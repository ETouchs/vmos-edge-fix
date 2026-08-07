"""点选与滑动验证码的统一识别服务。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from .click import (
    CaptchaLayout,
    CaptchaLayoutDetector,
    CaptchaMatchResult,
    CaptchaMatcher,
    ImageModel,
)
from ..vision.ocr import create_ocr_engine, run_ocr
from .slider import SliderCaptchaDetector, SliderCaptchaLayout


PixelPoint = tuple[int, int]


class CaptchaType(str, Enum):
    """公共识别服务支持的验证码类型。"""

    CLICK = "click"
    SLIDER = "slider"


@dataclass(frozen=True)
class ClickPointResult:
    """一个目标对应的有序点击点及模型置信度。"""

    order: int
    candidate_id: str
    point: PixelPoint
    confidence: float


@dataclass(frozen=True)
class ClickCaptchaResult:
    """点选验证码识别结果；不包含任何设备操作。"""

    captcha_type: CaptchaType
    click_points: tuple[ClickPointResult, ...]
    confidence: float
    confirm_point: PixelPoint
    refresh_point: PixelPoint
    digest: str
    layout: CaptchaLayout
    match_result: CaptchaMatchResult


@dataclass(frozen=True)
class SliderCaptchaResult:
    """滑块验证码识别结果；距离为终点相对起点的水平像素位移。"""

    captcha_type: CaptchaType
    start: PixelPoint
    end: PixelPoint
    distance: int
    target_point: PixelPoint
    refresh_point: PixelPoint
    confidence: float
    layout: SliderCaptchaLayout


class CaptchaSolver:
    """统一识别点选或滑动验证码，构造时注入可选 OCR 和视觉模型。"""

    def __init__(
        self,
        image_model: ImageModel | None = None,
        ocr_engine: Any | None = None,
        ocr_min_score: float = 0.5,
    ) -> None:
        if not 0 <= ocr_min_score <= 1:
            raise ValueError("ocr_min_score 必须在 0 到 1 之间")
        self.image_model = image_model
        self.ocr_engine = ocr_engine
        self.ocr_min_score = ocr_min_score
        self.click_detector = CaptchaLayoutDetector()
        self.click_matcher = CaptchaMatcher(image_model) if image_model else None
        self.slider_detector = SliderCaptchaDetector()

    def solve(
        self,
        image: bytes,
        captcha_type: CaptchaType,
    ) -> ClickCaptchaResult | SliderCaptchaResult:
        """根据图片和验证码类型返回点、距离及诊断信息。"""
        try:
            normalized_type = CaptchaType(captcha_type)
        except (TypeError, ValueError) as exc:
            raise RuntimeError(f"不支持的验证码类型：{captcha_type!r}") from exc
        if normalized_type is CaptchaType.SLIDER:
            return self._solve_slider(image)
        return self._solve_click(image)

    def _solve_click(self, image: bytes) -> ClickCaptchaResult:
        if self.click_matcher is None:
            raise RuntimeError("点选验证码识别未配置视觉模型")
        try:
            engine = self.ocr_engine or create_ocr_engine()
            self.ocr_engine = engine
            lines = run_ocr(image, self.ocr_min_score, engine)
            layout = self.click_detector.detect(image, lines)
            match_result, _ = self.click_matcher.match(layout)
        except Exception as exc:
            raise RuntimeError(f"点选验证码识别失败：{exc}") from exc
        candidates = {
            candidate.candidate_id: candidate for candidate in layout.candidates
        }
        points = tuple(
            ClickPointResult(
                match.order,
                match.candidate_id,
                candidates[match.candidate_id].anchor,
                match.confidence,
            )
            for match in match_result.matches
        )
        return ClickCaptchaResult(
            CaptchaType.CLICK,
            points,
            match_result.confidence,
            _bbox_center(layout.confirm_bbox),
            _bbox_center(layout.refresh_bbox),
            layout.digest,
            layout,
            match_result,
        )

    def _solve_slider(self, image: bytes) -> SliderCaptchaResult:
        try:
            layout = self.slider_detector.detect(image)
        except Exception as exc:
            raise RuntimeError(f"滑块验证码识别失败：{exc}") from exc
        return SliderCaptchaResult(
            CaptchaType.SLIDER,
            layout.slider_start,
            layout.slider_end,
            layout.horizontal_offset,
            layout.target_center,
            layout.refresh_point,
            layout.confidence,
            layout,
        )


def _bbox_center(bbox: tuple[int, int, int, int]) -> PixelPoint:
    """返回像素框中心点。"""
    return round((bbox[0] + bbox[2]) / 2), round((bbox[1] + bbox[3]) / 2)
