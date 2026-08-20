"""通用点选验证码布局检测、候选卡片生成与视觉字形匹配。"""

from __future__ import annotations

import hashlib
import json
import logging
import random
import re
from dataclasses import dataclass
from typing import Any, Protocol

from ..vision.model import ImageModelResponse
from ..vision.ocr import OcrLine
from .text import matches_captcha_text


LOGGER = logging.getLogger(__name__)
CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)
MATCH_PROMPT = """\
你只负责完成一次点选验证码的字形、符号或图标匹配。

输入图片顶部 TARGET 区域是页面提示语右侧的目标字形、符号或图标，目标顺序从左到右。
下方 C1、C2……卡片来自验证码候选图，每张卡片对应原图中的一个可点击候选区域。

要求：
1. 不要转录或猜测文字含义，只比较实际轮廓、部件和整体外形。
2. 忽略灰色/彩色、旋转、缩放和描边差异。
3. 按 TARGET 从左到右返回对应 candidate_id；背景卡片不得匹配。
4. candidate_id 不得重复；不确定时降低 confidence，禁止编造不存在的 ID。
5. 只输出一个 JSON 对象，不要 Markdown 或额外文字。
6. 顶层只能包含 schema_version、confidence、matches、reason。
7. matches 每项只能包含 order、candidate_id、confidence，order 从 0 连续编号。
8. reason 只写简短匹配依据，不要转录目标文字或逐字展开分析。

格式：
{"schema_version":1,"confidence":0.95,"matches":[
{"order":0,"candidate_id":"C3","confidence":0.97},
{"order":1,"candidate_id":"C1","confidence":0.96}],
"reason":"按目标字形从左到右匹配"}
"""

PixelBBox = tuple[int, int, int, int]


@dataclass(frozen=True)
class CandidateRegion:
    """候选字符在原截图中的点击区域和颜色掩膜锚点。"""

    candidate_id: str
    bbox: PixelBBox
    anchor: tuple[int, int]
    score: float


@dataclass(frozen=True)
class CaptchaLayout:
    """从原截图本地检测出的验证码完整布局。"""

    modal_bbox: PixelBBox
    target_bbox: PixelBBox
    image_bbox: PixelBBox
    confirm_bbox: PixelBBox
    refresh_bbox: PixelBBox
    target_count: int
    candidates: tuple[CandidateRegion, ...]
    model_image: bytes
    digest: str


@dataclass(frozen=True)
class CaptchaMatch:
    """单个目标字形对应的候选 ID 与置信度。"""

    order: int
    candidate_id: str
    confidence: float


@dataclass(frozen=True)
class CaptchaMatchResult:
    """经过严格结构校验的验证码匹配结果。"""

    confidence: float
    matches: tuple[CaptchaMatch, ...]
    reason: str


class ImageModel(Protocol):
    """验证码匹配所需的最小视觉模型接口。"""

    def complete(self, image: bytes, prompt: str) -> ImageModelResponse:
        """发送组合图并返回文本响应。"""


def _bbox_from_rect(rect: tuple[int, int, int, int]) -> PixelBBox:
    x, y, width, height = rect
    return x, y, x + width, y + height


def _box_width(box: PixelBBox) -> int:
    return box[2] - box[0]


def _box_height(box: PixelBBox) -> int:
    return box[3] - box[1]


def _contains_bbox(outer: PixelBBox, inner: PixelBBox) -> bool:
    """返回 inner 是否完整位于 outer 内。"""
    return (
        outer[0] <= inner[0] < inner[2] <= outer[2]
        and outer[1] <= inner[1] < inner[3] <= outer[3]
    )


def _bbox_intersection_area(first: PixelBBox, second: PixelBBox) -> int:
    """返回两个像素框的交集面积。"""
    return max(0, min(first[2], second[2]) - max(first[0], second[0])) * max(
        0,
        min(first[3], second[3]) - max(first[1], second[1]),
    )


def _encode_png(cv2: Any, image: Any) -> bytes:
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise RuntimeError("OpenCV 无法编码验证码组合图")
    return encoded.tobytes()


