"""B 站转正答题的 OCR 分类、题库决策与验证码工作流。"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any

from bilibili.helper import BilibiliApp
from bilibili.quiz.helper.answer_model import QuizAnswerModel
from bilibili.quiz.helper.captcha import (
    MAX_CAPTCHA_ATTEMPTS,
    refresh_captcha,
    submit_captcha,
)
from common_helper.captcha.click import CaptchaLayout
from bilibili.quiz.helper.config import QuizConfig
from bilibili.quiz.helper.question_bank import (
    QuestionBank,
    QuestionIdentity,
    build_question_identity,
    normalize_quiz_text,
)
from bilibili.quiz.helper.quiz import (
    detect_early_submit,
    detect_nickname_dialog,
    detect_promotion_success,
    detect_quiz_complete,
    detect_quiz_intro,
    detect_quiz_page,
    detect_wrong_answer_options,
    extract_quiz,
    join_ocr_text,
    next_retry_option_index,
    page_kind,
    question_progress,
    quiz_payload,
    random_ocr_click_point,
    recover_unlock_with_nickname,
)
from bilibili.quiz.helper.timing import (
    wait_page_transition,
    wait_random_interval,
)
from common_helper import (
    CaptchaSolver,
    CaptchaType,
    ClickCaptchaResult,
    OcrLine,
    png_size,
    run_ocr,
)
from vmos_helper import ControlApiClient


LOGGER = logging.getLogger(__name__)
QUIZ_ENTRY = {"resource_id": "tv.danmaku.bili:id/answer_entry"}
MAX_LOW_CONFIDENCE_ATTEMPTS = 5
MAX_ANSWER_MODEL_FAILURES = 5
MAX_NICKNAME_GENERATION_FAILURES = 5
MAX_NICKNAME_CONFIRM_ATTEMPTS = 2


@dataclass(frozen=True)
class PendingAnswer:
    """已点击、等待下一截图确认的答案。"""

    identity: QuestionIdentity
    answer_index: int
    answer_normalized: str
    source: str


class QuizWorkflow:
    """编排单台 VMOS 设备上的混合识别答题生命周期。"""

    def __init__(
        self,
        app: BilibiliApp,
        device: ControlApiClient,
        config: QuizConfig,
        ocr_engine: Any,
        answer_model: QuizAnswerModel,
        captcha_solver: CaptchaSolver,
        question_bank: QuestionBank | None,
    ) -> None:
        self.app = app
        self.device = device
        self.config = config
        self.ocr_engine = ocr_engine
        self.answer_model = answer_model
        self.captcha_solver = captcha_solver
        self.question_bank = question_bank
        self.answered_count = 0
        self.pending: PendingAnswer | None = None
        self.last_clicked_option_index: int | None = None
        self.attempted_option_indices: set[int] = set()
        self.captcha_attempt_count = 0
        self.pending_captcha_digest: str | None = None
        self.rejected_captcha_hashes: set[str] = set()
        self.generated_nickname: str | None = None
        self.nickname_feedback = ""
        self.nickname_attempts = 0
        self.nickname_entered = False
        self.nickname_input_attempted = False
        self.nickname_confirm_clicked = False
        self.nickname_confirm_attempt_count = 0
        self.low_confidence_question_key: str | None = None
        self.low_confidence_attempt_count = 0
        self.answer_model_failure_question_key: str | None = None
        self.answer_model_failure_count = 0
        self.nickname_generation_failure_count = 0

    def navigate_to_quiz(self) -> None:
        """按包名恢复 B 站，并通过 OCR 判断是否需要重新导航。"""
        if self.config.execution.dry_run:
            # 启动 Activity 和导航点击都属于设备副作用。dry-run 要求用户先手动停留
            # 在答题流程，只读取当前截图验证状态，不能为了方便识别而改变设备页面。
            LOGGER.warning(
                "dry-run 已跳过 App 启动和全部导航动作，开始只读检查当前页面"
            )
            try:
                image = self.device.screenshot_png()
                lines = run_ocr(
                    image,
                    self.config.ocr.min_score,
                    self.ocr_engine,
                )
            except Exception as exc:
                raise RuntimeError(f"dry-run 当前页面识别失败：{exc}") from exc
            marker = detect_quiz_page(lines)
            if marker is None:
                raise RuntimeError(
                    "dry-run 当前页面未命中答题流程；请手动进入答题页后重试"
                )
            LOGGER.info(
                "dry-run 当前页面已命中答题流程，只读导航检查通过：marker=%s",
                marker,
            )
            return
        self.app.start()
        time.sleep(self.config.navigation.delay)
        LOGGER.info("B 站启动完成，开始通过 RapidOCR 判断当前页面")
        try:
            image = self.device.screenshot_png()
            lines = run_ocr(
                image,
                self.config.ocr.min_score,
                self.ocr_engine,
            )
        except Exception as exc:
            raise RuntimeError(
                f"启动后 OCR 页面判断失败，为避免切走答题页已停止导航：{exc}"
            ) from exc
        marker = detect_quiz_page(lines)
        if marker is not None:
            LOGGER.info(
                "OCR 命中答题流程特征，保留当前页面并跳过导航：marker=%s",
                marker,
            )
            return
        LOGGER.info("OCR 未命中答题流程，启动 MainActivityV2")
        self.app.start_main_activity()
        time.sleep(self.config.navigation.delay)
        if self.config.navigation.skip:
            LOGGER.warning(
                "navigation.skip=true，跳过“我的”和“挑战转正答题”点击"
            )
            return

        try:
            navigation_image = self.device.screenshot_png()
            navigation_lines = run_ocr(
                navigation_image,
                self.config.ocr.min_score,
                self.ocr_engine,
            )
        except Exception as exc:
            raise RuntimeError(f"主页面语言识别失败，未执行导航点击：{exc}") from exc
        texts = [line.text.strip() for line in navigation_lines]
        if "我的" in texts:
            language = "zh"
            profile_text = "我的"
        elif any(text.casefold() == "me" for text in texts):
            language = "en"
            profile_text = "Me"
        else:
            raise RuntimeError(
                "主页面未识别到“我的”或“Me”，为避免盲点已停止导航"
            )
        LOGGER.info(
            "OCR 已确认 B 站导航语言：language=%s profile_text=%s",
            language,
            profile_text,
        )
        self.app.click_text(profile_text, self.config.navigation.node_wait_timeout)
        time.sleep(self.config.navigation.delay)
        try:
            profile_image = self.device.screenshot_png()
            profile_lines = run_ocr(
                profile_image,
                self.config.ocr.min_score,
                self.ocr_engine,
            )
        except Exception as exc:
            raise RuntimeError(f"个人页面入口识别失败，未点击答题入口：{exc}") from exc
        if language == "zh":
            if not any("挑战转正答题" in line.text for line in profile_lines):
                raise RuntimeError(
                    "中文个人页面未识别到“挑战转正答题”，为避免盲点已停止导航"
                )
        else:
            if not any(
                line.text.casefold().startswith("take the certification q")
                for line in profile_lines
            ):
                raise RuntimeError(
                    "英文个人页面未识别到认证答题入口，为避免盲点已停止导航"
                )
        # 入口文字是不可点击的 TextView；真正承接点击的是跨语言稳定的父容器。
        # OCR 仍作为当轮页面和入口证据，避免仅凭资源 ID 跨页面盲点。
        if not self.device.click_node(
            QUIZ_ENTRY,
            self.config.navigation.node_wait_timeout,
        ):
            raise RuntimeError(
                "已通过 OCR 确认认证答题入口，但入口父容器点击失败："
                f"language={language} resource_id={QUIZ_ENTRY['resource_id']}"
            )
        LOGGER.info(
            "认证答题入口父容器点击成功：language=%s resource_id=%s",
            language,
            QUIZ_ENTRY["resource_id"],
        )
        time.sleep(self.config.navigation.delay)

    def run(self) -> int:
        """持续截图，按 OCR 页面类型分发题目或验证码处理。"""
        while True:
            LOGGER.info("开始获取设备截图并执行 RapidOCR 页面识别")
            try:
                image = self.device.screenshot_png()
                width, height = png_size(image)
                lines = run_ocr(
                    image,
                    self.config.ocr.min_score,
                    self.ocr_engine,
                )
                kind = page_kind(lines, height)
                if kind == "quiz_complete":
                    recovered_target = recover_unlock_with_nickname(
                        image,
                        lines,
                        self.config.ocr.min_score,
                        self.ocr_engine,
                    )
                    if recovered_target is not None:
                        lines = [*lines, recovered_target]
                        kind = "promotion_success"
                LOGGER.info(
                    "OCR 页面分类完成：type=%s width=%d height=%d line_count=%d",
                    kind,
                    width,
                    height,
                    len(lines),
                )
                LOGGER.debug(
                    "OCR 识别行：%s",
                    json.dumps(
                        [line.as_dict() for line in lines],
                        ensure_ascii=False,
                    ),
                )
            except Exception as exc:
                LOGGER.warning(
                    "截图或 OCR 失败，本轮不点击：stage=page_recognition error=%s",
                    exc,
                )
                if self.config.execution.once:
                    return self._finish(1, "once 页面识别失败")
                self._wait_retry("页面识别失败，等待后重试")
                continue

            if kind not in {"captcha", "unknown"}:
                captcha_confirmed = self._confirm_captcha_submission(
                    f"OCR 识别到稳定后续页面 {kind}"
                )
                self.captcha_attempt_count = 0
                self.rejected_captcha_hashes.clear()
                if captcha_confirmed and self.config.execution.once:
                    return self._finish(0, "once 验证码业务结果确认成功")
            if kind == "quiz_complete":
                self._confirm_pending("进入答题完成页")
                exit_code = self._handle_quiz_complete(lines, width, height)
            elif self.nickname_confirm_clicked and kind != "nickname_dialog":
                exit_code = self._handle_post_nickname_page(kind, lines)
            elif kind == "quiz_intro":
                exit_code = self._handle_quiz_intro(lines, width, height)
            elif kind == "question":
                exit_code = self._handle_question(
                    lines,
                    width,
                    height,
                    image=image,
                )
            elif kind == "captcha":
                self._confirm_pending("进入验证码页面")
                exit_code = self._handle_captcha(image, lines, width, height)
            elif kind == "early_submit":
                self._confirm_pending("进入提前交卷页面")
                exit_code = self._handle_early_submit(lines, width, height)
            elif kind == "promotion_success":
                self._confirm_pending("进入晋级成功页面")
                exit_code = self._handle_promotion_success(lines, width, height)
            elif kind == "nickname_dialog":
                self._confirm_pending("进入昵称设置弹窗")
                exit_code = self._handle_nickname_dialog(lines, width, height)
            else:
                exit_code = self._handle_unknown()
            if exit_code is not None:
                return exit_code

    def _handle_question(
        self,
        lines: list[OcrLine],
        width: int,
        height: int,
        image: bytes | None = None,
    ) -> int | None:
        """执行题库优先、模型兜底和答错纠正的普通题流程。"""
        try:
            question_lines, options = extract_quiz(
                lines,
                height,
                self.config.ocr.option_count,
            )
            if len(options) < 2:
                raise RuntimeError(f"答案选项不足 2 个：{len(options)}")
        except RuntimeError as exc:
            LOGGER.warning("本轮普通题解析失败：%s", exc)
            if self.config.execution.once:
                return self._finish(1, "once 普通题解析失败")
            self._wait_retry("普通题解析失败")
            return None

        question_text = join_ocr_text(question_lines)
        progress = question_progress(lines)
        option_summary = " / ".join(
            f"{index + 1}.{option.text}" for index, option in enumerate(options)
        )
        if progress is not None:
            LOGGER.info(
                "开始进行第%d/%d题目处理，问题：%s，选项%s",
                progress[0],
                progress[1],
                question_text,
                option_summary,
            )
        else:
            LOGGER.info(
                "开始进行题目处理，问题：%s，选项%s",
                question_text,
                option_summary,
            )
        normalized_question = normalize_quiz_text(question_text)
        try:
            wrong_indices = detect_wrong_answer_options(options, image)
        except RuntimeError as exc:
            LOGGER.warning("英文答错颜色检测失败，本轮仅使用文字反馈：%s", exc)
            wrong_indices = detect_wrong_answer_options(options)
        same_as_pending = (
            self.pending is not None
            and normalized_question == self.pending.identity.question_normalized
        )
        historical_wrong_texts: set[str] = set()
        historical_wrong_indices: set[int] = set()

        if self.pending is not None and not same_as_pending:
            self._confirm_pending("OCR 识别到下一道题")
            self.attempted_option_indices.clear()
            self.last_clicked_option_index = None

        identity: QuestionIdentity
        if wrong_indices and same_as_pending and self.pending is not None:
            current_normalized_options = [
                normalize_quiz_text(option.text) for option in options
            ]
            mapped_pending_indices = {
                index
                for index, text in enumerate(current_normalized_options)
                if text == self.pending.answer_normalized
            }
            if (
                not mapped_pending_indices
                and len(current_normalized_options)
                == len(self.pending.identity.options_normalized)
            ):
                # 错误态可能给刚才的答案加上 “X/别气馁” 等装饰，导致文本不能
                # 直接相等。只有其余选项都能唯一映射时，才用唯一剩余位置反推，
                # 避免在选项换序时继续信任上一轮索引。
                other_current_indices: set[int] = set()
                inference_safe = True
                for pending_option in self.pending.identity.options_normalized:
                    if pending_option == self.pending.answer_normalized:
                        continue
                    matches = {
                        index
                        for index, text in enumerate(current_normalized_options)
                        if text == pending_option
                    }
                    if len(matches) != 1 or other_current_indices & matches:
                        inference_safe = False
                        break
                    other_current_indices.update(matches)
                remaining_indices = (
                    set(range(len(current_normalized_options)))
                    - other_current_indices
                )
                if inference_safe and len(remaining_indices) == 1:
                    mapped_pending_indices = remaining_indices
            feedback_matches_pending = (
                len(mapped_pending_indices) == 1
                and bool(mapped_pending_indices & wrong_indices)
            )
            if not feedback_matches_pending:
                LOGGER.warning(
                    "答错反馈与待确认答案不一致，本轮禁止纠错和点击："
                    "feedback_pending_match=false pending_index=%d "
                    "pending_answer=%s mapped_current_indices=%s "
                    "feedback_indices=%s feedback_texts=%s "
                    "bank_write=skipped click=skipped action=wait",
                    self.pending.answer_index,
                    self.pending.identity.options_raw[self.pending.answer_index],
                    sorted(mapped_pending_indices),
                    sorted(wrong_indices),
                    [options[index].text for index in sorted(wrong_indices)],
                )
                if self.config.execution.once:
                    return self._finish(1, "once 答错反馈归因不一致")
                self._wait_retry("答错反馈与待确认答案不一致")
                return None
            identity = self.pending.identity
            pending_current_index = (
                next(iter(mapped_pending_indices))
                if len(mapped_pending_indices) == 1
                else self.pending.answer_index
            )
            self.attempted_option_indices.update(wrong_indices)
            self.attempted_option_indices.add(pending_current_index)
            self._mark_pending_wrong()
            direct_retry = next_retry_option_index(
                len(options),
                self.attempted_option_indices,
                pending_current_index,
            )
            LOGGER.warning(
                "触发答错反馈：feedback_indices=%s excluded=%s "
                "next_index=%s model_call=skipped",
                sorted(wrong_indices),
                sorted(self.attempted_option_indices),
                direct_retry,
            )
            if direct_retry is None:
                if self.config.execution.once:
                    return self._finish(1, "once 所有选项均已排除")
                self._wait_retry("所有选项均已排除")
                return None
        elif same_as_pending:
            LOGGER.info(
                "页面仍是上一题且没有答错反馈，跳过重复点击：question=%s",
                question_text,
            )
            if self.config.execution.once:
                return self._finish(0, "once 页面未翻题")
            self._wait_retry("页面仍是上一题，等待反馈")
            return None
        else:
            try:
                identity = build_question_identity(
                    question_text,
                    [option.text for option in options],
                )
            except RuntimeError as exc:
                LOGGER.warning("题目无法建立安全索引：%s", exc)
                if self.config.execution.once:
                    return self._finish(1, "once 题目索引失败")
                self._wait_retry("题目索引失败")
                return None
            self.attempted_option_indices.clear()
            self.last_clicked_option_index = None
            direct_retry = None
            if self.question_bank is not None:
                try:
                    historical_wrong_texts = self.question_bank.known_wrong(identity)
                    historical_wrong_indices = {
                        index
                        for index, text in enumerate(identity.options_normalized)
                        if text in historical_wrong_texts
                    }
                except Exception as exc:
                    self._disable_bank("读取错误答案集合", exc)

        selected_index: int
        decision_source: str
        confidence = 1.0
        if direct_retry is not None:
            selected_index = direct_retry
            decision_source = "wrong_feedback"
        else:
            bank_hit = None
            if self.question_bank is not None:
                try:
                    bank_hit = self.question_bank.lookup(
                        identity,
                        update_mismatch=not self.config.execution.dry_run,
                    )
                except Exception as exc:
                    self._disable_bank("查询题库", exc)
            if (
                bank_hit is not None
                and identity.options_normalized[bank_hit.answer_index]
                in historical_wrong_texts
            ):
                LOGGER.warning(
                    "题库正确答案与历史错项冲突，拒绝直接复用并交由模型复核："
                    "answer_index=%d answer=%s historical_wrong_indices=%s",
                    bank_hit.answer_index,
                    bank_hit.answer_text,
                    sorted(historical_wrong_indices),
                )
                bank_hit = None
            if (
                bank_hit is not None
                and bank_hit.answer_index not in self.attempted_option_indices
            ):
                selected_index = bank_hit.answer_index
                decision_source = "question_bank"
            else:
                payload = quiz_payload(
                    question_lines,
                    options,
                    self.attempted_option_indices,
                )
                if not payload["options"]:
                    if self.config.execution.once:
                        return self._finish(1, "once 无剩余候选项")
                    self._wait_retry("无剩余候选项")
                    return None
                LOGGER.info(
                    "模型候选构造完成：bank_reusable=false question=%s "
                    "recognized_option_count=%d "
                    "historical_known_wrong_indices=%s "
                    "historical_known_wrong_texts=%s "
                    "historical_known_wrong_excluded=false "
                    "runtime_excluded_indices=%s runtime_excluded_texts=%s "
                    "model_candidate_indices=%s model_candidate_texts=%s "
                    "model_option_count=%d",
                    identity.question_raw,
                    len(options),
                    sorted(historical_wrong_indices),
                    [
                        options[index].text
                        for index in sorted(historical_wrong_indices)
                    ],
                    sorted(self.attempted_option_indices),
                    [
                        options[index].text
                        for index in sorted(self.attempted_option_indices)
                        if 0 <= index < len(options)
                    ],
                    [item["index"] for item in payload["options"]],
                    [item["text"] for item in payload["options"]],
                    len(payload["options"]),
                )
                try:
                    answer = self.answer_model.choose(payload)
                except RuntimeError as exc:
                    if self.answer_model_failure_question_key != identity.key:
                        self.answer_model_failure_question_key = identity.key
                        self.answer_model_failure_count = 0
                    self.answer_model_failure_count += 1
                    LOGGER.warning(
                        "答题模型决策失败：attempt=%d/%d error=%s",
                        self.answer_model_failure_count,
                        MAX_ANSWER_MODEL_FAILURES,
                        exc,
                    )
                    if self.config.execution.once:
                        return self._finish(1, "once 答题模型失败")
                    if self.answer_model_failure_count >= MAX_ANSWER_MODEL_FAILURES:
                        LOGGER.error(
                            "同一题连续五次答题模型调用或协议校验失败，退出任务，"
                            "用户需检查模型服务：question=%s",
                            identity.question_raw,
                        )
                        return self._finish(1, "答题模型连续五次失败")
                    self._wait_retry("答题模型失败")
                    return None
                self.answer_model_failure_question_key = None
                self.answer_model_failure_count = 0
                if answer.confidence < self.config.answer_model.min_confidence:
                    if self.low_confidence_question_key != identity.key:
                        self.low_confidence_question_key = identity.key
                        self.low_confidence_attempt_count = 0
                    self.low_confidence_attempt_count += 1
                    LOGGER.warning(
                        "答题模型置信度不足：confidence=%.3f threshold=%.3f "
                        "attempt=%d/%d",
                        answer.confidence,
                        self.config.answer_model.min_confidence,
                        self.low_confidence_attempt_count,
                        MAX_LOW_CONFIDENCE_ATTEMPTS,
                    )
                    if self.config.execution.once:
                        return self._finish(1, "once 答题模型置信度不足")
                    if (
                        self.low_confidence_attempt_count
                        >= MAX_LOW_CONFIDENCE_ATTEMPTS
                    ):
                        LOGGER.error(
                            "同一题连续五次答题模型置信度不足，退出任务，"
                            "用户需手动处理：question=%s",
                            identity.question_raw,
                        )
                        return self._finish(1, "答题模型连续五次置信度不足")
                    self._wait_retry("答题模型置信度不足")
                    return None
                self.low_confidence_question_key = None
                self.low_confidence_attempt_count = 0
                selected_index = answer.answer_index
                decision_source = "answer_model"
                confidence = answer.confidence

        selected = options[selected_index]
        selected_normalized = normalize_quiz_text(selected.text)
        if selected_normalized != identity.options_normalized[selected_index]:
            LOGGER.warning(
                "点击前选项身份校验失败，本轮禁止点击和题库写入："
                "selected_index=%d current_answer=%s current_normalized=%s "
                "identity_answer=%s identity_normalized=%s action=wait",
                selected_index,
                selected.text,
                selected_normalized,
                identity.options_raw[selected_index],
                identity.options_normalized[selected_index],
            )
            if self.config.execution.once:
                return self._finish(1, "once 选项身份校验失败")
            self._wait_retry("点击前选项身份校验失败")
            return None
        x, y = random_ocr_click_point(
            selected,
            self.config.click.jitter,
            width,
            height,
        )
        LOGGER.info(
            "题目决策完成：answer_index=%d answer=%s "
            "confidence=%.3f source=%s click=(%d,%d) dry_run=%s",
            selected_index,
            selected.text,
            confidence,
            decision_source,
            x,
            y,
            self.config.execution.dry_run,
        )
        if self.config.execution.dry_run:
            if self.config.execution.once:
                return self._finish(0, "once dry-run 题目处理完成")
            self._wait_retry("dry-run 已跳过题目点击和题库写入")
            return None

        try:
            self.device.click(x, y)
        except RuntimeError as exc:
            return self._handle_action_error(
                "answer_click",
                f"index={selected_index} error={exc}",
            )

        self.last_clicked_option_index = selected_index
        self.attempted_option_indices.add(selected_index)
        self.pending = PendingAnswer(
            identity,
            selected_index,
            identity.options_normalized[selected_index],
            decision_source,
        )
        if (
            self.question_bank is not None
            and decision_source != "question_bank"
        ):
            try:
                self.question_bank.stage(
                    identity,
                    selected_index,
                    decision_source,
                )
            except Exception as exc:
                self._disable_bank("暂存答案", exc)
        self.answered_count += 1
        if self.config.execution.once:
            return self._finish(0, "once 已点击答案")
        if (
            self.config.execution.max_questions > 0
            and self.answered_count >= self.config.execution.max_questions
        ):
            return self._finish(0, "达到 max_questions")
        wait_page_transition(
            self.config.click.page_transition_delay_ms,
            "答案点击接口成功，等待 Android 页面响应",
            self.answered_count,
        )
        self._wait_retry("页面跳转缓冲结束，等待下一轮截图")
        return None

    def _handle_quiz_intro(
        self,
        lines: list[OcrLine],
        width: int,
        height: int,
    ) -> int | None:
        """点击英文答题欢迎弹窗的 Start，并等待进入普通题页面。"""
        target = detect_quiz_intro(lines)
        if target is None:
            return self._handle_unknown()
        x, y = random_ocr_click_point(
            target,
            self.config.click.jitter,
            width,
            height,
        )
        LOGGER.info(
            "英文答题欢迎弹窗处理：action=click_start text=%s "
            "bbox=(%d,%d,%d,%d) click=(%d,%d) dry_run=%s",
            target.text,
            target.left,
            target.top,
            target.right,
            target.bottom,
            x,
            y,
            self.config.execution.dry_run,
        )
        if self.config.execution.dry_run:
            if self.config.execution.once:
                return self._finish(0, "once dry-run 英文欢迎弹窗识别成功")
            self._wait_retry("dry-run 已跳过英文 Start 点击")
            return None
        try:
            self.device.click(x, y)
        except RuntimeError as exc:
            return self._handle_action_error("quiz_intro_start", str(exc))
        if self.config.execution.once:
            return self._finish(0, "once 已点击英文 Start")
        wait_page_transition(
            self.config.click.page_transition_delay_ms,
            "英文 Start 点击成功，等待进入题目页面",
            self.answered_count,
        )
        self._wait_retry("英文欢迎弹窗跳转缓冲结束，等待下一轮截图")
        return None

    def _handle_captcha(
        self,
        image: bytes,
        lines: list[OcrLine],
        width: int,
        height: int,
    ) -> int | None:
        """检测验证码局部布局，执行一次小图字形匹配并安全操作。"""
        if self.captcha_attempt_count >= MAX_CAPTCHA_ATTEMPTS:
            LOGGER.error(
                "验证码处理次数达到上限：attempt=%d/%d，等待人工处理",
                self.captcha_attempt_count,
                MAX_CAPTCHA_ATTEMPTS,
            )
            if self.config.execution.once:
                return self._finish(1, "once 验证码达到上限")
            self._wait_retry("验证码达到处理上限")
            return None

        try:
            solution = self.captcha_solver.solve(image, CaptchaType.CLICK)
            if not isinstance(solution, ClickCaptchaResult):
                raise RuntimeError(
                    "统一验证码服务未返回 ClickCaptchaResult："
                    f"actual={type(solution).__name__}"
                )
            layout = solution.layout
        except RuntimeError as exc:
            self.captcha_attempt_count += 1
            LOGGER.warning(
                "验证码本地布局检测失败，本轮不盲点且无法安全刷新："
                "attempt=%d/%d error=%s",
                self.captcha_attempt_count,
                MAX_CAPTCHA_ATTEMPTS,
                exc,
            )
            if self.config.execution.once:
                return self._finish(1, "once 验证码布局失败")
            self._wait_retry("验证码布局检测失败")
            return None

        if self.pending_captcha_digest is not None:
            previous_digest = self.pending_captcha_digest
            if layout.digest == previous_digest:
                LOGGER.warning(
                    "验证码业务结果未通过，禁止再次提交同一挑战：digest=%s",
                    layout.digest,
                )
                self.rejected_captcha_hashes.add(layout.digest)
                self.pending_captcha_digest = None
            else:
                LOGGER.warning(
                    "验证码提交后仍停留在验证码页，但挑战内容已经变化："
                    "previous=%s current=%s",
                    previous_digest,
                    layout.digest,
                )
                self.rejected_captcha_hashes.add(previous_digest)
                self.pending_captcha_digest = None
                if self.config.execution.once:
                    return self._finish(1, "once 验证码未离开但挑战已变化")

        if layout.digest in self.rejected_captcha_hashes:
            refreshed = refresh_captcha(
                layout,
                width,
                height,
                self.device,
                self.config.click.jitter,
                self.config.execution.dry_run,
                "当前验证码已经提交失败，禁止重复提交",
            )
            self.captcha_attempt_count += 1
            LOGGER.warning(
                "已拒绝验证码的刷新结果：digest=%s refreshed=%s attempt=%d/%d",
                layout.digest,
                refreshed,
                self.captcha_attempt_count,
                MAX_CAPTCHA_ATTEMPTS,
            )
            if self.config.execution.once:
                return self._finish(1, "once 验证码业务结果未通过")
            self._wait_retry("验证码业务结果未通过，等待刷新后的新挑战")
            return None

        self.captcha_attempt_count += 1
        try:
            result = solution.match_result
        except RuntimeError as exc:
            refreshed = refresh_captcha(
                layout,
                width,
                height,
                self.device,
                self.config.click.jitter,
                self.config.execution.dry_run,
                f"视觉匹配失败：{exc}",
            )
            LOGGER.warning(
                "验证码视觉匹配失败后的刷新结果：refreshed=%s attempt=%d/%d",
                refreshed,
                self.captcha_attempt_count,
                MAX_CAPTCHA_ATTEMPTS,
            )
            if self.config.execution.once:
                return self._finish(
                    0 if self.config.execution.dry_run else 1,
                    "once 验证码视觉匹配失败",
                )
            self._wait_retry("验证码视觉匹配失败")
            return None

        low_matches = [
            match
            for match in result.matches
            if match.confidence
            < self.config.captcha_model.min_match_confidence
        ]
        if (
            result.confidence < self.config.captcha_model.min_confidence
            or low_matches
        ):
            refreshed = refresh_captcha(
                layout,
                width,
                height,
                self.device,
                self.config.click.jitter,
                self.config.execution.dry_run,
                "验证码匹配置信度不足",
            )
            LOGGER.warning(
                "验证码匹配置信度不足：overall=%.3f low_orders=%s "
                "refreshed=%s",
                result.confidence,
                [match.order for match in low_matches],
                refreshed,
            )
            if self.config.execution.once:
                return self._finish(
                    0 if self.config.execution.dry_run else 1,
                    "once 验证码置信度不足",
                )
            self._wait_retry("验证码置信度不足")
            return None

        try:
            layout, width, height = self._recapture_captcha_layout(layout.digest)
        except RuntimeError as exc:
            LOGGER.warning(
                "验证码模型返回后的页面一致性校验失败，本轮不点击：%s",
                exc,
            )
            if self.config.execution.once:
                return self._finish(1, "once 验证码页面一致性校验失败")
            self._wait_retry("验证码页面已变化或无法复核")
            return None

        success = submit_captcha(
            layout,
            result,
            width,
            height,
            self.device,
            self.config.click.jitter,
            self.config.execution.dry_run,
        )
        LOGGER.info(
            "验证码点击序列处理完成：success=%s dry_run=%s attempt=%d/%d "
            "match_ids=%s",
            success,
            self.config.execution.dry_run,
            self.captcha_attempt_count,
            MAX_CAPTCHA_ATTEMPTS,
            [match.candidate_id for match in result.matches],
        )
        if self.config.execution.dry_run:
            if self.config.execution.once:
                return self._finish(0, "once dry-run 验证码处理完成")
            self._wait_retry("dry-run 已跳过验证码点击")
            return None
        if success:
            self.pending_captcha_digest = layout.digest
            self._wait_retry("验证码点击序列已发送，等待业务页面确认")
            return None
        if self.captcha_attempt_count < MAX_CAPTCHA_ATTEMPTS:
            refreshed = refresh_captcha(
                layout,
                width,
                height,
                self.device,
                self.config.click.jitter,
                False,
                "验证码点击或确认失败",
            )
            LOGGER.warning("验证码点击序列失败后的刷新结果：refreshed=%s", refreshed)
        if self.config.execution.once:
            return self._finish(1, "once 验证码提交失败")
        self._wait_retry("验证码提交失败")
        return None

    def _recapture_captcha_layout(
        self,
        expected_digest: str,
    ) -> tuple[CaptchaLayout, int, int]:
        """模型返回后重新截图，确认验证码未变化并返回最新坐标布局。"""
        try:
            image = self.device.screenshot_png()
            width, height = png_size(image)
            lines = run_ocr(
                image,
                self.config.ocr.min_score,
                self.ocr_engine,
            )
            kind = page_kind(lines, height)
            if kind != "captcha":
                raise RuntimeError(f"最新页面类型不是验证码：type={kind}")
            solution = self.captcha_solver.solve(image, CaptchaType.CLICK)
            if not isinstance(solution, ClickCaptchaResult):
                raise RuntimeError(
                    "统一验证码服务未返回 ClickCaptchaResult："
                    f"actual={type(solution).__name__}"
                )
            layout = solution.layout
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(f"重新截图或识别验证码失败：{exc}") from exc
        if layout.digest != expected_digest:
            raise RuntimeError(
                "验证码内容在模型请求期间发生变化："
                f"expected={expected_digest} actual={layout.digest}"
            )
        LOGGER.info(
            "验证码页面一致性校验通过：digest=%s width=%d height=%d",
            layout.digest,
            width,
            height,
        )
        return layout, width, height

    def _confirm_captcha_submission(self, reason: str) -> bool:
        """只有离开验证码并进入稳定页面后，才确认上次点击序列业务成功。"""
        if self.pending_captcha_digest is None:
            return False
        LOGGER.info(
            "验证码业务结果确认成功：reason=%s digest=%s",
            reason,
            self.pending_captcha_digest,
        )
        self.pending_captcha_digest = None
        return True

    def _handle_early_submit(
        self,
        lines: list[OcrLine],
        width: int,
        height: int,
    ) -> int | None:
        target = detect_early_submit(lines, height)
        if target is None:
            return self._handle_unknown()
        x, y = random_ocr_click_point(
            target,
            self.config.click.jitter,
            width,
            height,
        )
        LOGGER.info(
            "提前交卷点击计划：text=%s bbox=(%d,%d,%d,%d) "
            "click=(%d,%d) dry_run=%s",
            target.text,
            target.left,
            target.top,
            target.right,
            target.bottom,
            x,
            y,
            self.config.execution.dry_run,
        )
        if not self.config.execution.dry_run:
            try:
                self.device.click(x, y)
            except RuntimeError as exc:
                return self._handle_action_error("early_submit", str(exc))
        if self.config.execution.once:
            return self._finish(0, "once 提前交卷处理完成")
        self._wait_retry("提前交卷处理完成")
        return None

    def _handle_promotion_success(
        self,
        lines: list[OcrLine],
        width: int,
        height: int,
    ) -> int | None:
        """点击晋级成功页的设置昵称入口，并继续等待昵称弹窗。"""
        target = detect_promotion_success(lines)
        if target is None:
            LOGGER.warning("晋级成功页缺少可安全定位的设置昵称入口，本轮不点击")
            if self.config.execution.once:
                return self._finish(1, "once 设置昵称入口识别失败")
            self._wait_retry("设置昵称入口识别失败")
            return None
        x, y = random_ocr_click_point(
            target,
            self.config.click.jitter,
            width,
            height,
        )
        LOGGER.info(
            "晋级成功页面处理：action=click_set_nickname "
            "text=%s bbox=(%d,%d,%d,%d) click=(%d,%d) dry_run=%s",
            target.text,
            target.left,
            target.top,
            target.right,
            target.bottom,
            x,
            y,
            self.config.execution.dry_run,
        )
        if self.config.execution.dry_run:
            if self.config.execution.once:
                return self._finish(0, "once dry-run 晋级成功页处理完成")
            self._wait_retry("dry-run 已跳过设置昵称入口点击")
            return None
        try:
            self.device.click(x, y)
        except RuntimeError as exc:
            return self._handle_action_error("set_nickname_entry", str(exc))
        if self.config.execution.once:
            return self._finish(0, "once 已点击设置昵称入口")
        wait_page_transition(
            self.config.click.page_transition_delay_ms,
            "设置昵称入口点击成功，等待昵称弹窗",
            self.answered_count,
        )
        self._wait_retry("昵称弹窗跳转缓冲结束，等待下一轮截图")
        return None

    def _handle_nickname_dialog(
        self,
        lines: list[OcrLine],
        width: int,
        height: int,
    ) -> int | None:
        """生成、提交并校验昵称，错误时按模型建议最多重试三次。"""
        dialog = detect_nickname_dialog(lines)
        if dialog is None:
            return self._handle_unknown()
        if self.nickname_confirm_clicked:
            nickname_visible = bool(
                self.generated_nickname is not None
                and self._nickname_text_visible(self.generated_nickname, lines)
            )
            # 之前只能确认点击接口成功；再次识别到弹窗证明业务状态没有变化，
            # 因此恢复为待确认状态，并把之前的点击计为第一次尝试。
            self.nickname_confirm_clicked = False
            self.nickname_entered = nickname_visible
            self.nickname_input_attempted = True
            self.nickname_confirm_attempt_count = max(
                1,
                self.nickname_confirm_attempt_count,
            )
            if nickname_visible:
                LOGGER.warning(
                    "昵称确定曾判定为已点击，但弹窗和已输入昵称仍存在；"
                    "恢复待确认状态并进行第%d/%d次确定点击",
                    self.nickname_confirm_attempt_count + 1,
                    MAX_NICKNAME_CONFIRM_ATTEMPTS,
                )
            else:
                LOGGER.warning(
                    "昵称确定曾判定为已点击但弹窗仍存在，当前未识别到完整昵称；"
                    "将先覆盖输入框再进行第%d/%d次确定点击",
                    self.nickname_confirm_attempt_count + 1,
                    MAX_NICKNAME_CONFIRM_ATTEMPTS,
                )
        if (
            self.nickname_entered
            and self.generated_nickname is not None
            and not self._nickname_text_visible(
                self.generated_nickname,
                lines,
            )
        ):
            # /input/text 返回成功只代表接口已处理请求；必须在新截图中识别到完整昵称，
            # 才能继续点击仍可能禁用的确定按钮。
            self.nickname_entered = False
            LOGGER.warning(
                "昵称输入接口已返回成功，但最新截图未识别到完整昵称；"
                "重置输入状态并等待重新定位"
            )
            if self.config.execution.once:
                return self._finish(1, "once 昵称文本未进入输入框")
            self._wait_retry("昵称文本未进入输入框")
            return None
        if self.generated_nickname is None:
            try:
                self.generated_nickname = self.answer_model.generate_nickname(
                    self.nickname_feedback
                )
            except RuntimeError as exc:
                self.nickname_generation_failure_count += 1
                LOGGER.warning(
                    "昵称生成失败，本轮不输入：attempt=%d/%d error=%s",
                    self.nickname_generation_failure_count,
                    MAX_NICKNAME_GENERATION_FAILURES,
                    exc,
                )
                if self.config.execution.once:
                    return self._finish(1, "once 昵称生成失败")
                if (
                    self.nickname_generation_failure_count
                    >= MAX_NICKNAME_GENERATION_FAILURES
                ):
                    LOGGER.error(
                        "昵称连续五次生成失败，退出任务，用户需检查模型服务"
                    )
                    return self._finish(1, "昵称连续五次生成失败")
                self._wait_retry("昵称生成失败")
                return None
            self.nickname_generation_failure_count = 0

        if (
            not self.nickname_entered
            and self._nickname_text_visible(self.generated_nickname, lines)
        ):
            # 输入后的首张截图可能因键盘动画或 OCR 波动暂时漏掉昵称，状态会被重置。
            # 下一轮若已从输入框识别到本次生成值，应恢复状态并直接确认；再次调用
            # /input/text 会在现有文本后追加同一昵称，造成超长。
            self.nickname_entered = True
            self.nickname_input_attempted = True
            LOGGER.info(
                "最新截图已识别到本次生成昵称，恢复已输入状态并跳过重复输入："
                "nickname=%s",
                self.generated_nickname,
            )

        if not self.nickname_entered:
            input_line = dialog.input_anchor
            input_x, input_y = random_ocr_click_point(
                input_line,
                self.config.click.jitter,
                width,
                height,
            )
            LOGGER.info(
                "昵称输入计划：nickname=%s input_text=%s "
                "input_bbox=(%d,%d,%d,%d) click=(%d,%d) dry_run=%s",
                self.generated_nickname,
                input_line.text,
                input_line.left,
                input_line.top,
                input_line.right,
                input_line.bottom,
                input_x,
                input_y,
                self.config.execution.dry_run,
            )
            if self.config.execution.dry_run:
                if self.config.execution.once:
                    return self._finish(0, "once dry-run 昵称输入计划完成")
                self._wait_retry("dry-run 已跳过昵称输入")
                return None
            try:
                self.device.click(input_x, input_y)
                wait_page_transition(
                    self.config.click.page_transition_delay_ms,
                    "昵称输入框点击成功，等待输入焦点",
                    self.answered_count,
                )
                should_replace = (
                    self.nickname_input_attempted
                    or dialog.input_text_line is not None
                )
                self.nickname_input_attempted = True
                if should_replace:
                    self.device.replace_text(self.generated_nickname)
                else:
                    self.device.input_text(self.generated_nickname)
                self.nickname_entered = True
            except (RuntimeError, ValueError) as exc:
                return self._handle_action_error("nickname_input", str(exc))

            # 输入后立即重新截图，键盘弹出可能改变确定按钮位置；后续点击只能使用
            # 这张新截图中的按钮坐标，不能沿用输入前的布局。
            try:
                refreshed_image = self.device.screenshot_png()
                refreshed_width, refreshed_height = png_size(refreshed_image)
                refreshed_lines = run_ocr(
                    refreshed_image,
                    self.config.ocr.min_score,
                    self.ocr_engine,
                )
                refreshed_dialog = detect_nickname_dialog(refreshed_lines)
            except Exception as exc:
                self.nickname_entered = False
                LOGGER.warning("昵称输入后立即截图或 OCR 失败，暂不点击确定：%s", exc)
                if self.config.execution.once:
                    return self._finish(1, "once 昵称输入后识别失败")
                self._wait_retry("昵称输入后识别失败")
                return None
            if refreshed_dialog is None:
                self.nickname_entered = False
                LOGGER.warning("昵称输入后未识别到确定按钮，暂不盲点")
                if self.config.execution.once:
                    return self._finish(1, "once 昵称确定按钮识别失败")
                self._wait_retry("昵称确定按钮识别失败")
                return None
            if not self._nickname_text_visible(
                self.generated_nickname,
                refreshed_lines,
            ):
                self.nickname_entered = False
                LOGGER.warning(
                    "昵称输入后最新截图未识别到完整昵称，暂不点击确定"
                )
                if self.config.execution.once:
                    return self._finish(1, "once 昵称文本未进入输入框")
                self._wait_retry("昵称文本未进入输入框")
                return None
            dialog = refreshed_dialog
            width, height = refreshed_width, refreshed_height

        if self.nickname_confirm_attempt_count >= MAX_NICKNAME_CONFIRM_ATTEMPTS:
            LOGGER.error(
                "昵称确定已连续尝试两次且弹窗仍存在，退出任务，用户需手动处理："
                "nickname=%s",
                self.generated_nickname,
            )
            return self._finish(1, "昵称确定连续两次未生效")

        confirm_x, confirm_y = random_ocr_click_point(
            dialog.confirm_line,
            self.config.click.jitter,
            width,
            height,
        )
        LOGGER.info(
            "昵称确认计划：nickname=%s confirm_text=%s "
            "confirm_bbox=(%d,%d,%d,%d) click=(%d,%d) dry_run=%s",
            self.generated_nickname,
            dialog.confirm_line.text,
            dialog.confirm_line.left,
            dialog.confirm_line.top,
            dialog.confirm_line.right,
            dialog.confirm_line.bottom,
            confirm_x,
            confirm_y,
            self.config.execution.dry_run,
        )
        if self.config.execution.dry_run:
            if self.config.execution.once:
                return self._finish(0, "once dry-run 昵称确认计划完成")
            self._wait_retry("dry-run 已跳过昵称确认")
            return None
        self.nickname_confirm_attempt_count += 1
        try:
            self.device.click(confirm_x, confirm_y)
        except RuntimeError as exc:
            if (
                self.nickname_confirm_attempt_count
                >= MAX_NICKNAME_CONFIRM_ATTEMPTS
            ):
                LOGGER.error(
                    "昵称确定连续两次点击接口失败，退出任务，用户需手动处理："
                    "nickname=%s error=%s",
                    self.generated_nickname,
                    exc,
                )
                return self._finish(1, "昵称确定连续两次点击失败")
            return self._handle_action_error("nickname_confirm", str(exc))

        self.nickname_attempts += 1
        nickname = self.generated_nickname
        LOGGER.info(
            "昵称确定点击成功，立即截图判断提交结果：attempt=%d/3 "
            "nickname=%s confirm=(%d,%d)",
            self.nickname_attempts,
            nickname,
            confirm_x,
            confirm_y,
        )

        # 点击接口成功不代表弹窗已经提交；先给 Android 页面响应时间，再截图判断
        # 弹窗是否真正消失，避免把尚未生效的点击误记为已确认。
        wait_page_transition(
            self.config.click.page_transition_delay_ms,
            "昵称确定点击成功，等待提交结果",
            self.answered_count,
        )

        try:
            result_image = self.device.screenshot_png()
            _, result_height = png_size(result_image)
            result_lines = run_ocr(
                result_image,
                self.config.ocr.min_score,
                self.ocr_engine,
            )
        except Exception as exc:
            return self._handle_nickname_submission_failure(
                f"提交后截图或 OCR 失败：{exc}",
                "",
                [],
            )

        result_kind = page_kind(result_lines, result_height)
        if result_kind == "quiz_complete":
            recovered_target = recover_unlock_with_nickname(
                result_image,
                result_lines,
                self.config.ocr.min_score,
                self.ocr_engine,
            )
            if recovered_target is not None:
                result_lines = [*result_lines, recovered_target]
                result_kind = "promotion_success"
        if result_kind == "quiz_complete":
            LOGGER.info(
                "昵称提交后命中完整完成页，跳过文本模型错误判断：nickname=%s",
                nickname,
            )
        elif (
            result_kind == "promotion_success"
            and detect_promotion_success(result_lines) is not None
        ):
            # 确定后重新出现“设置昵称”是可直接观测的业务失败，不能交给文本模型
            # 猜测为成功后永久等待。清理本次昵称并受三次提交上限约束重试。
            self.nickname_confirm_attempt_count = 0
            return self._handle_nickname_submission_failure(
                "昵称确定后重新出现设置昵称入口，提交未生效",
                "请生成不同昵称后重试",
                [line.text for line in result_lines],
            )
        else:
            try:
                judgement = self.answer_model.judge_nickname_error(
                    nickname,
                    [line.text for line in result_lines],
                )
            except Exception as exc:
                return self._handle_nickname_submission_failure(
                    f"提交后昵称错误判断失败：{exc}",
                    "",
                    [line.text for line in result_lines],
                )
            if judgement.is_error:
                self.nickname_confirm_attempt_count = 0
                return self._handle_nickname_submission_failure(
                    judgement.reason,
                    judgement.suggestion,
                    [line.text for line in result_lines],
                )
            result_dialog = detect_nickname_dialog(result_lines)
            if result_dialog is not None:
                nickname_visible = self._nickname_text_visible(
                    nickname,
                    result_lines,
                )
                self.nickname_entered = nickname_visible
                self.nickname_input_attempted = True
                LOGGER.warning(
                    "昵称确定点击后弹窗仍存在，提交尚未生效："
                    "nickname_visible=%s confirm_attempt=%d/%d "
                    "submission_attempt=%d/3 nickname=%s",
                    nickname_visible,
                    self.nickname_confirm_attempt_count,
                    MAX_NICKNAME_CONFIRM_ATTEMPTS,
                    self.nickname_attempts,
                    nickname,
                )
                if (
                    self.nickname_confirm_attempt_count
                    >= MAX_NICKNAME_CONFIRM_ATTEMPTS
                ):
                    LOGGER.error(
                        "昵称确定连续两次点击后弹窗仍存在，退出任务，"
                        "用户需手动处理：nickname=%s",
                        nickname,
                    )
                    return self._finish(1, "昵称确定连续两次未生效")
                if self.config.execution.once:
                    return self._finish(1, "once 昵称确定点击未生效")
                self._wait_retry(
                    "昵称确定点击未生效，等待补点确定"
                    if nickname_visible
                    else "昵称确定点击未生效，等待覆盖输入框后重试"
                )
                return None

        self.nickname_confirm_attempt_count = 0
        self.nickname_entered = False
        self.nickname_feedback = ""
        self.nickname_confirm_clicked = True
        LOGGER.info(
            "昵称提交结果判断成功：attempt=%d/3 nickname=%s",
            self.nickname_attempts,
            nickname,
        )
        if self.config.execution.once:
            return self._finish(0, "once 昵称输入、提交并判断成功")
        self._wait_retry("昵称确定后的页面跳转缓冲结束，等待下一轮截图")
        return None

    @staticmethod
    def _nickname_text_visible(
        nickname: str,
        lines: list[OcrLine],
    ) -> bool:
        """确认 OCR 至少有一行与本次昵称完全一致，拒绝重复追加或超长文本。"""
        target = normalize_quiz_text(nickname)
        return bool(target) and any(
            target == normalize_quiz_text(line.text) for line in lines
        )

    def _handle_nickname_submission_failure(
        self,
        reason: str,
        suggestion: str,
        ocr_texts: list[str],
    ) -> int | None:
        """清理失败昵称并为下一轮提交准备替换输入和生成约束。"""
        LOGGER.warning(
            "昵称提交结果判断为失败：attempt=%d/3 reason=%s suggestion=%s "
            "ocr_texts=%s",
            self.nickname_attempts,
            reason,
            suggestion,
            json.dumps(ocr_texts[:20], ensure_ascii=False),
        )
        self.nickname_confirm_clicked = False
        self.nickname_entered = False
        self.nickname_confirm_attempt_count = 0
        self.generated_nickname = None
        self.nickname_feedback = (suggestion or reason).strip()
        if self.nickname_attempts >= 3:
            LOGGER.error(
                "昵称连续三次提交失败，退出任务，用户需后续手动处理：reason=%s",
                reason,
            )
            return self._finish(1, "昵称连续三次提交失败")
        if self.config.execution.once:
            return self._finish(1, "once 昵称提交失败")
        self._wait_retry("昵称提交失败，按模型建议重新生成昵称")
        return None

    def _handle_post_nickname_page(
        self,
        kind: str,
        lines: list[OcrLine],
    ) -> int | None:
        """昵称确定后等待完整中英文完成页，特征不足时不提前结束。"""
        if (
            kind == "promotion_success"
            and detect_promotion_success(lines) is not None
        ):
            return self._handle_nickname_submission_failure(
                "昵称确认后的后续截图重新出现设置昵称入口，提交未生效",
                "请生成不同昵称后重试",
                [line.text for line in lines],
            )
        LOGGER.info(
            "昵称确定后尚未命中完整完成页：type=%s ocr_texts=%s",
            kind,
            json.dumps([line.text for line in lines[:20]], ensure_ascii=False),
        )
        if self.config.execution.once:
            return self._finish(0, "once 已捕获昵称确定后的页面")
        self._wait_retry("昵称确定后等待完整完成页")
        return None

    def _handle_quiz_complete(
        self,
        lines: list[OcrLine],
        width: int,
        height: int,
    ) -> int | None:
        """联合特征命中后点击退出答题，接口成功才结束当前进程。"""
        target = detect_quiz_complete(lines)
        if target is None:
            LOGGER.warning("答题完成页联合特征不完整，本轮不结束进程")
            if self.config.execution.once:
                return self._finish(1, "once 答题完成页校验失败")
            self._wait_retry("答题完成页校验失败")
            return None
        x, y = random_ocr_click_point(
            target,
            self.config.click.jitter,
            width,
            height,
        )
        LOGGER.info(
            "答题完成页识别成功：promotion_success=true "
            "official_user=true exit_quiz=true；"
            "exit_bbox=(%d,%d,%d,%d) click=(%d,%d) dry_run=%s",
            target.left,
            target.top,
            target.right,
            target.bottom,
            x,
            y,
            self.config.execution.dry_run,
        )
        if self.config.execution.dry_run:
            if self.config.execution.once:
                return self._finish(0, "once dry-run 答题完成页识别成功")
            self._wait_retry("dry-run 已跳过退出答题点击")
            return None
        try:
            self.device.click(x, y)
        except RuntimeError as exc:
            return self._handle_action_error("quiz_complete_exit", str(exc))
        return self._finish(0, "退出答题点击成功并结束当前执行进程")

    def _handle_unknown(self) -> int | None:
        LOGGER.warning("OCR 未识别到答题页面类型，本轮不点击")
        if self.config.execution.once:
            return self._finish(1, "once 未知页面")
        self._wait_retry("未知页面")
        return None

    def _confirm_pending(self, reason: str) -> None:
        """确认上一答案并清理等待状态。"""
        if self.pending is None:
            return
        pending = self.pending
        if pending.source == "question_bank":
            LOGGER.info(
                "上一答案来自已确认题库，无需重复确认：reason=%s",
                reason,
            )
            self.pending = None
            return
        if self.question_bank is not None:
            try:
                self.question_bank.confirm(
                    pending.identity.key,
                    pending.answer_normalized,
                )
            except Exception as exc:
                self._disable_bank("确认答案", exc)
        LOGGER.info(
            "上一答案已由页面跳转确认：reason=%s answer_index=%d",
            reason,
            pending.answer_index,
        )
        self.pending = None

    def _mark_pending_wrong(self) -> None:
        """把当前等待答案写入错误集合并清空等待状态。"""
        if self.pending is None:
            return
        pending = self.pending
        if self.question_bank is not None:
            try:
                self.question_bank.mark_wrong(
                    pending.identity.key,
                    pending.answer_normalized,
                    allow_confirmed=pending.source == "question_bank",
                )
            except Exception as exc:
                self._disable_bank("更新错误答案", exc)
        self.pending = None

    def _disable_bank(self, stage: str, error: Exception) -> None:
        LOGGER.warning(
            "共享题库操作失败，本进程将停用题库并继续使用模型："
            "stage=%s path=%s error=%s",
            stage,
            self.config.question_bank.path,
            error,
        )
        self.question_bank = None

    def _handle_action_error(self, stage: str, detail: str) -> int | None:
        LOGGER.error("设备动作失败：stage=%s %s", stage, detail)
        if self.config.execution.once:
            return self._finish(1, f"once {stage} 失败")
        self._wait_retry(f"{stage} 失败")
        return None

    def _wait_retry(self, reason: str) -> None:
        wait_random_interval(
            self.config.execution.retry_interval_range,
            reason,
            self.answered_count,
        )

    def _finish(self, exit_code: int, reason: str) -> int:
        LOGGER.info(
            "任务结束：reason=%s answered_count=%d exit_code=%d",
            reason,
            self.answered_count,
            exit_code,
        )
        return exit_code
