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
CONFIG_FIELD_TYPES = {"string", "integer", "number", "boolean", "number_range"}
CONFIG_WIDGETS = {
    "text",
    "password",
    "url",
    "path",
    "number",
    "switch",
    "select",
    "number_range",
}
CONFIG_WIDGET_TYPES = {
    "text": {"string"},
    "password": {"string"},
    "url": {"string"},
    "path": {"string"},
    "number": {"integer", "number"},
    "switch": {"boolean"},
    "select": {"string", "integer", "number"},
    "number_range": {"number_range"},
}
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


def _template_leaves(value: Any, path: str = "") -> dict[str, Any]:
    """展开配置模板的固定标量叶子；首版表单不支持数组或动态对象。"""
    if not isinstance(value, dict):
        raise SceneBuildError("config.template.yaml 根节点必须是对象")
    leaves: dict[str, Any] = {}
    for raw_key, item in value.items():
        if not isinstance(raw_key, str) or not raw_key:
            raise SceneBuildError("config.template.yaml 的字段名必须是非空字符串")
        child_path = f"{path}.{raw_key}" if path else raw_key
        if isinstance(item, dict):
            leaves.update(_template_leaves(item, child_path))
        elif isinstance(item, list):
            raise SceneBuildError(f"配置表单首版不支持数组字段：{child_path}")
        else:
            leaves[child_path] = item
    return leaves


def _matches_config_type(value: Any, field_type: str, nullable: bool) -> bool:
    """判断模板默认值是否与表单字段声明一致。"""
    if value is None:
        return nullable
    if field_type == "boolean":
        return type(value) is bool
    if field_type == "integer":
        return type(value) is int
    if field_type == "number":
        return not isinstance(value, bool) and isinstance(value, (int, float))
    if field_type in {"string", "number_range"}:
        return isinstance(value, str)
    return False


def _validate_number_range(value: str, field_path: str) -> tuple[float, float]:
    """校验并解析“最小值,最大值”格式的数值区间。"""
    parts = [part.strip() for part in value.split(",")]
    if len(parts) != 2 or not all(parts):
        raise SceneBuildError(f"配置字段 {field_path} 的默认值必须是“最小值,最大值”")
    try:
        minimum, maximum = (float(part) for part in parts)
    except ValueError as exc:
        raise SceneBuildError(f"配置字段 {field_path} 的区间包含非法数字") from exc
    if maximum < minimum:
        raise SceneBuildError(f"配置字段 {field_path} 的区间最大值不能小于最小值")
    return minimum, maximum


