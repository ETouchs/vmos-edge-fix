#!/usr/bin/env python3
"""将 VMOS Python 任务构建为可由桌面端导入的确定性场景包。"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parents[1]
DIST_DIR = ROOT / "dist"
FIXED_ZIP_TIME = (2020, 1, 1, 0, 0, 0)
SCENE_ID_PATTERN = re.compile(r"^[a-z0-9]+(?:[._-][a-z0-9]+)+$")
RESOURCE_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_-]*$")
RESOURCE_EXTENSION_PATTERN = re.compile(r"^[A-Za-z0-9]{1,16}$")
RESOURCE_ACTIONS = {"view", "import", "export"}
VERSION_PATTERN = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-(?:0|[1-9]\d*|[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9]\d*|[A-Za-z-][0-9A-Za-z-]*))*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)
SENSITIVE_KEY_PATTERN = re.compile(
    r"(?:api[_-]?key|access[_-]?token|secret|password|passwd)$",
    re.IGNORECASE,
)
EXCLUDED_PARTS = {
    ".git",
    ".idea",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "artifacts",
    "output",
    "screenshots",
}
EXCLUDED_NAMES = {"config.yaml", ".DS_Store"}
EXCLUDED_ARTIFACT_PATTERN = re.compile(
    r"^(?:debug|screenshot|trace)(?:[-_.].*)?$",
    re.IGNORECASE,
)


class SceneBuildError(RuntimeError):
    """场景描述或待打包内容不满足资源包契约。"""


def load_yaml(path: Path) -> dict[str, Any]:
    """读取 YAML 对象；构建工具复用项目已声明的 PyYAML 依赖。"""
    try:
        import yaml
    except ImportError as exc:
        raise SceneBuildError("缺少 PyYAML，请先安装根 requirements.txt") from exc
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise SceneBuildError(f"无法读取 YAML：{path}；{exc}") from exc
    if not isinstance(data, dict):
        raise SceneBuildError(f"YAML 根节点必须是对象：{path}")
    return data


def require_string(data: dict[str, Any], key: str) -> str:
    """读取必填非空字符串字段。"""
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise SceneBuildError(f"scene.yaml 字段 {key} 必须是非空字符串")
    return value.strip()


def require_positive_number(data: dict[str, Any], key: str) -> float:
    """读取必填正数，拒绝把布尔值当作数字。"""
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise SceneBuildError(f"scene.yaml 字段 {key} 必须是大于 0 的数字")
    return float(value)


def resolve_root_path(relative_path: str, field: str) -> Path:
    """将模块根目录相对路径解析为安全绝对路径。"""
    candidate = (ROOT / relative_path).resolve()
    try:
        candidate.relative_to(ROOT)
    except ValueError as exc:
        raise SceneBuildError(f"{field} 不得指向 vmos_scripts 外部：{relative_path}") from exc
    if not candidate.exists():
        raise SceneBuildError(f"{field} 指向的文件不存在：{relative_path}")
    return candidate


def is_excluded(path: Path) -> bool:
    """判断路径是否属于本地配置、缓存或一次性运行产物。"""
    relative = path.relative_to(ROOT)
    return (
        path.name in EXCLUDED_NAMES
        or path.name == ".env"
        or path.name.startswith(".env.")
        or EXCLUDED_ARTIFACT_PATTERN.fullmatch(path.name) is not None
        or any(part in EXCLUDED_PARTS for part in relative.parts)
        or path.suffix in {".pyc", ".pyo", ".log"}
    )


def iter_included_files(paths: Iterable[Path]) -> list[Path]:
    """展开 include 文件和目录，返回去重后的有序普通文件列表。"""
    files: dict[str, Path] = {}
    for include_path in paths:
        candidates = [include_path] if include_path.is_file() else include_path.rglob("*")
        for candidate in candidates:
            if not candidate.is_file() or candidate.is_symlink() or is_excluded(candidate):
                continue
            relative = candidate.relative_to(ROOT).as_posix()
            files[relative] = candidate
    return [files[key] for key in sorted(files)]


def validate_python(files: Iterable[Path]) -> None:
    """在内存中编译 Python 源码，避免生成 __pycache__。"""
    for path in files:
        if path.suffix != ".py":
            continue
        try:
            compile(path.read_text(encoding="utf-8"), path.as_posix(), "exec")
        except (OSError, SyntaxError, UnicodeError) as exc:
            raise SceneBuildError(f"Python 语法校验失败：{path.relative_to(ROOT)}；{exc}") from exc


def validate_template(path: Path) -> None:
    """拒绝设备节点和明显的非空敏感配置进入受控模板。"""
    data = load_yaml(path)
    if "device" in data:
        raise SceneBuildError("config.template.yaml 不得包含 device 节点")

    def walk(value: Any, dotted_path: str) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                key_text = str(key)
                child_path = f"{dotted_path}.{key_text}" if dotted_path else key_text
                if (
                    SENSITIVE_KEY_PATTERN.search(key_text)
                    and item is not None
                    and str(item).strip()
                ):
                    raise SceneBuildError(
                        f"配置模板包含非空敏感字段：{child_path}，请改为空字符串"
                    )
                walk(item, child_path)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                walk(item, f"{dotted_path}[{index}]")

    walk(data, "")


def parse_resources(descriptor: dict[str, Any]) -> list[dict[str, Any]]:
    """校验场景用户资源声明并转换为桌面端清单格式。"""
    raw_resources = descriptor.get("resources", [])
    if not isinstance(raw_resources, list):
        raise SceneBuildError("scene.yaml 字段 resources 必须是列表")
    resources: list[dict[str, Any]] = []
    resource_ids: set[str] = set()
    for index, raw in enumerate(raw_resources):
        path_prefix = f"resources[{index}]"
        if not isinstance(raw, dict):
            raise SceneBuildError(f"{path_prefix} 必须是对象")
        expected = {"id", "name", "description", "extensions", "actions"}
        unknown = sorted(set(raw) - expected)
        if unknown:
            raise SceneBuildError(f"{path_prefix} 包含未知字段：{unknown}")
        resource_id = require_string(raw, "id")
        name = require_string(raw, "name")
        description = str(raw.get("description") or "").strip()
        if not RESOURCE_ID_PATTERN.fullmatch(resource_id):
            raise SceneBuildError(f"{path_prefix}.id 格式无效")
        if resource_id in resource_ids:
            raise SceneBuildError(f"资源 ID 重复：{resource_id}")
        resource_ids.add(resource_id)
        extensions = raw.get("extensions")
        if (
            not isinstance(extensions, list)
            or not extensions
            or any(
                not isinstance(value, str)
                or not RESOURCE_EXTENSION_PATTERN.fullmatch(value)
                for value in extensions
            )
        ):
            raise SceneBuildError(f"{path_prefix}.extensions 必须是非空扩展名列表")
        normalized_extensions = list(dict.fromkeys(value.lower() for value in extensions))
        actions = raw.get("actions")
        if (
            not isinstance(actions, list)
            or not actions
            or any(
                not isinstance(value, str) or value not in RESOURCE_ACTIONS
                for value in actions
            )
        ):
            raise SceneBuildError(
                f"{path_prefix}.actions 必须是 view、import、export 的非空子集"
            )
        normalized_actions = list(dict.fromkeys(actions))
        resources.append(
            {
                "id": resource_id,
                "name": name,
                "description": description,
                "extensions": normalized_extensions,
                "actions": normalized_actions,
            }
        )
    return resources


def sha256(data: bytes) -> str:
    """返回内容的小写 SHA-256。"""
    return hashlib.sha256(data).hexdigest()


def json_bytes(value: Any) -> bytes:
    """输出稳定键序和紧凑分隔符的 UTF-8 JSON。"""
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("utf-8")


def write_zip_file(archive: zipfile.ZipFile, name: str, data: bytes) -> None:
    """以固定时间和权限写入 ZIP，保证构建结果可复现。"""
    info = zipfile.ZipInfo(name, FIXED_ZIP_TIME)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o100644 << 16
    archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def build_scene(scene_dir: Path) -> Path:
    """构建单个任务目录并返回生成的 `.vmos-scene` 路径。"""
    descriptor_path = scene_dir / "scene.yaml"
    descriptor = load_yaml(descriptor_path)
    schema_version = descriptor.get("schema_version")
    config_version = descriptor.get("config_version")
    if schema_version != 1:
        raise SceneBuildError("scene.yaml 字段 schema_version 当前只支持 1")
    if not isinstance(config_version, int) or isinstance(config_version, bool) or config_version < 1:
        raise SceneBuildError("scene.yaml 字段 config_version 必须是正整数")

    scene_id = require_string(descriptor, "id")
    scene_version = require_string(descriptor, "version")
    sdk_version = require_string(descriptor, "sdk_version")
    if not SCENE_ID_PATTERN.fullmatch(scene_id):
        raise SceneBuildError("scene.yaml 字段 id 只能使用小写字母、数字及 ._- 分隔")
    if not VERSION_PATTERN.fullmatch(scene_version) or not VERSION_PATTERN.fullmatch(sdk_version):
        raise SceneBuildError("version 与 sdk_version 必须使用 SemVer")

    module_version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    if sdk_version != module_version:
        raise SceneBuildError(
            f"scene.yaml sdk_version={sdk_version} 与根 VERSION={module_version} 不一致"
        )

    entry_value = require_string(descriptor, "entry")
    config_template_value = require_string(descriptor, "config_template")
    entry_path = resolve_root_path(entry_value, "entry")
    config_template_path = resolve_root_path(config_template_value, "config_template")
    if not entry_path.is_file() or entry_path.suffix != ".py":
        raise SceneBuildError("entry 必须指向 Python 文件")
    if not config_template_path.is_file():
        raise SceneBuildError("config_template 必须指向文件")

    include_values = descriptor.get("include")
    if not isinstance(include_values, list) or not include_values:
        raise SceneBuildError("scene.yaml 字段 include 必须是非空路径列表")
    include_paths = [
        resolve_root_path(str(value), "include")
        for value in include_values
        if isinstance(value, str) and value.strip()
    ]
    if len(include_paths) != len(include_values):
        raise SceneBuildError("scene.yaml 字段 include 只能包含非空字符串")

    payload_files = iter_included_files(include_paths)
    excluded_from_payload = {descriptor_path.resolve(), config_template_path.resolve()}
    icon_path: Path | None = None
    icon_value = descriptor.get("icon")
    if icon_value is not None:
        if not isinstance(icon_value, str) or not icon_value.strip():
            raise SceneBuildError("scene.yaml 字段 icon 必须是非空路径")
        icon_path = resolve_root_path(icon_value.strip(), "icon")
        if not icon_path.is_file() or icon_path.suffix.lower() not in {
            ".png",
            ".jpg",
            ".jpeg",
            ".webp",
        }:
            raise SceneBuildError("icon 必须是 png、jpg、jpeg 或 webp 文件")
        if icon_path.stat().st_size > 5 * 1024 * 1024:
            raise SceneBuildError("icon 文件不能超过 5 MB")
        excluded_from_payload.add(icon_path.resolve())
    payload_files = [path for path in payload_files if path.resolve() not in excluded_from_payload]
    if entry_path not in payload_files:
        raise SceneBuildError("entry 必须包含在 include 展开的 payload 中")
    validation_hook_path = entry_path.with_name("validate_hook.py")
    validation_hook: str | None = None
    if validation_hook_path.exists():
        if not validation_hook_path.is_file():
            raise SceneBuildError("validate_hook.py 必须是文件")
        if validation_hook_path not in payload_files:
            raise SceneBuildError(
                "entry 同目录存在 validate_hook.py，但未包含在 include 展开的 payload 中"
            )
        validation_hook = f"payload/{validation_hook_path.relative_to(ROOT).as_posix()}"
    validate_python(payload_files)
    validate_template(config_template_path)

    requirements_path = ROOT / "requirements.txt"
    if not requirements_path.is_file():
        raise SceneBuildError("根 requirements.txt 不存在")

    package_files: dict[str, bytes] = {
        "requirements.txt": requirements_path.read_bytes(),
        "config.template.yaml": config_template_path.read_bytes(),
    }
    if icon_path is not None:
        package_files["icon" + icon_path.suffix.lower()] = icon_path.read_bytes()
    for path in payload_files:
        relative = path.relative_to(ROOT).as_posix()
        package_files[f"payload/{relative}"] = path.read_bytes()

    resources = parse_resources(descriptor)
    resource_hook: str | None = None
    if resources:
        hook_path = entry_path.with_name("resource_hook.py")
        if hook_path not in payload_files:
            raise SceneBuildError(
                "声明 resources 时，必须在 main.py 同目录提供固定名称 resource_hook.py"
            )
        resource_hook = f"payload/{hook_path.relative_to(ROOT).as_posix()}"

    manifest = {
        "schemaVersion": schema_version,
        "id": scene_id,
        "name": require_string(descriptor, "name"),
        "description": str(descriptor.get("description") or "").strip(),
        "version": scene_version,
        "sdkVersion": sdk_version,
        "configVersion": config_version,
        "python": require_string(descriptor, "python"),
        "entry": f"payload/{entry_value}",
        "configTemplate": "config.template.yaml",
        "requirements": "requirements.txt",
        "icon": next((name for name in package_files if name.startswith("icon.")), None),
        "requestTimeoutDefault": require_positive_number(
            descriptor, "request_timeout_default"
        ),
        "resourceHook": resource_hook,
        "validationHook": validation_hook,
        "resources": resources,
    }
    if re.fullmatch(r">=\d+\.\d+", manifest["python"]) is None:
        raise SceneBuildError("scene.yaml 字段 python 必须使用 >=主版本.次版本 格式")
    manifest_data = json_bytes(manifest)
    checksums = {
        name: sha256(data)
        for name, data in sorted({"manifest.json": manifest_data, **package_files}.items())
    }

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    output_path = DIST_DIR / f"{scene_id}-{scene_version}.vmos-scene"
    with zipfile.ZipFile(output_path, "w") as archive:
        write_zip_file(archive, "manifest.json", manifest_data)
        write_zip_file(archive, "checksums.json", json_bytes(checksums))
        for name, data in sorted(package_files.items()):
            write_zip_file(archive, name, data)
    return output_path


def parse_args() -> argparse.Namespace:
    """解析构建命令参数。"""
    parser = argparse.ArgumentParser(description="构建 VMOS 自定义场景资源包")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("scene", nargs="?", help="场景目录，例如 bilibili/quiz")
    target.add_argument("--all", action="store_true", help="构建所有包含 scene.yaml 的场景")
    return parser.parse_args()


def main() -> int:
    """构建目标场景并输出产物路径。"""
    args = parse_args()
    try:
        if args.all:
            scene_dirs = sorted(
                {path.parent for path in ROOT.rglob("scene.yaml") if "dist" not in path.parts}
            )
        else:
            scene_dir = resolve_root_path(args.scene, "scene")
            if not scene_dir.is_dir():
                raise SceneBuildError("scene 参数必须指向任务目录")
            scene_dirs = [scene_dir]
        if not scene_dirs:
            raise SceneBuildError("未找到可构建的 scene.yaml")
        for scene_dir in scene_dirs:
            output = build_scene(scene_dir)
            print(output.relative_to(ROOT))
        return 0
    except (OSError, SceneBuildError) as exc:
        print(f"构建失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
