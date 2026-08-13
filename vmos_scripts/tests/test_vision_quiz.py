"""覆盖 RapidOCR 混合识别、共享题库和验证码安全协议。"""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import random
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from bilibili.helper import BilibiliApp
from bilibili.quiz.helper import (
    CandidateRegion,
    CaptchaLayout,
    CaptchaLayoutDetector,
    CaptchaMatch,
    CaptchaMatchResult,
    QuestionBank,
    QuizAnswerModel,
    build_question_identity,
    detect_nickname_dialog,
    detect_promotion_success,
    detect_quiz_complete,
    detect_quiz_intro,
    detect_wrong_answer_options,
    extract_quiz,
    load_config,
    normalize_quiz_text,
    page_kind,
    parse_captcha_match,
    parse_generated_nickname,
    parse_nickname_judgement,
    question_progress,
    random_pixel_click,
    recover_unlock_with_nickname,
)
from bilibili.quiz.helper.answer_model import ModelAnswer, NicknameJudgement
from bilibili.quiz.helper.timing import wait_page_transition
from bilibili.quiz.helper.workflow import (
    MAX_ANSWER_MODEL_FAILURES,
    MAX_LOW_CONFIDENCE_ATTEMPTS,
    MAX_NICKNAME_CONFIRM_ATTEMPTS,
    MAX_NICKNAME_GENERATION_FAILURES,
    QUIZ_ENTRY,
    QuizWorkflow,
)
from bilibili.quiz.main import configure_logging
from bilibili.quiz.resource_hook import (
    export_question_bank,
    import_question_bank,
    view_question_bank,
)
from bilibili.quiz.validate_hook import validate_config
from common_helper import (
    CaptchaType,
    ClickCaptchaResult,
    ClickPointResult,
    OcrLine,
    png_data_url,
)
from tools.build_scene import ROOT


def line(
    text: str,
    left: int,
    top: int,
    right: int,
    bottom: int,
    score: float = 0.99,
) -> OcrLine:
    """构造矩形 OCR 行。"""
    return OcrLine(
        text,
        score,
        [[left, top], [right, top], [right, bottom], [left, bottom]],
    )


class FakeAnswerModel:
    """返回固定索引并记录调用次数。"""

    def __init__(self, index: int = 0, confidence: float = 0.99) -> None:
        self.index = index
        self.confidence = confidence
        self.calls = 0
        self.quizzes: list[dict[str, object]] = []
        self.nickname_calls = 0
        self.nickname_judgement_calls = 0
        self.nickname_feedbacks: list[str] = []
        self.nickname_judgements: list[NicknameJudgement] = []

    def choose(self, quiz: dict[str, object]) -> ModelAnswer:
        self.calls += 1
        self.quizzes.append(quiz)
        return ModelAnswer(self.index, self.confidence, "测试")

    def generate_nickname(self, feedback: str = "") -> str:
        self.nickname_calls += 1
        self.nickname_feedbacks.append(feedback)
        return f"光影剧Lens{self.nickname_calls}"

    def judge_nickname_error(
        self,
        nickname: str,
        ocr_texts: list[str],
    ) -> NicknameJudgement:
        self.nickname_judgement_calls += 1
        if self.nickname_judgements:
            return self.nickname_judgements.pop(0)
        return NicknameJudgement(False, "未发现提交失败提示", "")


class FakeDevice:
    """只记录点击，不访问设备。"""

    def __init__(self) -> None:
        self.clicks: list[tuple[int, int]] = []
        self.input_texts: list[str] = []
        self.replace_texts: list[str] = []
        self.screenshots: list[bytes] = []
        self.node_clicks: list[tuple[dict[str, str], int]] = []

    def click(self, x: int, y: int) -> None:
        self.clicks.append((x, y))

    def click_node(self, selector: dict[str, str], wait_timeout: int = 0) -> bool:
        self.node_clicks.append((selector, wait_timeout))
        return True

    def input_text(self, text: str) -> None:
        self.input_texts.append(text)

    def replace_text(self, text: str) -> None:
        self.replace_texts.append(text)

    def screenshot_png(self) -> bytes:
        if not self.screenshots:
            raise RuntimeError("测试没有准备截图")
        return self.screenshots.pop(0)


class FakeApp:
    """记录导航动作的 B 站 App 占位对象。"""

    def __init__(self) -> None:
        self.actions: list[tuple[str, str | None]] = []

    def start(self) -> None:
        self.actions.append(("start", None))

    def start_main_activity(self) -> None:
        self.actions.append(("start_main_activity", None))

    def click_text(self, text: str, wait_timeout: int) -> None:
        self.actions.append(("click_text", text))

    def click_text_pattern(self, pattern: str, wait_timeout: int) -> None:
        self.actions.append(("click_text_pattern", pattern))


class DummyCaptcha:
    """普通题单元测试不使用的验证码占位对象。"""


def question_lines(first_option: str = "答案A") -> list[OcrLine]:
    """构造可被正式题目解析器读取的 OCR 行。"""
    return [
        line("第1/10题", 50, 80, 200, 110),
        line("Python 3.10，发布于哪一年？", 60, 150, 600, 190),
        line(first_option, 80, 260, 300, 310),
        line("答案B", 80, 350, 300, 400),
        line("当前得分12", 50, 1000, 250, 1040),
    ]


def english_question_lines() -> list[OcrLine]:
    """构造包含两行英文选项的 OCR 结果。"""
    return [
        line("Question 1/18", 50, 80, 220, 110),
        line("Why do we require users to take this", 60, 150, 620, 190),
        line("Certification Quiz?", 60, 198, 350, 238),
        line("For no specific reason", 80, 300, 360, 340),
        line("To maintain a healthy and friendly community", 80, 420, 650, 460),
        line("environment", 80, 468, 250, 508),
        line("Process 0", 50, 1100, 200, 1140),
        line("Goal: 18", 550, 1100, 680, 1140),
    ]


def synthetic_question_png(red_indices: set[int]) -> bytes:
    """生成蓝色题目背景，并按索引为选项添加英文错误态红色标记。"""
    import cv2
    import numpy as np

    image = np.full((1280, 720, 3), (120, 70, 20), dtype=np.uint8)
    regions = [(270, 370), (390, 530)]
    for index in red_indices:
        top, bottom = regions[index]
        cv2.rectangle(image, (80, top), (640, bottom), (70, 70, 120), -1)
        cv2.line(image, (585, top + 25), (625, bottom - 25), (30, 30, 255), 12)
        cv2.line(image, (625, top + 25), (585, bottom - 25), (30, 30, 255), 12)
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise RuntimeError("合成英文题目截图失败")
    return encoded.tobytes()


