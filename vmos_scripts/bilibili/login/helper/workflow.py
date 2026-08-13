"""BI 站首次启动、接码、验证码和登录结果确认工作流。"""

from __future__ import annotations

import calendar
import json
import logging
import random
import re
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any

from bilibili.helper import (
    BILIBILI_MAIN_ACTIVITY,
    BILIBILI_PACKAGE_NAME,
    BilibiliApp,
)
from common_helper import (
    CaptchaSolver,
    CaptchaType,
    ClickCaptchaResult,
    SliderCaptchaResult,
    matches_captcha_text,
    png_size,
    render_captcha_annotation,
    run_ocr,
)
from vmos_helper import ControlApiClient

from .config import LoginConfig
from .sms import (
    ActivationLease,
    CancellationDecision,
    GrizzlySmsRequestError,
    GrizzlySmsClient,
    SmsCountry,
    parse_national_phone_number,
)


LOGGER = logging.getLogger(__name__)
PHONE_INPUT = {"resource_id": "tv.danmaku.bili:id/phone_number"}
AGREEMENT_CHECKBOX = {"resource_id": "tv.danmaku.bili:id/log_reg_checkbox"}
SUBMIT_BUTTON = {"resource_id": "tv.danmaku.bili:id/tv_submit"}
CODE_INPUT = {"resource_id": "tv.danmaku.bili:id/code"}
GET_CODE = {"resource_id": "tv.danmaku.bili:id/get_code"}
AVATAR_LAYOUT = {"xpath": '//node[@resource-id="tv.danmaku.bili:id/avatar_layout"]'}
COUNTRY_CONTAINER = {
    "xpath": '//node[@resource-id="tv.danmaku.bili:id/country_code_container"]'
}
COUNTRY_CODE_TEXT = {"resource_id": "tv.danmaku.bili:id/country_code_text"}
COUNTRY_LIST = {
    "xpath": '//node[@resource-id="tv.danmaku.bili:id/select_dialog_listview"]'
}
COUNTRY_ITEM = {"resource_id": "android:id/text1"}
LOGIN_SUCCESS_MARKERS = (
    "首页",
    "动态",
    "热门",
    "我的",
    "home",
    "popular",
    "profile",
    "following",
)
LANGUAGE_MARKER = {"text": ".*Match app language.*"}
LANGUAGE_ACTION = {"text": ".*Enable.*"}
PRIVACY_MARKER = {"resource_id": "tv.danmaku.bili:id/privacy_info"}
PRIVACY_ACTION = {"resource_id": "tv.danmaku.bili:id/agree"}
TRANSLATION_MARKER = {"text": ".*Auto-Translation.*"}
TRANSLATION_ACTION = {"text": ".*Start.*"}
BIRTHDAY_MARKER = {"text": ".*your birthday.*"}
NAVIGATION_TRANSITION_LIMIT = 20
STALE_LOGIN_RECOVERY_LIMIT = 3
COUNTRY_CLICK_ATTEMPTS = 3
COUNTRY_CONFIRM_ATTEMPTS = 3
SMS_SUBMIT_STABILIZE_DELAY = 2.0
LOGIN_RESULT_ACTIVITY_ATTEMPTS = 3
LOGIN_RESULT_ACTIVITY_INTERVAL = 2.0
SMS_SEND_CONFIRM_ATTEMPTS = 5
SMS_SEND_CONFIRM_INTERVAL = 2.0
SMS_RESEND_READY_ATTEMPTS = 5
SMS_RESEND_READY_INTERVAL = 1.0
BILIBILI_FULLSCREEN_LOGIN_ACTIVITY = (
    "tv.danmaku.bili.fullscreen.FullscreenLoginActivity"
)
LOGIN_FRAGMENT_CONTAINER_ID = "tv.danmaku.bili:id/fragment_login_container"
LOGIN_FRAGMENT_CONTAINER = {"resource_id": LOGIN_FRAGMENT_CONTAINER_ID}
PROFILE_TAB = {"text": "^(?:Me|我的)$"}


class LoginPageState(str, Enum):
    """启动恢复阶段可以安全识别并迁移的 B 站页面状态。"""

    LANGUAGE_PROMPT = "language_prompt"
    PRIVACY_PROMPT = "privacy_prompt"
    TRANSLATION_PROMPT = "translation_prompt"
    BIRTHDAY_PROMPT = "birthday_prompt"
    LOGIN_ENTRY = "login_entry"
    PHONE_LOGIN = "phone_login"
    COUNTRY_LIST = "country_list"
    CAPTCHA = "captcha"
    SMS_CODE = "sms_code"
    LOGGED_IN = "logged_in"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class LoginPageSnapshot:
    """一次只读页面识别结果；marker 用于解释分类证据。"""

    state: LoginPageState
    marker: str


class SmsCostRiskError(RuntimeError):
    """短信可能已发送但无法安全确认；必须停止任务，禁止自动换号。"""


class SmsManualInterventionRequired(SmsCostRiskError):
    """自动化已停止并把当前激活完整交给用户。"""

    manual_handoff = True


class SmsCountdownEvidenceUnavailable(RuntimeError):
    """倒计时节点或 OCR 证据获取失败，本次不能作为有效否定确认。"""


