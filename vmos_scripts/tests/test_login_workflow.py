"""覆盖 BI 站接码登录状态流转和 dry-run 安全门。"""

from __future__ import annotations

import re
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

from bilibili.helper import BILIBILI_MAIN_ACTIVITY
from bilibili.login.helper import (
    ActivationLease,
    ActivationLeaseState,
    GrizzlySmsRequestError,
    SmsActivation,
    SmsCountry,
    load_config,
)
from bilibili.login.helper.workflow import (
    AVATAR_LAYOUT,
    BILIBILI_FULLSCREEN_LOGIN_ACTIVITY,
    BIRTHDAY_MARKER,
    CODE_INPUT,
    COUNTRY_CONTAINER,
    COUNTRY_CODE_TEXT,
    COUNTRY_ITEM,
    COUNTRY_LIST,
    GET_CODE,
    LOGIN_FRAGMENT_CONTAINER,
    LOGIN_RESULT_ACTIVITY_INTERVAL,
    PHONE_INPUT,
    PROFILE_TAB,
    PRIVACY_ACTION,
    PRIVACY_MARKER,
    SMS_SUBMIT_STABILIZE_DELAY,
    SUBMIT_BUTTON,
    LoginPageSnapshot,
    LoginPageState,
    LoginWorkflow,
    SmsCostRiskError,
    SmsManualInterventionRequired,
    _country_name_pattern,
)
from common_helper import CaptchaType, ClickCaptchaResult, ClickPointResult
from common_helper.captcha.click import (
    CandidateRegion,
    CaptchaLayout,
    CaptchaMatch,
    CaptchaMatchResult,
)


ROOT = Path(__file__).resolve().parents[1]


class DryRunDevice:
    """只允许截图的设备，任何写动作都会让测试失败。"""

    def __init__(self) -> None:
        self.screenshot_count = 0

    def screenshot_png(self) -> bytes:
        self.screenshot_count += 1
        return b"png"


class FakeSmsClient:
    """按预置顺序返回状态并记录激活状态更新。"""

    def __init__(
        self,
        statuses: list[str | Exception],
        status_updates: list[str | Exception] | None = None,
    ) -> None:
        self.statuses = list(statuses)
        self.status_updates = list(status_updates or [])
        self.updated: list[int] = []
        self.status_timeouts: list[float | None] = []

    def get_status(self, activation_id: str, timeout: float | None = None) -> str:
        del activation_id
        self.status_timeouts.append(timeout)
        status = self.statuses.pop(0)
        if isinstance(status, Exception):
            raise status
        return status

    def set_status(self, activation_id: str, status: int) -> str:
        del activation_id
        self.updated.append(status)
        if self.status_updates:
            response = self.status_updates.pop(0)
            if isinstance(response, Exception):
                raise response
            return response
        return {
            -1: "ACCESS_CANCEL",
            1: "ACCESS_READY",
            3: "ACCESS_RETRY_GET",
            6: "ACCESS_ACTIVATION",
            8: "ACCESS_CANCEL",
        }[status]


class SmsPageDevice:
    """提供短信重发按钮与倒计时节点。"""

    def __init__(self) -> None:
        self.resend_clicks = 0

    def click_node(self, selector, wait_timeout=0) -> bool:
        del wait_timeout
        if selector == GET_CODE:
            self.resend_clicks += 1
        return True

    def query_nodes(self, selector, wait_timeout=0):
        del wait_timeout
        if selector == GET_CODE:
            return [{"text": "Resend verification code (57s)"}]
        return []

    def screenshot_png(self) -> bytes:
        return b"png"


class SmsCountdownConfirmationDevice:
    """按顺序返回倒计时节点，并记录发送按钮是否被重复点击。"""

    def __init__(
        self,
        node_results: list[list[dict[str, object]] | Exception],
        *,
        click_success: bool = True,
    ) -> None:
        self.node_results = list(node_results)
        self.click_success = click_success
        self.clicks = 0
        self.screenshot_count = 0

    def click_node(self, selector, wait_timeout=0) -> bool:
        del wait_timeout
        if selector == GET_CODE:
            self.clicks += 1
        return self.click_success

    def query_nodes(self, selector, wait_timeout=0):
        del selector, wait_timeout
        result = self.node_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def screenshot_png(self) -> bytes:
        self.screenshot_count += 1
        return b"png"


class PhoneSubmitDevice:
    """记录手机号输入值并模拟已勾选协议的登录页。"""

    def __init__(self, calling_code_text: str | None = "+66") -> None:
        self.phone_text = ""
        self.calling_code_text = calling_code_text

    def set_node_text(self, selector, text, wait_timeout=0) -> bool:
        del selector, wait_timeout
        self.phone_text = text
        return True

    def query_nodes(self, selector, wait_timeout=0):
        del wait_timeout
        if selector == COUNTRY_CODE_TEXT:
            if self.calling_code_text is None:
                return []
            return [{"text": self.calling_code_text}]
        if selector.get("resource_id", "").endswith("log_reg_checkbox"):
            return [{"checked": True}]
        return []

    def click_node(self, selector, wait_timeout=0) -> bool:
        del selector, wait_timeout
        return True


class SmsSubmitDevice:
    """模拟短信验证码输入后等待节点稳定并点击登录按钮。"""

    def __init__(
        self,
        *,
        transition_after_input: bool = False,
        click_success: bool = True,
    ) -> None:
        self.transition_after_input = transition_after_input
        self.click_success = click_success
        self.controls_visible = True
        self.input_values: list[str] = []
        self.clicks: list[tuple[dict, int]] = []

    def set_node_text(self, selector, text, wait_timeout=0) -> bool:
        del wait_timeout
        if selector != CODE_INPUT:
            return False
        self.input_values.append(text)
        if self.transition_after_input:
            self.controls_visible = False
        return True

    def query_nodes(self, selector, wait_timeout=0):
        del wait_timeout
        if self.controls_visible and selector in (SUBMIT_BUTTON, CODE_INPUT, GET_CODE):
            return [{}]
        return []

    def click_node(self, selector, wait_timeout=0) -> bool:
        self.clicks.append((selector, wait_timeout))
        return (
            self.controls_visible
            and selector == SUBMIT_BUTTON
            and self.click_success
        )


class LoginResultDevice:
    """按顺序返回顶层 Activity，并记录 Me/我的 与登录容器节点操作。"""

    def __init__(
        self,
        activities: list[str],
        *,
        has_login_container: bool = False,
    ) -> None:
        self.activities = list(activities)
        self.has_login_container = has_login_container
        self.profile_selected = False
        self.profile_clicks = 0
        self.login_container_queries = 0

    def get_top_activity(self) -> tuple[str, str]:
        if not self.activities:
            raise AssertionError("测试没有提供足够的 Activity 状态")
        return "tv.danmaku.bili", self.activities.pop(0)

    def query_nodes(self, selector, wait_timeout=0):
        del wait_timeout
        if selector == PROFILE_TAB:
            return [{"selected": self.profile_selected}]
        if selector == LOGIN_FRAGMENT_CONTAINER:
            self.login_container_queries += 1
            return [{}] if self.has_login_container else []
        return []

    def click_node(self, selector, wait_timeout=0) -> bool:
        del wait_timeout
        if selector != PROFILE_TAB:
            return False
        self.profile_clicks += 1
        self.profile_selected = True
        return True


