"""与具体应用无关的公共脚本能力。"""

from .image_ocr import OcrLine, create_ocr_engine, png_size, run_ocr

__all__ = ["OcrLine", "create_ocr_engine", "png_size", "run_ocr"]