class NormalizationAndBankTest(unittest.TestCase):
    """验证稳定键、状态迁移和答错纠正。"""

    def test_normalization_keeps_letters_digits_and_removes_punctuation(self) -> None:
        self.assertEqual(
            normalize_quiz_text("ＡＢＣ，Python-3.10！ 中文？"),
            "abcpython310中文",
        )

    def test_identity_ignores_option_order_but_not_numbers(self) -> None:
        first = build_question_identity("第 10 题？", ["A。答案", "B,答案"])
        reordered = build_question_identity("第10题!", ["B答案", "A答案"])
        different = build_question_identity("第 11 题？", ["A答案", "B答案"])
        self.assertEqual(first.key, reordered.key)
        self.assertNotEqual(first.key, different.key)

    def test_duplicate_normalized_options_are_rejected(self) -> None:
        with self.assertRaises(RuntimeError):
            build_question_identity("题目", ["A。", "Ａ"])

    def test_read_only_bank_never_creates_missing_file_or_writes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "bank.sqlite3"
            with self.assertRaisesRegex(RuntimeError, "只读题库文件不存在"):
                QuestionBank(path, read_only=True)
            self.assertFalse(path.parent.exists())

            writable = QuestionBank(path)
            identity = build_question_identity("问题", ["甲", "乙"])
            writable.stage(identity, 0, "seed")
            writable.confirm(identity.key, identity.options_normalized[0])
            readonly = QuestionBank(path, read_only=True)
            self.assertEqual(readonly.lookup(identity).answer_index, 0)
            with self.assertRaisesRegex(RuntimeError, "只读题库禁止暂存"):
                readonly.stage(identity, 1, "test")

    def test_sqlite_provisional_confirm_lookup_and_wrong_update(self) -> None:
        identity = build_question_identity("问题？", ["甲。", "乙！"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bank.sqlite3"
            bank = QuestionBank(path)
            bank.stage(identity, 1, "answer_model")
            self.assertIsNone(bank.lookup(identity))
            self.assertTrue(bank.confirm(identity.key, identity.options_normalized[1]))
            hit = QuestionBank(path).lookup(
                build_question_identity("问题", ["乙", "甲"])
            )
            self.assertIsNotNone(hit)
            self.assertEqual(hit.answer_index, 0)

            bank.mark_wrong(
                identity.key,
                identity.options_normalized[1],
                allow_confirmed=True,
            )
            self.assertIsNone(bank.lookup(identity))
            self.assertEqual(
                bank.known_wrong(identity),
                {identity.options_normalized[1]},
            )
            bank.stage(identity, 0, "wrong_feedback")
            self.assertTrue(bank.confirm(identity.key, identity.options_normalized[0]))
            self.assertEqual(bank.lookup(identity).answer_index, 0)

    def test_historical_wrong_can_be_reconsidered_and_cleared_after_confirmation(
        self,
    ) -> None:
        identity = build_question_identity("污染题？", ["错误项", "正确项"])
        with tempfile.TemporaryDirectory() as directory:
            bank = QuestionBank(Path(directory) / "bank.sqlite3")
            bank.stage(identity, 1, "seed")
            self.assertTrue(
                bank.mark_wrong(identity.key, identity.options_normalized[1])
            )
            self.assertEqual(
                bank.known_wrong(identity),
                {identity.options_normalized[1]},
            )

            bank.stage(identity, 1, "answer_model")
            self.assertEqual(
                bank.known_wrong(identity),
                {identity.options_normalized[1]},
            )
            self.assertTrue(
                bank.confirm(identity.key, identity.options_normalized[1])
            )
            self.assertEqual(bank.known_wrong(identity), set())
            self.assertEqual(bank.lookup(identity).answer_index, 1)

    def test_stale_wrong_update_does_not_clear_confirmed_answer(self) -> None:
        identity = build_question_identity("并发题？", ["甲", "乙"])
        with tempfile.TemporaryDirectory() as directory:
            bank = QuestionBank(Path(directory) / "bank.sqlite3")
            bank.stage(identity, 1, "answer_model")
            self.assertTrue(
                bank.confirm(identity.key, identity.options_normalized[1])
            )

            self.assertFalse(
                bank.mark_wrong(identity.key, identity.options_normalized[1])
            )
            self.assertEqual(bank.known_wrong(identity), set())
            self.assertEqual(bank.lookup(identity).answer_index, 1)

    def test_lookup_miss_log_distinguishes_absent_empty_and_provisional(self) -> None:
        identity = build_question_identity("日志题？", ["甲", "乙"])
        with tempfile.TemporaryDirectory() as directory:
            bank = QuestionBank(Path(directory) / "bank.sqlite3")
            with self.assertLogs(
                "bilibili.quiz.helper.question_bank",
                level="INFO",
            ) as absent_logs:
                self.assertIsNone(bank.lookup(identity))
            self.assertIn("reason=exact_record_absent", "\n".join(absent_logs.output))
            self.assertIn("exact_record_exists=False", "\n".join(absent_logs.output))

            bank.stage(identity, 0, "seed")
            with self.assertLogs(
                "bilibili.quiz.helper.question_bank",
                level="INFO",
            ) as provisional_logs:
                self.assertIsNone(bank.lookup(identity))
            self.assertIn(
                "reason=exact_status_provisional",
                "\n".join(provisional_logs.output),
            )
            self.assertIn("exact_status=provisional", "\n".join(provisional_logs.output))

            self.assertTrue(
                bank.mark_wrong(identity.key, identity.options_normalized[0])
            )
            with self.assertLogs(
                "bilibili.quiz.helper.question_bank",
                level="INFO",
            ) as empty_logs:
                self.assertIsNone(bank.lookup(identity))
            self.assertIn("reason=exact_status_empty", "\n".join(empty_logs.output))
            self.assertIn("exact_status=empty", "\n".join(empty_logs.output))

    def test_two_instances_share_wal_database(self) -> None:
        identity = build_question_identity("共享题", ["一", "二"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bank.sqlite3"
            first = QuestionBank(path)
            second = QuestionBank(path)
            first.stage(identity, 0, "answer_model")
            second.confirm(identity.key, identity.options_normalized[0])
            self.assertEqual(first.lookup(identity).answer_index, 0)

    def test_same_question_falls_back_when_other_option_ocr_changes(self) -> None:
        stored = build_question_identity("相同题目？", ["正确答案", "错误选项"])
        current = build_question_identity("相同题目!", ["错误选项OCR", "正确答案"])
        with tempfile.TemporaryDirectory() as directory:
            bank = QuestionBank(Path(directory) / "bank.sqlite3")
            bank.stage(stored, 0, "answer_model")
            self.assertTrue(
                bank.confirm(stored.key, stored.options_normalized[0])
            )
            hit = bank.lookup(current)
            self.assertIsNotNone(hit)
            self.assertEqual(hit.answer_index, 1)
            self.assertEqual(hit.match_type, "normalized_question")

    def test_same_question_conflicting_answers_rejects_fallback(self) -> None:
        first = build_question_identity("冲突题？", ["甲", "乙"])
        second = build_question_identity("冲突题？", ["甲", "丙"])
        current = build_question_identity("冲突题？", ["甲", "丙", "丁"])
        with tempfile.TemporaryDirectory() as directory:
            bank = QuestionBank(Path(directory) / "bank.sqlite3")
            bank.stage(first, 0, "answer_model")
            bank.confirm(first.key, first.options_normalized[0])
            bank.stage(second, 1, "answer_model")
            bank.confirm(second.key, second.options_normalized[1])
            self.assertIsNone(bank.lookup(current))

    def test_unmapped_answer_invalidates_old_record_and_stages_current_variant(self) -> None:
        stored = build_question_identity("选项识别变化题？", ["旧答案", "旧选项"])
        current = build_question_identity("选项识别变化题!", ["新答案", "新选项"])
        with tempfile.TemporaryDirectory() as directory:
            bank = QuestionBank(Path(directory) / "bank.sqlite3")
            bank.stage(stored, 0, "seed")
            self.assertTrue(bank.confirm(stored.key, stored.options_normalized[0]))

            self.assertIsNone(bank.lookup(current))
            self.assertIsNone(bank.lookup(current))
            bank.stage(current, 1, "answer_model")
            self.assertTrue(bank.confirm(current.key, current.options_normalized[1]))
            self.assertEqual(bank.lookup(current).answer_index, 1)

    def test_dry_run_unmapped_answer_does_not_clear_confirmed_record(self) -> None:
        stored = build_question_identity("dry-run 题？", ["旧答案", "旧选项"])
        current = build_question_identity("dry-run 题!", ["新答案", "新选项"])
        with tempfile.TemporaryDirectory() as directory:
            bank = QuestionBank(Path(directory) / "bank.sqlite3")
            bank.stage(stored, 0, "seed")
            self.assertTrue(bank.confirm(stored.key, stored.options_normalized[0]))

            self.assertIsNone(bank.lookup(current, update_mismatch=False))
            self.assertEqual(bank.lookup(stored).answer_index, 0)


class PageAndCaptchaTest(unittest.TestCase):
    """验证页面分类、验证码 JSON 和本地布局检测。"""

    def test_question_progress_and_nickname_judgement_contract(self) -> None:
        self.assertEqual(
            question_progress([line("第 2 / 10 题", 0, 0, 100, 40)]),
            (2, 10),
        )
        self.assertEqual(
            question_progress([line("Question 11/18", 0, 0, 180, 40)]),
            (11, 18),
        )
        judgement = parse_nickname_judgement(
            '{"isError":true,"reason":"昵称重复","suggestion":"更换英文部分"}'
        )
        self.assertEqual(judgement.as_dict()["isError"], True)

    def test_bilibili_app_clicks_confirmed_text_pattern(self) -> None:
        calls: list[tuple[dict[str, object], str, int]] = []

        def node_action(
            selector: dict[str, object],
            action: str,
            *,
            wait_timeout: int,
        ) -> bool:
            calls.append((selector, action, wait_timeout))
            return True

        app = BilibiliApp(  # type: ignore[arg-type]
            SimpleNamespace(node_action=node_action)
        )
        app.click_text_pattern(r"Take\s+the\s+Certification\s+Q.*", 15000)
        self.assertEqual(
            calls,
            [
                (
                    {
                        "text": r"Take\s+the\s+Certification\s+Q.*",
                        "clickable": True,
                    },
                    "click",
                    15000,
                )
            ],
        )

    def test_english_intro_question_options_and_wrong_color(self) -> None:
        intro_lines = [
            line("Question 1/18", 50, 80, 220, 110),
            line("bilibili Certification Quiz", 180, 300, 540, 350),
            line("Start", 300, 600, 420, 650),
        ]
        self.assertEqual(page_kind(intro_lines, 1280), "quiz_intro")
        self.assertEqual(detect_quiz_intro(intro_lines).text, "Start")

        question, options = extract_quiz(
            english_question_lines(),
            1280,
            None,
        )
        self.assertEqual(
            " ".join(item.text for item in question),
            "Why do we require users to take this Certification Quiz?",
        )
        self.assertEqual(
            [item.text for item in options],
            [
                "For no specific reason",
                "To maintain a healthy and friendly community environment",
            ],
        )
        self.assertEqual(
            detect_wrong_answer_options(options, synthetic_question_png({0})),
            {0},
        )
        self.assertEqual(
            detect_wrong_answer_options(options, synthetic_question_png(set())),
            set(),
        )
        self.assertEqual(
            detect_wrong_answer_options(options, synthetic_question_png({0, 1})),
            set(),
        )
        with self.assertRaisesRegex(RuntimeError, "固定选项数未完整识别"):
            extract_quiz(english_question_lines(), 1280, 3)

    def test_config_rejects_non_finite_numbers_and_too_many_options(self) -> None:
        template = (ROOT / "bilibili/quiz/config.template.yaml").read_text(
            encoding="utf-8"
        )
        variants = (
            ("option_count: null", "option_count: 7", "2 到 6"),
            ("delay: 3", "delay: .nan", "有限数字"),
            ('retry_interval_range: "1,2"', 'retry_interval_range: "1,inf"', "有限数字"),
        )
        with tempfile.TemporaryDirectory() as directory:
            for old, new, message in variants:
                with self.subTest(replacement=new):
                    path = Path(directory) / "config.yaml"
                    path.write_text(template.replace(old, new, 1), encoding="utf-8")
                    with self.assertRaisesRegex(RuntimeError, message):
                        load_config(path)

    def test_english_result_and_blank_nickname_dialog(self) -> None:
        promotion = [
            line("Promoted", 100, 300, 500, 360),
            line("Welcome to bilibili Membership!", 100, 400, 620, 460),
            line("Unlock with Nickname", 200, 700, 600, 760),
            line("Exit Quiz", 300, 900, 480, 960),
        ]
        self.assertEqual(page_kind(promotion, 1280), "promotion_success")
        promotion_without_title = [
            item for item in promotion if item.text != "Promoted"
        ]
        self.assertEqual(
            page_kind(promotion_without_title, 1280),
            "promotion_success",
        )
        self.assertEqual(
            detect_promotion_success(promotion_without_title).text,
            "Unlock with Nickname",
        )
        complete = [item for item in promotion if item.text != "Unlock with Nickname"]
        self.assertEqual(page_kind(complete, 1280), "quiz_complete")

        dialog_lines = [
            line("Set Nickname", 250, 200, 500, 250),
            line("Set nickname to unlock remaining", 180, 300, 600, 345),
            line("privileges", 300, 355, 460, 395),
            line("Cancel", 180, 580, 300, 630),
            line("Confirm", 420, 580, 560, 630),
        ]
        dialog = detect_nickname_dialog(dialog_lines)
        self.assertIsNotNone(dialog)
        self.assertIsNone(dialog.input_text_line)
        self.assertGreater(dialog.input_anchor.top, 395)
        self.assertLess(dialog.input_anchor.bottom, 580)
        self.assertEqual(dialog.confirm_line.text, "Confirm")

    def test_recovers_unlock_button_from_targeted_result_crop(self) -> None:
        """整屏漏掉按钮时，局部 OCR 的坐标应正确映射回设备整屏。"""
        from PIL import Image

        image = Image.new("RGB", (720, 1280), "white")
        encoded = io.BytesIO()
        image.save(encoded, format="PNG")
        full_lines = [
            line("Promoted", 100, 100, 400, 200),
            line("Welcome to bilibili Membership!", 100, 220, 600, 280),
            line("Exit Quiz", 250, 1000, 470, 1060),
        ]
        with patch(
            "bilibili.quiz.helper.quiz.run_ocr",
            return_value=[line("Unlock with Nickname", 180, 500, 540, 560)],
        ) as targeted_ocr:
            target = recover_unlock_with_nickname(
                encoded.getvalue(),
                full_lines,
                0.5,
                object(),
            )
        self.assertIsNotNone(target)
        self.assertEqual((target.left, target.top), (180, 780))
        self.assertEqual((target.right, target.bottom), (540, 840))
        targeted_ocr.assert_called_once()

    def test_validation_hook_rejects_missing_model_key(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "答题模型 API Key"):
                validate_config(ROOT / "bilibili/quiz/config.template.yaml")

    def test_validation_hook_accepts_model_key_from_environment(self) -> None:
        with patch.dict(os.environ, {"DASHSCOPE_API_KEY": "test-key"}, clear=True):
            validate_config(ROOT / "bilibili/quiz/config.template.yaml")

    def test_page_kind_priority(self) -> None:
        self.assertEqual(
            page_kind([line("第1/10题", 0, 0, 10, 10)], 1000),
            "question",
        )
        self.assertEqual(
            page_kind([line("提前交卷", 0, 700, 100, 750)], 1000),
            "early_submit",
        )
        self.assertEqual(
            page_kind(
                [
                    line("晋级大成功", 0, 300, 300, 360),
                    line("设置昵称，解锁余下特权", 0, 700, 400, 760),
                ],
                1000,
            ),
            "promotion_success",
        )
        complete_lines = [
            line("晋级大成功", 0, 300, 300, 360),
            line("恭喜你成为哔哩哔哩正式用户", 0, 400, 500, 460),
            line("退出答题", 0, 700, 200, 760),
        ]
        self.assertTrue(detect_quiz_complete(complete_lines))
        self.assertEqual(
            page_kind(complete_lines, 1000),
            "quiz_complete",
        )
        needs_nickname_lines = [
            *complete_lines,
            line("设置昵称，解锁余下特权", 0, 600, 400, 660),
        ]
        self.assertIsNone(detect_quiz_complete(needs_nickname_lines))
        self.assertEqual(
            page_kind(needs_nickname_lines, 1000),
            "promotion_success",
        )
        self.assertEqual(
            page_kind(
                [
                    line("设置昵称", 0, 200, 200, 250),
                    line("輸入昵称", 0, 300, 200, 350),
                    line("确定", 300, 500, 400, 550),
                ],
                1000,
            ),
            "nickname_dialog",
        )
        self.assertEqual(
            page_kind(
                [
                    line("第1/10题", 0, 0, 10, 10),
                    line("请在下图依次点击：", 0, 100, 200, 130),
                ],
                1000,
            ),
            "captcha",
        )
        self.assertEqual(
            page_kind(
                [
                    line("请在下图", 0, 100, 100, 130),
                    line("依次点击：", 110, 100, 220, 130),
                ],
                1000,
            ),
            "captcha",
        )
        self.assertEqual(page_kind([], 1000), "unknown")

    def test_generated_nickname_contract(self) -> None:
        self.assertEqual(
            parse_generated_nickname('{"nickname":"光影剧场Lens1"}'),
            "光影剧场Lens1",
        )
        self.assertEqual(
            parse_generated_nickname(
                '{"nickname":"光影剧场Lens1"}',
                "123456",
            ),
            "光影剧Len123456",
        )
        with self.assertRaises(RuntimeError):
            parse_generated_nickname(
                '{"nickname":"光影剧-Lens1"}',
                "123456",
            )
        for content in (
            '{"nickname":"影视 推荐"}',
            '{"nickname":"光影剧Lens1","reason":"多余字段"}',
            '{"nickname":"影视推荐官"}',
            '{"nickname":"Movie123"}',
            '{"nickname":"光影剧场1"}',
            '{"nickname":"光影剧M1"}',
            '{"nickname":"光影剧Lens"}',
            '{"nickname":"光影剧Lens!"}',
            "光影推荐官",
        ):
            with self.subTest(content=content):
                with self.assertRaises(RuntimeError):
                    parse_generated_nickname(content)

    def test_nickname_requests_use_different_creative_tokens(self) -> None:
        requests: list[dict[str, object]] = []

        def create(**kwargs: object) -> SimpleNamespace:
            requests.append(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content='{"nickname":"光影剧Lens1"}'
                        )
                    )
                ]
            )

        model = QuizAnswerModel.__new__(QuizAnswerModel)
        model.model = "test-model"
        model.client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create)
            )
        )
        with patch(
            "bilibili.quiz.helper.answer_model.secrets.token_hex",
            side_effect=["a" * 16, "b" * 16],
        ):
            first = model.generate_nickname()
            second = model.generate_nickname()

        self.assertNotEqual(first, second)
        self.assertRegex(first, r"^光影剧Len[1-9][0-9]{5}$")
        self.assertRegex(second, r"^光影剧Len[1-9][0-9]{5}$")
        self.assertEqual(len(first), 12)
        self.assertEqual(len(second), 12)

        user_prompts = [
            request["messages"][1]["content"]  # type: ignore[index]
            for request in requests
        ]
        self.assertIn("a" * 16, user_prompts[0])
        self.assertIn("b" * 16, user_prompts[1])
        self.assertNotEqual(user_prompts[0], user_prompts[1])

    def test_captcha_match_contract(self) -> None:
        payload = {
            "schema_version": 1,
            "confidence": 0.95,
            "matches": [
                {"order": 0, "candidate_id": "C3", "confidence": 0.97},
                {"order": 1, "candidate_id": "C1", "confidence": 0.96},
            ],
            "reason": "字形对应",
        }
        result = parse_captcha_match(
            json.dumps(payload, ensure_ascii=False),
            {"C1", "C2", "C3"},
        )
        self.assertEqual(
            [match.candidate_id for match in result.matches],
            ["C3", "C1"],
        )
        payload["matches"][1]["candidate_id"] = "C3"
        with self.assertRaises(RuntimeError):
            parse_captcha_match(json.dumps(payload), {"C1", "C2", "C3"})

    def test_captcha_accepts_long_nonempty_reason(self) -> None:
        payload = {
            "schema_version": 1,
            "confidence": 0.98,
            "matches": [
                {"order": 0, "candidate_id": "C1", "confidence": 0.99},
                {"order": 1, "candidate_id": "C3", "confidence": 0.99},
            ],
            "reason": "模型可能忽略简短说明要求并展开字形分析。" * 10,
        }
        result = parse_captcha_match(
            json.dumps(payload, ensure_ascii=False),
            {"C1", "C2", "C3"},
        )
        self.assertEqual(
            [match.candidate_id for match in result.matches],
            ["C1", "C3"],
        )

    def test_captcha_rejects_match_count_different_from_targets(self) -> None:
        payload = {
            "schema_version": 1,
            "confidence": 0.99,
            "matches": [
                {"order": 0, "candidate_id": "C1", "confidence": 0.99}
            ],
            "reason": "只返回了部分目标",
        }
        with self.assertRaisesRegex(RuntimeError, "匹配数量与目标字数量不一致"):
            parse_captcha_match(
                json.dumps(payload, ensure_ascii=False),
                {"C1", "C2", "C3"},
                expected_count=2,
            )

    def test_captcha_rejects_invalid_order_confidence_and_unknown_id(self) -> None:
        cases = [
            {
                "schema_version": 1,
                "confidence": 1.1,
                "matches": [
                    {"order": 0, "candidate_id": "C1", "confidence": 0.9}
                ],
                "reason": "测试",
            },
            {
                "schema_version": 1,
                "confidence": 0.9,
                "matches": [
                    {"order": 1, "candidate_id": "C1", "confidence": 0.9}
                ],
                "reason": "测试",
            },
            {
                "schema_version": 1,
                "confidence": 0.9,
                "matches": [
                    {"order": 0, "candidate_id": "C9", "confidence": 0.9}
                ],
                "reason": "测试",
            },
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                with self.assertRaises(RuntimeError):
                    parse_captcha_match(json.dumps(payload), {"C1"})

    def test_synthetic_captcha_layout_has_candidates_and_buttons(self) -> None:
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("缺少 OpenCV")
        image = np.full((1280, 720, 3), (20, 40, 80), dtype=np.uint8)
        cv2.rectangle(image, (40, 250), (680, 1000), (255, 255, 255), -1)
        for center_x in (350, 440):
            cv2.rectangle(
                image,
                (center_x - 28, 285),
                (center_x + 28, 355),
                (125, 125, 125),
                7,
            )
            cv2.line(
                image,
                (center_x - 32, 320),
                (center_x + 32, 320),
                (125, 125, 125),
                7,
            )
        cv2.rectangle(image, (60, 390), (660, 830), (40, 90, 30), -1)
        for center, color in [
            ((170, 500), (255, 20, 220)),
            ((380, 610), (255, 220, 20)),
            ((550, 730), (220, 20, 255)),
        ]:
            x, y = center
            cv2.line(image, (x - 45, y), (x + 45, y), color, 12)
            cv2.line(image, (x, y - 45), (x, y + 45), color, 12)
            cv2.rectangle(image, (x - 35, y - 35), (x + 35, y + 35), color, 6)
        cv2.rectangle(image, (460, 865), (660, 960), (255, 205, 150), -1)
        cv2.circle(image, (165, 910), 28, (60, 60, 60), 7)
        ok, encoded = cv2.imencode(".png", image)
        self.assertTrue(ok)
        lines = [
            line("请在下图依次点击：", 65, 285, 340, 330),
            line("确认", 525, 885, 600, 930),
        ]
        layout = CaptchaLayoutDetector().detect(encoded.tobytes(), lines)
        self.assertEqual(layout.target_count, 2)
        self.assertGreaterEqual(len(layout.candidates), 3)
        self.assertGreater(len(layout.model_image), 1000)
        self.assertNotEqual(layout.confirm_bbox, layout.refresh_bbox)


def fake_captcha_layout(digest: str = "captcha-digest") -> CaptchaLayout:
    """构造验证码工作流测试使用的稳定布局。"""
    return CaptchaLayout(
        modal_bbox=(20, 100, 700, 1000),
        target_bbox=(250, 120, 520, 240),
        image_bbox=(40, 260, 680, 820),
        confirm_bbox=(500, 850, 660, 940),
        refresh_bbox=(100, 860, 160, 920),
        target_count=2,
        candidates=(
            CandidateRegion("C1", (100, 300, 220, 420), (160, 360), 1000),
            CandidateRegion("C2", (300, 450, 420, 570), (360, 510), 900),
            CandidateRegion("C3", (480, 600, 600, 720), (540, 660), 800),
        ),
        model_image=b"model-image",
        digest=digest,
    )


class FakeCaptchaDetector:
    """返回固定布局并记录检测次数。"""

    def __init__(self, layout: CaptchaLayout) -> None:
        self.layout = layout
        self.calls = 0

    def detect(self, image: bytes, lines: list[OcrLine]) -> CaptchaLayout:
        self.calls += 1
        return self.layout


class FakeCaptchaMatcher:
    """返回固定高置信度结果并记录模型匹配次数。"""

    def __init__(self) -> None:
        self.calls = 0

    def match(self, layout: CaptchaLayout) -> tuple[CaptchaMatchResult, bool]:
        self.calls += 1
        return (
            CaptchaMatchResult(
                0.99,
                (
                    CaptchaMatch(0, "C2", 0.99),
                    CaptchaMatch(1, "C1", 0.99),
                ),
                "测试匹配",
            ),
            False,
        )


class FakeCaptchaSolver:
    """组合固定布局和匹配结果，模拟统一验证码服务。"""

    def __init__(self, layout: CaptchaLayout, matcher: FakeCaptchaMatcher) -> None:
        self.layout = layout
        self.matcher = matcher

    def solve(self, image: bytes, captcha_type: CaptchaType) -> ClickCaptchaResult:
        self.matcher.calls += 1
        match_result = CaptchaMatchResult(
            0.99,
            (
                CaptchaMatch(0, "C2", 0.99),
                CaptchaMatch(1, "C1", 0.99),
            ),
            "测试匹配",
        )
        candidates = {item.candidate_id: item for item in self.layout.candidates}
        return ClickCaptchaResult(
            CaptchaType.CLICK,
            tuple(
                ClickPointResult(
                    match.order,
                    match.candidate_id,
                    candidates[match.candidate_id].anchor,
                    match.confidence,
                )
                for match in match_result.matches
            ),
            match_result.confidence,
            (580, 895),
            (130, 890),
            self.layout.digest,
            self.layout,
            match_result,
        )


class WorkflowCaptchaTest(unittest.TestCase):
    """验证验证码页面复核、业务确认与失败刷新闭环。"""

    def _workflow(
        self,
        once: bool = False,
    ) -> tuple[QuizWorkflow, FakeDevice, FakeCaptchaMatcher, CaptchaLayout]:
        config = load_config(ROOT / "bilibili/quiz/config.template.yaml")
        config = replace(
            config,
            execution=replace(config.execution, once=once, dry_run=False),
        )
        device = FakeDevice()
        layout = fake_captcha_layout()
        matcher = FakeCaptchaMatcher()
        workflow = QuizWorkflow(
            FakeApp(),  # type: ignore[arg-type]
            device,  # type: ignore[arg-type]
            config,
            object(),
            FakeAnswerModel(),  # type: ignore[arg-type]
            FakeCaptchaSolver(layout, matcher),  # type: ignore[arg-type]
            None,
        )
        return workflow, device, matcher, layout

    def test_submit_waits_for_business_confirmation(self) -> None:
        workflow, device, matcher, layout = self._workflow()
        with (
            patch.object(
                workflow,
                "_recapture_captcha_layout",
                return_value=(layout, 720, 1280),
            ),
            patch("bilibili.quiz.helper.captcha.time.sleep"),
            patch("bilibili.quiz.helper.workflow.wait_random_interval"),
        ):
            result = workflow._handle_captcha(b"image", [], 720, 1280)

        self.assertIsNone(result)
        self.assertEqual(matcher.calls, 1)
        self.assertEqual(len(device.clicks), 3)
        self.assertEqual(workflow.pending_captcha_digest, layout.digest)
        self.assertTrue(workflow._confirm_captcha_submission("进入下一页"))
        self.assertIsNone(workflow.pending_captcha_digest)

    def test_same_captcha_after_submit_refreshes_instead_of_skipping(self) -> None:
        workflow, device, matcher, layout = self._workflow()
        workflow.pending_captcha_digest = layout.digest
        workflow.captcha_attempt_count = 1
        with (
            patch(
                "bilibili.quiz.helper.workflow.refresh_captcha",
                return_value=True,
            ) as refresh,
            patch("bilibili.quiz.helper.workflow.wait_random_interval"),
        ):
            result = workflow._handle_captcha(b"image", [], 720, 1280)
            repeated = workflow._handle_captcha(b"image", [], 720, 1280)

        self.assertIsNone(result)
        self.assertIsNone(repeated)
        self.assertEqual(refresh.call_count, 2)
        # 统一服务先计算当前摘要再进入业务拒绝分支；实际 CaptchaMatcher 会按
        # digest 命中内存缓存，不会重复请求外部视觉模型。
        self.assertEqual(matcher.calls, 2)
        self.assertEqual(device.clicks, [])
        self.assertIsNone(workflow.pending_captcha_digest)

    def test_recapture_rejects_changed_digest(self) -> None:
        workflow, device, _, _ = self._workflow()
        changed = fake_captcha_layout("changed-digest")
        workflow.captcha_solver.layout = changed  # type: ignore[attr-defined]
        device.screenshots.append(b"latest-png")
        with (
            patch(
                "bilibili.quiz.helper.workflow.png_size",
                return_value=(720, 1280),
            ),
            patch("bilibili.quiz.helper.workflow.run_ocr", return_value=[]),
            patch(
                "bilibili.quiz.helper.workflow.page_kind",
                return_value="captcha",
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "模型请求期间发生变化"):
                workflow._recapture_captcha_layout("expected-digest")

    def test_changed_captcha_after_model_response_is_not_clicked(self) -> None:
        workflow, device, matcher, _ = self._workflow()
        with (
            patch.object(
                workflow,
                "_recapture_captcha_layout",
                side_effect=RuntimeError("digest changed"),
            ),
            patch("bilibili.quiz.helper.workflow.wait_random_interval"),
        ):
            result = workflow._handle_captcha(b"image", [], 720, 1280)

        self.assertIsNone(result)
        self.assertEqual(matcher.calls, 1)
        self.assertEqual(device.clicks, [])
        self.assertIsNone(workflow.pending_captcha_digest)

    def test_wrong_unified_captcha_result_type_is_recoverable(self) -> None:
        workflow, device, _, _ = self._workflow()
        workflow.captcha_solver = SimpleNamespace(solve=lambda *_: object())
        with patch("bilibili.quiz.helper.workflow.wait_random_interval"):
            self.assertIsNone(
                workflow._handle_captcha(b"image", [], 720, 1280)
            )
        self.assertEqual(workflow.captcha_attempt_count, 1)
        self.assertEqual(device.clicks, [])


class WorkflowQuestionTest(unittest.TestCase):
    """验证题库优先、答错更新和 dry-run 零写入。"""

    def _workflow(
        self,
        directory: str,
        model: FakeAnswerModel,
        dry_run: bool = False,
        once: bool = True,
    ) -> tuple[QuizWorkflow, FakeDevice, QuestionBank]:
        config = load_config(ROOT / "bilibili/quiz/config.template.yaml")
        config = replace(
            config,
            execution=replace(
                config.execution,
                once=once,
                dry_run=dry_run,
            ),
        )
        device = FakeDevice()
        bank = QuestionBank(Path(directory) / "bank.sqlite3")
        workflow = QuizWorkflow(
            FakeApp(),  # type: ignore[arg-type]
            device,  # type: ignore[arg-type]
            config,
            object(),
            model,  # type: ignore[arg-type]
            DummyCaptcha(),  # type: ignore[arg-type]
            bank,
        )
        return workflow, device, bank

    def test_bank_hit_skips_model(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel(0)
            workflow, device, bank = self._workflow(directory, model)
            identity = build_question_identity(
                "Python 3.10，发布于哪一年？",
                ["答案A", "答案B"],
            )
            bank.stage(identity, 1, "seed")
            bank.confirm(identity.key, identity.options_normalized[1])
            result = workflow._handle_question(question_lines(), 720, 1280)
            self.assertEqual(result, 0)
            self.assertEqual(model.calls, 0)
            self.assertEqual(len(device.clicks), 1)
            self.assertEqual(workflow.pending.answer_index, 1)
            self.assertEqual(bank.lookup(identity).answer_index, 1)

    def test_wrong_feedback_replaces_provisional_answer(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel(0)
            workflow, device, bank = self._workflow(directory, model)
            workflow._handle_question(question_lines(), 720, 1280)
            identity = workflow.pending.identity
            workflow._handle_question(
                question_lines("别气馁，再想想"),
                720,
                1280,
            )
            self.assertEqual(len(device.clicks), 2)
            self.assertEqual(workflow.pending.answer_index, 1)
            self.assertIn(
                identity.options_normalized[0],
                bank.known_wrong(identity),
            )
            self.assertIsNone(bank.lookup(identity))
            workflow._confirm_pending("测试跳转")
            self.assertEqual(bank.lookup(identity).answer_index, 1)

    def test_historical_wrong_is_visible_to_model_and_self_heals(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel(1)
            workflow, device, bank = self._workflow(directory, model)
            identity = build_question_identity(
                "Why do we require users to take this Certification Quiz?",
                [
                    "For no specific reason",
                    "To maintain a healthy and friendly community environment",
                ],
            )
            bank.stage(identity, 1, "seed")
            self.assertTrue(
                bank.mark_wrong(identity.key, identity.options_normalized[1])
            )

            with self.assertLogs(
                "bilibili.quiz.helper.workflow",
                level="INFO",
            ) as logs:
                result = workflow._handle_question(
                    english_question_lines(),
                    720,
                    1280,
                )

            self.assertEqual(result, 0)
            self.assertEqual(len(device.clicks), 1)
            self.assertEqual(model.calls, 1)
            self.assertEqual(
                [item["index"] for item in model.quizzes[0]["options"]],
                [0, 1],
            )
            output = "\n".join(logs.output)
            self.assertIn("recognized_option_count=2", output)
            self.assertIn("historical_known_wrong_indices=[1]", output)
            self.assertIn("historical_known_wrong_excluded=false", output)
            self.assertIn("model_candidate_indices=[0, 1]", output)

            self.assertEqual(
                bank.known_wrong(identity),
                {identity.options_normalized[1]},
            )
            workflow._confirm_pending("测试翻页")
            self.assertEqual(bank.known_wrong(identity), set())
            self.assertEqual(bank.lookup(identity).answer_index, 1)

    def test_matched_feedback_can_correct_confirmed_bank_hit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel(1)
            workflow, device, bank = self._workflow(directory, model)
            identity = build_question_identity(
                "Why do we require users to take this Certification Quiz?",
                [
                    "For no specific reason",
                    "To maintain a healthy and friendly community environment",
                ],
            )
            bank.stage(identity, 0, "seed")
            self.assertTrue(
                bank.confirm(identity.key, identity.options_normalized[0])
            )

            workflow._handle_question(english_question_lines(), 720, 1280)
            self.assertEqual(workflow.pending.source, "question_bank")
            self.assertEqual(workflow.pending.answer_index, 0)
            workflow._handle_question(
                english_question_lines(),
                720,
                1280,
                image=synthetic_question_png({0}),
            )

            self.assertEqual(model.calls, 0)
            self.assertEqual(len(device.clicks), 2)
            self.assertEqual(workflow.pending.answer_index, 1)
            self.assertEqual(
                bank.known_wrong(identity),
                {identity.options_normalized[0]},
            )
            workflow._confirm_pending("测试翻页")
            self.assertEqual(bank.lookup(identity).answer_index, 1)

    def test_mismatched_feedback_does_not_mark_pending_answer_wrong(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel(0)
            workflow, device, bank = self._workflow(directory, model)
            workflow._handle_question(english_question_lines(), 720, 1280)
            pending = workflow.pending
            self.assertIsNotNone(pending)

            with self.assertLogs(
                "bilibili.quiz.helper.workflow",
                level="WARNING",
            ) as logs:
                result = workflow._handle_question(
                    english_question_lines(),
                    720,
                    1280,
                    image=synthetic_question_png({1}),
                )

            self.assertEqual(result, 1)
            self.assertEqual(len(device.clicks), 1)
            self.assertIs(workflow.pending, pending)
            self.assertEqual(bank.known_wrong(pending.identity), set())
            output = "\n".join(logs.output)
            self.assertIn("feedback_pending_match=false", output)
            self.assertIn("bank_write=skipped", output)
            self.assertIn("click=skipped", output)

    def test_repeated_old_feedback_does_not_kill_retry_answer(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel(0)
            workflow, device, bank = self._workflow(
                directory,
                model,
                once=False,
            )
            with (
                patch("bilibili.quiz.helper.workflow.wait_page_transition"),
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
            ):
                workflow._handle_question(
                    english_question_lines(),
                    720,
                    1280,
                    image=synthetic_question_png(set()),
                )
                workflow._handle_question(
                    english_question_lines(),
                    720,
                    1280,
                    image=synthetic_question_png({0}),
                )
                retry_pending = workflow.pending
                self.assertIsNotNone(retry_pending)
                self.assertEqual(retry_pending.answer_index, 1)

                with self.assertLogs(
                    "bilibili.quiz.helper.workflow",
                    level="WARNING",
                ) as logs:
                    result = workflow._handle_question(
                        english_question_lines(),
                        720,
                        1280,
                        image=synthetic_question_png({0}),
                    )

            self.assertIsNone(result)
            self.assertEqual(len(device.clicks), 2)
            self.assertIs(workflow.pending, retry_pending)
            self.assertEqual(
                bank.known_wrong(retry_pending.identity),
                {retry_pending.identity.options_normalized[0]},
            )
            self.assertIn(
                "feedback_pending_match=false",
                "\n".join(logs.output),
            )

            workflow._confirm_pending("测试翻页")
            self.assertEqual(bank.lookup(retry_pending.identity).answer_index, 1)

    def test_dry_run_calls_model_but_does_not_click_or_write(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel(0)
            workflow, device, bank = self._workflow(directory, model, True)
            workflow._handle_question(question_lines(), 720, 1280)
            identity = build_question_identity(
                "Python 3.10，发布于哪一年？",
                ["答案A", "答案B"],
            )
            self.assertEqual(model.calls, 1)
            self.assertEqual(device.clicks, [])
            self.assertIsNone(bank.lookup(identity))

    def test_fifth_low_confidence_answer_exits_for_manual_handling(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel(0, confidence=0.05)
            workflow, device, _ = self._workflow(
                directory,
                model,
                once=False,
            )
            with patch("bilibili.quiz.helper.workflow.wait_random_interval"):
                results = [
                    workflow._handle_question(question_lines(), 720, 1280)
                    for _ in range(MAX_LOW_CONFIDENCE_ATTEMPTS)
                ]

            self.assertEqual(
                results,
                [None] * (MAX_LOW_CONFIDENCE_ATTEMPTS - 1) + [1],
            )
            self.assertEqual(model.calls, MAX_LOW_CONFIDENCE_ATTEMPTS)
            self.assertEqual(device.clicks, [])

    def test_fifth_answer_model_failure_exits_instead_of_retrying_forever(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel(0)
            workflow, device, _ = self._workflow(
                directory,
                model,
                once=False,
            )
            with (
                patch.object(
                    model,
                    "choose",
                    side_effect=RuntimeError("provider unavailable"),
                ) as choose,
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
            ):
                results = [
                    workflow._handle_question(question_lines(), 720, 1280)
                    for _ in range(MAX_ANSWER_MODEL_FAILURES)
                ]

            self.assertEqual(
                results,
                [None] * (MAX_ANSWER_MODEL_FAILURES - 1) + [1],
            )
            self.assertEqual(choose.call_count, MAX_ANSWER_MODEL_FAILURES)
            self.assertEqual(device.clicks, [])

    def test_dry_run_navigation_is_read_only(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workflow, device, _ = self._workflow(
                directory,
                FakeAnswerModel(),
                dry_run=True,
                once=False,
            )
            device.screenshots.append(b"current-page")
            with patch(
                "bilibili.quiz.helper.workflow.run_ocr",
                return_value=[line("第1/10题", 50, 80, 200, 110)],
            ):
                workflow.navigate_to_quiz()

            self.assertEqual(workflow.app.actions, [])
            self.assertEqual(device.node_clicks, [])
            self.assertEqual(device.clicks, [])

    def test_answer_click_waits_for_transition_before_only_random_interval(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workflow, _, _ = self._workflow(
                directory,
                FakeAnswerModel(0),
                once=False,
            )
            events: list[tuple[str, object]] = []
            with (
                patch(
                    "bilibili.quiz.helper.workflow.wait_page_transition",
                    side_effect=lambda delay_ms, trigger, count: events.append(
                        ("transition", (delay_ms, trigger, count))
                    ),
                ),
                patch(
                    "bilibili.quiz.helper.workflow.wait_random_interval",
                    side_effect=lambda interval, trigger, count: events.append(
                        ("random", (interval, trigger, count))
                    ),
                ),
            ):
                result = workflow._handle_question(
                    question_lines(),
                    720,
                    1280,
                )

            self.assertIsNone(result)
            self.assertEqual(
                [event[0] for event in events],
                ["transition", "random"],
            )
            self.assertEqual(
                events[0][1],
                (
                    workflow.config.click.page_transition_delay_ms,
                    "答案点击接口成功，等待 Android 页面响应",
                    1,
                ),
            )
            self.assertEqual(
                events[1][1],
                (
                    workflow.config.execution.retry_interval_range,
                    "页面跳转缓冲结束，等待下一轮截图",
                    1,
                ),
            )

    def test_english_wrong_color_retries_next_option_without_model(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel(0)
            workflow, device, _ = self._workflow(
                directory,
                model,
                once=False,
            )
            with (
                patch("bilibili.quiz.helper.workflow.wait_page_transition"),
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
            ):
                workflow._handle_question(
                    english_question_lines(),
                    720,
                    1280,
                    image=synthetic_question_png(set()),
                )
                workflow._handle_question(
                    english_question_lines(),
                    720,
                    1280,
                    image=synthetic_question_png({0}),
                )
            self.assertEqual(model.calls, 1)
            self.assertEqual(len(device.clicks), 2)
            self.assertEqual(workflow.pending.answer_index, 1)

    def test_english_intro_click_and_ocr_confirmed_navigation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workflow, device, _ = self._workflow(
                directory,
                FakeAnswerModel(),
                once=False,
            )
            intro_lines = [
                line("bilibili Certification Quiz", 180, 300, 540, 350),
                line("Start", 300, 600, 420, 650),
            ]
            with (
                patch("bilibili.quiz.helper.workflow.wait_page_transition"),
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
            ):
                self.assertIsNone(
                    workflow._handle_quiz_intro(intro_lines, 720, 1280)
                )
            self.assertEqual(len(device.clicks), 1)

            app = FakeApp()
            workflow.app = app  # type: ignore[assignment]
            device.screenshots.extend([b"startup", b"main", b"profile"])
            with (
                patch("bilibili.quiz.helper.workflow.time.sleep"),
                patch(
                    "bilibili.quiz.helper.workflow.run_ocr",
                    side_effect=[
                        [],
                        [line("Me", 650, 1100, 700, 1140)],
                        [
                            line(
                                "Take the Certification Q... >",
                                50,
                                100,
                                500,
                                150,
                            )
                        ],
                    ],
                ),
            ):
                workflow.navigate_to_quiz()
            self.assertEqual(
                app.actions,
                [
                    ("start", None),
                    ("start_main_activity", None),
                    ("click_text", "Me"),
                ],
            )
            self.assertEqual(device.node_clicks, [(QUIZ_ENTRY, 15000)])

    def test_promotion_success_opens_nickname_dialog(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workflow, device, _ = self._workflow(
                directory,
                FakeAnswerModel(),
                once=False,
            )
            lines = [
                line("晋级大成功", 100, 200, 500, 280),
                line("设置昵称，解锁余下特权", 200, 700, 600, 760),
            ]
            with (
                patch(
                    "bilibili.quiz.helper.workflow.wait_page_transition"
                ),
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
            ):
                result = workflow._handle_promotion_success(
                    lines,
                    720,
                    1280,
                )
            self.assertIsNone(result)
            self.assertEqual(len(device.clicks), 1)

    def test_unlock_with_nickname_opens_dialog_without_promoted_ocr(self) -> None:
        """英文标题漏识别时，正式工作流仍按完整按钮锚点打开昵称弹窗。"""
        with tempfile.TemporaryDirectory() as directory:
            workflow, device, _ = self._workflow(
                directory,
                FakeAnswerModel(),
                once=False,
            )
            lines = [line("Unlock with Nickname", 30, 685, 416, 736)]
            self.assertEqual(page_kind(lines, 928), "promotion_success")
            with (
                patch(
                    "bilibili.quiz.helper.workflow.wait_page_transition"
                ),
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
            ):
                result = workflow._handle_promotion_success(
                    lines,
                    495,
                    928,
                )
            self.assertIsNone(result)
            self.assertEqual(len(device.clicks), 1)

    def test_nickname_generation_failure_is_bounded(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel()
            workflow, device, _ = self._workflow(
                directory,
                model,
                once=False,
            )
            dialog = [
                line("设置昵称", 250, 100, 500, 150),
                line("輸入昵称", 180, 300, 480, 350),
                line("确定", 420, 450, 560, 500),
            ]
            with (
                patch.object(
                    model,
                    "generate_nickname",
                    side_effect=RuntimeError("provider unavailable"),
                ) as generate,
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
            ):
                results = [
                    workflow._handle_nickname_dialog(dialog, 720, 1280)
                    for _ in range(MAX_NICKNAME_GENERATION_FAILURES)
                ]

            self.assertEqual(
                results,
                [None] * (MAX_NICKNAME_GENERATION_FAILURES - 1) + [1],
            )
            self.assertEqual(generate.call_count, MAX_NICKNAME_GENERATION_FAILURES)
            self.assertEqual(device.clicks, [])

    def test_return_to_set_nickname_page_is_submission_failure(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel()
            workflow, device, _ = self._workflow(
                directory,
                model,
                once=False,
            )
            nickname = "光影剧Lens1"
            entered_dialog = [
                line("Set Nickname", 250, 100, 500, 150),
                line(nickname, 180, 330, 480, 380),
                line("Cancel", 180, 450, 300, 500),
                line("Confirm", 420, 450, 560, 500),
            ]
            promotion = [
                line("Promoted", 100, 200, 500, 260),
                line("Welcome to bilibili Membership!", 100, 300, 620, 360),
                line("Unlock with Nickname", 200, 700, 600, 760),
                line("Exit Quiz", 250, 900, 480, 960),
            ]
            workflow.generated_nickname = nickname
            workflow.nickname_entered = True
            device.screenshots.append(b"returned-to-promotion")
            with (
                patch("bilibili.quiz.helper.workflow.wait_page_transition"),
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
                patch(
                    "bilibili.quiz.helper.workflow.png_size",
                    return_value=(720, 1280),
                ),
                patch(
                    "bilibili.quiz.helper.workflow.run_ocr",
                    return_value=promotion,
                ),
            ):
                self.assertIsNone(
                    workflow._handle_nickname_dialog(
                        entered_dialog,
                        720,
                        1280,
                    )
                )

            self.assertEqual(model.nickname_judgement_calls, 0)
            self.assertEqual(workflow.nickname_attempts, 1)
            self.assertIsNone(workflow.generated_nickname)
            self.assertFalse(workflow.nickname_confirm_clicked)
            self.assertEqual(device.input_texts, [])

    def test_nickname_confirm_waits_for_complete_page(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel()
            workflow, device, _ = self._workflow(
                directory,
                model,
                once=False,
            )
            lines = [
                line("设置昵称", 200, 200, 500, 260),
                line("输入昵称", 180, 350, 500, 420),
                line("取消", 180, 500, 300, 560),
                line("确定", 400, 500, 520, 560),
            ]
            with (
                patch(
                    "bilibili.quiz.helper.workflow.wait_page_transition"
                ),
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
                patch(
                    "bilibili.quiz.helper.workflow.png_size",
                    return_value=(720, 1280),
                ),
                patch(
                    "bilibili.quiz.helper.workflow.run_ocr",
                    side_effect=[
                        [
                            line("设置昵称", 200, 120, 500, 180),
                            line("光影剧Lens1", 180, 270, 500, 340),
                            line("取消", 180, 420, 300, 480),
                            line("确定", 400, 420, 520, 480),
                        ],
                        [line("昵称提交成功", 100, 100, 400, 150)],
                    ],
                ),
            ):
                device.screenshots.extend([b"after-input", b"after-submit"])
                result = workflow._handle_nickname_dialog(
                    lines,
                    720,
                    1280,
                )
                waiting = workflow._handle_post_nickname_page(
                    "unknown",
                    [line("昵称提交成功", 100, 100, 400, 150)],
                )
            self.assertIsNone(result)
            self.assertIsNone(waiting)
            self.assertEqual(model.nickname_calls, 1)
            self.assertEqual(device.input_texts, ["光影剧Lens1"])
            self.assertEqual(len(device.clicks), 2)
            self.assertTrue(workflow.nickname_confirm_clicked)

    def test_visible_entered_nickname_recovers_stale_confirm_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel()
            workflow, device, _ = self._workflow(
                directory,
                model,
                once=False,
            )
            entered_dialog = [
                line("Set Nickname", 250, 100, 500, 150),
                line("Set nickname to unlock remaining", 180, 180, 600, 225),
                line("privileges", 300, 235, 460, 275),
                line("光影剧Lens1", 180, 330, 480, 380),
                line("Cancel", 180, 450, 300, 500),
                line("Confirm", 420, 450, 560, 500),
            ]
            complete = [
                line("Promoted", 100, 200, 500, 260),
                line("Welcome to bilibili Membership!", 100, 300, 620, 360),
                line("Exit Quiz", 250, 700, 480, 760),
            ]
            workflow.generated_nickname = "光影剧Lens1"
            workflow.nickname_entered = False
            workflow.nickname_confirm_clicked = True
            workflow.nickname_attempts = 1
            with (
                patch("bilibili.quiz.helper.workflow.wait_page_transition"),
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
                patch(
                    "bilibili.quiz.helper.workflow.png_size",
                    return_value=(720, 1280),
                ),
                patch(
                    "bilibili.quiz.helper.workflow.run_ocr",
                    return_value=complete,
                ),
            ):
                device.screenshots.append(b"after-submit")
                self.assertIsNone(
                    workflow._handle_nickname_dialog(
                        entered_dialog,
                        720,
                        1280,
                    )
                )

            self.assertEqual(len(device.clicks), 1)
            self.assertEqual(device.input_texts, [])
            self.assertEqual(device.replace_texts, [])
            self.assertEqual(workflow.nickname_attempts, 2)
            self.assertTrue(workflow.nickname_confirm_clicked)

    def test_visible_generated_nickname_skips_duplicate_input(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel()
            workflow, device, _ = self._workflow(
                directory,
                model,
                once=False,
            )
            entered_dialog = [
                line("Set Nickname", 250, 100, 500, 150),
                line("Set nickname to unlock remaining", 180, 180, 600, 225),
                line("privileges", 300, 235, 460, 275),
                line("光影剧Lens1", 180, 330, 480, 380),
                line("Cancel", 180, 450, 300, 500),
                line("Confirm", 420, 450, 560, 500),
            ]
            complete = [
                line("Promoted", 100, 200, 500, 260),
                line("Welcome to bilibili Membership!", 100, 300, 620, 360),
                line("Exit Quiz", 250, 700, 480, 760),
            ]
            workflow.generated_nickname = "光影剧Lens1"
            workflow.nickname_entered = False
            with (
                patch("bilibili.quiz.helper.workflow.wait_page_transition"),
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
                patch(
                    "bilibili.quiz.helper.workflow.png_size",
                    return_value=(720, 1280),
                ),
                patch(
                    "bilibili.quiz.helper.workflow.run_ocr",
                    return_value=complete,
                ),
            ):
                device.screenshots.append(b"after-submit")
                self.assertIsNone(
                    workflow._handle_nickname_dialog(
                        entered_dialog,
                        720,
                        1280,
                    )
                )

            self.assertEqual(len(device.clicks), 1)
            self.assertEqual(device.input_texts, [])
            self.assertEqual(device.replace_texts, [])
            self.assertTrue(workflow.nickname_confirm_clicked)

    def test_second_ineffective_nickname_confirm_exits(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel()
            workflow, device, _ = self._workflow(
                directory,
                model,
                once=False,
            )
            entered_dialog = [
                line("Set Nickname", 250, 100, 500, 150),
                line("Set nickname to unlock remaining", 180, 180, 600, 225),
                line("privileges", 300, 235, 460, 275),
                line("光影剧Len123456", 180, 330, 480, 380),
                line("Cancel", 180, 450, 300, 500),
                line("Confirm", 420, 450, 560, 500),
            ]
            workflow.generated_nickname = "光影剧Len123456"
            workflow.nickname_entered = True
            with (
                patch("bilibili.quiz.helper.workflow.wait_page_transition"),
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
                patch(
                    "bilibili.quiz.helper.workflow.png_size",
                    return_value=(720, 1280),
                ),
                patch(
                    "bilibili.quiz.helper.workflow.run_ocr",
                    return_value=entered_dialog,
                ),
            ):
                device.screenshots.extend([b"submit-1", b"submit-2"])
                self.assertIsNone(
                    workflow._handle_nickname_dialog(
                        entered_dialog,
                        720,
                        1280,
                    )
                )
                self.assertEqual(
                    workflow._handle_nickname_dialog(
                        entered_dialog,
                        720,
                        1280,
                    ),
                    1,
                )

            self.assertEqual(
                workflow.nickname_confirm_attempt_count,
                MAX_NICKNAME_CONFIRM_ATTEMPTS,
            )
            self.assertEqual(len(device.clicks), MAX_NICKNAME_CONFIRM_ATTEMPTS)
            self.assertEqual(device.input_texts, [])
            self.assertEqual(device.replace_texts, [])

    def test_second_nickname_confirm_api_failure_exits(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workflow, device, _ = self._workflow(
                directory,
                FakeAnswerModel(),
                once=False,
            )
            nickname = "光影剧Len123456"
            entered_dialog = [
                line("Set Nickname", 250, 100, 500, 150),
                line(nickname, 180, 330, 480, 380),
                line("Cancel", 180, 450, 300, 500),
                line("Confirm", 420, 450, 560, 500),
            ]
            workflow.generated_nickname = nickname
            workflow.nickname_entered = True
            with (
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
                patch.object(
                    device,
                    "click",
                    side_effect=RuntimeError("click failed"),
                ) as click_mock,
            ):
                self.assertIsNone(
                    workflow._handle_nickname_dialog(
                        entered_dialog,
                        720,
                        1280,
                    )
                )
                self.assertEqual(
                    workflow._handle_nickname_dialog(
                        entered_dialog,
                        720,
                        1280,
                    ),
                    1,
                )

            self.assertEqual(click_mock.call_count, MAX_NICKNAME_CONFIRM_ATTEMPTS)
            self.assertEqual(
                workflow.nickname_confirm_attempt_count,
                MAX_NICKNAME_CONFIRM_ATTEMPTS,
            )

    def test_remaining_dialog_without_nickname_replaces_before_second_confirm(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workflow, device, _ = self._workflow(
                directory,
                FakeAnswerModel(),
                once=False,
            )
            nickname = "光影剧Len123456"
            entered_dialog = [
                line("Set Nickname", 250, 100, 500, 150),
                line(nickname, 180, 330, 480, 380),
                line("Cancel", 180, 450, 300, 500),
                line("Confirm", 420, 450, 560, 500),
            ]
            blank_dialog = [
                line("Set Nickname", 250, 100, 500, 150),
                line("Set nickname to unlock remaining", 180, 180, 600, 225),
                line("privileges", 300, 235, 460, 275),
                line("Cancel", 180, 450, 300, 500),
                line("Confirm", 420, 450, 560, 500),
            ]
            workflow.generated_nickname = nickname
            workflow.nickname_entered = True
            workflow.nickname_input_attempted = True
            with (
                patch("bilibili.quiz.helper.workflow.wait_page_transition"),
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
                patch(
                    "bilibili.quiz.helper.workflow.png_size",
                    return_value=(720, 1280),
                ),
                patch(
                    "bilibili.quiz.helper.workflow.run_ocr",
                    side_effect=[blank_dialog, entered_dialog, blank_dialog],
                ),
            ):
                device.screenshots.extend(
                    [b"submit-1", b"after-replace", b"submit-2"]
                )
                self.assertIsNone(
                    workflow._handle_nickname_dialog(
                        entered_dialog,
                        720,
                        1280,
                    )
                )
                self.assertEqual(
                    workflow._handle_nickname_dialog(
                        blank_dialog,
                        720,
                        1280,
                    ),
                    1,
                )

            self.assertEqual(device.input_texts, [])
            self.assertEqual(device.replace_texts, [nickname])
            self.assertEqual(workflow.nickname_confirm_attempt_count, 2)

    def test_duplicate_nickname_text_is_replaced_before_confirm(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel()
            workflow, device, _ = self._workflow(
                directory,
                model,
                once=False,
            )
            nickname = "光影剧Len123456"
            duplicate_dialog = [
                line("Set Nickname", 250, 100, 500, 150),
                line(f"{nickname}{nickname}", 180, 330, 620, 380),
                line("Cancel", 180, 450, 300, 500),
                line("Confirm", 420, 450, 560, 500),
            ]
            entered_dialog = [
                line("Set Nickname", 250, 100, 500, 150),
                line(nickname, 180, 330, 480, 380),
                line("Cancel", 180, 450, 300, 500),
                line("Confirm", 420, 450, 560, 500),
            ]
            complete = [
                line("Promoted", 100, 200, 500, 260),
                line("Welcome to bilibili Membership!", 100, 300, 620, 360),
                line("Exit Quiz", 250, 700, 480, 760),
            ]
            workflow.generated_nickname = nickname
            workflow.nickname_entered = False
            workflow.nickname_input_attempted = True
            with (
                patch("bilibili.quiz.helper.workflow.wait_page_transition"),
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
                patch(
                    "bilibili.quiz.helper.workflow.png_size",
                    return_value=(720, 1280),
                ),
                patch(
                    "bilibili.quiz.helper.workflow.run_ocr",
                    side_effect=[entered_dialog, complete],
                ),
            ):
                device.screenshots.extend([b"after-replace", b"after-submit"])
                self.assertIsNone(
                    workflow._handle_nickname_dialog(
                        duplicate_dialog,
                        720,
                        1280,
                    )
                )

            self.assertEqual(device.input_texts, [])
            self.assertEqual(device.replace_texts, [nickname])
            self.assertEqual(len(device.clicks), 2)
            self.assertTrue(workflow.nickname_confirm_clicked)

    def test_english_nickname_uses_derived_anchor_and_complete_page(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel()
            workflow, device, _ = self._workflow(
                directory,
                model,
                once=False,
            )
            blank_dialog = [
                line("Set Nickname", 250, 200, 500, 250),
                line("Set nickname to unlock remaining", 180, 300, 600, 345),
                line("privileges", 300, 355, 460, 395),
                line("Cancel", 180, 580, 300, 630),
                line("Confirm", 420, 580, 560, 630),
            ]
            entered_dialog = [
                line("Set Nickname", 250, 100, 500, 150),
                line("Set nickname to unlock remaining", 180, 180, 600, 225),
                line("privileges", 300, 235, 460, 275),
                line("光影剧Lens1", 180, 330, 480, 380),
                line("Cancel", 180, 450, 300, 500),
                line("Confirm", 420, 450, 560, 500),
            ]
            complete = [
                line("Promoted", 100, 200, 500, 260),
                line("Welcome to bilibili Membership!", 100, 300, 620, 360),
                line("Exit Quiz", 250, 700, 480, 760),
            ]
            with (
                patch("bilibili.quiz.helper.workflow.wait_page_transition"),
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
                patch(
                    "bilibili.quiz.helper.workflow.png_size",
                    return_value=(720, 1280),
                ),
                patch(
                    "bilibili.quiz.helper.workflow.run_ocr",
                    side_effect=[entered_dialog, complete],
                ),
            ):
                device.screenshots.extend([b"after-input", b"after-submit"])
                self.assertIsNone(
                    workflow._handle_nickname_dialog(blank_dialog, 720, 1280)
                )
            self.assertEqual(device.input_texts, ["光影剧Lens1"])
            self.assertTrue(workflow.nickname_confirm_clicked)
            self.assertEqual(model.nickname_judgement_calls, 0)

    def test_nickname_error_retries_with_suggestion_and_replaces_text(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel()
            model.nickname_judgements = [
                NicknameJudgement(True, "昵称重复", "更换英文部分"),
                NicknameJudgement(False, "未发现错误", ""),
            ]
            workflow, device, _ = self._workflow(directory, model, once=False)
            dialog_lines = [
                line("设置昵称", 200, 200, 500, 260),
                line("输入昵称", 180, 350, 500, 420),
                line("确定", 400, 500, 520, 560),
            ]
            actual_lines = [
                line("设置昵称", 200, 120, 500, 180),
                line("光影剧Lens1", 180, 270, 500, 340),
                line("确定", 400, 420, 520, 480),
            ]
            replaced_lines = [
                line("设置昵称", 200, 120, 500, 180),
                line("光影剧Lens2", 180, 270, 500, 340),
                line("确定", 400, 420, 520, 480),
            ]
            with (
                patch("bilibili.quiz.helper.workflow.wait_page_transition"),
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
                patch(
                    "bilibili.quiz.helper.workflow.png_size",
                    return_value=(720, 1280),
                ),
                patch(
                    "bilibili.quiz.helper.workflow.run_ocr",
                    side_effect=[
                        actual_lines,
                        [line("昵称重复", 100, 100, 400, 150)],
                        replaced_lines,
                        [line("提交成功", 100, 100, 400, 150)],
                    ],
                ),
            ):
                device.screenshots.extend(
                    [b"input-1", b"submit-1", b"input-2", b"submit-2"]
                )
                self.assertIsNone(workflow._handle_nickname_dialog(dialog_lines, 720, 1280))
                self.assertIsNone(workflow._handle_nickname_dialog(actual_lines, 720, 1280))

            self.assertEqual(model.nickname_calls, 2)
            self.assertEqual(model.nickname_feedbacks, ["", "更换英文部分"])
            self.assertEqual(device.input_texts, ["光影剧Lens1"])
            self.assertEqual(device.replace_texts, ["光影剧Lens2"])
            self.assertTrue(workflow.nickname_confirm_clicked)

    def test_nickname_third_failed_submission_exits(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = FakeAnswerModel()
            model.nickname_judgements = [
                NicknameJudgement(True, "昵称重复", "换一个"),
                NicknameJudgement(True, "昵称重复", "再换一个"),
                NicknameJudgement(True, "昵称重复", "停止重试"),
            ]
            workflow, device, _ = self._workflow(directory, model, once=False)
            dialog_lines = [
                line("设置昵称", 200, 200, 500, 260),
                line("输入昵称", 180, 350, 500, 420),
                line("确定", 400, 500, 520, 560),
            ]
            actual_lines = [
                line("设置昵称", 200, 120, 500, 180),
                line("当前昵称", 180, 270, 500, 340),
                line("确定", 400, 420, 520, 480),
            ]
            entered_attempts = [
                [
                    line("设置昵称", 200, 120, 500, 180),
                    line(f"光影剧Lens{index}", 180, 270, 500, 340),
                    line("确定", 400, 420, 520, 480),
                ]
                for index in range(1, 4)
            ]
            with (
                patch("bilibili.quiz.helper.workflow.wait_page_transition"),
                patch("bilibili.quiz.helper.workflow.wait_random_interval"),
                patch(
                    "bilibili.quiz.helper.workflow.png_size",
                    return_value=(720, 1280),
                ),
                patch(
                    "bilibili.quiz.helper.workflow.run_ocr",
                    side_effect=[
                        entered_attempts[0],
                        [line("昵称重复", 100, 100, 400, 150)],
                        entered_attempts[1],
                        [line("昵称重复", 100, 100, 400, 150)],
                        entered_attempts[2],
                        [line("昵称重复", 100, 100, 400, 150)],
                    ],
                ),
            ):
                device.screenshots.extend(
                    [b"input-1", b"submit-1", b"input-2", b"submit-2", b"input-3", b"submit-3"]
                )
                self.assertIsNone(workflow._handle_nickname_dialog(dialog_lines, 720, 1280))
                self.assertIsNone(workflow._handle_nickname_dialog(actual_lines, 720, 1280))
                self.assertEqual(
                    workflow._handle_nickname_dialog(actual_lines, 720, 1280),
                    1,
                )
            self.assertEqual(workflow.nickname_attempts, 3)

    def test_quiz_complete_clicks_exit_then_ends_process(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workflow, device, _ = self._workflow(
                directory,
                FakeAnswerModel(),
                once=False,
            )
            result = workflow._handle_quiz_complete(
                [
                    line("晋级大成功", 100, 200, 500, 280),
                    line(
                        "恭喜你成为哔哩哔哩正式用户",
                        100,
                        300,
                        600,
                        360,
                    ),
                    line("退出答题", 200, 700, 500, 760),
                ],
                720,
                1280,
            )
            self.assertEqual(result, 0)
            self.assertEqual(len(device.clicks), 1)


class ImageAndLoggingTest(unittest.TestCase):
    """验证 Base64、随机点和 stdout 日志。"""

    def test_page_transition_delay_converts_milliseconds_to_seconds(
        self,
    ) -> None:
        with patch("bilibili.quiz.helper.timing.time.sleep") as sleep:
            waited = wait_page_transition(500, "测试点击", 1)
        self.assertEqual(waited, 0.5)
        sleep.assert_called_once_with(0.5)

    def test_png_data_url_and_random_click(self) -> None:
        from PIL import Image

        output = io.BytesIO()
        Image.new("RGB", (10, 20), "white").save(output, format="PNG")
        png = output.getvalue()
        url = png_data_url(png)
        self.assertTrue(url.startswith("data:image/png;base64,"))
        self.assertEqual(base64.b64decode(url.split(",", 1)[1]), png)
        random.seed(7)
        point = random_pixel_click((10, 20, 100, 120), (55, 70), 10, 200, 200)
        self.assertTrue(10 < point[0] < 100)
        self.assertTrue(20 < point[1] < 120)

    def test_info_and_debug_logs_use_stdout(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            configure_logging("DEBUG")
            logging.info("info-marker")
            logging.debug("debug-marker")
        self.assertIn("info-marker", stdout.getvalue())
        self.assertIn("debug-marker", stdout.getvalue())
        self.assertEqual(stderr.getvalue(), "")


class ResourceHookTest(unittest.TestCase):
    """验证题库资源由场景 Hook 完成查看、快照导出和导入。"""

    def test_question_bank_view_export_and_import(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_path = root / "source.sqlite3"
            exported_path = root / "exported.sqlite3"
            imported_path = root / "imported.sqlite3"
            identity = build_question_identity("资源题？", ["错误", "正确"])
            bank = QuestionBank(source_path)
            bank.stage(identity, 1, "answer_model")
            self.assertTrue(
                bank.confirm(identity.key, identity.options_normalized[1])
            )

            viewed = view_question_bank(source_path, 1, 20)
            self.assertEqual(viewed["total"], 1)
            self.assertEqual(viewed["rows"][0]["question_raw"], "资源题？")

            export_question_bank(source_path, exported_path)
            import_question_bank(exported_path, imported_path)
            imported = QuestionBank(imported_path).lookup(identity)
            self.assertIsNotNone(imported)
            self.assertEqual(imported.answer_index, 1)


if __name__ == "__main__":
    unittest.main()