class CountryDevice:
    """模拟目标国家需要滚动两次才可点击的列表。"""

    def __init__(self) -> None:
        self.country_attempts = 0
        self.scrolls = 0
        self.screenshot_count = 0
        self.list_open = False

    def screenshot_png(self) -> bytes:
        self.screenshot_count += 1
        return b"png"

    def click_node(self, selector, wait_timeout=0) -> bool:
        del wait_timeout
        if selector.get("xpath") and "country_code_container" in selector["xpath"]:
            self.list_open = True
            return True
        if "text" in selector:
            self.country_attempts += 1
            self.list_open = False
            return True
        return False

    def scroll_node(self, selector, direction, **kwargs) -> bool:
        del selector, direction, kwargs
        self.scrolls += 1
        return True

    def query_nodes(self, selector, wait_timeout=0):
        del wait_timeout
        if selector == COUNTRY_LIST:
            return [{}] if self.list_open else []
        if selector == PHONE_INPUT:
            return [{}]
        if selector == COUNTRY_ITEM and self.list_open:
            return [{"text": f"Country-{self.scrolls}"}]
        if "text" in selector and self.list_open and self.scrolls >= 2:
            return [{"text": "Thailand"}]
        return []


class ReverseCountryDevice(CountryDevice):
    """模拟向前不能滚动、切换向后后找到目标国家。"""

    def __init__(self) -> None:
        super().__init__()
        self.directions: list[str] = []

    def scroll_node(self, selector, direction, **kwargs) -> bool:
        del selector, kwargs
        self.directions.append(direction)
        if direction == "forward":
            return False
        self.scrolls = 2
        return True


class NoDirectionCountryDevice(CountryDevice):
    """模拟国家列表正反方向都无法继续滚动。"""

    def __init__(self) -> None:
        super().__init__()
        self.directions: list[str] = []

    def scroll_node(self, selector, direction, **kwargs) -> bool:
        del selector, kwargs
        self.directions.append(direction)
        return False


class StickyCountryDevice:
    """模拟首次点击已执行但国家弹窗延迟到第二次点击才关闭。"""

    def __init__(self) -> None:
        self.list_open = False
        self.target_clicks = 0

    def click_node(self, selector, wait_timeout=0) -> bool:
        del wait_timeout
        if selector == COUNTRY_CONTAINER:
            self.list_open = True
            return True
        if "text" in selector:
            self.target_clicks += 1
            if self.target_clicks >= 2:
                self.list_open = False
            return True
        return False

    def query_nodes(self, selector, wait_timeout=0):
        del wait_timeout
        if selector == COUNTRY_LIST:
            return [{}] if self.list_open else []
        if selector == PHONE_INPUT:
            return [{}]
        if "text" in selector and self.list_open:
            return [{"text": "Thailand", "checked": True}]
        return []


class StateMachineApp:
    """记录状态机是否只在未知页面回退到主 Activity。"""

    def __init__(self) -> None:
        self.main_activity_starts = 0

    def start_main_activity(self) -> None:
        self.main_activity_starts += 1


class StateMachineDevice:
    """提供页面分类所需的只读节点并记录迁移动作。"""

    def __init__(self, present: tuple[dict, ...] = ()) -> None:
        self.present = present
        self.clicked: list[dict] = []
        self.back_count = 0

    def screenshot_png(self) -> bytes:
        return b"png"

    def query_nodes(self, selector, wait_timeout=0):
        del wait_timeout
        return [{}] if selector in self.present else []

    def click_node(self, selector, wait_timeout=0) -> bool:
        del wait_timeout
        self.clicked.append(selector)
        return True

    def press_back(self) -> None:
        self.back_count += 1


class PrivacyPromptDevice:
    """模拟隐私弹窗在接受动作后关闭或继续滞留。"""

    def __init__(self, *, closes_after_click: bool) -> None:
        self.closes_after_click = closes_after_click
        self.prompt_visible = True
        self.clicked: list[dict] = []

    def click_node(self, selector, wait_timeout=0) -> bool:
        del wait_timeout
        self.clicked.append(selector)
        if selector == PRIVACY_ACTION and self.closes_after_click:
            self.prompt_visible = False
        return selector == PRIVACY_ACTION

    def query_nodes(self, selector, wait_timeout=0):
        del wait_timeout
        if selector == PRIVACY_MARKER and self.prompt_visible:
            return [{}]
        return []


class ClickCaptchaDevice:
    """记录实际坐标点击，默认不启用运行截图产物。"""

    screenshot_artifacts_enabled = False

    def __init__(self) -> None:
        self.points: list[tuple[int, int]] = []

    def click(self, x: int, y: int) -> None:
        self.points.append((x, y))


class FailedCaptchaRetryDevice:
    """首张截图为失败页，第二张截图模拟已经进入短信验证码页。"""

    def __init__(self) -> None:
        self.screenshot_count = 0

    def screenshot_png(self) -> bytes:
        self.screenshot_count += 1
        return b"png"

    def query_nodes(self, selector, wait_timeout=0):
        del wait_timeout
        if selector == GET_CODE and self.screenshot_count >= 2:
            return [{"text": "Resend verification code (57s)"}]
        return []


def make_workflow(device, sms_client) -> LoginWorkflow:
    """使用模板配置构造不访问真实设备和模型的工作流。"""
    config = load_config(ROOT / "bilibili/login/config.template.yaml")
    return LoginWorkflow(
        app=object(),  # type: ignore[arg-type]
        device=device,  # type: ignore[arg-type]
        config=config,
        country=SmsCountry("52", "Thailand", ("Thailand", "泰国")),
        sms_client=sms_client,  # type: ignore[arg-type]
        captcha_solver=object(),  # type: ignore[arg-type]
        ocr_engine=object(),
    )