def parse_config_form(
    descriptor: dict[str, Any], template: dict[str, Any]
) -> tuple[dict[str, Any] | None, Path | None]:
    """读取并规范化场景配置表单，确保它完整覆盖模板的固定叶子字段。"""
    form_value = descriptor.get("config_form")
    if form_value is None:
        return None, None
    if not isinstance(form_value, str) or not form_value.strip():
        raise SceneBuildError("scene.yaml 字段 config_form 必须是非空路径")
    form_path = resolve_root_path(form_value.strip(), "config_form")
    if not form_path.is_file():
        raise SceneBuildError("config_form 必须指向文件")
    form = load_yaml(form_path)
    if set(form) != {"schema_version", "groups"} or form.get("schema_version") != 1:
        raise SceneBuildError("config.form.yaml 仅支持 schema_version: 1 和 groups 字段")
    raw_groups = form.get("groups")
    if not isinstance(raw_groups, list) or not raw_groups:
        raise SceneBuildError("config.form.yaml groups 必须是非空列表")

    template_leaves = _template_leaves(template)
    declared_paths: set[str] = set()
    group_ids: set[str] = set()
    groups: list[dict[str, Any]] = []
    for group_index, raw_group in enumerate(raw_groups):
        prefix = f"groups[{group_index}]"
        if not isinstance(raw_group, dict):
            raise SceneBuildError(f"{prefix} 必须是对象")
        expected_group = {"id", "label", "description", "fields"}
        unknown_group = sorted(set(raw_group) - expected_group)
        if unknown_group:
            raise SceneBuildError(f"{prefix} 包含未知字段：{unknown_group}")
        group_id = require_string(raw_group, "id")
        label = require_string(raw_group, "label")
        description = str(raw_group.get("description") or "").strip()
        if not re.fullmatch(r"[a-z][a-z0-9_]*", group_id) or group_id in group_ids:
            raise SceneBuildError(f"{prefix}.id 格式无效或重复")
        group_ids.add(group_id)
        raw_fields = raw_group.get("fields")
        if not isinstance(raw_fields, list) or not raw_fields:
            raise SceneBuildError(f"{prefix}.fields 必须是非空列表")

        fields: list[dict[str, Any]] = []
        for field_index, raw_field in enumerate(raw_fields):
            field_prefix = f"{prefix}.fields[{field_index}]"
            if not isinstance(raw_field, dict):
                raise SceneBuildError(f"{field_prefix} 必须是对象")
            expected_field = {
                "path",
                "label",
                "description",
                "type",
                "widget",
                "nullable",
                "minimum",
                "maximum",
                "step",
                "unit",
                "placeholder",
                "options",
            }
            unknown_field = sorted(set(raw_field) - expected_field)
            if unknown_field:
                raise SceneBuildError(f"{field_prefix} 包含未知字段：{unknown_field}")
            field_path = require_string(raw_field, "path")
            field_label = require_string(raw_field, "label")
            field_type = require_string(raw_field, "type")
            widget = require_string(raw_field, "widget")
            if not re.fullmatch(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+", field_path):
                raise SceneBuildError(f"{field_prefix}.path 格式无效")
            if field_path.split(".", 1)[0] != group_id:
                raise SceneBuildError(f"配置字段 {field_path} 必须属于分组 {group_id}")
            if field_path in declared_paths:
                raise SceneBuildError(f"配置字段路径重复：{field_path}")
            if field_path not in template_leaves:
                raise SceneBuildError(f"配置字段不存在于模板：{field_path}")
            if field_type not in CONFIG_FIELD_TYPES or widget not in CONFIG_WIDGETS:
                raise SceneBuildError(f"配置字段 {field_path} 的类型或控件无效")
            if field_type not in CONFIG_WIDGET_TYPES[widget]:
                raise SceneBuildError(f"配置字段 {field_path} 的类型与控件不兼容")

            nullable = raw_field.get("nullable", False)
            if type(nullable) is not bool:
                raise SceneBuildError(f"{field_prefix}.nullable 必须是布尔值")
            default = template_leaves[field_path]
            if not _matches_config_type(default, field_type, nullable):
                raise SceneBuildError(f"配置字段 {field_path} 的模板默认值与声明类型不一致")

            minimum = raw_field.get("minimum")
            maximum = raw_field.get("maximum")
            step = raw_field.get("step")
            for key, value in (("minimum", minimum), ("maximum", maximum), ("step", step)):
                if value is not None and (
                    isinstance(value, bool) or not isinstance(value, (int, float))
                ):
                    raise SceneBuildError(f"{field_prefix}.{key} 必须是数字")
            if minimum is not None and maximum is not None and maximum < minimum:
                raise SceneBuildError(f"配置字段 {field_path} 的 maximum 不能小于 minimum")
            if step is not None and step <= 0:
                raise SceneBuildError(f"配置字段 {field_path} 的 step 必须大于 0")
            if field_type not in {"integer", "number", "number_range"} and any(
                value is not None for value in (minimum, maximum, step)
            ):
                raise SceneBuildError(f"非数值字段 {field_path} 不得声明数值范围或步长")

            numeric_defaults: list[float] = []
            if default is not None and field_type in {"integer", "number"}:
                numeric_defaults = [float(default)]
            elif default is not None and field_type == "number_range":
                numeric_defaults = list(_validate_number_range(default, field_path))
            if minimum is not None and any(value < minimum for value in numeric_defaults):
                raise SceneBuildError(f"配置字段 {field_path} 的默认值小于 minimum")
            if maximum is not None and any(value > maximum for value in numeric_defaults):
                raise SceneBuildError(f"配置字段 {field_path} 的默认值大于 maximum")

            raw_options = raw_field.get("options", [])
            options: list[dict[str, Any]] = []
            if widget == "select":
                if not isinstance(raw_options, list) or not raw_options:
                    raise SceneBuildError(f"配置字段 {field_path} 的 select 必须声明 options")
                option_values: list[Any] = []
                for option_index, option in enumerate(raw_options):
                    if not isinstance(option, dict) or set(option) != {"label", "value"}:
                        raise SceneBuildError(
                            f"{field_prefix}.options[{option_index}] 必须包含 label 和 value"
                        )
                    option_label = require_string(option, "label")
                    option_value = option["value"]
                    if not _matches_config_type(option_value, field_type, False):
                        raise SceneBuildError(f"配置字段 {field_path} 的选项值类型错误")
                    if option_value in option_values:
                        raise SceneBuildError(f"配置字段 {field_path} 的选项值重复")
                    option_values.append(option_value)
                    options.append({"label": option_label, "value": option_value})
                if default is not None and default not in option_values:
                    raise SceneBuildError(f"配置字段 {field_path} 的默认值不在 options 中")
            elif raw_options:
                raise SceneBuildError(f"非 select 字段 {field_path} 不得声明 options")

            declared_paths.add(field_path)
            fields.append(
                {
                    "path": field_path,
                    "label": field_label,
                    "description": str(raw_field.get("description") or "").strip(),
                    "type": field_type,
                    "widget": widget,
                    "nullable": nullable,
                    "minimum": minimum,
                    "maximum": maximum,
                    "step": step,
                    "unit": str(raw_field.get("unit") or "").strip(),
                    "placeholder": str(raw_field.get("placeholder") or "").strip(),
                    "options": options,
                }
            )
        groups.append(
            {"id": group_id, "label": label, "description": description, "fields": fields}
        )

    missing = sorted(set(template_leaves) - declared_paths)
    if missing:
        raise SceneBuildError(f"配置表单缺少模板字段：{missing}")
    return {"schemaVersion": 1, "groups": groups}, form_path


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
    template = load_yaml(config_template_path)
    config_form, config_form_path = parse_config_form(descriptor, template)
    if config_form_path is not None:
        excluded_from_payload.add(config_form_path.resolve())
        payload_files = [path for path in payload_files if path.resolve() not in excluded_from_payload]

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
        "configForm": config_form,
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
