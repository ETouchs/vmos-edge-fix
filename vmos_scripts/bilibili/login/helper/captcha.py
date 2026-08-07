"""兼容导出：滑块验证码识别实现已迁移到 ``common_helper``。"""

from common_helper.captcha.slider import (
    PixelBBox,
    PixelPoint,
    SliderCaptchaDetector,
    SliderCaptchaLayout,
)

__all__ = [
    "PixelBBox",
    "PixelPoint",
    "SliderCaptchaDetector",
    "SliderCaptchaLayout",
]
