"""登录滑块验证码场景 YAML 配置的严格加载与校验。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR"}


@dataclass(frozen=True)
class NavigationConfig:
    """B 站启动方式和截图前等待配置。"""

    start_app: bool
    delay: float


@dataclass(frozen=True)
class CaptchaConfig:
    """滑块缺口识别的质量门槛。"""

    min_confidence: float


@dataclass(frozen=True)
class SwipeConfig:
    """验证码直线滑动参数。"""

    duration_ms: int


@dataclass(frozen=True)
class ExecutionConfig:
    """场景是否只识别记录而不操作设备。"""

    dry_run: bool


@dataclass(frozen=True)
class LoggingConfig:
    """场景日志等级。"""

    level: str


@dataclass(frozen=True)
class LoginConfig:
    """B 站登录滑块验证码场景的完整配置。"""

    navigation: NavigationConfig
    captcha: CaptchaConfig
    swipe: SwipeConfig
    execution: ExecutionConfig
    logging: LoggingConfig


def _mapping(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise RuntimeError(f"配置项 {path} 必须是 YAML 对象")
    return value


def _keys(value: dict[str, Any], path: str, expected: set[str]) -> None:
    missing = sorted(expected - set(value))
    unknown = sorted(set(value) - expected)
    if missing:
        raise RuntimeError(f"配置项 {path} 缺少字段：{missing}")
    if unknown:
        raise RuntimeError(f"配置项 {path} 存在未知字段：{unknown}")


def _bool(value: dict[str, Any], key: str, path: str) -> bool:
    item = value[key]
    if type(item) is not bool:
        raise RuntimeError(f"配置项 {path}.{key} 必须是 true 或 false")
    return item


def _number(value: dict[str, Any], key: str, path: str) -> float:
    item = value[key]
    if isinstance(item, bool) or not isinstance(item, (int, float)):
        raise RuntimeError(f"配置项 {path}.{key} 必须是数字")
    return float(item)


def _int(value: dict[str, Any], key: str, path: str) -> int:
    item = value[key]
    if type(item) is not int:
        raise RuntimeError(f"配置项 {path}.{key} 必须是整数")
    return item


def load_config(path: Path) -> LoginConfig:
    """读取登录场景 YAML，并返回经过字段、类型和范围校验的配置。"""
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError("未安装 PyYAML，请先安装 requirements.txt") from exc
    config_path = path.expanduser().resolve()
    try:
        root = _mapping(
            yaml.safe_load(config_path.read_text(encoding="utf-8")),
            "root",
        )
    except OSError as exc:
        raise RuntimeError(f"无法读取配置文件 {config_path}：{exc}") from exc
    except yaml.YAMLError as exc:
        raise RuntimeError(f"配置文件不是合法 YAML：{config_path}；{exc}") from exc

    _keys(root, "root", {"navigation", "captcha", "swipe", "execution", "logging"})
    navigation_data = _mapping(root["navigation"], "navigation")
    _keys(navigation_data, "navigation", {"start_app", "delay"})
    navigation = NavigationConfig(
        _bool(navigation_data, "start_app", "navigation"),
        _number(navigation_data, "delay", "navigation"),
    )
    if navigation.delay < 0:
        raise RuntimeError("配置项 navigation.delay 不能小于 0")

    captcha_data = _mapping(root["captcha"], "captcha")
    _keys(captcha_data, "captcha", {"min_confidence"})
    captcha = CaptchaConfig(
        _number(captcha_data, "min_confidence", "captcha")
    )
    if not 0 <= captcha.min_confidence <= 1:
        raise RuntimeError("配置项 captcha.min_confidence 必须在 0 到 1 之间")

    swipe_data = _mapping(root["swipe"], "swipe")
    _keys(swipe_data, "swipe", {"duration_ms"})
    swipe = SwipeConfig(_int(swipe_data, "duration_ms", "swipe"))
    if swipe.duration_ms <= 0:
        raise RuntimeError("配置项 swipe.duration_ms 必须大于 0")

    execution_data = _mapping(root["execution"], "execution")
    _keys(execution_data, "execution", {"dry_run"})
    execution = ExecutionConfig(
        _bool(execution_data, "dry_run", "execution")
    )

    logging_data = _mapping(root["logging"], "logging")
    _keys(logging_data, "logging", {"level"})
    level = logging_data["level"]
    if not isinstance(level, str) or level.strip().upper() not in LOG_LEVELS:
        raise RuntimeError(
            f"配置项 logging.level 必须是 {sorted(LOG_LEVELS)} 之一"
        )
    return LoginConfig(
        navigation,
        captcha,
        swipe,
        execution,
        LoggingConfig(level.strip().upper()),
    )
