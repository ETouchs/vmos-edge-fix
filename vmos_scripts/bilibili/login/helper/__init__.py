"""登录滑块验证码场景的内部公共接口。"""

from .captcha import (
    PixelBBox,
    PixelPoint,
    SliderCaptchaDetector,
    SliderCaptchaLayout,
)
from .config import LoginConfig, load_config

__all__ = [
    "LoginConfig",
    "PixelBBox",
    "PixelPoint",
    "SliderCaptchaDetector",
    "SliderCaptchaLayout",
    "load_config",
]
