"""解析桌面端为单次 BI 站登录任务注入的临时运行参数。"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass


RUNTIME_PARAMETERS_ENV = "VMOS_SCENE_RUNTIME_PARAMETERS"
COUNTRY_CODE_PATTERN = re.compile(r"^[0-9A-Za-z_-]{1,32}$")


@dataclass(frozen=True)
class LoginRuntimeParameters:
    """本次运行选择的 Grizzly 国家代码。"""

    country_code: str


def load_runtime_parameters() -> LoginRuntimeParameters:
    """从固定环境变量读取并严格校验 BI 站登录运行参数。"""
    raw = os.getenv(RUNTIME_PARAMETERS_ENV, "").strip()
    if not raw:
        raise RuntimeError("运行面板未提供接码国家，请重新打开场景并选择国家")
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("场景运行参数不是合法 JSON") from exc
    if not isinstance(value, dict) or set(value) != {"schemaVersion", "countryCode"}:
        raise RuntimeError("BI站接码登录运行参数字段无效")
    if value["schemaVersion"] != 1:
        raise RuntimeError("BI站接码登录运行参数版本无效")
    country_code = value["countryCode"]
    if not isinstance(country_code, str) or not COUNTRY_CODE_PATTERN.fullmatch(country_code):
        raise RuntimeError("接码国家代码无效")
    return LoginRuntimeParameters(country_code)
