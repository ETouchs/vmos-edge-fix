"""转正答题 YAML 业务配置的加载与严格校验。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any


LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR"}


@dataclass(frozen=True)
class NavigationConfig:
    """进入答题页面所需的导航配置。"""

    skip: bool
    delay: float
    node_wait_timeout: int


@dataclass(frozen=True)
class OcrConfig:
    """RapidOCR 与题目选项提取配置。"""

    min_score: float
    option_count: int | None


@dataclass(frozen=True)
class AnswerModelConfig:
    """OpenAI 兼容文本答题模型配置。"""

    api_key: str
    base_url: str
    name: str
    timeout: float
    min_confidence: float


@dataclass(frozen=True)
class CaptchaModelConfig:
    """DashScope 验证码字形匹配模型配置。"""

    api_key: str
    base_url: str
    name: str
    timeout: float
    min_confidence: float
    min_match_confidence: float


@dataclass(frozen=True)
class QuestionBankConfig:
    """共享 SQLite 题库文件配置。"""

    path: Path


@dataclass(frozen=True)
class ClickConfig:
    """点击坐标随机偏移和页面跳转缓冲配置。"""

    jitter: int
    page_transition_delay_ms: int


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
    """日志级别配置。"""

    level: str


@dataclass(frozen=True)
class QuizConfig:
    """转正答题任务完整配置。"""

    navigation: NavigationConfig
    ocr: OcrConfig
    answer_model: AnswerModelConfig
    captcha_model: CaptchaModelConfig
    question_bank: QuestionBankConfig
    click: ClickConfig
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


def _number(value: dict[str, Any], key: str, path: str) -> float:
    item = value[key]
    if isinstance(item, bool) or not isinstance(item, (int, float)):
        raise RuntimeError(f"配置项 {path}.{key} 必须是数字")
    number = float(item)
    if not math.isfinite(number):
        raise RuntimeError(f"配置项 {path}.{key} 必须是有限数字")
    return number


def _range(value: dict[str, Any], key: str, path: str) -> tuple[float, float]:
    item = value[key]
    if not isinstance(item, str):
        raise RuntimeError(f"配置项 {path}.{key} 必须是“最小值,最大值”字符串")
    parts = [part.strip() for part in item.split(",")]
    if len(parts) != 2 or not all(parts):
        raise RuntimeError(f"配置项 {path}.{key} 必须包含两个数字")
    try:
        minimum, maximum = (float(part) for part in parts)
    except ValueError as exc:
        raise RuntimeError(f"配置项 {path}.{key} 包含非法数字") from exc
    if not math.isfinite(minimum) or not math.isfinite(maximum):
        raise RuntimeError(f"配置项 {path}.{key} 必须包含两个有限数字")
    if minimum <= 0 or maximum < minimum:
        raise RuntimeError(
            f"配置项 {path}.{key} 必须满足 0 < 最小值 <= 最大值"
        )
    return minimum, maximum


def _model_common(
    data: dict[str, Any],
    path: str,
) -> tuple[str, str, str, float, float]:
    api_key = _string(data, "api_key", path)
    base_url = _string(data, "base_url", path)
    name = _string(data, "name", path)
    timeout = _number(data, "timeout", path)
    confidence = _number(data, "min_confidence", path)
    if not base_url.startswith(("http://", "https://")):
        raise RuntimeError(f"配置项 {path}.base_url 必须是 HTTP 或 HTTPS 地址")
    if not name:
        raise RuntimeError(f"配置项 {path}.name 不能为空")
    if timeout <= 0:
        raise RuntimeError(f"配置项 {path}.timeout 必须大于 0")
    if not 0 <= confidence <= 1:
        raise RuntimeError(f"配置项 {path}.min_confidence 必须在 0 到 1 之间")
    return api_key, base_url, name, timeout, confidence


def load_config(path: Path) -> QuizConfig:
    """读取 YAML 并返回经过字段、类型和范围校验的配置。"""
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

    _keys(
        root,
        "root",
        {
            "navigation",
            "ocr",
            "answer_model",
            "captcha_model",
            "question_bank",
            "click",
            "execution",
            "logging",
        },
    )

    navigation_data = _mapping(root["navigation"], "navigation")
    _keys(navigation_data, "navigation", {"skip", "delay", "node_wait_timeout"})
    navigation = NavigationConfig(
        _bool(navigation_data, "skip", "navigation"),
        _number(navigation_data, "delay", "navigation"),
        _int(navigation_data, "node_wait_timeout", "navigation"),
    )

    ocr_data = _mapping(root["ocr"], "ocr")
    _keys(ocr_data, "ocr", {"min_score", "option_count"})
    ocr = OcrConfig(
        _number(ocr_data, "min_score", "ocr"),
        _optional_int(ocr_data, "option_count", "ocr"),
    )

    answer_data = _mapping(root["answer_model"], "answer_model")
    _keys(
        answer_data,
        "answer_model",
        {"api_key", "base_url", "name", "timeout", "min_confidence"},
    )
    answer_model = AnswerModelConfig(
        *_model_common(answer_data, "answer_model")
    )

    captcha_data = _mapping(root["captcha_model"], "captcha_model")
    _keys(
        captcha_data,
        "captcha_model",
        {
            "api_key",
            "base_url",
            "name",
            "timeout",
            "min_confidence",
            "min_match_confidence",
        },
    )
    common = _model_common(captcha_data, "captcha_model")
    min_match_confidence = _number(
        captcha_data,
        "min_match_confidence",
        "captcha_model",
    )
    if not 0 <= min_match_confidence <= 1:
        raise RuntimeError(
            "配置项 captcha_model.min_match_confidence 必须在 0 到 1 之间"
        )
    captcha_model = CaptchaModelConfig(*common, min_match_confidence)

    bank_data = _mapping(root["question_bank"], "question_bank")
    _keys(bank_data, "question_bank", {"path"})
    bank_value = _string(bank_data, "path", "question_bank")
    if not bank_value:
        raise RuntimeError("配置项 question_bank.path 不能为空")
    bank_path = Path(bank_value).expanduser()
    if not bank_path.is_absolute():
        bank_path = config_path.parent / bank_path
    question_bank = QuestionBankConfig(bank_path.resolve())

    click_data = _mapping(root["click"], "click")
    _keys(
        click_data,
        "click",
        {"jitter", "page_transition_delay_ms"},
    )
    click = ClickConfig(
        _int(click_data, "jitter", "click"),
        _int(click_data, "page_transition_delay_ms", "click"),
    )

    execution_data = _mapping(root["execution"], "execution")
    _keys(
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
        _bool(execution_data, "dry_run", "execution"),
        _bool(execution_data, "once", "execution"),
        _int(execution_data, "max_questions", "execution"),
        _optional_int(execution_data, "random_seed", "execution"),
        _range(execution_data, "retry_interval_range", "execution"),
    )

    logging_data = _mapping(root["logging"], "logging")
    _keys(logging_data, "logging", {"level"})
    logging_config = LoggingConfig(
        _string(logging_data, "level", "logging").upper()
    )

    if navigation.delay < 0 or navigation.node_wait_timeout < 0:
        raise RuntimeError("navigation.delay 和 node_wait_timeout 不能小于 0")
    if not 0 <= ocr.min_score <= 1:
        raise RuntimeError("配置项 ocr.min_score 必须在 0 到 1 之间")
    if ocr.option_count is not None and not 2 <= ocr.option_count <= 6:
        raise RuntimeError("配置项 ocr.option_count 必须在 2 到 6 之间或为 null")
    if click.jitter <= 0:
        raise RuntimeError("配置项 click.jitter 必须大于 0")
    if click.page_transition_delay_ms < 0:
        raise RuntimeError(
            "配置项 click.page_transition_delay_ms 不能小于 0"
        )
    if execution.max_questions < 0:
        raise RuntimeError("配置项 execution.max_questions 不能小于 0")
    if logging_config.level not in LOG_LEVELS:
        raise RuntimeError(
            f"配置项 logging.level 必须是 {sorted(LOG_LEVELS)} 之一"
        )

    return QuizConfig(
        navigation,
        ocr,
        answer_model,
        captcha_model,
        question_bank,
        click,
        execution,
        logging_config,
    )
