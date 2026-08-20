"""验证码页面中英文语义文案映射与统一匹配。"""

from __future__ import annotations

import re


CAPTCHA_TEXT_MAP: dict[str, tuple[str, ...]] = {
    "click_prompt": (
        "请在下图依次点击",
        "select in this order",
    ),
    "confirm": (
        "确认",
        "ok",
    ),
    "slider_prompt": (
        "拖动滑块完成拼图",
        "slide to complete the puzzle",
    ),
    "failure": (
        "please try again",
        "请重试",
        "请再试一次",
        "请重新尝试",
    ),
}


def normalize_captcha_text(text: str) -> str:
    """统一大小写、空白和标点，供不同语言 OCR 文案稳定匹配。"""
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", text.casefold())


def matches_captcha_text(text: str, semantic_key: str) -> bool:
    """判断 OCR 文案是否包含指定语义键的任一中英文别名。"""
    aliases = CAPTCHA_TEXT_MAP.get(semantic_key)
    if aliases is None:
        raise KeyError(f"未知验证码文案语义键：{semantic_key}")
    normalized = normalize_captcha_text(text)
    return any(normalize_captcha_text(alias) in normalized for alias in aliases)