class CaptchaLayoutDetector:
    """使用页面相对布局、颜色与轮廓生成候选字符卡片。"""

    def detect(self, image: bytes, lines: list[OcrLine]) -> CaptchaLayout:
        """检测验证码布局；任何质量门槛不满足时拒绝返回。"""
        try:
            import cv2
            import numpy as np
        except ImportError as exc:
            raise RuntimeError(
                "缺少 OpenCV/numpy，请先安装 requirements.txt"
            ) from exc

        raw = np.frombuffer(image, dtype=np.uint8)
        screen = cv2.imdecode(raw, cv2.IMREAD_COLOR)
        if screen is None:
            raise RuntimeError("OpenCV 无法解码截图")
        height, width = screen.shape[:2]
        prompt = next(
            (
                line
                for line in lines
                if matches_captcha_text(line.text, "click_prompt")
            ),
            None,
        )
        confirm_line = next(
            (
                line
                for line in lines
                if matches_captcha_text(line.text, "confirm")
            ),
            None,
        )
        if prompt is None or confirm_line is None:
            raise RuntimeError("OCR 未同时定位验证码提示行和确认按钮")

        hsv = cv2.cvtColor(screen, cv2.COLOR_BGR2HSV)
        white = (
            (hsv[:, :, 1] < 55) & (hsv[:, :, 2] > 190)
        ).astype(np.uint8) * 255
        modal_mask = cv2.morphologyEx(
            white,
            cv2.MORPH_CLOSE,
            np.ones((31, 31), np.uint8),
        )
        contours, _ = cv2.findContours(
            modal_mask,
            cv2.RETR_EXTERNAL,
            cv2.CHAIN_APPROX_SIMPLE,
        )
        prompt_center = (
            round((prompt.left + prompt.right) / 2),
            round((prompt.top + prompt.bottom) / 2),
        )
        modal_rects = []
        for contour in contours:
            rect = cv2.boundingRect(contour)
            x, y, rect_width, rect_height = rect
            if (
                x <= prompt_center[0] <= x + rect_width
                and y <= prompt_center[1] <= y + rect_height
                and rect_width >= width * 0.6
                and rect_height >= height * 0.25
            ):
                modal_rects.append(rect)
        if not modal_rects:
            raise RuntimeError("未检测到包含提示行的白色验证码弹窗")
        modal_rect = max(modal_rects, key=lambda value: value[2] * value[3])
        modal_bbox = _bbox_from_rect(modal_rect)

        mx, my, mw, mh = modal_rect
        non_white = 255 - white
        search = np.zeros_like(non_white)
        top = max(my, prompt.bottom)
        bottom = min(my + mh, confirm_line.top)
        search[top:bottom, mx : mx + mw] = non_white[top:bottom, mx : mx + mw]
        search = cv2.morphologyEx(
            search,
            cv2.MORPH_CLOSE,
            np.ones((11, 11), np.uint8),
        )
        contours, _ = cv2.findContours(
            search,
            cv2.RETR_EXTERNAL,
            cv2.CHAIN_APPROX_SIMPLE,
        )
        photo_rects = [
            cv2.boundingRect(contour)
            for contour in contours
            if cv2.boundingRect(contour)[2] >= mw * 0.6
            and cv2.boundingRect(contour)[3] >= mh * 0.3
        ]
        if not photo_rects:
            raise RuntimeError("未检测到验证码候选图片矩形")
        image_rect = max(photo_rects, key=lambda value: value[2] * value[3])
        image_bbox = _bbox_from_rect(image_rect)

        footer = np.zeros_like(non_white)
        footer_top = image_bbox[3]
        footer[footer_top : my + mh, mx : mx + mw] = non_white[
            footer_top : my + mh,
            mx : mx + mw,
        ]
        footer = cv2.morphologyEx(
            footer,
            cv2.MORPH_CLOSE,
            np.ones((9, 9), np.uint8),
        )
        contours, _ = cv2.findContours(
            footer,
            cv2.RETR_EXTERNAL,
            cv2.CHAIN_APPROX_SIMPLE,
        )
        confirm_rects = [
            cv2.boundingRect(contour)
            for contour in contours
            if cv2.boundingRect(contour)[0] >= mx + mw * 0.5
            and cv2.boundingRect(contour)[2] >= mw * 0.2
            and cv2.boundingRect(contour)[3] >= mh * 0.05
        ]
        if not confirm_rects:
            raise RuntimeError("未通过轮廓检测到确认按钮")
        confirm_bbox = _bbox_from_rect(
            max(confirm_rects, key=lambda value: value[2] * value[3])
        )

        refresh_roi = (
            round(mx + mw * 0.13),
            footer_top,
            round(mx + mw * 0.25),
            my + mh,
        )
        rx1, ry1, rx2, ry2 = refresh_roi
        refresh_pixels = footer[ry1:ry2, rx1:rx2]
        points = cv2.findNonZero(refresh_pixels)
        if points is None or len(points) < 80:
            raise RuntimeError("未通过按钮轮廓检测到刷新入口")
        rx, ry, rw, rh = cv2.boundingRect(points)
        refresh_bbox = (
            rx1 + rx,
            ry1 + ry,
            rx1 + rx + rw,
            ry1 + ry + rh,
        )
        if _box_width(refresh_bbox) < 20 or _box_height(refresh_bbox) < 20:
            raise RuntimeError("刷新按钮轮廓尺寸异常")

        target_left = round(mx + mw * 0.40)
        if matches_captcha_text(prompt.text, "click_prompt") and any(
            character.isascii() and character.isalpha() for character in prompt.text
        ):
            target_left = max(target_left, prompt.right + round(mw * 0.01))
        target_bbox = (
            target_left,
            my,
            round(mx + mw * 0.82),
            image_bbox[1],
        )
        self._validate_layout_geometry(
            (0, 0, width, height),
            modal_bbox,
            target_bbox,
            image_bbox,
            confirm_bbox,
            refresh_bbox,
        )
        target_count = self._target_count(screen, target_bbox, cv2, np)
        english_prompt = any(
            character.isascii() and character.isalpha() for character in prompt.text
        )
        candidates = self._candidate_regions(
            screen,
            image_bbox,
            cv2,
            np,
            english_prompt,
        )
        if target_count > len(candidates):
            raise RuntimeError(
                "验证码目标字数量超过候选区域数量："
                f"targets={target_count} candidates={len(candidates)}"
            )
        model_image = self._build_model_image(
            screen,
            target_bbox,
            candidates,
            cv2,
            np,
        )
        digest = hashlib.sha256(model_image).hexdigest()
        layout = CaptchaLayout(
            modal_bbox=modal_bbox,
            target_bbox=target_bbox,
            image_bbox=image_bbox,
            confirm_bbox=confirm_bbox,
            refresh_bbox=refresh_bbox,
            target_count=target_count,
            candidates=candidates,
            model_image=model_image,
            digest=digest,
        )
        LOGGER.info(
            "验证码本地布局检测完成：modal=%s target=%s image=%s "
            "target_count=%d candidate_count=%d confirm=%s refresh=%s digest=%s",
            modal_bbox,
            target_bbox,
            image_bbox,
            target_count,
            len(candidates),
            confirm_bbox,
            refresh_bbox,
            digest,
        )
        LOGGER.debug(
            "验证码候选区域：%s",
            [
                {
                    "id": candidate.candidate_id,
                    "bbox": candidate.bbox,
                    "anchor": candidate.anchor,
                    "score": round(candidate.score, 1),
                }
                for candidate in candidates
            ],
        )
        return layout

    def _validate_layout_geometry(
        self,
        screen_bbox: PixelBBox,
        modal_bbox: PixelBBox,
        target_bbox: PixelBBox,
        image_bbox: PixelBBox,
        confirm_bbox: PixelBBox,
        refresh_bbox: PixelBBox,
    ) -> None:
        """联合校验验证码各区域层级和相对位置，避免误用无关轮廓。"""
        if not _contains_bbox(screen_bbox, modal_bbox):
            raise RuntimeError(f"验证码弹窗越过屏幕边界：bbox={modal_bbox}")
        for name, bbox in (
            ("target", target_bbox),
            ("image", image_bbox),
            ("confirm", confirm_bbox),
            ("refresh", refresh_bbox),
        ):
            if not _contains_bbox(modal_bbox, bbox):
                raise RuntimeError(
                    f"验证码区域不在弹窗内：name={name} bbox={bbox} "
                    f"modal={modal_bbox}"
                )
        if target_bbox[3] > image_bbox[1]:
            raise RuntimeError("验证码目标字条与候选图片区发生垂直重叠")
        if confirm_bbox[1] < image_bbox[3] or refresh_bbox[1] < image_bbox[3]:
            raise RuntimeError("验证码底部按钮进入候选图片区")
        modal_center_x = (modal_bbox[0] + modal_bbox[2]) / 2
        confirm_center_x = (confirm_bbox[0] + confirm_bbox[2]) / 2
        refresh_center_x = (refresh_bbox[0] + refresh_bbox[2]) / 2
        if confirm_center_x <= modal_center_x or refresh_center_x >= modal_center_x:
            raise RuntimeError(
                "验证码确认/刷新按钮左右位置异常："
                f"confirm={confirm_bbox} refresh={refresh_bbox}"
            )
        if _bbox_intersection_area(confirm_bbox, refresh_bbox) > 0:
            raise RuntimeError("验证码确认按钮与刷新按钮区域重叠")

    def _target_count(
        self,
        screen: Any,
        target_bbox: PixelBBox,
        cv2: Any,
        np: Any,
    ) -> int:
        """按目标字条的水平墨迹跨度估算 1～4 个待点击字形。

        目标字存在旋转和笔画断裂，直接按连通域计数会把一个汉字拆成多块。验证码
        字形的单字宽度相对字条高度稳定，因此先过滤顶部/底部边线和提示语冒号等
        小块，再用有效墨迹总跨度估算数量；结果不可信时拒绝自动点击。
        """
        left, top, right, bottom = target_bbox
        crop = screen[top:bottom, left:right]
        if crop.size == 0:
            raise RuntimeError("验证码目标字条裁剪为空")
        height, width = crop.shape[:2]
        vertical_margin = max(2, round(height * 0.10))
        if height <= vertical_margin * 2:
            raise RuntimeError("验证码目标字条高度不足")
        gray = cv2.cvtColor(
            crop[vertical_margin : height - vertical_margin],
            cv2.COLOR_BGR2GRAY,
        )
        ink = (gray < 210).astype(np.uint8)
        minimum_column_ink = max(3, round(gray.shape[0] * 0.025))
        active = (ink.sum(axis=0) >= minimum_column_ink).astype(np.uint8)
        close_width = max(3, round(height * 0.035))
        active = cv2.morphologyEx(
            active.reshape(1, width),
            cv2.MORPH_CLOSE,
            np.ones((1, close_width), np.uint8),
        ).ravel()

        minimum_run_width = max(8, round(height * 0.08))
        minimum_run_ink = max(40, round(gray.shape[0] * 0.7))
        runs: list[tuple[int, int]] = []
        start: int | None = None
        for index, value in enumerate([*active.tolist(), 0]):
            if value and start is None:
                start = index
            elif not value and start is not None:
                run_ink = int(ink[:, start:index].sum())
                if (
                    index - start >= minimum_run_width
                    and run_ink >= minimum_run_ink
                ):
                    runs.append((start, index))
                start = None
        if not runs:
            raise RuntimeError("验证码目标字条没有检测到有效字形墨迹")

        ink_span = runs[-1][1] - runs[0][0]
        estimated_cell_width = height * 0.53
        target_count = round(ink_span / estimated_cell_width)
        if not 1 <= target_count <= 4:
            raise RuntimeError(
                "验证码目标字数量估算异常："
                f"count={target_count} ink_span={ink_span} target_height={height}"
            )
        per_target_width = ink_span / target_count
        if not height * 0.38 <= per_target_width <= height * 0.72:
            raise RuntimeError(
                "验证码目标字间距不满足质量门槛："
                f"count={target_count} per_target_width={per_target_width:.1f} "
                f"target_height={height}"
            )
        LOGGER.debug(
            "验证码目标字数量检测完成：count=%d ink_span=%d runs=%s",
            target_count,
            ink_span,
            runs,
        )
        return target_count

    def _candidate_regions(
        self,
        screen: Any,
        image_bbox: PixelBBox,
        cv2: Any,
        np: Any,
        include_flat_colors: bool = False,
    ) -> tuple[CandidateRegion, ...]:
        """用局部颜色残差峰值生成 3～8 个候选字符区域。"""
        left, top, right, bottom = image_bbox
        crop = screen[top:bottom, left:right]
        if include_flat_colors:
            return self._flat_color_candidate_regions(
                crop,
                image_bbox,
                cv2,
                np,
            )
        median = cv2.medianBlur(crop, 15)
        residual = np.max(
            np.abs(crop.astype(np.int16) - median.astype(np.int16)),
            axis=2,
        )
        blue, green, red = [
            channel.astype(np.int16) for channel in cv2.split(crop)
        ]
        cool = (
            ((blue > 120) & (blue > green + 25) & (blue > red + 30))
            | (
                (blue > 120)
                & (green > 95)
                & (red + 30 < np.maximum(blue, green))
            )
            | (
                (blue > 100)
                & (red > 100)
                & (green + 25 < np.minimum(blue, red))
            )
        )
        warm = (
            (red > 175)
            & (red > green + 35)
            & (red > blue + 55)
        )
        yellow = (
            (red > 175)
            & (green > 150)
            & (blue + 55 < np.minimum(red, green))
        )
        mask = (
            (cool & (residual > 18))
            | (warm & (residual > 32))
        ).astype(np.float32)
        window = max(120, round(min(crop.shape[:2]) * 0.19))
        score_map = cv2.boxFilter(
            mask,
            -1,
            (window, window),
            normalize=False,
        )
        suppression_radius = max(100, round(min(crop.shape[:2]) * 0.185))
        half_box = max(90, round(min(crop.shape[:2]) * 0.12))
        peaks: list[tuple[float, int, int]] = []
        for _ in range(8):
            _, score, _, location = cv2.minMaxLoc(score_map)
            if score <= 0:
                break
            x, y = location
            peaks.append((float(score), x, y))
            cv2.circle(score_map, (x, y), suppression_radius, 0, -1)
        if not peaks:
            raise RuntimeError("验证码候选图片没有检测到彩色字形")
        minimum_score = max(900.0, peaks[0][0] * 0.08)
        selected = [peak for peak in peaks if peak[0] >= minimum_score][:8]
        if len(selected) < 3:
            # 英文图标验证码可能同时包含低饱和灰色和高亮彩色图标，第三个真实
            # 候选的颜色残差会明显低于中文彩色字。仍只从已经完成非极大值抑制的
            # 峰值中补足三个区域，避免把同一图标的局部峰重复计入。
            selected = peaks[:3]
        if len(selected) < 3:
            raise RuntimeError(
                f"验证码候选区域不足 3 个：count={len(selected)}"
            )

        raw_regions = []
        for score, x, y in selected:
            box = (
                max(left, left + x - half_box),
                max(top, top + y - half_box),
                min(right, left + x + half_box),
                min(bottom, top + y + half_box),
            )
            raw_regions.append((score, left + x, top + y, box))
        # 非极大值抑制的圆形边界附近可能残留同一大字的局部峰值。仅当局部框与
        # 更高分框明显重叠且得分不足其 40% 时移除；相邻的两个真实候选即便框
        # 有交叠，也会因各自得分较高而保留。
        deduplicated: list[tuple[float, int, int, PixelBBox]] = []
        for item in sorted(raw_regions, key=lambda value: value[0], reverse=True):
            duplicate = False
            for accepted in deduplicated:
                ax1, ay1, ax2, ay2 = accepted[3]
                bx1, by1, bx2, by2 = item[3]
                intersection = max(0, min(ax2, bx2) - max(ax1, bx1)) * max(
                    0,
                    min(ay2, by2) - max(ay1, by1),
                )
                smaller_area = min(
                    (ax2 - ax1) * (ay2 - ay1),
                    (bx2 - bx1) * (by2 - by1),
                )
                if (
                    smaller_area > 0
                    and intersection / smaller_area > 0.15
                    and item[0] < accepted[0] * 0.4
                ):
                    duplicate = True
                    break
            if not duplicate:
                deduplicated.append(item)
        raw_regions = deduplicated
        if len(raw_regions) < 3:
            # 纯色黄色图标的内部与局部中值相同，常规颜色残差可能完全漏掉；但
            # 黄色树林等背景也可能占满整图。因此只在候选不足时补充尺寸紧凑的
            # 黄色连通域，拒绝覆盖大面积背景的轮廓。
            yellow_mask = yellow.astype(np.uint8) * 255
            yellow_mask = cv2.morphologyEx(
                yellow_mask,
                cv2.MORPH_CLOSE,
                np.ones((7, 7), np.uint8),
            )
            yellow_contours, _ = cv2.findContours(
                yellow_mask,
                cv2.RETR_EXTERNAL,
                cv2.CHAIN_APPROX_SIMPLE,
            )
            for contour in sorted(
                yellow_contours,
                key=cv2.contourArea,
                reverse=True,
            ):
                x, y, region_width, region_height = cv2.boundingRect(contour)
                area = float(cv2.contourArea(contour))
                if not (
                    crop.shape[1] * 0.07 <= region_width <= crop.shape[1] * 0.30
                    and crop.shape[0] * 0.07 <= region_height <= crop.shape[0] * 0.30
                    and area >= region_width * region_height * 0.12
                ):
                    continue
                center_x = left + x + round(region_width / 2)
                center_y = top + y + round(region_height / 2)
                if any(
                    (center_x - accepted[1]) ** 2 + (center_y - accepted[2]) ** 2
                    < suppression_radius**2
                    for accepted in raw_regions
                ):
                    continue
                box = (
                    max(left, center_x - half_box),
                    max(top, center_y - half_box),
                    min(right, center_x + half_box),
                    min(bottom, center_y + half_box),
                )
                raw_regions.append((area, center_x, center_y, box))
                if len(raw_regions) >= 3:
                    break
        if len(raw_regions) < 3:
            raise RuntimeError(
                f"验证码候选区域去重后不足 3 个：count={len(raw_regions)}"
            )
        raw_regions.sort(key=lambda item: (item[2], item[1]))
        return tuple(
            CandidateRegion(
                candidate_id=f"C{index + 1}",
                bbox=item[3],
                anchor=(item[1], item[2]),
                score=item[0],
            )
            for index, item in enumerate(raw_regions)
        )

    def _flat_color_candidate_regions(
        self,
        crop: Any,
        image_bbox: PixelBBox,
        cv2: Any,
        np: Any,
    ) -> tuple[CandidateRegion, ...]:
        """按色相连通域提取英文图标验证码中的大块纯色候选。"""
        left, top, right, bottom = image_bbox
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        hue, saturation, value = cv2.split(hsv)
        raw: list[tuple[float, int, int]] = []
        for hue_start in range(0, 180, 10):
            mask = (
                (hue >= hue_start)
                & (hue < hue_start + 10)
                & (saturation > 110)
                & (value > 90)
            ).astype(np.uint8) * 255
            mask = cv2.morphologyEx(
                mask,
                cv2.MORPH_CLOSE,
                np.ones((11, 11), np.uint8),
            )
            contours, _ = cv2.findContours(
                mask,
                cv2.RETR_EXTERNAL,
                cv2.CHAIN_APPROX_SIMPLE,
            )
            for contour in contours:
                x, y, region_width, region_height = cv2.boundingRect(contour)
                area = float(cv2.contourArea(contour))
                if not (
                    crop.shape[1] * 0.065 <= region_width <= crop.shape[1] * 0.31
                    and crop.shape[0] * 0.065 <= region_height <= crop.shape[0] * 0.31
                    and area >= 800
                    and area >= region_width * region_height * 0.30
                ):
                    continue
                raw.append(
                    (
                        area,
                        left + x + round(region_width / 2),
                        top + y + round(region_height / 2),
                    )
                )
        radius = max(90, round(min(crop.shape[:2]) * 0.12))
        selected: list[tuple[float, int, int]] = []
        for item in sorted(raw, reverse=True):
            if any(
                (item[1] - accepted[1]) ** 2 + (item[2] - accepted[2]) ** 2
                < radius**2
                for accepted in selected
            ):
                continue
            selected.append(item)
            if len(selected) >= 8:
                break
        if len(selected) < 3:
            raise RuntimeError(
                f"英文图标验证码候选区域不足 3 个：count={len(selected)}"
            )
        half_box = max(90, round(min(crop.shape[:2]) * 0.12))
        selected.sort(key=lambda item: (item[2], item[1]))
        return tuple(
            CandidateRegion(
                candidate_id=f"C{index + 1}",
                bbox=(
                    max(left, item[1] - half_box),
                    max(top, item[2] - half_box),
                    min(right, item[1] + half_box),
                    min(bottom, item[2] + half_box),
                ),
                anchor=(item[1], item[2]),
                score=item[0],
            )
            for index, item in enumerate(selected)
        )

    def _build_model_image(
        self,
        screen: Any,
        target_bbox: PixelBBox,
        candidates: tuple[CandidateRegion, ...],
        cv2: Any,
        np: Any,
    ) -> bytes:
        """构造目标字条和候选卡片组成的小型单图模型输入。"""
        canvas_width = 768
        target_height = 170
        tile_width = 240
        tile_height = 230
        rows = (len(candidates) + 2) // 3
        canvas = np.full(
            (target_height + rows * tile_height, canvas_width, 3),
            255,
            dtype=np.uint8,
        )
        tx1, ty1, tx2, ty2 = target_bbox
        target = screen[ty1:ty2, tx1:tx2]
        if target.size == 0:
            raise RuntimeError("验证码目标字条裁剪为空")
        target = cv2.resize(
            target,
            (canvas_width - 160, target_height - 30),
            interpolation=cv2.INTER_CUBIC,
        )
        cv2.putText(
            canvas,
            "TARGET",
            (12, 45),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.9,
            (0, 0, 0),
            2,
            cv2.LINE_AA,
        )
        canvas[15 : target_height - 15, 150 : canvas_width - 10] = target
        for index, candidate in enumerate(candidates):
            row, column = divmod(index, 3)
            x = column * tile_width
            y = target_height + row * tile_height
            x1, y1, x2, y2 = candidate.bbox
            tile = screen[y1:y2, x1:x2]
            if tile.size == 0:
                raise RuntimeError(f"候选卡片裁剪为空：{candidate.candidate_id}")
            tile = cv2.resize(tile, (190, 180), interpolation=cv2.INTER_CUBIC)
            canvas[y + 5 : y + 185, x + 25 : x + 215] = tile
            cv2.rectangle(
                canvas,
                (x + 20, y),
                (x + 220, y + 220),
                (40, 40, 40),
                2,
            )
            cv2.putText(
                canvas,
                candidate.candidate_id,
                (x + 88, y + 215),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.75,
                (0, 0, 0),
                2,
                cv2.LINE_AA,
            )
        return _encode_png(cv2, canvas)


