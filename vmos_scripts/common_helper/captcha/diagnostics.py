"""验证码识别结果的可视化诊断图生成。"""

from __future__ import annotations

import io
from typing import Any

from .solver import ClickCaptchaResult, SliderCaptchaResult


PixelPoint = tuple[int, int]


def _draw_box(
    draw: Any,
    bbox: tuple[int, int, int, int],
    color: str,
    label: str,
) -> None:
    """绘制检测框和标签。"""
    draw.rectangle(bbox, outline=color, width=4)
    draw.text((bbox[0] + 4, max(0, bbox[1] - 20)), label, fill=color)


def _draw_point(draw: Any, point: PixelPoint, color: str, label: str) -> None:
    """绘制空心圆、十字和坐标标签。"""
    x, y = point
    radius = 14
    draw.ellipse(
        (x - radius, y - radius, x + radius, y + radius),
        outline=color,
        width=4,
    )
    draw.line((x - radius, y, x + radius, y), fill=color, width=3)
    draw.line((x, y - radius, x, y + radius), fill=color, width=3)
    draw.text((x + radius + 3, y - radius), label, fill=color)


def annotate_captcha_result(
    source: Any,
    result: ClickCaptchaResult | SliderCaptchaResult,
    actual_click_points: tuple[tuple[int, PixelPoint], ...] | None = None,
) -> Any:
    """生成与批量样本验证一致的标注图。

    ``actual_click_points`` 用于运行时覆盖识别锚点，确保标注的是加入随机偏移后
    真正将要发送给设备的坐标；离线样本验证不传时仍标注识别结果锚点。
    """
    from PIL import ImageDraw

    annotated = source.copy()
    draw = ImageDraw.Draw(annotated)
    if isinstance(result, ClickCaptchaResult):
        layout = result.layout
        _draw_box(draw, layout.modal_bbox, "white", "modal")
        _draw_box(draw, layout.target_bbox, "yellow", "target")
        _draw_box(draw, layout.image_bbox, "deepskyblue", "captcha image")
        selected = {point.candidate_id: point.order for point in result.click_points}
        for candidate in layout.candidates:
            _draw_box(
                draw,
                candidate.bbox,
                "magenta" if candidate.candidate_id in selected else "deepskyblue",
                candidate.candidate_id,
            )
        points = actual_click_points or tuple(
            (point.order, point.point) for point in result.click_points
        )
        for order, point in points:
            _draw_point(draw, point, "red", f"click {order + 1}")
        _draw_point(draw, result.confirm_point, "lime", "confirm")
        _draw_point(draw, result.refresh_point, "orange", "refresh")
    else:
        layout = result.layout
        _draw_box(draw, layout.modal_bbox, "white", "modal")
        _draw_box(draw, layout.image_bbox, "deepskyblue", "captcha image")
        _draw_box(draw, layout.piece_bbox, "yellow", "piece")
        _draw_box(draw, layout.target_bbox, "cyan", "gap")
        _draw_point(draw, result.start, "red", "start")
        _draw_point(draw, result.end, "lime", "end")
        _draw_point(draw, result.target_point, "cyan", "gap")
        _draw_point(draw, result.refresh_point, "orange", "refresh")
        draw.line((*result.start, *result.end), fill="lime", width=5)
    return annotated


def render_captcha_annotation(
    image: bytes,
    result: ClickCaptchaResult | SliderCaptchaResult,
    actual_click_points: tuple[tuple[int, PixelPoint], ...] | None = None,
) -> bytes:
    """把截图与识别结果渲染成 PNG 标注图，不修改原始图片。"""
    from PIL import Image

    with Image.open(io.BytesIO(image)) as source:
        annotated = annotate_captcha_result(
            source.convert("RGB"),
            result,
            actual_click_points,
        )
    output = io.BytesIO()
    annotated.save(output, format="PNG")
    return output.getvalue()
