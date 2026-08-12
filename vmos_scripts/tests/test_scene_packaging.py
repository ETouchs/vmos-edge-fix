"""验证场景资源包的可复现性、安全清单和动态设备参数。"""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from bilibili.quiz.main import parse_arguments
from tools.build_scene import (
    ROOT,
    SceneBuildError,
    build_scene,
    parse_config_form,
    validate_template,
)
from vmos_helper import build_control_base_url


class ScenePackagingTest(unittest.TestCase):
    """覆盖开发者打包和 Electron 导入所依赖的稳定资源包契约。"""

    def test_build_is_reproducible_and_checksums_cover_manifest(self) -> None:
        """相同源码重复构建必须字节一致，且不包含本地配置或缓存。"""
        package_path = build_scene(ROOT / "bilibili" / "quiz")
        first_digest = hashlib.sha256(package_path.read_bytes()).hexdigest()
        package_path = build_scene(ROOT / "bilibili" / "quiz")
        second_digest = hashlib.sha256(package_path.read_bytes()).hexdigest()
        self.assertEqual(first_digest, second_digest)

        with zipfile.ZipFile(package_path) as archive:
            names = set(archive.namelist())
            self.assertIn("manifest.json", names)
            self.assertIn("checksums.json", names)
            self.assertNotIn("config.yaml", names)
            self.assertFalse(any("__pycache__" in name for name in names))
            checksums = json.loads(archive.read("checksums.json"))
            manifest = json.loads(archive.read("manifest.json"))
            requirements = archive.read("requirements.txt").decode("utf-8")
            self.assertIn("manifest.json", checksums)
            self.assertNotIn("checksums.json", checksums)
            self.assertEqual(manifest["version"], "1.8.5")
            self.assertIn("socksio>=1.0.0", requirements)
            self.assertEqual(manifest["resources"][0]["name"], "题库")
            self.assertEqual(
                manifest["resources"][0]["actions"],
                ["view", "import", "export"],
            )
            self.assertEqual(
                manifest["resourceHook"],
                "payload/bilibili/quiz/resource_hook.py",
            )
            self.assertEqual(
                manifest["validationHook"],
                "payload/bilibili/quiz/validate_hook.py",
            )
            self.assertEqual(manifest["configForm"]["schemaVersion"], 1)
            form_paths = {
                field["path"]
                for group in manifest["configForm"]["groups"]
                for field in group["fields"]
            }
            self.assertIn("answer_model.api_key", form_paths)
            self.assertIn("execution.retry_interval_range", form_paths)
            self.assertNotIn("payload/bilibili/quiz/config.form.yaml", names)
            self.assertNotIn("payload/bilibili/quiz/test.py", names)
            self.assertIn("payload/bilibili/quiz/validate_hook.py", names)
            for name, expected in checksums.items():
                self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(), expected)

    def test_sensitive_template_is_rejected(self) -> None:
        """非空 API Key 等敏感值不能进入受控配置模板。"""
        with tempfile.TemporaryDirectory() as directory:
            template = Path(directory) / "config.template.yaml"
            template.write_text("model:\n  api_key: exposed-secret\n", encoding="utf-8")
            with self.assertRaises(SceneBuildError):
                validate_template(template)
            template.write_text("device:\n  device_id: DEVICE-A\n", encoding="utf-8")
            with self.assertRaises(SceneBuildError):
                validate_template(template)

    def test_modified_package_file_no_longer_matches_checksum(self) -> None:
        """包内任意文件被修改后都能由 checksums.json 发现。"""
        package_path = build_scene(ROOT / "bilibili" / "quiz")
        with zipfile.ZipFile(package_path) as archive:
            checksums = json.loads(archive.read("checksums.json"))
            original = archive.read("config.template.yaml")
        modified = original + b"\n# tampered\n"
        self.assertNotEqual(
            hashlib.sha256(modified).hexdigest(),
            checksums["config.template.yaml"],
        )

    def test_bilibili_login_package_exposes_runtime_contract_without_tests(self) -> None:
        """接码登录包必须携带表单与校验 Hook，但不能打入本地测试入口。"""
        package_path = build_scene(ROOT / "bilibili" / "login")
        with zipfile.ZipFile(package_path) as archive:
            names = set(archive.namelist())
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["name"], "BI站接码登录")
            self.assertEqual(manifest["version"], "2.2.0")
            self.assertEqual(manifest["configVersion"], 4)
            self.assertEqual(
                manifest["validationHook"],
                "payload/bilibili/login/validate_hook.py",
            )
            self.assertEqual(manifest["configForm"]["schemaVersion"], 1)
            self.assertIn("payload/bilibili/login/main.py", names)
            self.assertNotIn("payload/bilibili/login/test.py", names)
            self.assertNotIn("config.yaml", names)

    def test_config_form_must_cover_template_and_match_default_types(self) -> None:
        """表单遗漏模板叶子或声明错误类型时必须拒绝构建。"""
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            directory_path = Path(directory)
            form_path = directory_path / "config.form.yaml"
            relative_form = form_path.relative_to(ROOT).as_posix()
            template = {"execution": {"dry_run": False, "count": 1}}
            form_path.write_text(
                """schema_version: 1
groups:
  - id: execution
    label: 执行
    fields:
      - path: execution.dry_run
        label: 试运行
        type: boolean
        widget: switch
""",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(SceneBuildError, "缺少模板字段"):
                parse_config_form({"config_form": relative_form}, template)

            form_path.write_text(
                """schema_version: 1
groups:
  - id: execution
    label: 执行
    fields:
      - path: execution.dry_run
        label: 试运行
        type: string
        widget: text
      - path: execution.count
        label: 次数
        type: integer
        widget: number
""",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(SceneBuildError, "默认值与声明类型不一致"):
                parse_config_form({"config_form": relative_form}, template)

    def test_runtime_parameters_keep_ipv6_and_device_values_independent(self) -> None:
        """每个进程从参数读取设备值，IPv6 只在 URL 构造层添加方括号。"""
        config_path, runtime = parse_arguments(
            [
                "--config",
                "bilibili/quiz/config.template.yaml",
                "--device-id",
                "DEVICE-A",
                "--device-host",
                "2409:8a20:862:2471::1",
                "--request-timeout",
                "45",
            ]
        )
        self.assertEqual(config_path, (ROOT / "bilibili/quiz/config.template.yaml").resolve())
        self.assertEqual(runtime.device_id, "DEVICE-A")
        self.assertEqual(runtime.request_timeout, 45)
        self.assertEqual(
            build_control_base_url(runtime.device_host, runtime.device_id),
            "http://[2409:8a20:862:2471::1]:18182/android_api/v2/DEVICE-A",
        )
        _, second_runtime = parse_arguments(
            [
                "--config",
                "bilibili/quiz/config.template.yaml",
                "--device-id",
                "DEVICE-B",
                "--device-host",
                "192.0.2.20",
                "--request-timeout",
                "15",
            ]
        )
        self.assertEqual(runtime.device_id, "DEVICE-A")
        self.assertEqual(second_runtime.device_id, "DEVICE-B")
        self.assertEqual(second_runtime.device_host, "192.0.2.20")
        self.assertEqual(second_runtime.request_timeout, 15)
        with self.assertRaises(SystemExit):
            parse_arguments(
                [
                    "--config",
                    "bilibili/quiz/config.template.yaml",
                    "--device-id",
                    "DEVICE-C",
                    "--device-host",
                    "192.0.2.30",
                    "--request-timeout",
                    "nan",
                ]
            )


if __name__ == "__main__":
    unittest.main()
