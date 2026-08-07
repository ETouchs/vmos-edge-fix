"""点选与滑动验证码的公共识别能力。"""

from .solver import (
    CaptchaSolver,
    CaptchaType,
    ClickCaptchaResult,
    ClickPointResult,
    SliderCaptchaResult,
)
from .text import CAPTCHA_TEXT_MAP, matches_captcha_text, normalize_captcha_text

__all__ = [
    "CAPTCHA_TEXT_MAP",
    "CaptchaSolver",
    "CaptchaType",
    "ClickCaptchaResult",
    "ClickPointResult",
    "SliderCaptchaResult",
    "matches_captcha_text",
    "normalize_captcha_text",
]
