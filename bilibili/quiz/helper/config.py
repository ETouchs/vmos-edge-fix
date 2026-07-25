"""转正答题 YAML 配置的加载、环境变量展开与严格校验。"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR"}


@dataclass(frozen=True)
class DeviceConfig:
    """VMOS 云机外调用所需的设备连接配置。"""

    device_id: str
    device_host: str
    request_timeout: float


@dataclass(frozen=True)
class NavigationConfig:
    """进入答题页面所需的导航配置。"""

    skip: bool
    delay: float
    node_wait_timeout: int


@dataclass(frozen=True)
class OcrConfig:
    """OCR 识别及答题成功后的下一题等待配置。"""

    interval_range: tuple[float, float]
    min_score: float
    option_count: int | None


@dataclass(frozen=True)
class ModelConfig:
    """OpenAI 兼容答题模型配置。"""

    api_key: str
    base_url: str
    name: str
    timeout: float
    min_confidence: float


@dataclass(frozen=True)
class ClickConfig:
    """答案点击坐标配置。"""

    jitter: int


@dataclass(frozen=True)
class ExecutionConfig:
    """任务运行方式和退出条件配置。"""

    dry_run: bool
    once: bool
    max_questions: int
    random_seed: int | None
    retry_interval_range: tuple[float, float]


@dataclass(frozen=True)
class LoggingConfig:
    """任务日志配置。"""

    level: str


@dataclass(frozen=True)
class QuizConfig:
    """转正答题任务的完整配置。"""

    device: DeviceConfig
    navigation: NavigationConfig
    ocr: OcrConfig
    model: ModelConfig
    click: ClickConfig
    execution: ExecutionConfig
    logging: LoggingConfig


def _expand_environment(value: Any) -> Any:
    """递归展开 YAML 字符串中的 ``${ENV_NAME}`` 环境变量占位符。"""
    if isinstance(value, str):
        return ENV_PATTERN.sub(lambda match: os.getenv(match.group(1), ""), value)
    if isinstance(value, list):
        return [_expand_environment(item) for item in value]
    if isinstance(value, dict):
        return {key: _expand_environment(item) for key, item in value.items()}
    return value


def _mapping(value: Any, path: str) -> dict[str, Any]:
    """校验配置节点为映射并返回它。"""
    if not isinstance(value, dict):
        raise RuntimeError(f"配置项 {path} 必须是 YAML 对象")
    return value


def _check_keys(
    mapping: dict[str, Any],
    path: str,
    expected: set[str],
) -> None:
    """拒绝缺失或多余字段，避免配置拼写错误被静默忽略。"""
    actual = set(mapping)
    missing = sorted(expected - actual)
    unknown = sorted(actual - expected)
    if missing:
        raise RuntimeError(f"配置项 {path} 缺少字段：{missing}")
    if unknown:
        raise RuntimeError(f"配置项 {path} 存在未知字段：{unknown}")


def _string(mapping: dict[str, Any], key: str, path: str) -> str:
    """读取字符串配置；空字符串是否允许由调用方按业务语义判断。"""
    value = mapping[key]
    if not isinstance(value, str):
        raise RuntimeError(f"配置项 {path}.{key} 必须是字符串")
    return value.strip()


def _bool(mapping: dict[str, Any], key: str, path: str) -> bool:
    """读取严格布尔值，拒绝 YAML 中容易混淆的字符串形式。"""
    value = mapping[key]
    if type(value) is not bool:
        raise RuntimeError(f"配置项 {path}.{key} 必须是 true 或 false")
    return value


def _int(mapping: dict[str, Any], key: str, path: str) -> int:
    """读取严格整数，避免将布尔值误当成整数。"""
    value = mapping[key]
    if type(value) is not int:
        raise RuntimeError(f"配置项 {path}.{key} 必须是整数")
    return value


def _optional_int(mapping: dict[str, Any], key: str, path: str) -> int | None:
    """读取可为 null 的严格整数。"""
    value = mapping[key]
    if value is None:
        return None
    if type(value) is not int:
        raise RuntimeError(f"配置项 {path}.{key} 必须是整数或 null")
    return value


def _number(mapping: dict[str, Any], key: str, path: str) -> float:
    """读取整数或浮点数，并统一转换为浮点数。"""
    value = mapping[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RuntimeError(f"配置项 {path}.{key} 必须是数字")
    return float(value)


def _number_pair(
    mapping: dict[str, Any],
    key: str,
    path: str,
) -> tuple[float, float]:
    """读取由英文逗号分隔的两个数字，并返回最小值、最大值。"""
    value = mapping[key]
    if not isinstance(value, str):
        raise RuntimeError(
            f"配置项 {path}.{key} 必须是英文逗号分隔的字符串，例如 \"5,8\""
        )
    parts = [part.strip() for part in value.split(",")]
    if len(parts) != 2 or not all(parts):
        raise RuntimeError(
            f"配置项 {path}.{key} 必须包含两个数字，例如 \"5,8\""
        )
    try:
        minimum, maximum = (float(part) for part in parts)
    except ValueError as exc:
        raise RuntimeError(
            f"配置项 {path}.{key} 必须包含两个合法数字，例如 \"5,8\""
        ) from exc
    return minimum, maximum


def load_config(path: Path) -> QuizConfig:
    """读取固定 YAML 文件，返回经过字段、类型和取值范围校验的配置。"""
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError(
            "未安装 PyYAML，请先执行：python3 -m pip install PyYAML"
        ) from exc

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise RuntimeError(f"无法读取配置文件 {path}：{exc}") from exc
    except yaml.YAMLError as exc:
        raise RuntimeError(f"配置文件不是合法 YAML：{path}；{exc}") from exc

    root = _mapping(_expand_environment(raw), "root")
    root_keys = {
        "device",
        "navigation",
        "ocr",
        "model",
        "click",
        "execution",
        "logging",
    }
    _check_keys(root, "root", root_keys)

    device_data = _mapping(root["device"], "device")
    _check_keys(
        device_data,
        "device",
        {"device_id", "device_host", "request_timeout"},
    )
    device = DeviceConfig(
        device_id=_string(device_data, "device_id", "device"),
        device_host=_string(device_data, "device_host", "device"),
        request_timeout=_number(device_data, "request_timeout", "device"),
    )

    navigation_data = _mapping(root["navigation"], "navigation")
    _check_keys(
        navigation_data,
        "navigation",
        {"skip", "delay", "node_wait_timeout"},
    )
    navigation = NavigationConfig(
        skip=_bool(navigation_data, "skip", "navigation"),
        delay=_number(navigation_data, "delay", "navigation"),
        node_wait_timeout=_int(
            navigation_data,
            "node_wait_timeout",
            "navigation",
        ),
    )

    ocr_data = _mapping(root["ocr"], "ocr")
    _check_keys(
        ocr_data,
        "ocr",
        {"interval_range", "min_score", "option_count"},
    )
    ocr = OcrConfig(
        interval_range=_number_pair(ocr_data, "interval_range", "ocr"),
        min_score=_number(ocr_data, "min_score", "ocr"),
        option_count=_optional_int(ocr_data, "option_count", "ocr"),
    )

    model_data = _mapping(root["model"], "model")
    _check_keys(
        model_data,
        "model",
        {"api_key", "base_url", "name", "timeout", "min_confidence"},
    )
    model = ModelConfig(
        api_key=_string(model_data, "api_key", "model"),
        base_url=_string(model_data, "base_url", "model"),
        name=_string(model_data, "name", "model"),
        timeout=_number(model_data, "timeout", "model"),
        min_confidence=_number(model_data, "min_confidence", "model"),
    )

    click_data = _mapping(root["click"], "click")
    _check_keys(click_data, "click", {"jitter"})
    click = ClickConfig(jitter=_int(click_data, "jitter", "click"))

    execution_data = _mapping(root["execution"], "execution")
    _check_keys(
        execution_data,
        "execution",
        {
            "dry_run",
            "once",
            "max_questions",
            "random_seed",
            "retry_interval_range",
        },
    )
    execution = ExecutionConfig(
        dry_run=_bool(execution_data, "dry_run", "execution"),
        once=_bool(execution_data, "once", "execution"),
        max_questions=_int(execution_data, "max_questions", "execution"),
        random_seed=_optional_int(execution_data, "random_seed", "execution"),
        retry_interval_range=_number_pair(
            execution_data,
            "retry_interval_range",
            "execution",
        ),
    )

    logging_data = _mapping(root["logging"], "logging")
    _check_keys(logging_data, "logging", {"level"})
    logging_config = LoggingConfig(
        level=_string(logging_data, "level", "logging").upper()
    )

    # 集中校验取值范围，错误信息使用 YAML 路径方便直接定位配置项。
    if not device.device_host:
        raise RuntimeError("配置项 device.device_host 不能为空")
    if not device.device_id:
        raise RuntimeError("配置项 device.device_id 不能为空")
    if device.request_timeout <= 0:
        raise RuntimeError("配置项 device.request_timeout 必须大于 0")
    if navigation.delay < 0:
        raise RuntimeError("配置项 navigation.delay 不能小于 0")
    if navigation.node_wait_timeout < 0:
        raise RuntimeError("配置项 navigation.node_wait_timeout 不能小于 0")
    interval_min, interval_max = ocr.interval_range
    if interval_min <= 0:
        raise RuntimeError("配置项 ocr.interval_range 的最小值必须大于 0")
    if interval_max < interval_min:
        raise RuntimeError(
            "配置项 ocr.interval_range 的最大值不能小于最小值"
        )
    if not 0 <= ocr.min_score <= 1:
        raise RuntimeError("配置项 ocr.min_score 必须在 0 到 1 之间")
    if ocr.option_count is not None and ocr.option_count <= 0:
        raise RuntimeError("配置项 ocr.option_count 必须大于 0 或为 null")
    if not model.base_url:
        raise RuntimeError("配置项 model.base_url 不能为空")
    if not model.name:
        raise RuntimeError("配置项 model.name 不能为空")
    if model.timeout <= 0:
        raise RuntimeError("配置项 model.timeout 必须大于 0")
    if not 0 <= model.min_confidence <= 1:
        raise RuntimeError("配置项 model.min_confidence 必须在 0 到 1 之间")
    if not execution.dry_run and not model.api_key:
        raise RuntimeError(
            "非 dry_run 模式下配置项 model.api_key 不能为空；"
            "若使用 ${DASHSCOPE_API_KEY}，请先设置对应环境变量"
        )
    if click.jitter < 0:
        raise RuntimeError("配置项 click.jitter 不能小于 0")
    if execution.max_questions < 0:
        raise RuntimeError("配置项 execution.max_questions 不能小于 0")
    retry_min, retry_max = execution.retry_interval_range
    if retry_min <= 0:
        raise RuntimeError(
            "配置项 execution.retry_interval_range 的最小值必须大于 0"
        )
    if retry_max < retry_min:
        raise RuntimeError(
            "配置项 execution.retry_interval_range 的最大值不能小于最小值"
        )
    if logging_config.level not in LOG_LEVELS:
        raise RuntimeError(
            f"配置项 logging.level 必须是 {sorted(LOG_LEVELS)} 之一"
        )

    return QuizConfig(
        device=device,
        navigation=navigation,
        ocr=ocr,
        model=model,
        click=click,
        execution=execution,
        logging=logging_config,
    )
