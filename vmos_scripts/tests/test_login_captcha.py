"""覆盖 B 站登录滑块验证码的本地识别与配置契约。"""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bilibili.login.helper import SliderCaptchaDetector, load_config
from vmos_helper import ControlApiClient
from vmos_helper.control_api import SCREENSHOT_STORAGE_ENV


ROOT = Path(__file__).resolve().parents[1]


class LoginCaptchaTest(unittest.TestCase):
    """验证登录场景配置和可重复的本地滑块定位。"""

    def test_config_template_is_valid_and_safe_by_default(self) -> None:
        config = load_config(ROOT / "bilibili/login/config.template.yaml")
        self.assertTrue(config.execution.dry_run)
        self.assertGreater(config.captcha.min_confidence, 0)
        self.assertGreater(config.swipe.duration_ms, 0)

    def test_synthetic_slider_captcha_locates_offset_and_controls(self) -> None:
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("缺少 OpenCV/numpy")

        screen = np.full((2400, 1080, 3), (105, 105, 105), dtype=np.uint8)
        modal_left, modal_top, modal_width, modal_height = 151, 835, 778, 797
        cv2.rectangle(
            screen,
            (modal_left, modal_top),
            (modal_left + modal_width - 1, modal_top + modal_height - 1),
            (255, 255, 255),
            -1,
        )
        image_left = modal_left + round(modal_width * 0.032)
        image_top = modal_top + round(modal_width * 0.032)
        image_width = modal_width - round(modal_width * 0.032) * 2
        image_height = round(modal_width * 0.573)
        yy, xx = np.mgrid[0:image_height, 0:image_width]
        captcha = np.empty((image_height, image_width, 3), dtype=np.uint8)
        # 保持背景为蓝紫色，避免合成纹理本身落入黄色描边阈值。
        captcha[:, :, 0] = (xx * 3 + yy * 2) % 100 + 140
        captcha[:, :, 1] = (xx * 2 + yy * 5) % 60 + 30
        captcha[:, :, 2] = (xx * 5 + yy * 3) % 80 + 50

        piece = (17, 170, 130, 120)
        target = (390, 170, 130, 120)
        px, py, pw, ph = piece
        tx, ty, tw, th = target
        copied = captcha[ty : ty + th, tx : tx + tw].copy()
        captcha[py : py + ph, px : px + pw] = copied
        captcha[ty : ty + th, tx : tx + tw] = (
            captcha[ty : ty + th, tx : tx + tw].astype(np.float32) * 0.55
        ).astype(np.uint8)
        cv2.rectangle(
            captcha,
            (px, py),
            (px + pw - 1, py + ph - 1),
            (40, 245, 255),
            6,
        )
        screen[
            image_top : image_top + image_height,
            image_left : image_left + image_width,
        ] = captcha

        image_bottom = image_top + image_height
        for bar_x in (229, 249, 269):
            cv2.rectangle(
                screen,
                (bar_x, image_bottom + 73),
                (bar_x + 7, image_bottom + 117),
                (240, 120, 20),
                -1,
            )
        cv2.ellipse(
            screen,
            (304, modal_top + modal_height - 65),
            (30, 27),
            0,
            35,
            310,
            (110, 110, 110),
            7,
        )
        cv2.line(
            screen,
            (324, modal_top + modal_height - 92),
            (334, modal_top + modal_height - 79),
            (110, 110, 110),
            7,
        )
        ok, encoded = cv2.imencode(".png", screen)
        self.assertTrue(ok)

        layout = SliderCaptchaDetector().detect(encoded.tobytes())
        self.assertGreater(layout.confidence, 0.9)
        self.assertAlmostEqual(layout.horizontal_offset, tx - px, delta=3)
        self.assertEqual(
            layout.slider_end[0] - layout.slider_start[0],
            layout.horizontal_offset,
        )
        self.assertGreater(layout.refresh_point[0], layout.slider_start[0])

    def test_control_api_swipe_uses_documented_payload(self) -> None:
        client = ControlApiClient("http://127.0.0.1/device")
        with patch.object(client, "post") as post:
            client.swipe(10, 20, 210, 20, 800)
        post.assert_called_once_with(
            "/input/swipe",
            {
                "start_x": 10,
                "start_y": 20,
                "end_x": 210,
                "end_y": 20,
                "duration": 800,
            },
        )

    def test_control_api_screenshot_retention_writes_incremental_jpeg(self) -> None:
        from PIL import Image

        output = io.BytesIO()
        Image.new("RGBA", (10, 20), (255, 255, 255, 128)).save(output, format="PNG")
        png = output.getvalue()
        with tempfile.TemporaryDirectory() as directory, patch.dict(
            os.environ,
            {SCREENSHOT_STORAGE_ENV: directory},
        ):
            client = ControlApiClient("http://127.0.0.1/device")
            with patch.object(client, "_request", return_value=png):
                self.assertEqual(client.screenshot_png(), png)
                self.assertEqual(client.screenshot_png(), png)

            files = sorted(Path(directory).glob("*.jpg"))
            self.assertEqual([file.name for file in files], ["第1次截图.jpg", "第2次截图.jpg"])
            with Image.open(files[0]) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertEqual(image.size, (10, 20))

    def test_control_api_screenshot_save_failure_does_not_raise(self) -> None:
        from PIL import Image

        output = io.BytesIO()
        Image.new("RGB", (2, 2), "white").save(output, format="PNG")
        with tempfile.TemporaryDirectory() as directory:
            invalid_path = Path(directory) / "not-a-directory"
            invalid_path.write_text("file", encoding="utf-8")
            with patch.dict(os.environ, {SCREENSHOT_STORAGE_ENV: str(invalid_path)}):
                client = ControlApiClient("http://127.0.0.1/device")
                with patch.object(client, "_request", return_value=output.getvalue()):
                    self.assertEqual(client.screenshot_png(), output.getvalue())


if __name__ == "__main__":
    unittest.main()
