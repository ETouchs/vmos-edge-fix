"""BI 站接码登录场景 YAML 配置的严格加载与校验。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any


LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR"}
MAX_NAVIGATION_DELAY = 60.0
MAX_NODE_WAIT_TIMEOUT = 120_000
MAX_COUNTRY_SCROLL_LIMIT = 500
MAX_CAPTCHA_MODEL_TIMEOUT = 300.0
MAX_CAPTCHA_ATTEMPTS = 20
MAX_CAPTCHA_SWIPE_DURATION_MS = 10_000
MAX_CAPTCHA_CLICK_JITTER = 100
MAX_SMS_REQUEST_TIMEOUT = 60.0
MAX_SMS_POLL_INTERVAL = 30.0
MAX_SMS_POLL_ATTEMPTS = 600
MIN_SMS_ACTIVATION_TIMEOUT = 120.0
MAX_SMS_ACTIVATION_TIMEOUT = 600.0
MAX_SMS_VERIFICATION_ROUNDS = 2
MAX_SMS_NUMBER_RETRIES = 3


@dataclass(frozen=True)
class NavigationConfig:
    """应用启动、页面等待、生日和国家列表滚动参数。"""

    start_delay: float
    page_delay: float
    input_delay: float
    node_wait_timeout: int
    country_scroll_limit: int
    birthday_year_range: tuple[int, int]


@dataclass(frozen=True)
class OcrConfig:
    """RapidOCR 页面与验证码文案识别门槛。"""

    min_score: float


@dataclass(frozen=True)
class CaptchaModelConfig:
    """点选验证码使用的 DashScope 视觉模型配置。"""

    api_key: str
    base_url: str
    name: str
    timeout: float


@dataclass(frozen=True)
class CaptchaConfig:
    """点选、滑块验证码的安全阈值和设备动作参数。"""

    min_confidence: float
    min_match_confidence: float
    max_attempts: int
    click_interval: float
    swipe_duration_ms: int
    click_jitter: int


@dataclass(frozen=True)
class SmsConfig:
    """Grizzly SMS 认证、轮询和换号限制。"""

    api_key: str
    max_price: float
    request_timeout: float
    poll_interval: float
    poll_attempts: int
    activation_timeout: float
    verification_round_limit: int
    number_retry_limit: int


@dataclass(frozen=True)
class ExecutionConfig:
    """安全试运行与可重复随机参数。"""

    dry_run: bool
    random_seed: int | None


@dataclass(frozen=True)
class LoggingConfig:
    """场景日志级别。"""

    level: str


@dataclass(frozen=True)
class LoginConfig:
    """BI 站接码登录场景的完整不可变配置。"""

    navigation: NavigationConfig
    ocr: OcrConfig
    captcha_model: CaptchaModelConfig
    captcha: CaptchaConfig
    sms: SmsConfig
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


def _string(value: dict[str, Any], key: str, path: str) -> str:
    item = value[key]
    if not isinstance(item, str):
        raise RuntimeError(f"配置项 {path}.{key} 必须是字符串")
    return item.strip()


def _bool(value: dict[str, Any], key: str, path: str) -> bool:
    item = value[key]
    if type(item) is not bool:
        raise RuntimeError(f"配置项 {path}.{key} 必须是 true 或 false")
    return item


def _number(value: dict[str, Any], key: str, path: str) -> float:
    item = value[key]
    if isinstance(item, bool) or not isinstance(item, (int, float)):
        raise RuntimeError(f"配置项 {path}.{key} 必须是数字")
    number = float(item)
    if not math.isfinite(number):
        raise RuntimeError(f"配置项 {path}.{key} 必须是有限数字")
    return number


def _int(value: dict[str, Any], key: str, path: str) -> int:
    item = value[key]
    if type(item) is not int:
        raise RuntimeError(f"配置项 {path}.{key} 必须是整数")
    return item


def _optional_int(value: dict[str, Any], key: str, path: str) -> int | None:
    item = value[key]
    if item is None:
        return None
    if type(item) is not int:
        raise RuntimeError(f"配置项 {path}.{key} 必须是整数或 null")
    return item


def _year_range(value: dict[str, Any], key: str, path: str) -> tuple[int, int]:
    item = value[key]
    if not isinstance(item, str):
        raise RuntimeError(f"配置项 {path}.{key} 必须是“最小值,最大值”字符串")
    parts = [part.strip() for part in item.split(",")]
    try:
        if len(parts) != 2 or not all(parts):
            raise ValueError
        minimum, maximum = (int(part) for part in parts)
    except ValueError as exc:
        raise RuntimeError(f"配置项 {path}.{key} 必须包含两个整数年份") from exc
    if minimum < 1900 or maximum > 2100 or maximum < minimum:
        raise RuntimeError(f"配置项 {path}.{key} 必须满足 1900 <= 最小年份 <= 最大年份 <= 2100")
    return minimum, maximum


def _bounded(value: float, path: str, minimum: float, maximum: float) -> float:
    if not minimum <= value <= maximum:
        raise RuntimeError(f"配置项 {path} 必须在 {minimum} 到 {maximum} 之间")
    return value


def load_config(path: Path) -> LoginConfig:
    """读取登录 YAML，并拒绝缺失、未知、错误类型和越界配置。"""
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError("未安装 PyYAML，请先安装 requirements.txt") from exc
    config_path = path.expanduser().resolve()
    try:
        root = _mapping(yaml.safe_load(config_path.read_text(encoding="utf-8")), "root")
    except OSError as exc:
        raise RuntimeError(f"无法读取配置文件 {config_path}：{exc}") from exc
    except yaml.YAMLError as exc:
        raise RuntimeError(f"配置文件不是合法 YAML：{config_path}；{exc}") from exc

    _keys(
        root,
        "root",
        {"navigation", "ocr", "captcha_model", "captcha", "sms", "execution", "logging"},
    )

    navigation_data = _mapping(root["navigation"], "navigation")
    _keys(
        navigation_data,
        "navigation",
        {
            "start_delay",
            "page_delay",
            "input_delay",
            "node_wait_timeout",
            "country_scroll_limit",
            "birthday_year_range",
        },
    )
    navigation = NavigationConfig(
        _number(navigation_data, "start_delay", "navigation"),
        _number(navigation_data, "page_delay", "navigation"),
        _number(navigation_data, "input_delay", "navigation"),
        _int(navigation_data, "node_wait_timeout", "navigation"),
        _int(navigation_data, "country_scroll_limit", "navigation"),
        _year_range(navigation_data, "birthday_year_range", "navigation"),
    )
    if min(navigation.start_delay, navigation.page_delay, navigation.input_delay) < 0:
        raise RuntimeError("navigation 的等待时间不能小于 0")
    if (
        max(navigation.start_delay, navigation.page_delay, navigation.input_delay)
        > MAX_NAVIGATION_DELAY
    ):
        raise RuntimeError(f"navigation 的单次等待时间不能超过 {MAX_NAVIGATION_DELAY:g} 秒")
    if not 0 <= navigation.node_wait_timeout <= MAX_NODE_WAIT_TIMEOUT:
        raise RuntimeError(
            "配置项 navigation.node_wait_timeout 必须在 0 到 "
            f"{MAX_NODE_WAIT_TIMEOUT} 之间"
        )
    if not 1 <= navigation.country_scroll_limit <= MAX_COUNTRY_SCROLL_LIMIT:
        raise RuntimeError(
            "配置项 navigation.country_scroll_limit 必须在 1 到 "
            f"{MAX_COUNTRY_SCROLL_LIMIT} 之间"
        )

    ocr_data = _mapping(root["ocr"], "ocr")
    _keys(ocr_data, "ocr", {"min_score"})
    ocr = OcrConfig(_bounded(_number(ocr_data, "min_score", "ocr"), "ocr.min_score", 0, 1))

    model_data = _mapping(root["captcha_model"], "captcha_model")
    _keys(model_data, "captcha_model", {"api_key", "base_url", "name", "timeout"})
    model = CaptchaModelConfig(
        _string(model_data, "api_key", "captcha_model"),
        _string(model_data, "base_url", "captcha_model"),
        _string(model_data, "name", "captcha_model"),
        _number(model_data, "timeout", "captcha_model"),
    )
    if not model.base_url.startswith(("http://", "https://")):
        raise RuntimeError("配置项 captcha_model.base_url 必须是 HTTP 或 HTTPS 地址")
    if not model.name or not 0 < model.timeout <= MAX_CAPTCHA_MODEL_TIMEOUT:
        raise RuntimeError(
            "captcha_model.name 不能为空且 timeout 必须在 0 到 "
            f"{MAX_CAPTCHA_MODEL_TIMEOUT:g} 秒之间"
        )

    captcha_data = _mapping(root["captcha"], "captcha")
    _keys(
        captcha_data,
        "captcha",
        {
            "min_confidence",
            "min_match_confidence",
            "max_attempts",
            "click_interval",
            "swipe_duration_ms",
            "click_jitter",
        },
    )
    captcha = CaptchaConfig(
        _bounded(_number(captcha_data, "min_confidence", "captcha"), "captcha.min_confidence", 0, 1),
        _bounded(
            _number(captcha_data, "min_match_confidence", "captcha"),
            "captcha.min_match_confidence",
            0,
            1,
        ),
        _int(captcha_data, "max_attempts", "captcha"),
        _bounded(
            _number(captcha_data, "click_interval", "captcha"),
            "captcha.click_interval",
            0,
            60,
        ),
        _int(captcha_data, "swipe_duration_ms", "captcha"),
        _int(captcha_data, "click_jitter", "captcha"),
    )
    if not 1 <= captcha.max_attempts <= MAX_CAPTCHA_ATTEMPTS:
        raise RuntimeError(
            f"captcha.max_attempts 必须在 1 到 {MAX_CAPTCHA_ATTEMPTS} 之间"
        )
    if not 1 <= captcha.swipe_duration_ms <= MAX_CAPTCHA_SWIPE_DURATION_MS:
        raise RuntimeError(
            "captcha.swipe_duration_ms 必须在 1 到 "
            f"{MAX_CAPTCHA_SWIPE_DURATION_MS} 之间"
        )
    if not 1 <= captcha.click_jitter <= MAX_CAPTCHA_CLICK_JITTER:
        raise RuntimeError(
            "captcha.click_jitter 必须在 1 到 "
            f"{MAX_CAPTCHA_CLICK_JITTER} 之间"
        )

    sms_data = _mapping(root["sms"], "sms")
    _keys(
        sms_data,
        "sms",
        {
            "api_key",
            "max_price",
            "request_timeout",
            "poll_interval",
            "poll_attempts",
            "activation_timeout",
            "verification_round_limit",
            "number_retry_limit",
        },
    )
    sms = SmsConfig(
        _string(sms_data, "api_key", "sms"),
        _number(sms_data, "max_price", "sms"),
        _number(sms_data, "request_timeout", "sms"),
        _number(sms_data, "poll_interval", "sms"),
        _int(sms_data, "poll_attempts", "sms"),
        _number(sms_data, "activation_timeout", "sms"),
        _int(sms_data, "verification_round_limit", "sms"),
        _int(sms_data, "number_retry_limit", "sms"),
    )
    if sms.max_price <= 0:
        raise RuntimeError("sms.max_price 必须大于 0")
    if not 0 < sms.request_timeout <= MAX_SMS_REQUEST_TIMEOUT:
        raise RuntimeError(
            f"sms.request_timeout 必须在 0 到 {MAX_SMS_REQUEST_TIMEOUT:g} 秒之间"
        )
    if not 0 < sms.poll_interval <= MAX_SMS_POLL_INTERVAL:
        raise RuntimeError(
            f"sms.poll_interval 必须在 0 到 {MAX_SMS_POLL_INTERVAL:g} 秒之间"
        )
    if not 1 <= sms.poll_attempts <= MAX_SMS_POLL_ATTEMPTS:
        raise RuntimeError(
            f"sms.poll_attempts 必须在 1 到 {MAX_SMS_POLL_ATTEMPTS} 之间"
        )
    if not (
        MIN_SMS_ACTIVATION_TIMEOUT
        <= sms.activation_timeout
        <= MAX_SMS_ACTIVATION_TIMEOUT
    ):
        raise RuntimeError(
            "sms.activation_timeout 必须在 "
            f"{MIN_SMS_ACTIVATION_TIMEOUT:g} 到 "
            f"{MAX_SMS_ACTIVATION_TIMEOUT:g} 秒之间"
        )
    if sms.poll_interval > sms.activation_timeout:
        raise RuntimeError("sms.poll_interval 不能大于 sms.activation_timeout")
    if (sms.poll_attempts - 1) * sms.poll_interval < sms.activation_timeout:
        raise RuntimeError(
            "sms.poll_attempts 和 sms.poll_interval 必须覆盖完整的 "
            "sms.activation_timeout；首次状态查询会立即执行"
        )
    if not 1 <= sms.verification_round_limit <= MAX_SMS_VERIFICATION_ROUNDS:
        raise RuntimeError(
            "sms.verification_round_limit 必须在 1 到 "
            f"{MAX_SMS_VERIFICATION_ROUNDS} 之间"
        )
    if not 0 <= sms.number_retry_limit <= MAX_SMS_NUMBER_RETRIES:
        raise RuntimeError(
            "sms.number_retry_limit 必须在 0 到 "
            f"{MAX_SMS_NUMBER_RETRIES} 之间"
        )

    execution_data = _mapping(root["execution"], "execution")
    _keys(execution_data, "execution", {"dry_run", "random_seed"})
    execution = ExecutionConfig(
        _bool(execution_data, "dry_run", "execution"),
        _optional_int(execution_data, "random_seed", "execution"),
    )

    logging_data = _mapping(root["logging"], "logging")
    _keys(logging_data, "logging", {"level"})
    level = _string(logging_data, "level", "logging").upper()
    if level not in LOG_LEVELS:
        raise RuntimeError(f"配置项 logging.level 必须是 {sorted(LOG_LEVELS)} 之一")

    return LoginConfig(
        navigation=navigation,
        ocr=ocr,
        captcha_model=model,
        captcha=captcha,
        sms=sms,
        execution=execution,
        logging=LoggingConfig(level),
    )
