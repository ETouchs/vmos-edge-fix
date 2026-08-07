#!/usr/bin/env python3
"""批量验证公共验证码服务并输出标注图与 JSON 汇总。"""

from __future__ import annotations

import argparse
import io
import json
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bilibili.login.helper import load_config as load_login_config  # noqa: E402
from bilibili.quiz.helper import load_config as load_quiz_config  # noqa: E402
from common_helper import (  # noqa: E402
    CaptchaSolver,
    CaptchaType,
    ClickCaptchaResult,
    DashScopeImageModel,
    SliderCaptchaResult,
    create_ocr_engine,
)


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def parse_arguments() -> argparse.Namespace:
    """解析测试集、配置和结果父目录。"""
    parser = argparse.ArgumentParser(description="批量验证点选与滑动验证码")
    parser.add_argument("--input", type=Path, required=True, help="测试集根目录")
    parser.add_argument(
        "--output-parent",
        type=Path,
        required=True,
        help="结果目录的父目录",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("bilibili/quiz/config.yaml"),
        help="Quiz 本地配置，用于 OCR、视觉模型和置信度阈值",
    )
    parser.add_argument(
        "--login-config",
        type=Path,
        default=Path("bilibili/login/config.template.yaml"),
        help="Login 配置，用于滑动置信度阈值",
    )
    return parser.parse_args()


def image_png(path: Path) -> tuple[bytes, Any]:
    """读取常见图片，并在内存中统一为 RGB PNG。"""
    from PIL import Image

    with Image.open(path) as source:
        image = source.convert("RGB")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue(), image


def sample_type(path: Path) -> CaptchaType:
    """根据测试集分类目录判断验证码类型。"""
    names = "/".join(path.parts).casefold()
    if "点选" in names or "click" in names:
        return CaptchaType.CLICK
    if "滑动" in names or "slider" in names:
        return CaptchaType.SLIDER
    raise RuntimeError(f"无法从目录名判断验证码类型：{path}")


def draw_box(draw: Any, bbox: tuple[int, int, int, int], color: str, label: str) -> None:
    """绘制检测框和标签。"""
    draw.rectangle(bbox, outline=color, width=4)
    draw.text((bbox[0] + 4, max(0, bbox[1] - 20)), label, fill=color)


def draw_point(draw: Any, point: tuple[int, int], color: str, label: str) -> None:
    """绘制空心圆、十字和坐标标签。"""
    x, y = point
    radius = 14
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), outline=color, width=4)
    draw.line((x - radius, y, x + radius, y), fill=color, width=3)
    draw.line((x, y - radius, x, y + radius), fill=color, width=3)
    draw.text((x + radius + 3, y - radius), label, fill=color)


def annotate(source: Any, result: ClickCaptchaResult | SliderCaptchaResult) -> Any:
    """根据联合结果生成点选或滑动标注图。"""
    from PIL import ImageDraw

    annotated = source.copy()
    draw = ImageDraw.Draw(annotated)
    if isinstance(result, ClickCaptchaResult):
        layout = result.layout
        draw_box(draw, layout.modal_bbox, "white", "modal")
        draw_box(draw, layout.target_bbox, "yellow", "target")
        draw_box(draw, layout.image_bbox, "deepskyblue", "captcha image")
        selected = {point.candidate_id: point.order for point in result.click_points}
        for candidate in layout.candidates:
            draw_box(
                draw,
                candidate.bbox,
                "magenta" if candidate.candidate_id in selected else "deepskyblue",
                candidate.candidate_id,
            )
        for point in result.click_points:
            draw_point(draw, point.point, "red", f"click {point.order + 1}")
        draw_point(draw, result.confirm_point, "lime", "confirm")
        draw_point(draw, result.refresh_point, "orange", "refresh")
    else:
        layout = result.layout
        draw_box(draw, layout.modal_bbox, "white", "modal")
        draw_box(draw, layout.image_bbox, "deepskyblue", "captcha image")
        draw_box(draw, layout.piece_bbox, "yellow", "piece")
        draw_box(draw, layout.target_bbox, "cyan", "gap")
        draw_point(draw, result.start, "red", "start")
        draw_point(draw, result.end, "lime", "end")
        draw_point(draw, result.target_point, "cyan", "gap")
        draw_point(draw, result.refresh_point, "orange", "refresh")
        draw.line((*result.start, *result.end), fill="lime", width=5)
    return annotated