class LoginWorkflow:
    """编排单台 VMOS 设备上的 BI 站接码登录生命周期。"""

    def __init__(
        self,
        app: BilibiliApp,
        device: ControlApiClient,
        config: LoginConfig,
        country: SmsCountry,
        sms_client: GrizzlySmsClient,
        captcha_solver: CaptchaSolver,
        ocr_engine: Any,
    ) -> None:
        self.app = app
        self.device = device
        self.config = config
        self.country = country
        self.sms_client = sms_client
        self.captcha_solver = captcha_solver
        self.ocr_engine = ocr_engine

    def run(self) -> int:
        """执行完整登录；每次运行最多使用配置允许的号码数量。"""
        if self.config.execution.dry_run:
            return self._run_dry()

        LOGGER.info("开始准备 BI 站登录页面")
        self.device.grant_permissions(
            BILIBILI_PACKAGE_NAME,
            ["android.permission.POST_NOTIFICATIONS"],
        )
        self.app.start()
        self._wait(self.config.navigation.start_delay, "等待 B 站启动完成")
        if self._reach_phone_login():
            LOGGER.info("当前设备已经处于登录后的稳定页面，无需获取接码号码")
            return 0

        total_numbers = self.config.sms.number_retry_limit + 1
        last_error: Exception | None = None
        for number_index in range(total_numbers):
            if number_index and self._reach_phone_login():
                LOGGER.info("换号前确认设备已经登录，无需继续获取号码")
                return 0
            LOGGER.info(
                "准备获取登录号码：number_attempt=%d/%d country_code=%s "
                "service=zs max_price=%.4f",
                number_index + 1,
                total_numbers,
                self.country.code,
                self.config.sms.max_price,
            )
            activation = self.sms_client.get_number(
                self.country.code,
                self.config.sms.max_price,
            )
            lease = ActivationLease(self.sms_client, activation)
            LOGGER.info(
                "登录激活阶段开始：number_attempt=%d/%d activation_id=%s "
                "phone_suffix=%s stage=number_acquired",
                number_index + 1,
                total_numbers,
                activation.activation_id,
                activation.phone_number[-4:],
            )
            try:
                with lease:
                    LOGGER.info(
                        "登录激活阶段：activation_id=%s stage=submit_phone",
                        activation.activation_id,
                    )
                    self._submit_phone_number(activation.phone_number)
                    self._handle_captcha_until_sms_page()
                    LOGGER.info(
                        "登录激活阶段：activation_id=%s "
                        "stage=captcha_complete_sms_page_confirmed",
                        activation.activation_id,
                    )
                    self._confirm_sms_countdown()
                    first_round_started_at = time.monotonic()
                    LOGGER.info(
                        "登录激活阶段：activation_id=%s "
                        "stage=sms_send_confirmed next=set_ready",
                        activation.activation_id,
                    )
                    lease.ready()
                    code = self._receive_sms_code(
                        lease,
                        first_round_started_at=first_round_started_at,
                    )
                    LOGGER.info(
                        "登录激活阶段：activation_id=%s "
                        "stage=sms_code_received next=submit_code code_length=%d",
                        activation.activation_id,
                        len(code),
                    )
                    try:
                        self._submit_sms_code(code)
                        if not self._confirm_login_success():
                            raise RuntimeError(
                                "短信验证码提交后的 Activity 页面证据未确认登录成功"
                            )
                    except RuntimeError as exc:
                        raise SmsCostRiskError(
                            "已收到短信验证码且该号码可能已经计费，"
                            "本次登录结果未确认，禁止自动换号"
                        ) from exc
                    LOGGER.info(
                        "BI 站接码登录成功：activation_id=%s "
                        "number_attempt=%d/%d stage=login_confirmed",
                        activation.activation_id,
                        number_index + 1,
                        total_numbers,
                    )
                    return 0
            except SmsCostRiskError as exc:
                LOGGER.error(
                    "登录激活因计费风险停止：number_attempt=%d/%d "
                    "activation_id=%s terminal_state=%s error=%s",
                    number_index + 1,
                    total_numbers,
                    activation.activation_id,
                    lease.state.value,
                    exc,
                )
                if isinstance(exc, SmsManualInterventionRequired):
                    raise
                if not lease.closed:
                    raise SmsCostRiskError(
                        f"{exc}；activation_id={activation.activation_id} 的取消状态也未确认，"
                        "请先检查 Grizzly 激活记录"
                    ) from exc
                raise
            except RuntimeError as exc:
                if not lease.closed:
                    raise SmsCostRiskError(
                        "当前号码失败后未取得 Grizzly 的明确 ACCESS_CANCEL，"
                        "为避免并行激活和重复计费已停止换号："
                        f"activation_id={activation.activation_id} error={exc}"
                    ) from exc
                last_error = exc
                LOGGER.warning(
                    "当前号码登录失败且取消已确认，将按配置决定是否换号："
                    "number_attempt=%d/%d activation_id=%s cancel_confirmed=true "
                    "has_next=%s error=%s",
                    number_index + 1,
                    total_numbers,
                    activation.activation_id,
                    number_index + 1 < total_numbers,
                    exc,
                )
        raise RuntimeError(
            f"号码重试次数已用尽：number_total={total_numbers} last_error={last_error}"
        )

    def _run_dry(self) -> int:
        """只读截图和 OCR，记录当前页面及下一动作，不触发任何设备或接码副作用。"""
        LOGGER.info("dry-run 开始只读检查：不会启动 App、授予权限、取号、点击或输入")
        image = self.device.screenshot_png()
        lines = run_ocr(image, self.config.ocr.min_score, self.ocr_engine)
        LOGGER.info(
            "dry-run 页面识别完成：country=%s line_count=%d next_action=根据当前页面恢复登录流程",
            self.country.name,
            len(lines),
        )
        LOGGER.debug(
            "dry-run OCR 行：%s",
            json.dumps([line.as_dict() for line in lines], ensure_ascii=False),
        )
        return 0

    def _reach_phone_login(self) -> bool:
        """通过显式状态机恢复到已选国家的手机号页。

        返回 ``True`` 表示在已知主页面确认已登录。只有当前页面无法归入任何
        登录状态时，才按 quiz 的两阶段导航原则回到 MainActivityV2 重新识别。
        """
        main_navigation_done = False
        login_entry_seen = False
        country_selected = False
        stale_recovery_count = 0
        for transition in range(1, NAVIGATION_TRANSITION_LIMIT + 1):
            snapshot = self._classify_page(
                main_navigation_done and not login_entry_seen
            )
            LOGGER.info(
                "登录页面状态识别：transition=%d/%d state=%s marker=%s",
                transition,
                NAVIGATION_TRANSITION_LIMIT,
                snapshot.state.value,
                snapshot.marker,
            )
            state = snapshot.state
            if state is LoginPageState.PHONE_LOGIN:
                if not country_selected:
                    self._select_country()
                LOGGER.info("手机号登录页和国家选择组件均已确认")
                return False
            if state is LoginPageState.COUNTRY_LIST:
                self._select_country_from_open_list()
                country_selected = True
                continue
            if state is LoginPageState.LOGIN_ENTRY:
                login_entry_seen = True
                self._click_required(AVATAR_LAYOUT, "登录入口")
                self._wait(self.config.navigation.page_delay, "等待登录入口页面迁移")
                continue
            if state is LoginPageState.LANGUAGE_PROMPT:
                self._click_required(LANGUAGE_ACTION, "匹配系统语言")
                self._wait(self.config.navigation.page_delay, "等待语言弹窗关闭")
                continue
            if state is LoginPageState.PRIVACY_PROMPT:
                self._accept_privacy_prompt()
                continue
            if state is LoginPageState.TRANSLATION_PROMPT:
                self._click_required(TRANSLATION_ACTION, "自动翻译")
                continue
            if state is LoginPageState.BIRTHDAY_PROMPT:
                self._select_birthday()
                continue
            if state in {LoginPageState.CAPTCHA, LoginPageState.SMS_CODE}:
                stale_recovery_count += 1
                if stale_recovery_count > STALE_LOGIN_RECOVERY_LIMIT:
                    raise RuntimeError("恢复旧登录进度超过安全次数，无法返回手机号页面")
                LOGGER.info(
                    "检测到没有本次激活上下文的旧登录进度，执行返回恢复：state=%s attempt=%d/%d",
                    state.value,
                    stale_recovery_count,
                    STALE_LOGIN_RECOVERY_LIMIT,
                )
                self.device.press_back()
                self._wait(self.config.navigation.page_delay, "等待旧登录页面返回")
                continue
            if state is LoginPageState.LOGGED_IN:
                return True
            if main_navigation_done:
                raise RuntimeError(
                    "进入 MainActivityV2 后仍无法识别登录按钮或国家选择组件"
                )
            LOGGER.info("当前不是已知登录页面，回到 MainActivityV2 后重新判断")
            self.app.start_main_activity()
            self._wait(self.config.navigation.page_delay, "等待 B 站主页面出现")
            main_navigation_done = True
        raise RuntimeError("登录页面状态迁移次数已用尽")

    def _classify_page(self, allow_logged_in: bool) -> LoginPageSnapshot:
        """先截图识别覆盖层，再用节点锚点分类当前登录页面。

        验证码可能覆盖手机号输入控件，因此其 OCR 证据优先于底层节点；国家列表
        同理优先于手机号页面。登录成功只允许在已经走过已知 MainActivity 导航后
        判断，避免把普通首页的“首页/我的”误当成已登录证据。
        """
        image = self.device.screenshot_png()
        lines = run_ocr(image, self.config.ocr.min_score, self.ocr_engine)
        texts = [line.text for line in lines]
        captcha_type = self._captcha_type(texts)
        if captcha_type is not None:
            return LoginPageSnapshot(LoginPageState.CAPTCHA, captcha_type.value)
        checks = (
            (COUNTRY_LIST, LoginPageState.COUNTRY_LIST, "country_list"),
            (CODE_INPUT, LoginPageState.SMS_CODE, "code_input"),
            (GET_CODE, LoginPageState.SMS_CODE, "get_code"),
            (LANGUAGE_MARKER, LoginPageState.LANGUAGE_PROMPT, "language"),
            (BIRTHDAY_MARKER, LoginPageState.BIRTHDAY_PROMPT, "birthday"),
            (PRIVACY_MARKER, LoginPageState.PRIVACY_PROMPT, "privacy"),
            (TRANSLATION_MARKER, LoginPageState.TRANSLATION_PROMPT, "translation"),
        )
        for selector, state, marker in checks:
            if self.device.query_nodes(selector):
                return LoginPageSnapshot(state, marker)
        if self.device.query_nodes(COUNTRY_CONTAINER):
            return LoginPageSnapshot(LoginPageState.PHONE_LOGIN, "country_component")
        if self.device.query_nodes(PHONE_INPUT):
            return LoginPageSnapshot(LoginPageState.PHONE_LOGIN, "phone_input")
        if self.device.query_nodes(AVATAR_LAYOUT):
            return LoginPageSnapshot(LoginPageState.LOGIN_ENTRY, "avatar_layout")
        stable_marker = self._stable_marker_from_texts(texts)
        if allow_logged_in and stable_marker:
            return LoginPageSnapshot(LoginPageState.LOGGED_IN, stable_marker)
        return LoginPageSnapshot(LoginPageState.UNKNOWN, stable_marker or "no_known_marker")

    def _click_required(self, selector: dict[str, Any], label: str) -> None:
        """执行状态迁移动作；只允许点击当前分类明确对应的目标。"""
        if not self.device.click_node(selector, self.config.navigation.node_wait_timeout):
            raise RuntimeError(f"已识别{label}页面，但对应按钮点击失败")
        LOGGER.info("登录页面状态迁移动作完成：action=%s", label)

    def _accept_privacy_prompt(self) -> None:
        """点击唯一的隐私接受按钮，并确认弹窗已真正关闭。"""
        if not self.device.click_node(
            PRIVACY_ACTION,
            self.config.navigation.node_wait_timeout,
        ):
            raise RuntimeError(
                "已识别用户协议与隐私页面，但接受按钮点击失败"
            )
        LOGGER.info("隐私弹窗接受按钮点击接口已执行")
        self._wait(self.config.navigation.page_delay, "等待隐私弹窗关闭")
        if self.device.query_nodes(PRIVACY_MARKER):
            raise RuntimeError(
                "隐私弹窗接受按钮点击接口已执行，但隐私弹窗未关闭"
            )
        LOGGER.info("登录页面状态迁移动作完成：action=用户协议与隐私")

    def _select_birthday(self) -> None:
        """从页面默认值一月一日 2000 年滚动到随机合法生日。"""
        minimum_year, maximum_year = self.config.navigation.birthday_year_range
        year = random.randint(minimum_year, maximum_year)
        month = random.randint(1, 12)
        day = random.randint(1, calendar.monthrange(year, month)[1])
        month_selector = {
            "xpath": "//node[@scrollable='true' and .//node[@text='January' or "
            "@text='February' or @text='March' or @text='April' or @text='May' or "
            "@text='June' or @text='July' or @text='August' or @text='September' or "
            "@text='October' or @text='November' or @text='December']]"
        }
        day_selector = {"xpath": month_selector["xpath"] + "/following-sibling::node[1]"}
        year_selector = {"xpath": month_selector["xpath"] + "/following-sibling::node[2]"}
        self._scroll_times(month_selector, "forward", month - 1, "生日月份")
        self._scroll_times(day_selector, "forward", day - 1, "生日日期")
        direction = "backward" if year <= 2000 else "forward"
        self._scroll_times(year_selector, direction, abs(2000 - year), "生日年份")
        if not self.device.click_node({"text": ".*Continue.*"}):
            raise RuntimeError("生日选择完成后 Continue 点击失败")
        LOGGER.info("随机生日选择完成：year=%d month=%d day=%d", year, month, day)
        self._wait(self.config.navigation.page_delay, "等待生日页面关闭")

    def _scroll_times(
        self,
        selector: dict[str, Any],
        direction: str,
        count: int,
        label: str,
    ) -> None:
        for index in range(count):
            if not self.device.scroll_node(selector, direction):
                raise RuntimeError(f"{label}滚动失败：step={index + 1}/{count}")
        LOGGER.debug("滚动选择完成：label=%s direction=%s count=%d", label, direction, count)

    def _select_country(self) -> None:
        """从手机号页面打开国家列表，再交给已打开列表的幂等处理。"""
        if not self.device.click_node(COUNTRY_CONTAINER, self.config.navigation.node_wait_timeout):
            raise RuntimeError("无法打开国家选择列表")
        self._wait(self.config.navigation.page_delay, "等待国家列表出现")
        if not self.device.query_nodes(COUNTRY_LIST, self.config.navigation.node_wait_timeout):
            raise RuntimeError("点击国家选择组件后未确认国家列表出现")
        self._select_country_from_open_list()

    def _select_country_from_open_list(self) -> None:
        """选择已经打开的国家列表，支持应用恢复在第 7 步的情况。"""
        aliases = tuple(alias for alias in self.country.aliases if alias)
        if not aliases:
            raise RuntimeError("目标国家没有可用于 B 站匹配的名称")
        pattern = _country_name_pattern(aliases)
        LOGGER.debug(
            "生成 B 站国家节点精确匹配条件：country=%s code=%s aliases=%s",
            self.country.name,
            self.country.code,
            aliases,
        )
        scroll_direction = "forward"
        direction_switched = False
        for scroll_index in range(self.config.navigation.country_scroll_limit + 1):
            list_nodes = self.device.query_nodes(COUNTRY_LIST)
            if not list_nodes:
                raise RuntimeError(
                    "国家查找过程中列表已关闭，拒绝继续滚动或点击"
                )
            target_nodes = self.device.query_nodes({"text": pattern})
            visible_countries = self._visible_country_texts()
            LOGGER.info(
                "国家列表状态判断：country=%s code=%s scroll=%d/%d "
                "list_open=true target_visible=%s visible_count=%d direction=%s decision=%s",
                self.country.name,
                self.country.code,
                scroll_index,
                self.config.navigation.country_scroll_limit,
                bool(target_nodes),
                len(visible_countries),
                scroll_direction,
                "click" if target_nodes else "scroll",
            )
            LOGGER.debug(
                "国家列表当前可见项：scroll=%d countries=%s",
                scroll_index,
                visible_countries,
            )
            if target_nodes:
                self._click_visible_country(pattern, scroll_index, target_nodes)
                LOGGER.info(
                    "国家选择成功：country=%s code=%s scroll_count=%d",
                    self.country.name,
                    self.country.code,
                    scroll_index,
                )
                return
            if scroll_index >= self.config.navigation.country_scroll_limit:
                break
            scrolled = self.device.scroll_node(
                COUNTRY_LIST,
                scroll_direction,
                speed="10",
                duration=1000,
            )
            if not scrolled:
                if direction_switched:
                    raise RuntimeError(
                        "国家列表正反方向均已无法继续滚动，未找到目标国家"
                    )
                previous_direction = scroll_direction
                scroll_direction = _opposite_scroll_direction(scroll_direction)
                direction_switched = True
                LOGGER.warning(
                    "国家列表当前方向无法滚动，尝试反方向：from=%s to=%s",
                    previous_direction,
                    scroll_direction,
                )
                scrolled = self.device.scroll_node(
                    COUNTRY_LIST,
                    scroll_direction,
                    speed="10",
                    duration=1000,
                )
                if not scrolled:
                    raise RuntimeError(
                        "国家列表正反方向均已无法继续滚动，未找到目标国家"
                    )
            LOGGER.info(
                "当前屏未找到目标国家，已执行列表滚动：attempt=%d/%d direction=%s",
                scroll_index + 1,
                self.config.navigation.country_scroll_limit,
                scroll_direction,
            )
            image = self.device.screenshot_png()
            lines = run_ocr(image, self.config.ocr.min_score, self.ocr_engine)
            self._log_ocr_diagnostics(
                f"国家列表滚动后 attempt={scroll_index + 1}",
                lines,
            )
            if not self.device.query_nodes(COUNTRY_LIST):
                raise RuntimeError("国家列表滚动后意外关闭，拒绝继续操作")
            updated_countries = self._visible_country_texts()
            updated_target_nodes = self.device.query_nodes({"text": pattern})
            visible_changed = (
                not visible_countries
                or not updated_countries
                or visible_countries != updated_countries
            )
            LOGGER.info(
                "国家列表滚动结果确认：attempt=%d/%d list_open=true "
                "visible_changed=%s target_visible=%s before_count=%d after_count=%d "
                "next_decision=%s",
                scroll_index + 1,
                self.config.navigation.country_scroll_limit,
                visible_changed,
                bool(updated_target_nodes),
                len(visible_countries),
                len(updated_countries),
                "click" if updated_target_nodes else "recheck_before_scroll",
            )
            LOGGER.debug(
                "国家列表滚动后可见项：attempt=%d countries=%s",
                scroll_index + 1,
                updated_countries,
            )
            if not visible_changed and not updated_target_nodes:
                if direction_switched:
                    raise RuntimeError(
                        "国家列表反方向滚动后可见项仍未变化，未找到目标国家"
                    )
                previous_direction = scroll_direction
                scroll_direction = _opposite_scroll_direction(scroll_direction)
                direction_switched = True
                LOGGER.warning(
                    "国家列表滚动后可见项未变化，下一轮尝试反方向：from=%s to=%s",
                    previous_direction,
                    scroll_direction,
                )
        raise RuntimeError(f"滚动国家列表后仍未找到：{self.country.name}")

    def _visible_country_texts(self) -> tuple[str, ...]:
        """只读获取国家弹窗当前可见项，用于确认滚动确实推进了列表。"""
        return tuple(
            text
            for node in self.device.query_nodes(COUNTRY_ITEM)
            if (text := str(node.get("text", "")).strip())
        )

    def _click_visible_country(
        self,
        pattern: str,
        scroll_index: int,
        target_nodes: list[dict[str, Any]] | None = None,
    ) -> bool:
        """点击当前屏可见的目标国家，并通过列表关闭和手机号控件确认迁移。

        调用方必须先只读判断目标可见；目标一旦可见，即使点击接口暂时失败也只
        能重试同一目标，不能再滚动到其他国家。
        """
        visible_nodes = target_nodes
        if visible_nodes is None:
            visible_nodes = self.device.query_nodes({"text": pattern})
        if not visible_nodes:
            return False
        click_reported = False
        for click_attempt in range(1, COUNTRY_CLICK_ATTEMPTS + 1):
            LOGGER.info(
                "尝试点击目标国家节点：country=%s code=%s scroll=%d click=%d/%d",
                self.country.name,
                self.country.code,
                scroll_index,
                click_attempt,
                COUNTRY_CLICK_ATTEMPTS,
            )
            clicked = self.device.click_node({"text": pattern})
            if clicked:
                click_reported = True
                LOGGER.info(
                    "目标国家点击接口已执行：country=%s code=%s click=%d/%d",
                    self.country.name,
                    self.country.code,
                    click_attempt,
                    COUNTRY_CLICK_ATTEMPTS,
                )
            else:
                LOGGER.warning(
                    "目标国家已确认可见但点击未执行，不滚动并重试同一目标：click=%d/%d",
                    click_attempt,
                    COUNTRY_CLICK_ATTEMPTS,
                )
            self._wait(self.config.navigation.page_delay, "等待国家点击后的页面迁移")
            if self._confirm_country_page_transition(pattern):
                return True
            if click_attempt < COUNTRY_CLICK_ATTEMPTS:
                LOGGER.warning(
                    "目标国家点击后列表仍未关闭，将重新点击同一目标：click=%d/%d",
                    click_attempt,
                    COUNTRY_CLICK_ATTEMPTS,
                )
        raise RuntimeError("目标国家点击接口已执行，但列表持续未关闭，未确认选择成功")

    def _confirm_country_page_transition(self, pattern: str) -> bool:
        """有限轮询国家弹窗关闭，并记录目标节点的 checked 业务证据。"""
        for confirm_attempt in range(1, COUNTRY_CONFIRM_ATTEMPTS + 1):
            list_open = bool(self.device.query_nodes(COUNTRY_LIST))
            phone_ready = bool(self.device.query_nodes(PHONE_INPUT))
            target_nodes = self.device.query_nodes({"text": pattern}) if list_open else []
            checked = any(node.get("checked") is True for node in target_nodes)
            if not list_open and phone_ready:
                LOGGER.info(
                    "国家点击后的页面迁移已确认：confirm=%d/%d",
                    confirm_attempt,
                    COUNTRY_CONFIRM_ATTEMPTS,
                )
                return True
            LOGGER.warning(
                "国家点击后的页面迁移尚未完成：confirm=%d/%d "
                "list_open=%s phone_ready=%s target_count=%d checked=%s",
                confirm_attempt,
                COUNTRY_CONFIRM_ATTEMPTS,
                list_open,
                phone_ready,
                len(target_nodes),
                checked,
            )
            if confirm_attempt < COUNTRY_CONFIRM_ATTEMPTS:
                self._wait(self.config.navigation.page_delay, "继续等待国家列表关闭")
        return False

    def _submit_phone_number(self, phone_number: str) -> None:
        calling_code_nodes = self.device.query_nodes(
            COUNTRY_CODE_TEXT,
            self.config.navigation.node_wait_timeout,
        )
        calling_code_values = tuple(
            dict.fromkeys(
                text
                for node in calling_code_nodes
                if (text := str(node.get("text", "")).strip())
            )
        )
        LOGGER.debug(
            "读取 B 站手机号页国家区号节点：selector=%s node_count=%d values=%s",
            COUNTRY_CODE_TEXT,
            len(calling_code_nodes),
            calling_code_values,
        )
        if not calling_code_values:
            raise RuntimeError(
                "手机号输入前未读取到 B 站页面国家区号：country_code_text"
            )
        if len(calling_code_values) != 1:
            raise RuntimeError(
                "B 站手机号页出现多个不同国家区号："
                f"values={calling_code_values}"
            )
        normalized = parse_national_phone_number(
            phone_number,
            calling_code_values[0],
        )
        LOGGER.info(
            "已按 B 站页面区号截取接码号码：country=%s calling_code=+%s "
            "international_length=%d national_length=%d phone_suffix=%s",
            self.country.name,
            normalized.calling_code,
            len(phone_number.lstrip("+")),
            len(normalized.national_number),
            normalized.national_number[-4:],
        )
        if not self.device.set_node_text(
            PHONE_INPUT,
            normalized.national_number,
            self.config.navigation.node_wait_timeout,
        ):
            raise RuntimeError("手机号输入失败")
        self._wait(self.config.navigation.input_delay, "等待手机号输入完成")
        checkbox_nodes = self.device.query_nodes(AGREEMENT_CHECKBOX)
        if not checkbox_nodes:
            raise RuntimeError("手机号登录页缺少用户协议勾选框")
        if not any(node.get("checked") is True for node in checkbox_nodes):
            if not self.device.click_node(AGREEMENT_CHECKBOX):
                raise RuntimeError("用户协议勾选失败")
            self._wait(self.config.navigation.input_delay, "等待用户协议状态更新")
            confirmed = self.device.query_nodes(AGREEMENT_CHECKBOX)
            if not any(node.get("checked") is True for node in confirmed):
                raise RuntimeError("用户协议点击后未确认勾选状态")
        if not self.device.click_node(SUBMIT_BUTTON):
            raise RuntimeError("手机号登录提交按钮点击失败")
        LOGGER.info("手机号已提交，开始等待并处理验证码")
        self._wait(self.config.navigation.page_delay, "等待验证码或短信页面出现")

    def _handle_captcha_until_sms_page(self) -> None:
        for attempt in range(1, self.config.captcha.max_attempts + 1):
            image = self.device.screenshot_png()
            width, height = png_size(image)
            lines = run_ocr(image, self.config.ocr.min_score, self.ocr_engine)
            texts = [line.text for line in lines]
            captcha_type = self._captcha_type(texts)
            failure_marker = self._captcha_failure_marker(texts)
            transition_marker = self._captcha_transition_marker(texts)
            captcha_overlay_visible = (
                captcha_type is not None
                or failure_marker is not None
                or transition_marker is not None
            )
            self._log_ocr_diagnostics(
                f"登录验证码页面 attempt={attempt}/{self.config.captcha.max_attempts}",
                lines,
            )
            if not captcha_overlay_visible and (
                self.device.query_nodes(GET_CODE) or self.device.query_nodes(CODE_INPUT)
            ):
                LOGGER.info("图形验证码已结束，短信验证码输入页已出现")
                return

            if failure_marker is not None:
                # 失败页上的 1/2/3 是上一轮点击标记，会污染候选检测和视觉匹配；
                # 失败文案比小号数字稳定，命中后只等待页面刷新，绝不把当前图送给模型。
                LOGGER.warning(
                    "检测到上一轮点选验证码失败页，本轮跳过识别和点击："
                    "marker=%r retry_after=%.1fs",
                    failure_marker,
                    self.config.navigation.page_delay,
                )
                self._wait(
                    self.config.navigation.page_delay,
                    "等待失败验证码页面刷新后重新截图",
                )
                continue
            if transition_marker is not None:
                LOGGER.info(
                    "验证码页面仍处于过渡态，本轮不点击：marker=%r retry_after=%.1fs",
                    transition_marker,
                    self.config.navigation.page_delay,
                )
                self._wait(
                    self.config.navigation.page_delay,
                    "等待验证码过渡态结束后重新截图",
                )
                continue
            LOGGER.info(
                "识别登录图形验证码：attempt=%d/%d type=%s",
                attempt,
                self.config.captcha.max_attempts,
                captcha_type.value if captcha_type else "unknown",
            )
            if captcha_type is CaptchaType.CLICK:
                self._submit_click_captcha(image, width, height)
            elif captcha_type is CaptchaType.SLIDER:
                self._submit_slider_captcha(image, width, height)
            else:
                LOGGER.warning("当前截图未识别为受支持验证码，本轮不点击")
            self._wait(self.config.navigation.page_delay, "等待验证码业务结果")

        # 最后一次验证码动作后页面仍可能在等待期间完成迁移；必须用新截图确认，
        # 不能沿用动作前的覆盖层状态而把已成功进入短信页误判为次数耗尽。
        final_image = self.device.screenshot_png()
        final_lines = run_ocr(
            final_image,
            self.config.ocr.min_score,
            self.ocr_engine,
        )
        final_texts = [line.text for line in final_lines]
        final_overlay_visible = (
            self._captcha_type(final_texts) is not None
            or self._captcha_failure_marker(final_texts) is not None
            or self._captcha_transition_marker(final_texts) is not None
        )
        self._log_ocr_diagnostics("登录验证码页面最终迁移确认", final_lines)
        if not final_overlay_visible and (
            self.device.query_nodes(GET_CODE) or self.device.query_nodes(CODE_INPUT)
        ):
            LOGGER.info("最后一次验证码动作后已确认进入短信验证码页面")
            return
        raise RuntimeError("图形验证码处理次数已用尽，仍未进入短信验证码页面")

    @staticmethod
    def _captcha_type(texts: list[str]) -> CaptchaType | None:
        if any(matches_captcha_text(text, "click_prompt") for text in texts):
            return CaptchaType.CLICK
        if any(matches_captcha_text(text, "slider_prompt") for text in texts):
            return CaptchaType.SLIDER
        return None

    @staticmethod
    def _captcha_failure_marker(texts: list[str]) -> str | None:
        """返回失败语义映射命中的实际文案，未命中时返回 ``None``。"""
        return next(
            (
                text
                for text in texts
                if matches_captcha_text(text, "failure")
            ),
            None,
        )

    @staticmethod
    def _captcha_transition_marker(texts: list[str]) -> str | None:
        """识别会遮挡底层短信节点的 Loading/验证中过渡层。"""
        pattern = re.compile(r"(?:\bloading\b|\bverifying\b|\bplease\s*wait\b|加载中|验证中)", re.I)
        return next((text for text in texts if pattern.search(text)), None)

    def _submit_click_captcha(self, image: bytes, width: int, height: int) -> None:
        result = self.captcha_solver.solve(image, CaptchaType.CLICK)
        if not isinstance(result, ClickCaptchaResult):
            raise RuntimeError("点选验证码识别返回了错误结果类型")
        if result.confidence < self.config.captcha.min_confidence:
            raise RuntimeError("点选验证码整体置信度低于安全阈值")
        if any(
            point.confidence < self.config.captcha.min_match_confidence
            for point in result.click_points
        ):
            raise RuntimeError("点选验证码存在低置信度目标，拒绝点击")
        click_plan = tuple(
            (
                point,
                self._jitter_point(point.point, width, height),
            )
            for point in result.click_points
        )
        if getattr(self.device, "screenshot_artifacts_enabled", False):
            annotated = render_captcha_annotation(
                image,
                result,
                tuple((point.order, click_point) for point, click_point in click_plan),
            )
            self.device.save_screenshot_artifact("点选验证码标注", annotated)
            self.device.save_screenshot_artifact(
                "视觉模型输入",
                result.layout.model_image,
            )
        for point, (x, y) in click_plan:
            self.device.click(x, y)
            LOGGER.info("点选验证码目标已点击：order=%d point=(%d,%d)", point.order, x, y)
            self._wait(
                self.config.captcha.click_interval,
                f"等待下一个验证码点选动作：order={point.order + 1}",
            )
        confirm = self._bounded_point(result.confirm_point, width, height)
        self.device.click(*confirm)
        LOGGER.info("点选验证码确认按钮已点击：point=%s", confirm)

    def _submit_slider_captcha(self, image: bytes, width: int, height: int) -> None:
        result = self.captcha_solver.solve(image, CaptchaType.SLIDER)
        if not isinstance(result, SliderCaptchaResult):
            raise RuntimeError("滑块验证码识别返回了错误结果类型")
        if result.confidence < self.config.captcha.min_confidence:
            raise RuntimeError("滑块验证码置信度低于安全阈值")
        start = self._bounded_point(result.start, width, height)
        end = self._bounded_point(result.end, width, height)
        self.device.swipe(*start, *end, self.config.captcha.swipe_duration_ms)
        LOGGER.info("滑块验证码已执行：start=%s end=%s", start, end)

    def _jitter_point(
        self,
        point: tuple[int, int],
        width: int,
        height: int,
    ) -> tuple[int, int]:
        jitter = self.config.captcha.click_jitter
        return self._bounded_point(
            (
                point[0] + random.randint(-jitter, jitter),
                point[1] + random.randint(-jitter, jitter),
            ),
            width,
            height,
        )

    @staticmethod
    def _bounded_point(
        point: tuple[int, int],
        width: int,
        height: int,
    ) -> tuple[int, int]:
        if not 0 <= point[0] < width or not 0 <= point[1] < height:
            raise RuntimeError(f"验证码坐标越界：point={point} screen={width}x{height}")
        return point

    def _confirm_sms_countdown(self) -> None:
        try:
            countdown_exists = self._has_sms_countdown(
                "发送验证码前",
                include_ocr=True,
            )
        except SmsCountdownEvidenceUnavailable as exc:
            raise SmsManualInterventionRequired(
                "发送前无法确认当前是否已有短信倒计时，"
                "为避免重复扣费已停止全部自动操作并交由用户处理"
            ) from exc
        if countdown_exists:
            LOGGER.info("短信发送倒计时已出现，号码已被 B 站接受")
            return
        self._click_and_confirm_sms_send("发送验证码")

    def _click_and_confirm_sms_send(self, action: str) -> None:
        """点击一次后重跑完整验证码状态机，再只读确认短信倒计时。"""
        try:
            clicked = self.device.click_node(GET_CODE)
        except RuntimeError as exc:
            clicked = False
            LOGGER.warning(
                "%s按钮请求结果未知，不重复点击并转入只读确认：error=%s",
                action,
                exc,
            )
        else:
            LOGGER.debug("%s按钮动作结果：clicked=%s", action, clicked)
            if not clicked:
                LOGGER.warning(
                    "%s按钮未确认执行，不重复点击并转入只读确认",
                    action,
                )
        try:
            self._wait(
                self.config.navigation.page_delay,
                f"等待{action}后的页面迁移",
            )
            self._handle_captcha_until_sms_page()
            self._confirm_sms_send_after_click(action)
        except SmsManualInterventionRequired:
            raise
        except Exception as exc:
            LOGGER.error(
                "%s 后的完整页面状态确认失败，停止自动操作并交由用户处理: %s",
                action,
                exc,
            )
            raise SmsManualInterventionRequired(
                f"{action}可能已生效，但点击后的完整页面状态确认失败；"
                "已停止全部自动操作并交由用户处理"
            ) from exc

    def _confirm_sms_send_after_click(self, action: str) -> None:
        """点击后最多五次重跑完整页面识别并只读确认倒计时。"""
        evidence_errors: list[str] = []
        for attempt in range(1, SMS_SEND_CONFIRM_ATTEMPTS + 1):
            self._wait(
                SMS_SEND_CONFIRM_INTERVAL,
                f"等待{action}倒计时确认：attempt={attempt}",
            )
            try:
                # 验证码可能晚于第一次页面迁移确认出现；每次倒计时检查前都重新
                # 执行完整状态机，避免只轮询倒计时而漏掉延迟的点选/滑块验证码。
                self._handle_captcha_until_sms_page()
                confirmed = self._has_sms_countdown(
                    f"{action}后 attempt={attempt}/{SMS_SEND_CONFIRM_ATTEMPTS}",
                    include_ocr=True,
                )
            except SmsCountdownEvidenceUnavailable as exc:
                evidence_errors.append(str(exc))
                LOGGER.warning(
                    "%s后第 %d/%d 次倒计时证据不完整，"
                    "仅继续只读确认，不重复点击：error=%s",
                    action,
                    attempt,
                    SMS_SEND_CONFIRM_ATTEMPTS,
                    exc,
                )
                continue
            if confirmed:
                LOGGER.info(
                    "%s后已确认短信倒计时：attempt=%d/%d",
                    action,
                    attempt,
                    SMS_SEND_CONFIRM_ATTEMPTS,
                )
                return
            if attempt < SMS_SEND_CONFIRM_ATTEMPTS:
                LOGGER.warning(
                    "%s后暂未确认倒计时，仅继续只读确认，不重复点击："
                    "attempt=%d/%d",
                    action,
                    attempt,
                    SMS_SEND_CONFIRM_ATTEMPTS,
                )
        detail = (
            f"；evidence_errors={evidence_errors}"
            if evidence_errors
            else ""
        )
        raise SmsManualInterventionRequired(
            f"{action}后连续 {SMS_SEND_CONFIRM_ATTEMPTS} 次仍未发现短信倒计时，"
            "判定发送确认失败；已停止全部自动操作，请用户自行确认页面和短信状态"
            f"{detail}"
        )

    def _has_sms_countdown(
        self,
        stage: str = "短信倒计时检查",
        *,
        include_ocr: bool = False,
    ) -> bool:
        """使用节点及可选 OCR 证据判断发送按钮是否已进入倒计时。"""
        nodes: list[dict[str, Any]] = []
        evidence_errors: list[str] = []
        try:
            nodes = self.device.query_nodes(GET_CODE)
        except RuntimeError as exc:
            evidence_errors.append(f"节点查询失败：{exc}")
            LOGGER.warning("%s节点证据获取失败：error=%s", stage, exc)
        pattern = re.compile(
            r"(?:resend(?:verification)?code|重新(?:发送|获取)验证码|获取验证码)"
            r".*?\d+(?:s|秒)",
            re.I,
        )
        def normalize(value: str) -> str:
            return re.sub(r"\s+", "", value).casefold()

        node_matched = any(
            pattern.search(normalize(str(node.get("text", "")))) for node in nodes
        )
        ocr_matched = False
        ocr_checked = False
        if include_ocr and not node_matched:
            try:
                image = self.device.screenshot_png()
                lines = run_ocr(image, self.config.ocr.min_score, self.ocr_engine)
            except (RuntimeError, OSError) as exc:
                evidence_errors.append(f"OCR 证据获取失败：{exc}")
                LOGGER.warning("%s OCR 证据获取失败：error=%s", stage, exc)
            else:
                ocr_checked = True
                ocr_texts = [str(line.text) for line in lines]
                ocr_candidates = [*ocr_texts, "".join(ocr_texts)]
                ocr_matched = any(
                    pattern.search(normalize(text)) for text in ocr_candidates
                )
                self._log_ocr_diagnostics(f"{stage} OCR", lines)
        matched = node_matched or ocr_matched
        LOGGER.debug(
            "%s倒计时证据：node_count=%d node_matched=%s "
            "ocr_checked=%s ocr_matched=%s matched=%s nodes=%s",
            stage,
            len(nodes),
            node_matched,
            ocr_checked,
            ocr_matched,
            matched,
            json.dumps(
                [self._node_diagnostic(node) for node in nodes],
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        )
        if not matched and evidence_errors:
            raise SmsCountdownEvidenceUnavailable("; ".join(evidence_errors))
        return matched

    def _receive_sms_code(
        self,
        lease: ActivationLease,
        *,
        first_round_started_at: float | None = None,
    ) -> str:
        """按独立轮次轮询验证码，并在轮末执行确定性的取消/重发决策。"""
        round_limit = self.config.sms.verification_round_limit
        LOGGER.info(
            "开始等待短信验证码：activation_id=%s round_limit=%d "
            "round_timeout=%.1fs poll_interval=%.1fs",
            lease.activation.activation_id,
            round_limit,
            self.config.sms.round_timeout,
            self.config.sms.poll_interval,
        )
        for round_index in range(1, round_limit + 1):
            LOGGER.info(
                "开始短信轮询轮次：activation_id=%s round=%d/%d timeout=%.1fs",
                lease.activation.activation_id,
                round_index,
                round_limit,
                self.config.sms.round_timeout,
            )
            code = self._poll_sms_round(
                lease,
                round_index,
                round_limit,
                started_at=first_round_started_at if round_index == 1 else None,
            )
            if code is not None:
                return code

            if not self._wait_for_resend_ready(round_index, round_limit):
                reason = (
                    f"第 {round_index}/{round_limit} 轮结束后连续 "
                    f"{SMS_RESEND_READY_ATTEMPTS} 次未发现可点击的 resend"
                )
                lease.handoff_manual(reason)
                raise SmsManualInterventionRequired(reason)

            cancellation = lease.cancel_both(
                f"第 {round_index}/{round_limit} 轮等待 {self.config.sms.round_timeout:g} 秒仍无码"
            )
            LOGGER.info(
                "轮末双取消合并决策：activation_id=%s round=%d/%d "
                "decision=%s reason=%s",
                lease.activation.activation_id,
                round_index,
                round_limit,
                cancellation.decision.value,
                cancellation.reason,
            )
            if cancellation.decision is CancellationDecision.CONFIRMED:
                raise RuntimeError(
                    f"第 {round_index}/{round_limit} 轮仍无码且取消已确认"
                )
            if cancellation.decision is CancellationDecision.MANUAL:
                reason = (
                    f"第 {round_index}/{round_limit} 轮双取消结果不确定："
                    f"{cancellation.reason}"
                )
                lease.handoff_manual(reason)
                raise SmsManualInterventionRequired(reason)
            if round_index >= round_limit:
                reason = (
                    f"第 {round_index}/{round_limit} 轮仍无码，双取消均被明确拒绝；"
                    "已达到同号轮次上限，不再重发"
                )
                lease.handoff_manual(reason)
                raise SmsManualInterventionRequired(reason)

            try:
                lease.retry()
            except RuntimeError as exc:
                reason = "Grizzly status=3 未精确返回 ACCESS_RETRY_GET，禁止点击 resend"
                lease.handoff_manual(reason)
                raise SmsManualInterventionRequired(reason) from exc
            self._click_and_confirm_sms_send("重新发送验证码")
            LOGGER.info(
                "重发后的倒计时已确认，下一轮从此刻开始计时："
                "activation_id=%s next_round=%d/%d",
                lease.activation.activation_id,
                round_index + 1,
                round_limit,
            )
        raise AssertionError("短信验证码轮次状态机异常退出")

    def _poll_sms_round(
        self,
        lease: ActivationLease,
        round_index: int,
        round_limit: int,
        *,
        started_at: float | None = None,
    ) -> str | None:
        """在本轮独立时限内轮询；所有等待态只表示继续等待。"""
        started = time.monotonic() if started_at is None else started_at
        poll_index = 0
        while True:
            elapsed = time.monotonic() - started
            remaining = self.config.sms.round_timeout - elapsed
            if remaining <= 0:
                LOGGER.warning(
                    "短信轮次等待结束：activation_id=%s round=%d/%d "
                    "elapsed=%.3fs polls=%d",
                    lease.activation.activation_id,
                    round_index,
                    round_limit,
                    elapsed,
                    poll_index,
                )
                return None
            poll_index += 1
            try:
                status = self.sms_client.get_status(
                    lease.activation.activation_id,
                    timeout=min(self.config.sms.request_timeout, remaining),
                )
            except GrizzlySmsRequestError as exc:
                LOGGER.warning(
                    "短信状态查询暂时失败，本轮继续：activation_id=%s "
                    "round=%d/%d poll=%d remaining=%.3fs error=%s",
                    lease.activation.activation_id,
                    round_index,
                    round_limit,
                    poll_index,
                    remaining,
                    exc,
                )
            except RuntimeError as exc:
                reason = f"短信状态返回无法安全解释，已停止自动操作：{exc}"
                lease.handoff_manual(reason)
                raise SmsManualInterventionRequired(reason) from exc
            else:
                upper = status.upper()
                if upper.startswith("STATUS_OK:"):
                    code = status.split(":", 1)[1].strip()
                    try:
                        lease.finish("Grizzly 已返回短信验证码，号码可能已经计费")
                    except RuntimeError as exc:
                        LOGGER.error(
                            "Grizzly 激活完成状态未确认，但继续提交已收到的验证码："
                            "activation_id=%s error=%s",
                            lease.activation.activation_id,
                            exc,
                        )
                    if re.fullmatch(r"\d{4,8}", code) is None:
                        raise SmsCostRiskError(
                            "Grizzly 已返回 STATUS_OK，但验证码不是 4 到 8 位数字"
                        )
                    return code
                if upper == "STATUS_CANCEL":
                    lease.mark_cancelled("getStatus 返回 STATUS_CANCEL")
                    raise RuntimeError("Grizzly SMS 激活已被取消")
                if not (
                    upper in {"STATUS_WAIT_CODE", "STATUS_WAIT_RESEND"}
                    or upper.startswith("STATUS_WAIT_RETRY:")
                ):
                    reason = f"未知 Grizzly SMS 激活状态：{_sms_status_label(status)}"
                    lease.handoff_manual(reason)
                    raise SmsManualInterventionRequired(reason)
                LOGGER.debug(
                    "等待短信验证码：activation_id=%s round=%d/%d poll=%d "
                    "remaining=%.3fs status=%s",
                    lease.activation.activation_id,
                    round_index,
                    round_limit,
                    poll_index,
                    remaining,
                    _sms_status_label(status),
                )
            remaining = self.config.sms.round_timeout - (time.monotonic() - started)
            if remaining > 0:
                self._wait(
                    min(self.config.sms.poll_interval, remaining),
                    "等待下一次短信状态查询",
                )

    def _wait_for_resend_ready(self, round_index: int, round_limit: int) -> bool:
        """轮末每秒只读检查 resend，最多五次且不做任何点击。"""
        pattern = re.compile(
            r"^(?:getcode|resend(?:verification)?code|重新(?:发送|获取)验证码|获取验证码)$",
            re.I,
        )
        for attempt in range(1, SMS_RESEND_READY_ATTEMPTS + 1):
            try:
                nodes = self.device.query_nodes(GET_CODE)
            except RuntimeError as exc:
                nodes = []
                LOGGER.warning(
                    "resend 节点查询失败，仅继续只读检查：attempt=%d/%d error=%s",
                    attempt,
                    SMS_RESEND_READY_ATTEMPTS,
                    exc,
                )
            available = any(
                pattern.fullmatch(
                    re.sub(r"\s+", "", str(node.get("text", ""))).casefold()
                )
                and node.get("clickable", True) is not False
                and node.get("enabled", True) is not False
                for node in nodes
            )
            LOGGER.debug(
                "轮末 resend 只读检查：round=%d/%d attempt=%d/%d available=%s",
                round_index,
                round_limit,
                attempt,
                SMS_RESEND_READY_ATTEMPTS,
                available,
            )
            if available:
                return True
            if attempt < SMS_RESEND_READY_ATTEMPTS:
                self._wait(SMS_RESEND_READY_INTERVAL, "等待 resend 按钮可用")
        return False

    @classmethod
    def _log_ocr_diagnostics(cls, stage: str, lines: list[Any]) -> None:
        """记录页面 OCR 审查证据；长号码掩码且永不包含图片正文。"""
        details: list[dict[str, Any]] = []
        for line in lines:
            if hasattr(line, "as_dict"):
                item = dict(line.as_dict())
            else:
                item = {
                    "text": str(getattr(line, "text", "")),
                    "score": getattr(line, "score", None),
                    "box": getattr(line, "box", None),
                }
            item["text"] = cls._redact_diagnostic_text(str(item.get("text", "")))
            details.append(item)
        LOGGER.debug(
            "%s OCR 明细：line_count=%d lines=%s",
            stage,
            len(details),
            json.dumps(details, ensure_ascii=False, separators=(",", ":")),
        )

    @classmethod
    def _node_diagnostic(cls, node: dict[str, Any]) -> dict[str, Any]:
        """提取定位短信按钮所需的稳定字段，避免把整个接口响应无差别写入日志。"""
        result: dict[str, Any] = {}
        for key in (
            "text",
            "content_desc",
            "class",
            "resource_id",
            "bounds",
            "enabled",
            "clickable",
            "focusable",
            "focused",
            "selected",
            "checked",
        ):
            if key in node:
                value = node[key]
                if key in {"text", "content_desc"}:
                    value = cls._redact_diagnostic_text(str(value))
                result[key] = value
        return result

    @staticmethod
    def _redact_diagnostic_text(text: str) -> str:
        """掩码 OCR 或节点文本中的长电话号码，同时保留末四位供日志关联。"""
        return re.sub(
            r"(?<!\d)(\+?\d{5,11})(\d{4})(?!\d)",
            lambda match: f"<号码尾号:{match.group(2)}>",
            text,
        )

    def _submit_sms_code(self, code: str) -> None:
        if not self.device.set_node_text(CODE_INPUT, code, self.config.navigation.node_wait_timeout):
            raise RuntimeError("短信验证码输入失败")
        submit_delay = max(
            SMS_SUBMIT_STABILIZE_DELAY,
            self.config.navigation.input_delay,
        )
        self._wait(submit_delay, "等待短信验证码输入完成并稳定登录按钮")

        before_counts = self._sms_submit_control_counts()
        LOGGER.debug(
            "短信验证码提交前页面证据：submit_count=%d code_count=%d "
            "get_code_count=%d submit_delay=%.1f",
            *before_counts,
            submit_delay,
        )
        LOGGER.debug(
            "准备点击短信验证码登录按钮：selector=%s wait_timeout=%d",
            SUBMIT_BUTTON,
            self.config.navigation.node_wait_timeout,
        )
        if self.device.click_node(
            SUBMIT_BUTTON,
            self.config.navigation.node_wait_timeout,
        ):
            LOGGER.info(
                "短信验证码登录按钮点击成功，等待登录结果："
                "action=click selector=tv_submit"
            )
            self._wait(LOGIN_RESULT_ACTIVITY_INTERVAL, "等待登录提交后的 Activity 迁移")
            return

        after_counts = self._sms_submit_control_counts()
        LOGGER.debug(
            "短信验证码登录按钮未命中后的页面证据：submit_count=%d "
            "code_count=%d get_code_count=%d",
            *after_counts,
        )
        if not any(after_counts):
            LOGGER.info(
                "登录按钮点击请求未命中，但页面已经迁移，继续确认登录结果："
                "action=none reason=login_controls_disappeared_during_click"
            )
            self._wait(LOGIN_RESULT_ACTIVITY_INTERVAL, "等待登录提交后的 Activity 迁移")
            return
        raise RuntimeError(
            "短信验证码登录按钮点击失败：输入后已等待 "
            f"{submit_delay:.1f} 秒，当前页面仍有短信登录控件 "
            f"(submit={after_counts[0]}, code={after_counts[1]}, "
            f"get_code={after_counts[2]})"
        )

    def _sms_submit_control_counts(self) -> tuple[int, int, int]:
        """读取短信提交相关节点数量，用当前页面证据区分未点击与页面已迁移。"""
        return tuple(
            len(self.device.query_nodes(selector))
            for selector in (SUBMIT_BUTTON, CODE_INPUT, GET_CODE)
        )

    def _confirm_login_success(self) -> bool:
        """按顶层 Activity 和“我的”页登录容器判定本次短信登录结果。"""
        package_name = ""
        activity = ""
        for attempt in range(1, LOGIN_RESULT_ACTIVITY_ATTEMPTS + 1):
            package_name, activity = self.device.get_top_activity()
            LOGGER.info(
                "登录提交后顶层 Activity 检查：attempt=%d/%d package=%s "
                "activity=%s target=%s",
                attempt,
                LOGIN_RESULT_ACTIVITY_ATTEMPTS,
                package_name,
                activity,
                BILIBILI_MAIN_ACTIVITY,
            )
            if (
                package_name == BILIBILI_PACKAGE_NAME
                and activity == BILIBILI_MAIN_ACTIVITY
            ):
                break
            if attempt < LOGIN_RESULT_ACTIVITY_ATTEMPTS:
                self._wait(
                    LOGIN_RESULT_ACTIVITY_INTERVAL,
                    "顶层 Activity 尚未进入 MainActivityV2，等待后重查",
                )
        else:
            marker = (
                "fullscreen_login_activity"
                if activity == BILIBILI_FULLSCREEN_LOGIN_ACTIVITY
                else "main_activity_not_reached"
            )
            LOGGER.warning(
                "登录失败证据确认：stage=before_profile package=%s activity=%s "
                "marker=%s decision=failure",
                package_name,
                activity,
                marker,
            )
            return False

        self._click_profile_tab()
        self._wait(LOGIN_RESULT_ACTIVITY_INTERVAL, "等待 Me/我的 页面稳定")
        package_name, activity = self.device.get_top_activity()
        LOGGER.info(
            "Me/我的 点击后顶层 Activity 检查：package=%s activity=%s",
            package_name,
            activity,
        )

        if (
            package_name == BILIBILI_PACKAGE_NAME
            and activity == BILIBILI_MAIN_ACTIVITY
        ):
            profile_nodes = self.device.query_nodes(PROFILE_TAB)
            profile_selected = any(
                node.get("selected") is True for node in profile_nodes
            )
            if not profile_selected:
                LOGGER.warning(
                    "登录结果未确认：stage=profile marker=profile_tab_not_selected "
                    "node_count=%d decision=unknown",
                    len(profile_nodes),
                )
                return False
            login_container_nodes = self.device.query_nodes(LOGIN_FRAGMENT_CONTAINER)
            has_login_container = bool(login_container_nodes)
            LOGGER.info(
                "MainActivityV2 我的页登录容器节点检查：resource_id=%s "
                "node_count=%d found=%s",
                LOGIN_FRAGMENT_CONTAINER_ID,
                len(login_container_nodes),
                has_login_container,
            )
            if has_login_container:
                LOGGER.warning(
                    "登录失败证据确认：stage=profile marker=fragment_login_container "
                    "decision=failure"
                )
                return False
            LOGGER.info(
                "登录成功证据确认：stage=profile activity=MainActivityV2 "
                "fragment_login_container=false decision=success"
            )
            return True

        if activity == BILIBILI_FULLSCREEN_LOGIN_ACTIVITY:
            LOGGER.warning(
                "登录失败证据确认：stage=profile "
                "marker=fullscreen_login_activity decision=failure"
            )
            return False

        LOGGER.warning(
            "登录结果未确认：stage=profile package=%s activity=%s "
            "marker=unexpected_activity decision=unknown",
            package_name,
            activity,
        )
        return False

    def _click_profile_tab(self) -> None:
        """点击中英文环境下的 Me/我的标签，并兼容标签已经选中的幂等状态。"""
        nodes = self.device.query_nodes(PROFILE_TAB)
        if any(node.get("selected") is True for node in nodes):
            LOGGER.info("Me/我的 标签已经选中，跳过重复点击")
            return
        if self.device.click_node(
            PROFILE_TAB,
            self.config.navigation.node_wait_timeout,
        ):
            LOGGER.info("Me/我的 标签点击成功：selector=%s", PROFILE_TAB)
            return
        confirmed = self.device.query_nodes(PROFILE_TAB)
        if any(node.get("selected") is True for node in confirmed):
            LOGGER.info("Me/我的 点击接口未执行，但标签已确认选中")
            return
        raise RuntimeError("已进入 MainActivityV2，但 Me/我的 标签点击失败")

    @staticmethod
    def _stable_marker_from_texts(texts: list[str]) -> str | None:
        """从 OCR 文本中提取登录后页面候选标记，不单独作为启动成功证据。"""
        normalized = [text.casefold() for text in texts]
        return next(
            (
                marker
                for marker in LOGIN_SUCCESS_MARKERS
                if any(marker in text for text in normalized)
            ),
            None,
        )

    @staticmethod
    def _wait(seconds: float, reason: str) -> None:
        LOGGER.debug("等待 %.3f 秒：reason=%s", seconds, reason)
        if seconds > 0:
            time.sleep(seconds)


def _country_name_pattern(aliases: tuple[str, ...]) -> str:
    """生成国家列表整项匹配正则，避免短名称误命中其他国家或地区。"""
    normalized = tuple(dict.fromkeys(alias.strip() for alias in aliases if alias.strip()))
    if not normalized:
        raise RuntimeError("目标国家没有有效名称别名")
    return "^(?:" + "|".join(re.escape(alias) for alias in normalized) + ")$"


def _opposite_scroll_direction(direction: str) -> str:
    """返回国家列表唯一允许的反向滚动方向。"""
    if direction == "forward":
        return "backward"
    if direction == "backward":
        return "forward"
    raise ValueError(f"未知国家列表滚动方向：{direction}")


def _sms_status_label(status: str) -> str:
    """只保留 Grizzly 状态类别，隐藏可能附带的历史或当前验证码。"""
    prefix, separator, _ = status.strip().partition(":")
    clean_prefix = re.sub(
        r"(?<!\d)\d{4,8}(?!\d)",
        "<redacted>",
        prefix[:80],
    ) or "<empty>"
    return f"{clean_prefix}:<redacted>" if separator else clean_prefix
