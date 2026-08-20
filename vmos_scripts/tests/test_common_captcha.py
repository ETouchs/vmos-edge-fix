"""覆盖统一验证码服务和中英文语义文案契约。"""

from __future__ import annotations

import io
import unittest
from unittest.mock import patch

from common_helper import (
    CaptchaSolver,
    CaptchaType,
    SliderCaptchaResult,
    matches_captcha_text,
    normalize_captcha_text,
    render_captcha_annotation,
)
from common_helper.captcha.slider import SliderCaptchaLayout


class CaptchaTextTest(unittest.TestCase):
    """验证验证码锚点文案不再绑定单一语言。"""

    def test_chinese_and_english_aliases(self) -> None:
        self.assertTrue(matches_captcha_text("请在下图依次点击：", "click_prompt"))
        self.assertTrue(matches_captcha_text("Select in this order:", "click_prompt"))
        self.assertTrue(matches_captcha_text("确认", "confirm"))
        self.assertTrue(matches_captcha_text(" OK ", "confirm"))
        self.assertTrue(matches_captcha_text("拖动滑块完成拼图", "slider_prompt"))
        self.assertTrue(
            matches_captcha_text("Slide to complete the puzzle", "slider_prompt")
        )
        self.assertTrue(matches_captcha_text("Please try again", "failure"))
        self.assertTrue(matches_captcha_text("验证失败，请再试一次", "failure"))

    def test_normalization_ignores_case_spaces_and_punctuation(self) -> None:
        self.assertEqual(
            normalize_captcha_text(" Select-in THIS order: "),
            "selectinthisorder",
        )


class CaptchaSolverTest(unittest.TestCase):
    """验证公共服务按类型分派并输出滑动距离。"""

    def test_slider_result_contract(self) -> None:
        layout = SliderCaptchaLayout(
            modal_bbox=(10, 10, 500, 500),
            image_bbox=(20, 20, 480, 300),
            piece_bbox=(40, 100, 100, 160),
            target_bbox=(240, 100, 300, 160),
            slider_start=(70, 350),
            slider_end=(270, 350),
            refresh_point=(100, 430),
            confidence=0.9,
        )
        solver = CaptchaSolver()
        with patch.object(solver.slider_detector, "detect", return_value=layout):
            result = solver.solve(b"png", CaptchaType.SLIDER)
        self.assertIsInstance(result, SliderCaptchaResult)
        self.assertEqual(result.distance, 200)
        self.assertEqual(result.start, (70, 350))
        self.assertEqual(result.end, (270, 350))

        from PIL import Image

        source = io.BytesIO()
        Image.new("RGB", (600, 600), "gray").save(source, format="PNG")
        annotated = render_captcha_annotation(source.getvalue(), result)
        self.assertTrue(annotated.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(len(annotated), len(source.getvalue()))

    def test_click_requires_model_and_unknown_type_is_rejected(self) -> None:
        solver = CaptchaSolver()
        with self.assertRaisesRegex(RuntimeError, "未配置视觉模型"):
            solver.solve(b"png", CaptchaType.CLICK)
        with self.assertRaisesRegex(RuntimeError, "不支持的验证码类型"):
            solver.solve(b"png", "rotate")  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
