"""用指定本地图验证混合识别，并输出正式逻辑的点击点标注图。"""

from __future__ import annotations

import io
import json
import logging
import os
import random
import unittest
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bilibili.quiz.helper import (
    CaptchaLayoutDetector,
    CaptchaMatcher,
    QuizAnswerModel,
    build_question_identity,
    detect_early_submit,
    detect_nickname_dialog,
    detect_promotion_success,
    detect_quiz_complete,
    extract_quiz,
    join_ocr_text,
    load_config,
    lookup_question_bank_read_only,
    page_kind,
    random_ocr_click_point,
    random_pixel_click,
    recover_unlock_with_nickname,
)
from bilibili.quiz.main import configure_logging
from common_helper import DashScopeImageModel, create_ocr_engine, run_ocr


LOGGER = logging.getLogger(__name__)
IMAGE_ENV = "BILIBILI_QUIZ_TEST_IMAGE"
CONFIG_ENV = "BILIBILI_QUIZ_TEST_CONFIG"
OUTPUT_ENV = "BILIBILI_QUIZ_TEST_OUTPUT"


@dataclass(frozen=True)
class VisualValidationResult:
    """单张本地图的页面类型、点击计划和输出路径。"""

    page_type: str
    decision: dict[str, Any]
    click_points: tuple[dict[str, Any], ...]
    output_path: Path
    model_input_path: Path | None


def _png_bytes_and_image(path: Path) -> tuple[bytes, Any]:
    """读取常见图片并在内存中转换为 RGB PNG。"""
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
    """绘制像素边界框和标签。"""
    draw.rectangle(bbox, outline=color, width=line_width)
    draw.text((bbox[0] + 3, max(0, bbox[1] - 16)), label, fill=color)