def parse_captcha_match(
    raw_text: str,
    candidate_ids: set[str],
    expected_count: int | None = None,
) -> CaptchaMatchResult:
    """严格解析验证码字形匹配 JSON。"""
    text = raw_text.strip()
    fenced = CODE_FENCE_RE.fullmatch(text)
    if fenced:
        text = fenced.group(1)
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"验证码模型未返回合法 JSON：{raw_text}") from exc
    if not isinstance(value, dict):
        raise RuntimeError("验证码模型 JSON 顶层必须是对象")
    expected = {"schema_version", "confidence", "matches", "reason"}
    if set(value) != expected:
        raise RuntimeError(
            f"验证码模型字段不符合要求：expected={sorted(expected)} "
            f"actual={sorted(value)}"
        )
    if type(value["schema_version"]) is not int or value["schema_version"] != 1:
        raise RuntimeError("验证码模型 schema_version 必须等于 1")
    confidence = value["confidence"]
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, (int, float))
        or not 0 <= float(confidence) <= 1
    ):
        raise RuntimeError("验证码模型 confidence 必须在 0 到 1 之间")
    reason = value["reason"]
    # reason 只是便于调试的补充信息，不参与点击决策。部分模型即使收到
    # “简短说明”要求仍会输出较长分析，因此这里只校验类型和非空，避免合法的
    # candidate_id、顺序与置信度被无关的说明长度阻断。
    if not isinstance(reason, str) or not reason.strip():
        raise RuntimeError("验证码模型 reason 必须是非空字符串")
    raw_matches = value["matches"]
    if not isinstance(raw_matches, list) or not raw_matches:
        raise RuntimeError("验证码模型 matches 必须是非空数组")
    if expected_count is not None and len(raw_matches) != expected_count:
        raise RuntimeError(
            "验证码模型匹配数量与目标字数量不一致："
            f"expected={expected_count} actual={len(raw_matches)}"
        )
    matches: list[CaptchaMatch] = []
    used: set[str] = set()
    for position, raw_match in enumerate(raw_matches):
        if not isinstance(raw_match, dict):
            raise RuntimeError("验证码模型 match 必须是对象")
        if set(raw_match) != {"order", "candidate_id", "confidence"}:
            raise RuntimeError("验证码模型 match 字段不符合要求")
        if type(raw_match["order"]) is not int or raw_match["order"] != position:
            raise RuntimeError("验证码模型 order 必须从 0 连续编号")
        candidate_id = raw_match["candidate_id"]
        if not isinstance(candidate_id, str) or candidate_id not in candidate_ids:
            raise RuntimeError(
                f"验证码模型引用不存在的 candidate_id：{candidate_id!r}"
            )
        if candidate_id in used:
            raise RuntimeError("验证码模型 candidate_id 不得重复")
        match_confidence = raw_match["confidence"]
        if (
            isinstance(match_confidence, bool)
            or not isinstance(match_confidence, (int, float))
            or not 0 <= float(match_confidence) <= 1
        ):
            raise RuntimeError("验证码模型单项 confidence 非法")
        used.add(candidate_id)
        matches.append(
            CaptchaMatch(position, candidate_id, float(match_confidence))
        )
    return CaptchaMatchResult(
        float(confidence),
        tuple(matches),
        reason.strip(),
    )


