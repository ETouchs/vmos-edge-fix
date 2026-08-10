"""与具体应用无关的公共脚本能力。

具体实现按 ``vision`` 与 ``captcha`` 能力分包；跨场景使用时优先从本模块导入，
避免业务代码依赖内部目录结构。
"""

from .vision import (
    DashScopeImageModel,
    ImageModelResponse,
    OcrLine,
    create_ocr_engine,
    image_sha256,
    png_data_url,
    png_size,
    run_ocr,
)
from .captcha import (
    CAPTCHA_TEXT_MAP,
    CaptchaSolver,
    CaptchaType,
    ClickCaptchaResult,
    ClickPointResult,
    SliderCaptchaResult,
    annotate_captcha_result,
    matches_captcha_text,
    normalize_captcha_text,
    render_captcha_annotation,
)

__all__ = [
    "DashScopeImageModel",
    "ImageModelResponse",
    "OcrLine",
    "image_sha256",
    "create_ocr_engine",
    "png_data_url",
    "png_size",
    "run_ocr",
    "CAPTCHA_TEXT_MAP",
    "CaptchaSolver",
    "CaptchaType",
    "ClickCaptchaResult",
    "ClickPointResult",
    "SliderCaptchaResult",
    "annotate_captcha_result",
    "matches_captcha_text",
    "normalize_captcha_text",
    "render_captcha_annotation",
]