def _draw_click(draw: Any, x: int, y: int, color: str, radius: int) -> None:
    """用实心圆和十字绘制实际计划点击点。"""
    draw.ellipse(
        (x - radius, y - radius, x + radius, y + radius),
        fill=color,
        outline="white",
        width=max(1, radius // 3),
    )
    draw.line((x - radius * 2, y, x + radius * 2, y), fill=color, width=2)
    draw.line((x, y - radius * 2, x, y + radius * 2), fill=color, width=2)


def validate_local_image(
    image_path: Path,
    config_path: Path,
    output_path: Path,
) -> VisualValidationResult:
    """执行正式 OCR/模型决策但不连接设备、不写题库，并生成标注图。"""
    from PIL import ImageDraw

    config = load_config(config_path)
    configure_logging(config.logging.level)
    png, source_image = _png_bytes_and_image(image_path)
    width, height = source_image.size
    engine = create_ocr_engine()
    lines = run_ocr(png, config.ocr.min_score, engine)
    kind = page_kind(lines, height)
    if kind == "quiz_complete":
        recovered_target = recover_unlock_with_nickname(
            png,
            lines,
            config.ocr.min_score,
            engine,
        )
        if recovered_target is not None:
            lines = [*lines, recovered_target]
            kind = "promotion_success"
    annotated = source_image.copy()
    draw = ImageDraw.Draw(annotated)
    line_width = max(2, round(min(width, height) / 250))
    radius = max(5, round(min(width, height) / 100))
    random.seed(
        config.execution.random_seed
        if config.execution.random_seed is not None
        else 0
    )
    clicks: list[dict[str, Any]] = []
    decision: dict[str, Any] = {"type": kind}
    model_input_path: Path | None = None
    fallback_key = os.getenv("DASHSCOPE_API_KEY", "")

    if kind == "question":
        question_lines, options = extract_quiz(
            lines,
            height,
            config.ocr.option_count,
        )
        identity = build_question_identity(
            join_ocr_text(question_lines),
            [option.text for option in options],
        )
        hit = lookup_question_bank_read_only(config.question_bank.path, identity)
        if hit is not None:
            selected_index = hit.answer_index
            source = "question_bank"
            confidence = 1.0
        else:
            answer_model = QuizAnswerModel(
                config.answer_model.api_key or fallback_key,
                config.answer_model.base_url,
                config.answer_model.name,
                config.answer_model.timeout,
            )
            answer = answer_model.choose(
                {
                    "question": identity.question_raw,
                    "options": [
                        {"index": index, "text": option.text}
                        for index, option in enumerate(options)
                    ],
                }
            )
            selected_index = answer.answer_index
            source = "answer_model"
            confidence = answer.confidence
        for index, option in enumerate(options):
            _draw_box(
                draw,
                (option.left, option.top, option.right, option.bottom),
                "#00d26a" if index == selected_index else "#5aa9ff",
                f"option {index}",
                line_width,
            )
        selected = options[selected_index]
        x, y = random_ocr_click_point(
            selected,
            config.click.jitter,
            width,
            height,
        )
        if confidence >= config.answer_model.min_confidence:
            _draw_click(draw, x, y, "#ff2d55", radius)
            clicks.append(
                {
                    "action": "answer",
                    "index": selected_index,
                    "text": selected.text,
                    "point": {"x": x, "y": y},
                }
            )
        decision.update(
            {
                "question_key": identity.key,
                "source": source,
                "answer_index": selected_index,
                "answer": selected.text,
                "confidence": confidence,
            }
        )

    elif kind == "captcha":
        detector = CaptchaLayoutDetector()
        layout = detector.detect(png, lines)
        image_model = DashScopeImageModel(
            config.captcha_model.api_key or fallback_key,
            config.captcha_model.base_url,
            config.captcha_model.name,
            config.captcha_model.timeout,
        )
        result, cache_hit = CaptchaMatcher(image_model).match(layout)
        _draw_box(draw, layout.modal_bbox, "#ffffff", "modal", line_width)
        _draw_box(draw, layout.target_bbox, "#ffd60a", "target", line_width)
        _draw_box(draw, layout.image_bbox, "#5aa9ff", "captcha image", line_width)
        candidate_map = {
            candidate.candidate_id: candidate for candidate in layout.candidates
        }
        selected_ids = {
            match.candidate_id for match in result.matches
        }
        for candidate in layout.candidates:
            _draw_box(
                draw,
                candidate.bbox,
                "#a855f7" if candidate.candidate_id in selected_ids else "#5aa9ff",
                candidate.candidate_id,
                line_width,
            )
        _draw_box(draw, layout.confirm_bbox, "#00d26a", "confirm", line_width)
        _draw_box(draw, layout.refresh_bbox, "#ff9500", "refresh", line_width)

        valid = (
            result.confidence >= config.captcha_model.min_confidence
            and all(
                match.confidence
                >= config.captcha_model.min_match_confidence
                for match in result.matches
            )
        )
        if valid:
            for match in result.matches:
                candidate = candidate_map[match.candidate_id]
                x, y = random_pixel_click(
                    candidate.bbox,
                    candidate.anchor,
                    config.click.jitter,
                    width,
                    height,
                )
                _draw_click(draw, x, y, "#ff2d55", radius)
                clicks.append(
                    {
                        "action": "captcha",
                        "order": match.order,
                        "candidate_id": match.candidate_id,
                        "point": {"x": x, "y": y},
                    }
                )
            x, y = random_pixel_click(
                layout.confirm_bbox,
                None,
                config.click.jitter,
                width,
                height,
            )
            _draw_click(draw, x, y, "#00d26a", radius)
            clicks.append(
                {"action": "confirm", "point": {"x": x, "y": y}}
            )
        else:
            x, y = random_pixel_click(
                layout.refresh_bbox,
                None,
                config.click.jitter,
                width,
                height,
            )
            _draw_click(draw, x, y, "#ff9500", radius)
            clicks.append(
                {"action": "refresh", "point": {"x": x, "y": y}}
            )
        model_input_path = output_path.with_name(
            output_path.stem + ".model-input.png"
        )
        model_input_path.parent.mkdir(parents=True, exist_ok=True)
        model_input_path.write_bytes(layout.model_image)
        decision.update(
            {
                "confidence": result.confidence,
                "matches": [
                    {
                        "order": match.order,
                        "candidate_id": match.candidate_id,
                        "confidence": match.confidence,
                    }
                    for match in result.matches
                ],
                "reason": result.reason,
                "target_count": layout.target_count,
                "candidate_count": len(layout.candidates),
                "cache_hit": cache_hit,
                "digest": layout.digest,
            }
        )

    elif kind == "early_submit":
        target = detect_early_submit(lines, height)
        assert target is not None
        bbox = (target.left, target.top, target.right, target.bottom)
        _draw_box(draw, bbox, "#ff9500", "early submit", line_width)
        x, y = random_ocr_click_point(
            target,
            config.click.jitter,
            width,
            height,
        )
        _draw_click(draw, x, y, "#ff2d55", radius)
        clicks.append(
            {"action": "early_submit", "point": {"x": x, "y": y}}
        )
        decision["text"] = target.text

    elif kind == "promotion_success":
        target = detect_promotion_success(lines)
        if target is None:
            raise RuntimeError("晋级成功页未识别到设置昵称入口")
        bbox = (target.left, target.top, target.right, target.bottom)
        _draw_box(draw, bbox, "#ff9500", "set nickname", line_width)
        x, y = random_ocr_click_point(
            target,
            config.click.jitter,
            width,
            height,
        )
        _draw_click(draw, x, y, "#ff2d55", radius)
        clicks.append(
            {"action": "open_nickname_dialog", "point": {"x": x, "y": y}}
        )
        decision["text"] = target.text

    elif kind == "nickname_dialog":
        dialog = detect_nickname_dialog(lines)
        if dialog is None:
            raise RuntimeError("昵称弹窗缺少输入框或确定按钮")
        answer_model = QuizAnswerModel(
            config.answer_model.api_key or fallback_key,
            config.answer_model.base_url,
            config.answer_model.name,
            config.answer_model.timeout,
        )
        nickname = answer_model.generate_nickname()
        for target, label, color, action in (
            (dialog.input_anchor, "nickname input", "#ffd60a", "focus_input"),
            (dialog.confirm_line, "nickname confirm", "#00d26a", "confirm"),
        ):
            bbox = (target.left, target.top, target.right, target.bottom)
            _draw_box(draw, bbox, color, label, line_width)
            x, y = random_ocr_click_point(
                target,
                config.click.jitter,
                width,
                height,
            )
            _draw_click(draw, x, y, color, radius)
            clicks.append({"action": action, "point": {"x": x, "y": y}})
        decision["nickname"] = nickname

    elif kind == "quiz_complete":
        target = detect_quiz_complete(lines)
        if target is None:
            raise RuntimeError("答题完成页联合特征校验失败")
        bbox = (target.left, target.top, target.right, target.bottom)
        _draw_box(draw, bbox, "#00d26a", "exit quiz", line_width)
        x, y = random_ocr_click_point(
            target,
            config.click.jitter,
            width,
            height,
        )
        _draw_click(draw, x, y, "#ff2d55", radius)
        clicks.append(
            {"action": "exit_quiz", "point": {"x": x, "y": y}}
        )
        decision["terminal"] = True

    output_path.parent.mkdir(parents=True, exist_ok=True)
    annotated.save(output_path, format="PNG")
    LOGGER.info(
        "本地图验证完成：type=%s output=%s model_input=%s clicks=%s",
        kind,
        output_path,
        model_input_path or "-",
        json.dumps(clicks, ensure_ascii=False),
    )
    return VisualValidationResult(
        kind,
        decision,
        tuple(clicks),
        output_path,
        model_input_path,
    )


class LocalImageModelValidationTest(unittest.TestCase):
    """显式提供环境变量时验证单张本地图并输出点击标注。"""

    def test_given_image_and_render_click_points(self) -> None:
        image_value = os.getenv(IMAGE_ENV, "").strip()
        if not image_value:
            self.skipTest(f"未设置 {IMAGE_ENV}，跳过真实本地图模型调用")
        config_value = os.getenv(CONFIG_ENV, "").strip()
        config_path = Path(config_value) if config_value else Path(__file__).with_name(
            "config.yaml"
        )
        image_path = Path(image_value).expanduser().resolve()
        output_value = os.getenv(OUTPUT_ENV, "").strip()
        output_path = (
            Path(output_value).expanduser().resolve()
            if output_value
            else image_path.with_name(
                image_path.stem + ".bilibili-quiz-clicks.png"
            )
        )
        result = validate_local_image(
            image_path,
            config_path.expanduser().resolve(),
            output_path,
        )
        print(
            json.dumps(
                {
                    "type": result.page_type,
                    "decision": result.decision,
                    "click_points": result.click_points,
                    "output": str(result.output_path),
                    "model_input": (
                        str(result.model_input_path)
                        if result.model_input_path is not None
                        else None
                    ),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        self.assertTrue(result.output_path.is_file())