class CaptchaMatcher:
    """调用视觉模型匹配候选 ID，并缓存相同组合图。"""

    def __init__(self, model: ImageModel) -> None:
        self.model = model
        self._cache: dict[str, CaptchaMatchResult] = {}

    def match(self, layout: CaptchaLayout) -> tuple[CaptchaMatchResult, bool]:
        """返回严格匹配结果和是否命中缓存。"""
        cached = self._cache.get(layout.digest)
        if cached is not None:
            LOGGER.info(
                "命中验证码组合图缓存：digest=%s confidence=%.3f",
                layout.digest,
                cached.confidence,
            )
            return cached, True
        prompt = (
            f"{MATCH_PROMPT}\n"
            f"本次 TARGET 区域包含且只包含 {layout.target_count} 个目标字形；"
            f"matches 必须恰好返回 {layout.target_count} 项。"
        )
        response = self.model.complete(layout.model_image, prompt)
        try:
            result = parse_captcha_match(
                response.text,
                {candidate.candidate_id for candidate in layout.candidates},
                layout.target_count,
            )
        except RuntimeError as exc:
            raise RuntimeError(
                "验证码视觉响应校验失败："
                f"request_id={response.request_id or '-'} digest={layout.digest} "
                f"error={exc}"
            ) from exc
        self._cache[layout.digest] = result
        LOGGER.info(
            "验证码字形匹配完成：confidence=%.3f match_count=%d "
            "request_id=%s digest=%s",
            result.confidence,
            len(result.matches),
            response.request_id or "-",
            layout.digest,
        )
        LOGGER.debug(
            "验证码字形匹配结构：%s",
            json.dumps(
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
                },
                ensure_ascii=False,
            ),
        )
        return result, False


def random_pixel_click(
    bbox: PixelBBox,
    anchor: tuple[int, int] | None,
    jitter: int,
    width: int,
    height: int,
) -> tuple[int, int]:
    """围绕本地锚点生成不越过像素边界的轻微随机点击点。"""
    left, top, right, bottom = bbox
    center = anchor or (round((left + right) / 2), round((top + bottom) / 2))
    x = center[0] + random.randint(-jitter, jitter)
    y = center[1] + random.randint(-jitter, jitter)
    x = max(left + 1, min(right - 1, x))
    y = max(top + 1, min(bottom - 1, y))
    return max(0, min(width - 1, x)), max(0, min(height - 1, y))
