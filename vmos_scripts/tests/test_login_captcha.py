"""覆盖 B 站登录滑块验证码的本地识别与配置契约。"""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

from bilibili.login.helper import (
    ActivationLease,
    CancellationDecision,
    GrizzlySmsClient,
    SliderCaptchaDetector,
    SmsActivation,
    load_config,
    load_runtime_parameters,
    parse_national_phone_number,
)
from bilibili.login.helper.runtime import RUNTIME_PARAMETERS_ENV
from bilibili.login.main import parse_arguments as parse_login_arguments
from vmos_helper import ControlApiClient
from vmos_helper.control_api import SCREENSHOT_STORAGE_ENV


ROOT = Path(__file__).resolve().parents[1]


class LoginCaptchaTest(unittest.TestCase):
    """验证登录场景配置和可重复的本地滑块定位。"""

    def test_config_template_is_valid_and_safe_by_default(self) -> None:
        config = load_config(ROOT / "bilibili/login/config.template.yaml")
        self.assertTrue(config.execution.dry_run)
        self.assertGreater(config.captcha.min_confidence, 0)
        self.assertGreater(config.captcha.swipe_duration_ms, 0)
        self.assertEqual(config.navigation.birthday_year_range, (1989, 1998))
        self.assertEqual(config.sms.max_price, 1)
        self.assertEqual(config.sms.poll_interval, 1)
        self.assertEqual(config.sms.round_timeout, 60)
        self.assertEqual(config.sms.verification_round_limit, 5)
        self.assertEqual(config.sms.number_retry_limit, 1)

    def test_config_rejects_nonfinite_waits_and_unbounded_retry_counts(self) -> None:
        template = (ROOT / "bilibili/login/config.template.yaml").read_text(
            encoding="utf-8"
        )
        cases = (
            ("round_timeout: 60", "round_timeout: .inf"),
            ("round_timeout: 60", "round_timeout: 59"),
            ("round_timeout: 60", "round_timeout: 601"),
            ("verification_round_limit: 5", "verification_round_limit: 6"),
            ("number_retry_limit: 1", "number_retry_limit: 4"),
            ("max_attempts: 5", "max_attempts: 21"),
            ("country_scroll_limit: 200", "country_scroll_limit: 501"),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.yaml"
            for original, replacement in cases:
                with self.subTest(replacement=replacement):
                    path.write_text(
                        template.replace(original, replacement),
                        encoding="utf-8",
                    )
                    with self.assertRaises(RuntimeError):
                        load_config(path)

    def test_login_runtime_timeout_rejects_nan(self) -> None:
        with self.assertRaises(SystemExit):
            parse_login_arguments(
                [
                    "--device-id",
                    "DEVICE-A",
                    "--device-host",
                    "192.0.2.10",
                    "--request-timeout",
                    "nan",
                ]
            )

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

    def test_control_api_get_top_activity_uses_documented_get_contract(self) -> None:
        client = ControlApiClient("http://127.0.0.1/device")
        payload = {
            "code": 200,
            "data": {
                "package_name": "tv.danmaku.bili",
                "class_name": "tv.danmaku.bili.MainActivityV2",
            },
            "msg": "OK",
            "request_id": "activity-1",
        }
        with patch.object(
            client,
            "_request",
            return_value=json.dumps(payload).encode("utf-8"),
        ) as request:
            self.assertEqual(
                client.get_top_activity(),
                ("tv.danmaku.bili", "tv.danmaku.bili.MainActivityV2"),
            )

        http_request = request.call_args.args[0]
        self.assertEqual(http_request.get_method(), "GET")
        self.assertTrue(http_request.full_url.endswith("/activity/top_activity"))

    def test_control_api_get_top_activity_rejects_missing_class_name(self) -> None:
        client = ControlApiClient("http://127.0.0.1/device")
        with patch.object(
            client,
            "get",
            return_value={
                "code": 200,
                "data": {"package_name": "tv.danmaku.bili"},
            },
        ):
            with self.assertRaisesRegex(RuntimeError, "class_name"):
                client.get_top_activity()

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

            artifact = client.save_screenshot_artifact("点选验证码标注", png)
            self.assertIsNotNone(artifact)
            self.assertEqual(
                Path(str(artifact)).name,
                "第2次截图-点选验证码标注.png",
            )
            self.assertEqual(Path(str(artifact)).read_bytes(), png)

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

    def test_control_api_node_action_accepts_both_success_fields(self) -> None:
        client = ControlApiClient("http://127.0.0.1/device")
        for field in ("action_performed", "action_success"):
            with self.subTest(field=field), patch.object(
                client,
                "post",
                return_value={
                    "code": 200,
                    "request_id": "request-1",
                    "data": {"nodes": [{}], field: True},
                },
            ):
                self.assertTrue(client.click_node({"resource_id": "example:id/button"}))

    def test_control_api_node_not_found_allows_search_and_scroll_to_continue(self) -> None:
        client = ControlApiClient("http://127.0.0.1/device")
        body = b'{"request_id":"request-1","code":404,"msg":"Node not found"}'

        def not_found() -> urllib.error.HTTPError:
            return urllib.error.HTTPError(
                "http://127.0.0.1/device/accessibility/node",
                404,
                "Not Found",
                None,
                io.BytesIO(body),
            )

        with patch.object(
            client._opener,  # noqa: SLF001 - 验证 HTTP 404 到节点语义的边界转换
            "open",
            side_effect=[not_found() for _ in range(5)],
        ):
            self.assertEqual(client.query_nodes({"text": "Thailand"}), [])
            self.assertFalse(client.click_node({"text": "Thailand"}))
            with self.assertRaisesRegex(RuntimeError, "未找到“Thailand”"):
                client.click_text("Thailand", 1000)

    def test_control_api_does_not_swallow_other_http_404_errors(self) -> None:
        client = ControlApiClient("http://127.0.0.1/device")
        error = urllib.error.HTTPError(
            "http://127.0.0.1/device/accessibility/node",
            404,
            "Not Found",
            None,
            io.BytesIO(b'{"code":404,"msg":"Route not found"}'),
        )
        with patch.object(client._opener, "open", side_effect=error):  # noqa: SLF001
            with self.assertRaisesRegex(RuntimeError, "Route not found"):
                client.click_node({"text": "Thailand"})

    def test_runtime_parameters_are_strict(self) -> None:
        with patch.dict(
            os.environ,
            {
                RUNTIME_PARAMETERS_ENV: json.dumps(
                    {"schemaVersion": 1, "countryCode": "52"}
                )
            },
        ):
            self.assertEqual(load_runtime_parameters().country_code, "52")
        with patch.dict(
            os.environ,
            {RUNTIME_PARAMETERS_ENV: '{"schemaVersion":1,"countryCode":"52","apiKey":"x"}'},
        ):
            with self.assertRaisesRegex(RuntimeError, "字段无效"):
                load_runtime_parameters()


class GrizzlySmsClientTest(unittest.TestCase):
    """覆盖 Grizzly 文本/JSON 协议和激活资源清理。"""

    def setUp(self) -> None:
        self.client = GrizzlySmsClient("test-key", 5)

    def test_international_phone_number_uses_page_calling_code(self) -> None:
        cases = (
            ("18036181752", "+1", "1", "8036181752"),
            ("+66645059661", "+66", "66", "645059661"),
            ("447537184920", "+44", "44", "7537184920"),
        )
        for raw, page_text, calling_code, national_number in cases:
            with self.subTest(raw=raw):
                parsed = parse_national_phone_number(raw, page_text)
                self.assertEqual(parsed.calling_code, calling_code)
                self.assertEqual(parsed.national_number, national_number)

    def test_invalid_international_phone_number_is_rejected(self) -> None:
        cases = (
            ("not-a-phone", "+1"),
            ("18036181752", "1"),
            ("18036181752", "+66"),
            ("1", "+1"),
        )
        for raw, page_text in cases:
            with self.subTest(raw=raw, page_text=page_text):
                with self.assertRaises(RuntimeError):
                    parse_national_phone_number(raw, page_text)

    def test_parses_balance_countries_number_and_status(self) -> None:
        countries = json.dumps(
            [
                {"id": 52, "eng": "Thailand", "chn": "泰国"},
                {"id": 47, "eng": "Yemen", "chn": "也门"},
            ]
        )
        with patch.object(
            self.client,
            "_request",
            side_effect=[
                "ACCESS_BALANCE:12.50",
                countries,
                "ACCESS_NUMBER:12345:66812345678",
                "STATUS_OK:987654",
            ],
        ):
            self.assertEqual(self.client.get_balance(), "12.50")
            result = self.client.get_countries()
            thailand = next(country for country in result if country.code == "52")
            self.assertEqual(thailand.name, "泰国")
            self.assertIn("Thailand", thailand.aliases)
            activation = self.client.get_number("52", 1)
            self.assertEqual(activation.activation_id, "12345")
            self.assertEqual(activation.phone_number, "66812345678")
            self.assertEqual(self.client.get_status("12345"), "STATUS_OK:987654")

    def test_https_request_uses_explicit_certifi_ssl_context(self) -> None:
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b"STATUS_WAIT_CODE"
        with patch(
            "bilibili.login.helper.sms.urllib.request.urlopen",
            return_value=response,
        ) as urlopen:
            self.assertEqual(
                self.client.get_status("activation-1"),
                "STATUS_WAIT_CODE",
            )
        self.assertIs(urlopen.call_args.kwargs["context"], self.client.ssl_context)
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 5)

    def test_status_request_can_shorten_timeout_to_round_time_remaining(self) -> None:
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b"STATUS_WAIT_CODE"
        with patch(
            "bilibili.login.helper.sms.urllib.request.urlopen",
            return_value=response,
        ) as urlopen:
            self.assertEqual(
                self.client.get_status("activation-1", timeout=2.5),
                "STATUS_WAIT_CODE",
            )
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 2.5)

    def test_get_number_sends_atomic_server_price_limit(self) -> None:
        with patch.object(
            self.client,
            "_request",
            return_value="ACCESS_NUMBER:12345:66812345678",
        ) as request:
            self.client.get_number("52", 1.25)
        request.assert_called_once_with(
            "getNumber",
            service="zs",
            country="52",
            maxPrice="1.25",
        )

    def test_set_status_requires_response_for_the_requested_transition(self) -> None:
        cases = (
            (-1, "ACCESS_CANCEL"),
            (1, "ACCESS_READY"),
            (3, "ACCESS_RETRY_GET"),
            (6, "ACCESS_ACTIVATION"),
            (8, "ACCESS_CANCEL"),
        )
        for status, response in cases:
            with self.subTest(status=status):
                with patch.object(self.client, "_request", return_value=response):
                    self.assertEqual(
                        self.client.set_status("activation-1", status),
                        response,
                    )
        with (
            patch.object(self.client, "_request", return_value="ACCESS_READY"),
            self.assertRaisesRegex(RuntimeError, "expected=ACCESS_CANCEL"),
        ):
            self.client.set_status("activation-1", 8)
        with (
            patch.object(self.client, "_request", return_value="access_cancel"),
            self.assertRaisesRegex(RuntimeError, "expected=ACCESS_CANCEL"),
        ):
            self.client.set_status("activation-1", 8)

    def test_activation_lease_finishes_or_cancels_exactly_once(self) -> None:
        activation = SmsActivation("12345", "66812345678")
        with patch.object(self.client, "set_status", return_value="ACCESS_ACTIVATION") as status:
            with ActivationLease(self.client, activation) as lease:
                lease.ready()
                lease.retry()
                lease.finish()
            self.assertEqual(
                [call.args[1] for call in status.call_args_list],
                [1, 3, 6],
            )

        with (
            patch.object(self.client, "set_status", return_value="ACCESS_CANCEL") as status,
            self.assertLogs("bilibili.login.helper.sms", level="WARNING") as logs,
        ):
            with self.assertRaisesRegex(RuntimeError, "workflow failed"):
                with ActivationLease(self.client, activation):
                    raise RuntimeError("workflow failed")
            self.assertEqual(
                [call.args[1] for call in status.call_args_list],
                [-1, 8],
            )
        output = "\n".join(logs.output)
        self.assertIn("action=cancel_both", output)
        self.assertIn("RuntimeError: workflow failed", output)

    def test_dual_cancel_merges_success_denial_and_uncertainty(self) -> None:
        activation = SmsActivation("12345", "66812345678")
        cases = (
            (
                ["ACCESS_CANCEL", "EARLY_CANCEL_DENIED"],
                CancellationDecision.CONFIRMED,
            ),
            (
                ["EARLY_CANCEL_DENIED", "EARLY_CANCEL_DENIED"],
                CancellationDecision.RETRY_ALLOWED,
            ),
            (
                [RuntimeError("timeout"), "EARLY_CANCEL_DENIED"],
                CancellationDecision.MANUAL,
            ),
            (
                ["NO_ACTIVATION", "EARLY_CANCEL_DENIED"],
                CancellationDecision.MANUAL,
            ),
        )
        for responses, expected in cases:
            with self.subTest(expected=expected):
                lease = ActivationLease(self.client, activation)
                with patch.object(
                    self.client,
                    "set_status",
                    side_effect=responses,
                ) as status:
                    result = lease.cancel_both("test")
                self.assertEqual(result.decision, expected)
                self.assertEqual(
                    [call.args[1] for call in status.call_args_list],
                    [-1, 8],
                )

    def test_finish_request_failure_never_falls_back_to_cancel(self) -> None:
        activation = SmsActivation("12345", "66812345678")
        lease = ActivationLease(self.client, activation)
        with patch.object(
            self.client,
            "set_status",
            side_effect=RuntimeError("finish response unavailable"),
        ) as status:
            with self.assertRaisesRegex(RuntimeError, "response unavailable"):
                lease.finish()
            self.assertTrue(lease.closed)
            lease.cancel("must not reverse finish")
        status.assert_called_once_with("12345", 6)


if __name__ == "__main__":
    unittest.main()