def result_json(
    result: ClickCaptchaResult | SliderCaptchaResult,
    accepted: bool,
) -> dict[str, Any]:
    """将公共结果转换为可审查 JSON。"""
    if isinstance(result, ClickCaptchaResult):
        return {
            "accepted": accepted,
            "confidence": round(result.confidence, 4),
            "click_points": [
                {
                    "order": point.order,
                    "candidate_id": point.candidate_id,
                    "point": {"x": point.point[0], "y": point.point[1]},
                    "confidence": round(point.confidence, 4),
                }
                for point in result.click_points
            ],
            "confirm_point": {"x": result.confirm_point[0], "y": result.confirm_point[1]},
            "refresh_point": {"x": result.refresh_point[0], "y": result.refresh_point[1]},
            "digest": result.digest,
            "target_count": result.layout.target_count,
            "candidate_count": len(result.layout.candidates),
        }
    return {
        "accepted": accepted,
        "confidence": round(result.confidence, 4),
        "distance": result.distance,
        "start": {"x": result.start[0], "y": result.start[1]},
        "end": {"x": result.end[0], "y": result.end[1]},
        "target_point": {"x": result.target_point[0], "y": result.target_point[1]},
        "refresh_point": {"x": result.refresh_point[0], "y": result.refresh_point[1]},
    }


def main() -> int:
    """执行全量样本识别，单图失败不阻断其余样本。"""
    args = parse_arguments()
    source_root = args.input.expanduser().resolve()
    output_root = args.output_parent.expanduser().resolve() / (
        "验证码测试结果_" + datetime.now().strftime("%Y%m%d_%H%M%S")
    )
    quiz_config = load_quiz_config(args.config.expanduser().resolve())
    login_config = load_login_config(args.login_config.expanduser().resolve())
    api_key = quiz_config.captcha_model.api_key or os.getenv("DASHSCOPE_API_KEY", "")
    model = DashScopeImageModel(
        api_key,
        quiz_config.captcha_model.base_url,
        quiz_config.captcha_model.name,
        quiz_config.captcha_model.timeout,
    )
    solver = CaptchaSolver(model, create_ocr_engine(), quiz_config.ocr.min_score)
    images = sorted(
        path for path in source_root.rglob("*")
        if path.is_file() and path.suffix.casefold() in IMAGE_SUFFIXES
    )
    output_root.mkdir(parents=True, exist_ok=False)
    records: list[dict[str, Any]] = []
    for path in images:
        relative = path.relative_to(source_root)
        captcha_type = sample_type(relative)
        output_path = output_root / relative.parent / f"{path.stem}.annotated.png"
        started = time.monotonic()
        record: dict[str, Any] = {
            "input": str(path),
            "type": captcha_type.value,
            "output": str(output_path),
        }
        try:
            image, source = image_png(path)
            result = solver.solve(image, captcha_type)
            accepted = (
                result.confidence >= login_config.captcha.min_confidence
                if isinstance(result, SliderCaptchaResult)
                else result.confidence >= quiz_config.captcha_model.min_confidence
                and all(
                    point.confidence >= quiz_config.captcha_model.min_match_confidence
                    for point in result.click_points
                )
            )
            output_path.parent.mkdir(parents=True, exist_ok=True)
            annotate(source, result).save(output_path, format="PNG")
            if isinstance(result, ClickCaptchaResult):
                model_path = output_path.with_name(path.stem + ".model-input.png")
                model_path.write_bytes(result.layout.model_image)
                record["model_input"] = str(model_path)
            record.update({"success": True, **result_json(result, accepted)})
        except Exception as exc:
            record.update({"success": False, "accepted": False, "error": str(exc)})
            logging.exception("样本识别失败：%s", path)
        record["elapsed_seconds"] = round(time.monotonic() - started, 3)
        records.append(record)
        print(json.dumps(record, ensure_ascii=False))
    summary = {
        "input_root": str(source_root),
        "output_root": str(output_root),
        "total": len(records),
        "success": sum(bool(item["success"]) for item in records),
        "accepted": sum(bool(item["accepted"]) for item in records),
        "failed": sum(not bool(item["success"]) for item in records),
        "results": records,
    }
    (output_root / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps({key: summary[key] for key in ("output_root", "total", "success", "accepted", "failed")}, ensure_ascii=False))
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    raise SystemExit(main())