class LoginWorkflowTest(unittest.TestCase):
    """验证高风险动作受控、短信重发和国家滚动确认。"""

    def test_dry_run_only_reads_one_screenshot(self) -> None:
        device = DryRunDevice()
        workflow = make_workflow(device, object())
        with patch("bilibili.login.helper.workflow.run_ocr", return_value=[]):
            self.assertEqual(workflow.run(), 0)
        self.assertEqual(device.screenshot_count, 1)

    def test_waiting_statuses_poll_until_full_round_timeout(self) -> None:
        sms = FakeSmsClient(
            ["STATUS_WAIT_CODE", "STATUS_WAIT_RESEND", "STATUS_WAIT_RETRY:123456"]
        )
        workflow = make_workflow(SmsPageDevice(), sms)
        lease = ActivationLease(
            sms,
            SmsActivation("activation-1", "66812345678"),
        )  # type: ignore[arg-type]
        with (
            patch.object(workflow, "_wait"),
            patch(
                "bilibili.login.helper.workflow.time.monotonic",
                side_effect=[0.0, 0.0, 10.0, 10.0, 20.0, 20.0, 30.0, 60.0],
            ),
        ):
            self.assertIsNone(workflow._poll_sms_round(lease, 1, 5))
        self.assertEqual(len(sms.status_timeouts), 3)
        self.assertEqual(sms.updated, [])

    def test_sms_countdown_debug_log_contains_node_evidence(self) -> None:
        workflow = make_workflow(SmsPageDevice(), object())
        with self.assertLogs(
            "bilibili.login.helper.workflow", level="DEBUG"
        ) as logs:
            self.assertTrue(workflow._has_sms_countdown("测试发送后"))
        output = "\n".join(logs.output)
        self.assertIn("测试发送后倒计时证据", output)
        self.assertIn('"text":"Resend verification code (57s)"', output)
        self.assertIn("matched=True", output)

    def test_sms_countdown_accepts_supported_chinese_wording(self) -> None:
        for text in ("重新发送验证码（58秒）", "重新获取验证码 57s"):
            with self.subTest(text=text):
                device = SmsCountdownConfirmationDevice([[{"text": text}]])
                workflow = make_workflow(device, object())
                self.assertTrue(workflow._has_sms_countdown("中文倒计时"))

    def test_resend_ready_accepts_get_code_wording(self) -> None:
        device = SmsCountdownConfirmationDevice(
            [[{"text": "Get Code", "enabled": True, "clickable": True}]]
        )
        workflow = make_workflow(device, object())
        self.assertTrue(workflow._wait_for_resend_ready(1, 5))

    def test_sms_send_confirms_second_read_without_clicking_again(self) -> None:
        device = SmsCountdownConfirmationDevice(
            [[], [], [{"text": "Resend verification code (56s)"}]]
        )
        workflow = make_workflow(device, object())
        with (
            patch.object(workflow, "_wait") as wait,
            patch.object(workflow, "_handle_captcha_until_sms_page"),
            patch(
                "bilibili.login.helper.workflow.run_ocr",
                side_effect=[[], []],
            ),
        ):
            workflow._confirm_sms_countdown()
        self.assertEqual(device.clicks, 1)
        self.assertEqual(device.screenshot_count, 2)
        self.assertEqual(wait.call_count, 3)

    def test_existing_ocr_countdown_skips_duplicate_send(self) -> None:
        device = SmsCountdownConfirmationDevice([[]])
        workflow = make_workflow(device, object())
        split_lines = [
            SimpleNamespace(text="Resend verification", score=1.0, box=[]),
            SimpleNamespace(text="code (58s)", score=1.0, box=[]),
        ]
        with (
            patch.object(workflow, "_wait") as wait,
            patch.object(workflow, "_handle_captcha_until_sms_page"),
            patch(
                "bilibili.login.helper.workflow.run_ocr",
                return_value=split_lines,
            ),
        ):
            workflow._confirm_sms_countdown()
        self.assertEqual(device.clicks, 0)
        self.assertEqual(device.screenshot_count, 1)
        wait.assert_not_called()

    def test_sms_send_accepts_post_click_ocr_countdown_when_nodes_are_empty(self) -> None:
        device = SmsCountdownConfirmationDevice([[], []])
        workflow = make_workflow(device, object())
        countdown_line = SimpleNamespace(
            text="重新发送验证码（58秒）",
            score=1.0,
            box=[],
        )
        with (
            patch.object(workflow, "_wait") as wait,
            patch.object(workflow, "_handle_captcha_until_sms_page"),
            patch(
                "bilibili.login.helper.workflow.run_ocr",
                side_effect=[[], [countdown_line]],
            ),
        ):
            workflow._confirm_sms_countdown()
        self.assertEqual(device.clicks, 1)
        self.assertEqual(device.screenshot_count, 2)
        self.assertEqual(wait.call_count, 2)

    def test_uncertain_click_result_still_confirms_without_second_click(self) -> None:
        device = SmsCountdownConfirmationDevice(
            [[], [{"text": "Resend verification code (58s)"}]],
            click_success=False,
        )
        workflow = make_workflow(device, object())
        with (
            patch.object(workflow, "_handle_captcha_until_sms_page"),
            patch("bilibili.login.helper.workflow.run_ocr", return_value=[]),
        ):
            workflow._confirm_sms_countdown()
        self.assertEqual(device.clicks, 1)
        self.assertEqual(device.screenshot_count, 1)

    def test_sms_send_fails_only_after_five_full_state_checks(self) -> None:
        device = SmsCountdownConfirmationDevice([[] for _ in range(5)])
        workflow = make_workflow(device, object())
        with (
            patch.object(workflow, "_wait") as wait,
            patch.object(workflow, "_handle_captcha_until_sms_page") as page_state,
            patch("bilibili.login.helper.workflow.run_ocr", return_value=[]),
            self.assertRaisesRegex(
                SmsManualInterventionRequired,
                "连续 5 次.*发送确认失败",
            ),
        ):
            workflow._confirm_sms_send_after_click("重新发送验证码")
        self.assertEqual(device.clicks, 0)
        self.assertEqual(device.screenshot_count, 5)
        self.assertEqual(wait.call_count, 5)
        self.assertEqual(page_state.call_count, 5)

    def test_get_code_without_countdown_fails_and_hands_off_after_five_checks(
        self,
    ) -> None:
        device = SmsCountdownConfirmationDevice([[] for _ in range(6)])
        workflow = make_workflow(device, object())
        with (
            patch.object(workflow, "_wait") as wait,
            patch.object(workflow, "_handle_captcha_until_sms_page") as page_state,
            patch("bilibili.login.helper.workflow.run_ocr", return_value=[]),
            self.assertRaisesRegex(
                SmsManualInterventionRequired,
                "发送验证码后连续 5 次.*发送确认失败.*用户自行确认",
            ),
        ):
            workflow._confirm_sms_countdown()
        self.assertEqual(device.clicks, 1)
        self.assertEqual(device.screenshot_count, 6)
        self.assertEqual(wait.call_count, 6)
        self.assertEqual(page_state.call_count, 6)

    def test_countdown_can_appear_on_fifth_read_only_check(self) -> None:
        device = SmsCountdownConfirmationDevice(
            [[], [], [], [], [{"text": "Resend verification code (52s)"}]]
        )
        workflow = make_workflow(device, object())
        with (
            patch.object(workflow, "_wait") as wait,
            patch.object(workflow, "_handle_captcha_until_sms_page") as page_state,
            patch("bilibili.login.helper.workflow.run_ocr", return_value=[]),
        ):
            workflow._confirm_sms_send_after_click("重新发送验证码")
        self.assertEqual(wait.call_count, 5)
        self.assertEqual(page_state.call_count, 5)

    def test_countdown_wait_rechecks_full_state_before_every_read(self) -> None:
        workflow = make_workflow(SmsPageDevice(), object())
        order: list[str] = []

        def record_page_state() -> None:
            order.append("page_state")

        def record_countdown(*_args, **_kwargs) -> bool:
            order.append("countdown")
            return order.count("countdown") == 2

        with (
            patch.object(workflow, "_wait"),
            patch.object(
                workflow,
                "_handle_captcha_until_sms_page",
                side_effect=record_page_state,
            ),
            patch.object(
                workflow,
                "_has_sms_countdown",
                side_effect=record_countdown,
            ),
        ):
            workflow._confirm_sms_send_after_click("重新发送验证码")
        self.assertEqual(
            order,
            ["page_state", "countdown", "page_state", "countdown"],
        )

    def test_resend_click_runs_full_post_send_state_machine_once(self) -> None:
        device = SmsPageDevice()
        workflow = make_workflow(device, object())
        order: list[str] = []
        with (
            patch.object(workflow, "_wait") as wait,
            patch.object(
                workflow,
                "_handle_captcha_until_sms_page",
                side_effect=lambda: order.append("captcha"),
            ),
            patch.object(
                workflow,
                "_confirm_sms_send_after_click",
                side_effect=lambda _action: order.append("countdown"),
            ),
        ):
            workflow._click_and_confirm_sms_send("重新发送验证码")
        self.assertEqual(device.resend_clicks, 1)
        self.assertEqual(order, ["captcha", "countdown"])
        wait.assert_called_once_with(
            workflow.config.navigation.page_delay,
            "等待重新发送验证码后的页面迁移",
        )

    def test_captcha_overlay_wins_over_stale_sms_nodes(self) -> None:
        device = MagicMock()
        device.screenshot_png.return_value = b"png"
        device.query_nodes.return_value = [{"text": "stale sms node"}]
        workflow = make_workflow(device, object())
        workflow.config = replace(
            workflow.config,
            captcha=replace(workflow.config.captcha, max_attempts=1),
        )
        with (
            patch("bilibili.login.helper.workflow.png_size", return_value=(1080, 2400)),
            patch("bilibili.login.helper.workflow.run_ocr", return_value=[]),
            patch.object(workflow, "_captcha_type", return_value=CaptchaType.CLICK),
            patch.object(workflow, "_submit_click_captcha"),
            patch.object(workflow, "_wait"),
            self.assertRaisesRegex(RuntimeError, "仍未进入短信验证码页面"),
        ):
            workflow._handle_captcha_until_sms_page()

    def test_loading_overlay_wins_over_stale_sms_nodes(self) -> None:
        device = MagicMock()
        device.screenshot_png.return_value = b"png"
        device.query_nodes.return_value = [{"text": "stale sms node"}]
        workflow = make_workflow(device, object())
        workflow.config = replace(
            workflow.config,
            captcha=replace(workflow.config.captcha, max_attempts=1),
        )
        loading = SimpleNamespace(text="Loading...", score=1.0, box=[])
        with (
            patch("bilibili.login.helper.workflow.png_size", return_value=(1080, 2400)),
            patch("bilibili.login.helper.workflow.run_ocr", return_value=[loading]),
            patch.object(workflow, "_wait") as wait,
            self.assertRaisesRegex(RuntimeError, "仍未进入短信验证码页面"),
        ):
            workflow._handle_captcha_until_sms_page()
        wait.assert_called_once_with(
            workflow.config.navigation.page_delay,
            "等待验证码过渡态结束后重新截图",
        )

    def test_last_captcha_attempt_uses_fresh_page_state_after_wait(self) -> None:
        device = MagicMock()
        device.screenshot_png.return_value = b"png"
        sms_page_ready = False

        def query_nodes(selector, wait_timeout=0):
            del wait_timeout
            return [{}] if sms_page_ready and selector == GET_CODE else []

        def finish_transition(*_args) -> None:
            nonlocal sms_page_ready
            sms_page_ready = True

        device.query_nodes.side_effect = query_nodes
        workflow = make_workflow(device, object())
        workflow.config = replace(
            workflow.config,
            captcha=replace(workflow.config.captcha, max_attempts=1),
        )
        with (
            patch("bilibili.login.helper.workflow.png_size", return_value=(1080, 2400)),
            patch("bilibili.login.helper.workflow.run_ocr", return_value=[]),
            patch.object(
                workflow,
                "_captcha_type",
                side_effect=[CaptchaType.CLICK, None],
            ),
            patch.object(workflow, "_submit_click_captcha"),
            patch.object(workflow, "_wait", side_effect=finish_transition),
        ):
            workflow._handle_captcha_until_sms_page()
        self.assertEqual(device.screenshot_png.call_count, 2)

    def test_same_number_resend_requires_dual_denial_and_retry_status(self) -> None:
        sms = FakeSmsClient(
            [],
            [
                "EARLY_CANCEL_DENIED",
                "EARLY_CANCEL_DENIED",
                "ACCESS_RETRY_GET",
            ],
        )
        workflow = make_workflow(SmsPageDevice(), sms)
        workflow.config = replace(
            workflow.config,
            sms=replace(workflow.config.sms, verification_round_limit=2),
        )
        lease = ActivationLease(
            sms,
            SmsActivation("activation-1", "66812345678"),
        )  # type: ignore[arg-type]
        with (
            patch.object(workflow, "_poll_sms_round", side_effect=[None, "246810"]),
            patch.object(workflow, "_wait_for_resend_ready", return_value=True),
            patch.object(workflow, "_click_and_confirm_sms_send") as resend,
        ):
            self.assertEqual(workflow._receive_sms_code(lease), "246810")
        self.assertEqual(sms.updated, [-1, 8, 3])
        resend.assert_called_once_with("重新发送验证码")

    def test_post_resend_page_error_hands_off_without_second_cancel(self) -> None:
        sms = FakeSmsClient(
            [],
            [
                "EARLY_CANCEL_DENIED",
                "EARLY_CANCEL_DENIED",
                "ACCESS_RETRY_GET",
            ],
        )
        workflow = make_workflow(SmsPageDevice(), sms)
        workflow.config = replace(
            workflow.config,
            sms=replace(workflow.config.sms, verification_round_limit=2),
        )
        lease = ActivationLease(
            sms,
            SmsActivation("activation-1", "66812345678"),
        )  # type: ignore[arg-type]
        with (
            patch.object(workflow, "_poll_sms_round", return_value=None),
            patch.object(workflow, "_wait_for_resend_ready", return_value=True),
            patch.object(workflow, "_wait"),
            patch.object(
                workflow,
                "_handle_captcha_until_sms_page",
                side_effect=RuntimeError("OCR unavailable"),
            ),
            self.assertRaisesRegex(
                SmsManualInterventionRequired,
                "完整页面状态确认失败",
            ),
        ):
            with lease:
                workflow._receive_sms_code(lease)
        self.assertEqual(sms.updated, [-1, 8, 3])
        self.assertEqual(lease.state, ActivationLeaseState.MANUAL)

    def test_dual_cancel_success_switches_without_resend(self) -> None:
        sms = FakeSmsClient([], ["ACCESS_CANCEL", "EARLY_CANCEL_DENIED"])
        workflow = make_workflow(SmsPageDevice(), sms)
        lease = ActivationLease(
            sms,
            SmsActivation("activation-1", "66812345678"),
        )  # type: ignore[arg-type]
        with (
            patch.object(workflow, "_poll_sms_round", return_value=None),
            patch.object(workflow, "_wait_for_resend_ready", return_value=True),
            patch.object(workflow, "_click_and_confirm_sms_send") as resend,
            self.assertRaisesRegex(RuntimeError, "取消已确认"),
        ):
            workflow._receive_sms_code(lease)
        self.assertEqual(sms.updated, [-1, 8])
        self.assertTrue(lease.closed)
        resend.assert_not_called()

    def test_uncertain_dual_cancel_hands_off_without_resend(self) -> None:
        sms = FakeSmsClient(
            [],
            [RuntimeError("network unavailable"), "EARLY_CANCEL_DENIED"],
        )
        workflow = make_workflow(SmsPageDevice(), sms)
        lease = ActivationLease(
            sms,
            SmsActivation("activation-1", "66812345678"),
        )  # type: ignore[arg-type]
        with (
            patch.object(workflow, "_poll_sms_round", return_value=None),
            patch.object(workflow, "_wait_for_resend_ready", return_value=True),
            patch.object(workflow, "_click_and_confirm_sms_send") as resend,
            self.assertRaisesRegex(SmsManualInterventionRequired, "结果不确定"),
        ):
            workflow._receive_sms_code(lease)
        self.assertEqual(sms.updated, [-1, 8])
        self.assertEqual(lease.state, ActivationLeaseState.MANUAL)
        resend.assert_not_called()

    def test_missing_resend_hands_off_without_cancel(self) -> None:
        sms = FakeSmsClient([])
        workflow = make_workflow(SmsPageDevice(), sms)
        lease = ActivationLease(
            sms,
            SmsActivation("activation-1", "66812345678"),
        )  # type: ignore[arg-type]
        with (
            patch.object(workflow, "_poll_sms_round", return_value=None),
            patch.object(workflow, "_wait_for_resend_ready", return_value=False),
            self.assertRaisesRegex(SmsManualInterventionRequired, "未发现可点击"),
        ):
            workflow._receive_sms_code(lease)
        self.assertEqual(sms.updated, [])
        self.assertEqual(lease.state, ActivationLeaseState.MANUAL)

    def test_fifth_round_denial_never_resends_again(self) -> None:
        updates: list[str] = []
        for _ in range(4):
            updates.extend(
                ["EARLY_CANCEL_DENIED", "EARLY_CANCEL_DENIED", "ACCESS_RETRY_GET"]
            )
        updates.extend(["EARLY_CANCEL_DENIED", "EARLY_CANCEL_DENIED"])
        sms = FakeSmsClient([], updates)
        workflow = make_workflow(SmsPageDevice(), sms)
        lease = ActivationLease(
            sms,
            SmsActivation("activation-1", "66812345678"),
        )  # type: ignore[arg-type]
        with (
            patch.object(workflow, "_poll_sms_round", return_value=None) as poll,
            patch.object(workflow, "_wait_for_resend_ready", return_value=True),
            patch.object(workflow, "_click_and_confirm_sms_send") as resend,
            self.assertRaisesRegex(SmsManualInterventionRequired, "轮次上限"),
        ):
            workflow._receive_sms_code(lease)
        self.assertEqual(poll.call_count, 5)
        self.assertEqual(resend.call_count, 4)
        self.assertEqual(sms.updated.count(3), 4)
        self.assertEqual(sms.updated[-2:], [-1, 8])

    def test_workflow_changes_number_only_after_confirmed_cancel(self) -> None:
        sms = MagicMock()
        sms.get_number.side_effect = [
            SmsActivation("activation-1", "66812345678"),
            SmsActivation("activation-2", "66887654321"),
        ]
        sms.get_status.side_effect = AssertionError("poll should be mocked")
        sms.set_status.side_effect = [
            "ACCESS_READY",
            "ACCESS_CANCEL",
            "ACCESS_CANCEL",
            "ACCESS_READY",
            "ACCESS_CANCEL",
            "ACCESS_CANCEL",
        ]
        device = SmsPageDevice()
        device.grant_permissions = MagicMock()  # type: ignore[attr-defined]
        workflow = make_workflow(device, sms)
        workflow.app = MagicMock()
        workflow.config = replace(
            workflow.config,
            sms=replace(
                workflow.config.sms,
                number_retry_limit=1,
            ),
            execution=replace(workflow.config.execution, dry_run=False),
        )
        with (
            patch.object(workflow, "_reach_phone_login", side_effect=[False, False]),
            patch.object(workflow, "_submit_phone_number"),
            patch.object(workflow, "_handle_captcha_until_sms_page"),
            patch.object(workflow, "_confirm_sms_countdown") as initial_send,
            patch.object(workflow, "_poll_sms_round", return_value=None),
            patch.object(workflow, "_wait_for_resend_ready", return_value=True),
            patch.object(workflow, "_wait"),
            self.assertRaisesRegex(RuntimeError, "号码重试次数已用尽"),
        ):
            workflow.run()

        self.assertEqual(initial_send.call_count, 2)
        self.assertEqual(device.resend_clicks, 0)
        self.assertEqual(sms.get_number.call_count, 2)
        self.assertEqual(
            sms.set_status.call_args_list,
            [
                call("activation-1", 1),
                call("activation-1", -1),
                call("activation-1", 8),
                call("activation-2", 1),
                call("activation-2", -1),
                call("activation-2", 8),
            ],
        )

    def test_uncertain_send_evidence_never_triggers_automatic_number_change(self) -> None:
        sms = MagicMock()
        sms.get_number.return_value = SmsActivation(
            "activation-1",
            "66812345678",
        )
        device = MagicMock()
        workflow = make_workflow(device, sms)
        workflow.app = MagicMock()
        workflow.config = replace(
            workflow.config,
            execution=replace(workflow.config.execution, dry_run=False),
        )
        with (
            patch.object(workflow, "_reach_phone_login", return_value=False),
            patch.object(workflow, "_submit_phone_number"),
            patch.object(workflow, "_handle_captcha_until_sms_page"),
            patch.object(
                workflow,
                "_confirm_sms_countdown",
                side_effect=SmsManualInterventionRequired("发送状态不确定"),
            ),
            patch.object(workflow, "_wait"),
            self.assertRaisesRegex(SmsCostRiskError, "发送状态不确定"),
        ):
            workflow.run()
        sms.get_number.assert_called_once()

    def test_received_code_failure_never_cancels_or_changes_number(self) -> None:
        sms = MagicMock()
        sms.get_number.return_value = SmsActivation(
            "activation-1",
            "66812345678",
        )
        sms.get_status.return_value = "STATUS_OK:246810"
        sms.set_status.side_effect = ["ACCESS_READY", "ACCESS_ACTIVATION"]
        device = MagicMock()
        workflow = make_workflow(device, sms)
        workflow.app = MagicMock()
        workflow.config = replace(
            workflow.config,
            execution=replace(workflow.config.execution, dry_run=False),
        )
        with (
            patch.object(workflow, "_reach_phone_login", return_value=False),
            patch.object(workflow, "_submit_phone_number"),
            patch.object(workflow, "_handle_captcha_until_sms_page"),
            patch.object(workflow, "_confirm_sms_countdown"),
            patch.object(workflow, "_submit_sms_code"),
            patch.object(workflow, "_confirm_login_success", return_value=False),
            patch.object(workflow, "_wait"),
            self.assertRaisesRegex(SmsCostRiskError, "禁止自动换号"),
        ):
            workflow.run()
        sms.get_number.assert_called_once()
        self.assertEqual(
            sms.set_status.call_args_list,
            [call("activation-1", 1), call("activation-1", 6)],
        )

    def test_invalid_status_ok_code_finishes_and_forbids_number_change(self) -> None:
        sms = FakeSmsClient(["STATUS_OK:not-a-bilibili-code"])
        workflow = make_workflow(SmsPageDevice(), sms)
        lease = ActivationLease(
            sms,
            SmsActivation("activation-1", "66812345678"),
        )  # type: ignore[arg-type]
        with self.assertRaisesRegex(SmsCostRiskError, "不是 4 到 8 位数字"):
            workflow._poll_sms_round(lease, 1, 5)
        self.assertTrue(lease.closed)
        self.assertEqual(sms.updated, [6])

    def test_transient_status_request_error_keeps_current_round(self) -> None:
        sms = FakeSmsClient(
            [GrizzlySmsRequestError("temporary network error"), "STATUS_OK:246810"]
        )
        workflow = make_workflow(SmsPageDevice(), sms)
        lease = ActivationLease(
            sms,
            SmsActivation("activation-1", "66812345678"),
        )  # type: ignore[arg-type]
        with (
            patch.object(workflow, "_wait") as wait,
            patch(
                "bilibili.login.helper.workflow.time.monotonic",
                side_effect=[0.0, 0.0, 1.0, 2.0],
            ),
        ):
            self.assertEqual(workflow._poll_sms_round(lease, 1, 5), "246810")
        self.assertEqual(sms.updated, [6])
        self.assertEqual(len(sms.status_timeouts), 2)
        wait.assert_called_once()

    def test_phone_submit_uses_calling_code_from_current_page(self) -> None:
        device = PhoneSubmitDevice()
        workflow = make_workflow(device, object())
        with patch.object(workflow, "_wait"):
            workflow._submit_phone_number("66645059661")
        self.assertEqual(device.phone_text, "645059661")

    def test_phone_submit_rejects_missing_page_calling_code(self) -> None:
        device = PhoneSubmitDevice(None)
        workflow = make_workflow(device, object())
        with self.assertRaisesRegex(RuntimeError, "未读取到.*国家区号"):
            workflow._submit_phone_number("66645059661")
        self.assertEqual(device.phone_text, "")

    def test_phone_submit_rejects_number_not_matching_page_calling_code(self) -> None:
        device = PhoneSubmitDevice("+1")
        workflow = make_workflow(device, object())
        with self.assertRaisesRegex(RuntimeError, "页面国家区号不一致"):
            workflow._submit_phone_number("66645059661")
        self.assertEqual(device.phone_text, "")

    def test_sms_code_waits_two_seconds_then_clicks_current_submit_button(self) -> None:
        device = SmsSubmitDevice()
        workflow = make_workflow(device, object())
        with patch.object(workflow, "_wait") as wait:
            workflow._submit_sms_code("246810")

        self.assertEqual(device.input_values, ["246810"])
        self.assertEqual(
            device.clicks,
            [(SUBMIT_BUTTON, workflow.config.navigation.node_wait_timeout)],
        )
        self.assertEqual(
            wait.call_args_list[0].args,
            (SMS_SUBMIT_STABILIZE_DELAY, "等待短信验证码输入完成并稳定登录按钮"),
        )

    def test_sms_code_still_attempts_submit_when_controls_have_disappeared(self) -> None:
        device = SmsSubmitDevice(transition_after_input=True)
        workflow = make_workflow(device, object())
        with (
            patch.object(workflow, "_wait"),
            self.assertLogs("bilibili.login.helper.workflow", level="INFO") as logs,
        ):
            workflow._submit_sms_code("246810")

        self.assertEqual(
            device.clicks,
            [(SUBMIT_BUTTON, workflow.config.navigation.node_wait_timeout)],
        )
        self.assertIn(
            "action=none reason=login_controls_disappeared_during_click",
            "\n".join(logs.output),
        )

    def test_sms_code_click_failure_keeps_actionable_page_evidence(self) -> None:
        device = SmsSubmitDevice(click_success=False)
        workflow = make_workflow(device, object())
        with patch.object(workflow, "_wait"):
            with self.assertRaisesRegex(
                RuntimeError,
                r"已等待 2\.0 秒.*submit=1, code=1, get_code=1",
            ):
                workflow._submit_sms_code("246810")

    def test_login_result_main_profile_without_login_container_is_success(self) -> None:
        device = LoginResultDevice(
            [BILIBILI_MAIN_ACTIVITY, BILIBILI_MAIN_ACTIVITY]
        )
        workflow = make_workflow(device, object())
        with patch.object(workflow, "_wait") as wait:
            self.assertTrue(workflow._confirm_login_success())

        self.assertEqual(device.profile_clicks, 1)
        self.assertEqual(device.login_container_queries, 1)
        wait.assert_called_once_with(
            LOGIN_RESULT_ACTIVITY_INTERVAL,
            "等待 Me/我的 页面稳定",
        )

    def test_login_result_retries_main_activity_twice_before_profile_check(self) -> None:
        device = LoginResultDevice(
            [
                "tv.danmaku.bili.SplashActivity",
                "tv.danmaku.bili.TransientActivity",
                BILIBILI_MAIN_ACTIVITY,
                BILIBILI_MAIN_ACTIVITY,
            ]
        )
        workflow = make_workflow(device, object())
        with patch.object(workflow, "_wait") as wait:
            self.assertTrue(workflow._confirm_login_success())

        self.assertEqual(device.profile_clicks, 1)
        self.assertEqual(wait.call_count, 3)
        self.assertTrue(
            all(
                call.args[0] == LOGIN_RESULT_ACTIVITY_INTERVAL
                for call in wait.call_args_list
            )
        )

    def test_login_result_main_profile_with_login_container_is_failure(self) -> None:
        device = LoginResultDevice(
            [BILIBILI_MAIN_ACTIVITY, BILIBILI_MAIN_ACTIVITY],
            has_login_container=True,
        )
        workflow = make_workflow(device, object())
        with patch.object(workflow, "_wait"):
            self.assertFalse(workflow._confirm_login_success())

        self.assertEqual(device.profile_clicks, 1)
        self.assertEqual(device.login_container_queries, 1)

    def test_login_result_fullscreen_login_activity_after_profile_is_failure(self) -> None:
        device = LoginResultDevice(
            [BILIBILI_MAIN_ACTIVITY, BILIBILI_FULLSCREEN_LOGIN_ACTIVITY]
        )
        workflow = make_workflow(device, object())
        with patch.object(workflow, "_wait"):
            self.assertFalse(workflow._confirm_login_success())

        self.assertEqual(device.profile_clicks, 1)
        self.assertEqual(device.login_container_queries, 0)

    def test_login_result_other_activity_after_profile_is_unknown(self) -> None:
        device = LoginResultDevice(
            [BILIBILI_MAIN_ACTIVITY, "tv.danmaku.bili.VideoDetailsActivity"]
        )
        workflow = make_workflow(device, object())
        with patch.object(workflow, "_wait"):
            self.assertFalse(workflow._confirm_login_success())

        self.assertEqual(device.profile_clicks, 1)
        self.assertEqual(device.login_container_queries, 0)

    def test_login_result_stops_after_three_checks_without_main_activity(self) -> None:
        device = LoginResultDevice(
            [
                "tv.danmaku.bili.SplashActivity",
                "tv.danmaku.bili.TransientActivity",
                BILIBILI_FULLSCREEN_LOGIN_ACTIVITY,
            ]
        )
        workflow = make_workflow(device, object())
        with patch.object(workflow, "_wait") as wait:
            self.assertFalse(workflow._confirm_login_success())

        self.assertEqual(device.profile_clicks, 0)
        self.assertEqual(wait.call_count, 2)

    def test_ocr_diagnostic_masks_long_phone_number(self) -> None:
        line = SimpleNamespace(
            text="Phone 66645059661",
            score=0.99,
            box=[[1, 2], [3, 2], [3, 4], [1, 4]],
        )
        with self.assertLogs(
            "bilibili.login.helper.workflow", level="DEBUG"
        ) as logs:
            LoginWorkflow._log_ocr_diagnostics("未知页面", [line])
        output = "\n".join(logs.output)
        self.assertIn("未知页面 OCR 明细", output)
        self.assertIn("<号码尾号:9661>", output)
        self.assertNotIn("66645059661", output)

    def test_click_captcha_waits_configured_interval_between_actions(self) -> None:
        device = ClickCaptchaDevice()
        workflow = make_workflow(device, object())
        layout = CaptchaLayout(
            modal_bbox=(0, 0, 500, 900),
            target_bbox=(200, 20, 400, 120),
            image_bbox=(20, 140, 480, 700),
            confirm_bbox=(300, 730, 480, 850),
            refresh_bbox=(30, 730, 100, 850),
            target_count=2,
            candidates=(
                CandidateRegion("C1", (80, 200, 180, 300), (130, 250), 1000),
                CandidateRegion("C2", (280, 400, 380, 500), (330, 450), 900),
            ),
            model_image=b"model-image",
            digest="digest",
        )
        match_result = CaptchaMatchResult(
            0.99,
            (CaptchaMatch(0, "C1", 0.99), CaptchaMatch(1, "C2", 0.98)),
            "测试匹配",
        )
        result = ClickCaptchaResult(
            CaptchaType.CLICK,
            (
                ClickPointResult(0, "C1", (130, 250), 0.99),
                ClickPointResult(1, "C2", (330, 450), 0.98),
            ),
            0.99,
            (390, 790),
            (65, 790),
            "digest",
            layout,
            match_result,
        )
        workflow.captcha_solver = SimpleNamespace(solve=lambda *_: result)
        with (
            patch.object(workflow, "_wait") as wait,
            patch("bilibili.login.helper.workflow.random.randint", return_value=0),
        ):
            workflow._submit_click_captcha(b"png", 500, 900)
        self.assertEqual(device.points, [(130, 250), (330, 450), (390, 790)])
        self.assertEqual(wait.call_count, 2)
        self.assertTrue(
            all(call.args[0] == workflow.config.captcha.click_interval for call in wait.call_args_list)
        )

    def test_failed_click_captcha_waits_and_never_reuses_marked_image(self) -> None:
        device = FailedCaptchaRetryDevice()
        workflow = make_workflow(device, object())
        solver = MagicMock()
        workflow.captcha_solver = solver
        failure_lines = [
            SimpleNamespace(text="Select in this order:", score=1.0, box=[]),
            SimpleNamespace(text="Please try again", score=1.0, box=[]),
        ]
        with (
            patch(
                "bilibili.login.helper.workflow.run_ocr",
                side_effect=[failure_lines, []],
            ),
            patch(
                "bilibili.login.helper.workflow.png_size",
                return_value=(1080, 2400),
            ),
            patch.object(workflow, "_wait") as wait,
        ):
            workflow._handle_captcha_until_sms_page()

        solver.solve.assert_not_called()
        self.assertEqual(device.screenshot_count, 2)
        wait.assert_called_once_with(
            workflow.config.navigation.page_delay,
            "等待失败验证码页面刷新后重新截图",
        )
        self.assertEqual(workflow.config.navigation.page_delay, 2)

    def test_country_selection_scrolls_until_business_confirmation(self) -> None:
        device = CountryDevice()
        workflow = make_workflow(device, object())
        with (
            patch.object(workflow, "_wait"),
            patch("bilibili.login.helper.workflow.run_ocr", return_value=[]),
        ):
            workflow._select_country()
        self.assertEqual(device.scrolls, 2)
        self.assertEqual(device.country_attempts, 1)
        self.assertEqual(device.screenshot_count, 2)

    def test_country_pattern_only_matches_the_selected_country_name(self) -> None:
        pattern = _country_name_pattern(("中国", "China", "中国"))
        self.assertIsNotNone(re.fullmatch(pattern, "中国"))
        self.assertIsNotNone(re.fullmatch(pattern, "China"))
        self.assertIsNone(re.fullmatch(pattern, "中国香港"))
        self.assertIsNone(re.fullmatch(pattern, "China Mobile"))

    def test_country_selection_switches_to_reverse_direction_once(self) -> None:
        device = ReverseCountryDevice()
        workflow = make_workflow(device, object())
        with (
            patch.object(workflow, "_wait"),
            patch("bilibili.login.helper.workflow.run_ocr", return_value=[]),
        ):
            workflow._select_country()
        self.assertEqual(device.directions, ["forward", "backward"])
        self.assertEqual(device.country_attempts, 1)
        self.assertEqual(device.screenshot_count, 1)

    def test_country_selection_stops_when_both_directions_fail(self) -> None:
        device = NoDirectionCountryDevice()
        workflow = make_workflow(device, object())
        with patch.object(workflow, "_wait"):
            with self.assertRaisesRegex(RuntimeError, "正反方向均已无法"):
                workflow._select_country()
        self.assertEqual(device.directions, ["forward", "backward"])
        self.assertEqual(device.screenshot_count, 0)

    def test_country_click_is_logged_and_retried_until_dialog_closes(self) -> None:
        device = StickyCountryDevice()
        workflow = make_workflow(device, object())
        with (
            patch.object(workflow, "_wait"),
            self.assertLogs("bilibili.login.helper.workflow", level="INFO") as logs,
        ):
            workflow._select_country()
        self.assertEqual(device.target_clicks, 2)
        output = "\n".join(logs.output)
        self.assertIn("目标国家点击接口已执行", output)
        self.assertIn("列表仍未关闭，将重新点击同一目标", output)
        self.assertIn("国家选择成功", output)

    def test_page_classifier_distinguishes_login_entry_and_country_component(self) -> None:
        cases = (
            ((COUNTRY_CONTAINER, AVATAR_LAYOUT), LoginPageState.PHONE_LOGIN),
            ((AVATAR_LAYOUT,), LoginPageState.LOGIN_ENTRY),
        )
        for present, expected in cases:
            with self.subTest(expected=expected):
                workflow = make_workflow(StateMachineDevice(present), object())
                with patch("bilibili.login.helper.workflow.run_ocr", return_value=[]):
                    snapshot = workflow._classify_page(False)
                self.assertEqual(snapshot.state, expected)

    def test_page_classifier_prioritizes_birthday_over_welcome_privacy_marker(self) -> None:
        cases = (
            (
                (PRIVACY_MARKER, BIRTHDAY_MARKER),
                LoginPageState.BIRTHDAY_PROMPT,
            ),
            ((PRIVACY_MARKER,), LoginPageState.PRIVACY_PROMPT),
        )
        for present, expected in cases:
            with self.subTest(expected=expected):
                workflow = make_workflow(StateMachineDevice(present), object())
                with patch("bilibili.login.helper.workflow.run_ocr", return_value=[]):
                    snapshot = workflow._classify_page(False)
                self.assertEqual(snapshot.state, expected)

    def test_privacy_prompt_clicks_exact_button_and_confirms_closed(self) -> None:
        device = PrivacyPromptDevice(closes_after_click=True)
        workflow = make_workflow(device, object())
        with patch.object(workflow, "_wait") as wait:
            workflow._accept_privacy_prompt()
        self.assertEqual(device.clicked, [PRIVACY_ACTION])
        wait.assert_called_once_with(
            workflow.config.navigation.page_delay,
            "等待隐私弹窗关闭",
        )

    def test_privacy_prompt_stops_when_click_does_not_close_it(self) -> None:
        device = PrivacyPromptDevice(closes_after_click=False)
        workflow = make_workflow(device, object())
        with patch.object(workflow, "_wait"):
            with self.assertRaisesRegex(RuntimeError, "隐私弹窗未关闭"):
                workflow._accept_privacy_prompt()
        self.assertEqual(device.clicked, [PRIVACY_ACTION])

    def test_stable_text_only_means_logged_in_after_known_main_navigation(self) -> None:
        workflow = make_workflow(StateMachineDevice(), object())
        lines = [SimpleNamespace(text="首页 我的")]
        with patch("bilibili.login.helper.workflow.run_ocr", return_value=lines):
            self.assertEqual(
                workflow._classify_page(False).state,
                LoginPageState.UNKNOWN,
            )
            self.assertEqual(
                workflow._classify_page(True).state,
                LoginPageState.LOGGED_IN,
            )

    def test_state_machine_keeps_completed_steps_and_uses_open_country_list(self) -> None:
        device = StateMachineDevice()
        workflow = make_workflow(device, object())
        workflow.app = StateMachineApp()  # type: ignore[assignment]
        states = [
            LoginPageSnapshot(LoginPageState.COUNTRY_LIST, "country_list"),
            LoginPageSnapshot(LoginPageState.PHONE_LOGIN, "country_component"),
        ]
        with (
            patch.object(workflow, "_classify_page", side_effect=states),
            patch.object(workflow, "_select_country_from_open_list") as select_open,
            patch.object(workflow, "_select_country") as select_country,
            patch.object(workflow, "_wait"),
        ):
            self.assertFalse(workflow._reach_phone_login())
        select_open.assert_called_once_with()
        select_country.assert_not_called()
        self.assertEqual(workflow.app.main_activity_starts, 0)  # type: ignore[attr-defined]

    def test_unknown_page_returns_to_main_activity_then_clicks_login(self) -> None:
        device = StateMachineDevice()
        app = StateMachineApp()
        workflow = make_workflow(device, object())
        workflow.app = app  # type: ignore[assignment]
        states = [
            LoginPageSnapshot(LoginPageState.UNKNOWN, "no_known_marker"),
            LoginPageSnapshot(LoginPageState.LOGIN_ENTRY, "avatar_layout"),
            LoginPageSnapshot(LoginPageState.PHONE_LOGIN, "country_component"),
        ]
        with (
            patch.object(workflow, "_classify_page", side_effect=states),
            patch.object(workflow, "_select_country"),
            patch.object(workflow, "_wait"),
        ):
            self.assertFalse(workflow._reach_phone_login())
        self.assertEqual(app.main_activity_starts, 1)
        self.assertEqual(device.clicked, [AVATAR_LAYOUT])

    def test_unknown_after_main_activity_stops_without_guessing(self) -> None:
        device = StateMachineDevice()
        app = StateMachineApp()
        workflow = make_workflow(device, object())
        workflow.app = app  # type: ignore[assignment]
        states = [
            LoginPageSnapshot(LoginPageState.UNKNOWN, "first_unknown"),
            LoginPageSnapshot(LoginPageState.UNKNOWN, "main_unknown"),
        ]
        with (
            patch.object(workflow, "_classify_page", side_effect=states),
            patch.object(workflow, "_wait"),
        ):
            with self.assertRaisesRegex(RuntimeError, "MainActivityV2"):
                workflow._reach_phone_login()
        self.assertEqual(app.main_activity_starts, 1)
        self.assertEqual(device.clicked, [])

    def test_stale_sms_page_returns_before_getting_a_new_number(self) -> None:
        device = StateMachineDevice()
        workflow = make_workflow(device, object())
        states = [
            LoginPageSnapshot(LoginPageState.SMS_CODE, "code_input"),
            LoginPageSnapshot(LoginPageState.PHONE_LOGIN, "country_component"),
        ]
        with (
            patch.object(workflow, "_classify_page", side_effect=states),
            patch.object(workflow, "_select_country"),
            patch.object(workflow, "_wait"),
        ):
            self.assertFalse(workflow._reach_phone_login())
        self.assertEqual(device.back_count, 1)


if __name__ == "__main__":
    unittest.main()
