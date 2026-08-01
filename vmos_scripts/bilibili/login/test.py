"""用本地截图验证登录滑块识别，并输出坐标标注图。"""

from __future__ import annotations

import io
import json
import logging
import os
import unittest
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bilibili.login.helper import SliderCaptchaDetector
from bilibili.login.main import configure_logging


LOGGER = logging.getLogger(__name__)
IMAGE_ENV = "BILIBILI_LOGIN_TEST_IMAGE"
OUTPUT_ENV = "BILIBILI_LOGIN_TEST_OUTPUT"


@dataclass(frozen=True)
class VisualValidationResult:
    """单张本地图的滑块识别结果和标注图路径。"""

    image_path: Path
    output_path: Path
    confidence: float
    piece_center: tuple[int, int]
    target_center: tuple[int, int]
    slider_start: tuple[int, int]
    slider_end: tuple[int, int]
    refresh_point: tuple[int, int]


def _png_bytes_and_image(path: Path) -> tuple[bytes, Any]:
    """读取常见图片，并在内存中转换成 RGB PNG。"""
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("未安装 Pillow，请安装 requirements.txt") from exc
    try:
        with Image.open(path) as source:
            image = source.convert("RGB")
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"无法读取测试图片 {path}：{exc}") from exc
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue(), image


def _draw_box(
    draw: Any,
    bbox: tuple[int, int, int, int],
    color: str,
    label: str,
    line_width: int,
) -> None:
    """绘制边界框和标签。"""
    draw.rectangle(bbox, outline=color, width=line_width)
    draw.text((bbox[0] + 3, max(0, bbox[1] - 18)), label, fill=color)


def _draw_point(
    draw: Any,
    point: tuple[int, int],
    color: str,
    label: str,
    radius: int,
) -> None:
    """用空心圆、十字和标签标出坐标，避免遮挡原始控件。"""
    x, y = point
    draw.ellipse(
        (x - radius, y - radius, x + radius, y + radius),
        outline=color,
        width=max(3, radius // 4),
    )
    draw.line((x - radius, y, x + radius, y), fill=color, width=2)
    draw.line((x, y - radius, x, y + radius), fill=color, width=2)
    draw.text((x + radius + 4, y - radius), label, fill=color)


def validate_local_image(
    image_path: Path,
    output_path: Path,
) -> VisualValidationResult:
    """执行正式本地检测但不连接设备，并生成滑块坐标标注图。"""
    from PIL import ImageDraw

    png, source_image = _png_bytes_and_image(image_path)
    layout = SliderCaptchaDetector().detect(png)
    annotated = source_image.copy()
    draw = ImageDraw.Draw(annotated)
    width, height = annotated.size
    line_width = max(3, round(min(width, height) / 220))
    radius = max(12, round(min(width, height) / 55))

    _draw_box(draw, layout.modal_bbox, "#ffffff", "captcha modal", line_width)
    _draw_box(draw, layout.image_bbox, "#5aa9ff", "captcha image", line_width)
    _draw_box(draw, layout.piece_bbox, "#ffd60a", "puzzle piece", line_width)
    _draw_box(draw, layout.target_bbox, "#00d5ff", "target gap", line_width)
    _draw_point(draw, layout.piece_center, "#ffd60a", "piece", radius)
    _draw_point(draw, layout.target_center, "#00d5ff", "gap", radius)
    _draw_point(draw, layout.slider_start, "#ff2d55", "swipe start", radius)
    _draw_point(draw, layout.slider_end, "#00d26a", "swipe end", radius)
    _draw_point(draw, layout.refresh_point, "#ff9500", "refresh", radius)
    draw.line(
        (*layout.slider_start, *layout.slider_end),
        fill="#00d26a",
        width=line_width,
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    annotated.save(output_path, format="PNG")
    LOGGER.info(
        "登录验证码本地图验证完成：input=%s output=%s start=%s "
        "target=%s end=%s refresh=%s confidence=%.3f",
        image_path,
        output_path,
        layout.slider_start,
        layout.target_center,
        layout.slider_end,
        layout.refresh_point,
        layout.confidence,
    )
    return VisualValidationResult(
        image_path,
        output_path,
        layout.confidence,
        layout.piece_center,
        layout.target_center,
        layout.slider_start,
        layout.slider_end,
        layout.refresh_point,
    )


def _input_images(path: Path) -> list[Path]:
    """把单图或目录展开成稳定排序的本地测试图片列表。"""
    if path.is_file():
        return [path]
    if not path.is_dir():
        raise RuntimeError(f"测试图片路径不存在：{path}")
    images = sorted(
        (
            child
            for child in path.iterdir()
            if child.is_file()
            and child.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
        ),
        key=lambda child: child.name,
    )
    if not images:
        raise RuntimeError(f"测试目录中没有可识别图片：{path}")
    return images


class LocalImageCaptchaValidationTest(unittest.TestCase):
    """显式提供本地图或目录时批量识别并输出坐标标注。"""

    def test_given_images_and_render_slider_points(self) -> None:
        image_value = os.getenv(IMAGE_ENV, "").strip()
        if not image_value:
            self.skipTest(f"未设置 {IMAGE_ENV}，跳过真实本地图识别")
        source = Path(image_value).expanduser().resolve()
        images = _input_images(source)
        output_value = os.getenv(OUTPUT_ENV, "").strip()
        configured_output = (
            Path(output_value).expanduser().resolve()
            if output_value
            else None
        )
        results: list[VisualValidationResult] = []
        for image_path in images:
            if configured_output is None:
                output_path = image_path.with_name(
                    image_path.stem + ".bilibili-login-slider.png"
                )
            elif len(images) == 1 and configured_output.suffix.lower() == ".png":
                output_path = configured_output
            else:
                output_path = configured_output / (
                    image_path.stem + ".bilibili-login-slider.png"
                )
            results.append(validate_local_image(image_path, output_path))

        print(
            json.dumps(
                [
                    {
                        "input": str(result.image_path),
                        "confidence": round(result.confidence, 4),
                        "piece_center": result.piece_center,
                        "target_center": result.target_center,
                        "slider_start": result.slider_start,
                        "slider_end": result.slider_end,
                        "refresh": result.refresh_point,
                        "output": str(result.output_path),
                    }
                    for result in results
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
        self.assertTrue(all(result.output_path.is_file() for result in results))


if __name__ == "__main__":
    configure_logging("INFO")
    unittest.main()
