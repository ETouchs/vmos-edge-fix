"""兼容导出：点选验证码识别实现已迁移到 ``common_helper``。"""

from common_helper.captcha.click import (
    MATCH_PROMPT,
    CandidateRegion,
    CaptchaLayout,
    CaptchaLayoutDetector,
    CaptchaMatch,
    CaptchaMatcher,
    CaptchaMatchResult,
    ImageModel,
    parse_captcha_match,
    random_pixel_click,
)

__all__ = [
    "MATCH_PROMPT",
    "CandidateRegion",
    "CaptchaLayout",
    "CaptchaLayoutDetector",
    "CaptchaMatch",
    "CaptchaMatcher",
    "CaptchaMatchResult",
    "ImageModel",
    "parse_captcha_match",
    "random_pixel_click",
]
