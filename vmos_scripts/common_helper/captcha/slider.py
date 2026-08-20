"""通用滑块验证码的本地布局与缺口检测。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any


LOGGER = logging.getLogger(__name__)
PixelBBox = tuple[int, int, int, int]
PixelPoint = tuple[int, int]


@dataclass(frozen=True)
class SliderCaptchaLayout:
    """单张截图中的滑块、拼图块、缺口、滑动终点和刷新位置。"""

    modal_bbox: PixelBBox
    image_bbox: PixelBBox
    piece_bbox: PixelBBox
    target_bbox: PixelBBox
    slider_start: PixelPoint
    slider_end: PixelPoint
    refresh_point: PixelPoint
    confidence: float

    @property
    def piece_center(self) -> PixelPoint:
        """返回左侧拼图块的中心坐标。"""
        return _bbox_center(self.piece_bbox)

    @property
    def target_center(self) -> PixelPoint:
        """返回右侧缺口的中心坐标。"""
        return _bbox_center(self.target_bbox)

    @property
    def horizontal_offset(self) -> int:
        """返回拼图块对齐缺口所需的水平位移。"""
        return self.target_center[0] - self.piece_center[0]


def _bbox_center(bbox: PixelBBox) -> PixelPoint:
    left, top, right, bottom = bbox
    return round((left + right) / 2), round((top + bottom) / 2)


def _bbox_from_rect(rect: tuple[int, int, int, int]) -> PixelBBox:
    left, top, width, height = rect
    return left, top, left + width, top + height


class SliderCaptchaDetector:
    """通过弹窗几何、黄色拼图描边和归一化模板匹配定位滑块缺口。"""

    def detect(self, image: bytes) -> SliderCaptchaLayout:
        """识别 PNG 截图并返回经过边界校验的滑动计划。

        登录验证码会把缺口原图内容复制到左侧拼图块，再在原位置覆盖半透明暗色。
        因此先用黄色描边找到拼图块，再使用对亮度缩放不敏感的归一化相关匹配，
        能在不调用外部视觉模型的情况下定位同一内容的缺口。
        """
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
            raise RuntimeError("OpenCV 无法解码登录验证码截图")
        screen_height, screen_width = screen.shape[:2]

        modal_bbox = self._detect_modal(screen, cv2, np)
        image_bbox = self._captcha_image_bbox(modal_bbox, screen_width, screen_height)
        ix1, iy1, ix2, iy2 = image_bbox
        captcha_image = screen[iy1:iy2, ix1:ix2]
        piece_rect = self._detect_piece(captcha_image, cv2, np)
        target_rect, confidence = self._detect_target(
            captcha_image,
            piece_rect,
            cv2,
            np,
        )
        slider_start = self._detect_slider_start(
            screen,
            modal_bbox,
            image_bbox,
            cv2,
            np,
        )
        refresh_point = self._detect_refresh(
            screen,
            modal_bbox,
            image_bbox,
            cv2,
            np,
        )

        px, py, pw, ph = piece_rect
        tx, ty, tw, th = target_rect
        piece_bbox = (ix1 + px, iy1 + py, ix1 + px + pw, iy1 + py + ph)
        target_bbox = (ix1 + tx, iy1 + ty, ix1 + tx + tw, iy1 + ty + th)
        offset = _bbox_center(target_bbox)[0] - _bbox_center(piece_bbox)[0]
        slider_end = (slider_start[0] + offset, slider_start[1])
        if offset <= round((ix2 - ix1) * 0.08):
            raise RuntimeError(f"滑块水平位移过小，拒绝执行：offset={offset}")
        if not 0 <= slider_end[0] < screen_width:
            raise RuntimeError(
                f"滑动终点超出屏幕边界：end={slider_end} width={screen_width}"
            )

        layout = SliderCaptchaLayout(
            modal_bbox=modal_bbox,
            image_bbox=image_bbox,
            piece_bbox=piece_bbox,
            target_bbox=target_bbox,
            slider_start=slider_start,
            slider_end=slider_end,
            refresh_point=refresh_point,
            confidence=confidence,
        )
        LOGGER.info(
            "登录滑块验证码定位完成：piece=%s target=%s offset=%d "
            "start=%s end=%s refresh=%s confidence=%.3f",
            piece_bbox,
            target_bbox,
            offset,
            slider_start,
            slider_end,
            refresh_point,
            confidence,
        )
        return layout

    def _detect_modal(self, screen: Any, cv2: Any, np: Any) -> PixelBBox:
        """定位覆盖当前页面的白色验证码弹窗。"""
        height, width = screen.shape[:2]
        hsv = cv2.cvtColor(screen, cv2.COLOR_BGR2HSV)
        white = cv2.inRange(
            hsv,
            np.array([0, 0, 235], dtype=np.uint8),
            np.array([179, 35, 255], dtype=np.uint8),
        )
        kernel_size = max(9, round(min(width, height) / 35))
        if kernel_size % 2 == 0:
            kernel_size += 1
        white = cv2.morphologyEx(
            white,
            cv2.MORPH_CLOSE,
            np.ones((kernel_size, kernel_size), dtype=np.uint8),
        )
        contours, _ = cv2.findContours(
            white,
            cv2.RETR_EXTERNAL,
            cv2.CHAIN_APPROX_SIMPLE,
        )
        candidates: list[tuple[int, int, int, int]] = []
        for contour in contours:
            rect = cv2.boundingRect(contour)
            left, top, rect_width, rect_height = rect
            if (
                width * 0.55 <= rect_width <= width * 0.9
                and height * 0.2 <= rect_height <= height * 0.5
                and left <= width / 2 <= left + rect_width
                and top <= height / 2 <= top + rect_height
            ):
                candidates.append(rect)
        if not candidates:
            raise RuntimeError("未检测到位于屏幕中央的白色登录验证码弹窗")
        return _bbox_from_rect(max(candidates, key=lambda item: item[2] * item[3]))

    def _captcha_image_bbox(
        self,
        modal_bbox: PixelBBox,
        screen_width: int,
        screen_height: int,
    ) -> PixelBBox:
        """按验证码组件的稳定内边距和宽高比得到候选图片区。"""
        left, top, right, _ = modal_bbox
        modal_width = right - left
        padding = round(modal_width * 0.032)
        image_height = round(modal_width * 0.573)
        bbox = (
            left + padding,
            top + padding,
            right - padding,
            top + padding + image_height,
        )
        if (
            bbox[0] < 0
            or bbox[1] < 0
            or bbox[2] > screen_width
            or bbox[3] > screen_height
            or bbox[2] - bbox[0] < 200
            or bbox[3] - bbox[1] < 100
        ):
            raise RuntimeError(f"验证码图片区边界异常：bbox={bbox}")
        return bbox

    def _detect_piece(
        self,
        captcha_image: Any,
        cv2: Any,
        np: Any,
    ) -> tuple[int, int, int, int]:
        """利用左侧黄色描边定位可拖动拼图块。"""
        height, width = captcha_image.shape[:2]
        hsv = cv2.cvtColor(captcha_image, cv2.COLOR_BGR2HSV)
        yellow = cv2.inRange(
            hsv,
            np.array([15, 15, 140], dtype=np.uint8),
            np.array([45, 255, 255], dtype=np.uint8),
        )
        yellow[:, round(width * 0.24) :] = 0
        yellow = cv2.morphologyEx(
            yellow,
            cv2.MORPH_CLOSE,
            np.ones((5, 5), dtype=np.uint8),
        )
        contours, _ = cv2.findContours(
            yellow,
            cv2.RETR_EXTERNAL,
            cv2.CHAIN_APPROX_SIMPLE,
        )
        candidates: list[tuple[float, tuple[int, int, int, int]]] = []
        for contour in contours:
            rect = cv2.boundingRect(contour)
            left, _, rect_width, rect_height = rect
            if (
                width * 0.01 <= left <= width * 0.06
                and width * 0.12 <= rect_width <= width * 0.24
                and height * 0.18 <= rect_height <= height * 0.38
            ):
                candidates.append((cv2.contourArea(contour), rect))
        if not candidates:
            detected = sorted(
                (
                    (round(cv2.contourArea(contour)), cv2.boundingRect(contour))
                    for contour in contours
                ),
                reverse=True,
            )[:5]
            raise RuntimeError(
                "未在验证码图片左侧检测到黄色描边拼图块："
                f"detected={detected}"
            )
        return max(candidates, key=lambda item: item[0])[1]

    def _detect_target(
        self,
        captcha_image: Any,
        piece_rect: tuple[int, int, int, int],
        cv2: Any,
        np: Any,
    ) -> tuple[tuple[int, int, int, int], float]:
        """用拼图块内部原图内容匹配同一水平线上的暗色缺口。"""
        height, width = captcha_image.shape[:2]
        piece_x, piece_y, piece_width, piece_height = piece_rect
        margin_x = max(10, round(piece_width * 0.23))
        margin_y = max(10, round(piece_height * 0.23))
        gray = cv2.cvtColor(captcha_image, cv2.COLOR_BGR2GRAY)
        template = gray[
            piece_y + margin_y : piece_y + piece_height - margin_y,
            piece_x + margin_x : piece_x + piece_width - margin_x,
        ]
        if template.size == 0 or float(np.std(template)) < 5:
            raise RuntimeError("拼图块内部纹理不足，无法安全匹配缺口")
        search_left = max(
            piece_x + piece_width + round(width * 0.03),
            round(width * 0.24),
        )
        search_top = piece_y + margin_y
        search_bottom = piece_y + piece_height - margin_y
        search = gray[search_top:search_bottom, search_left:]
        if search.shape[1] < template.shape[1]:
            raise RuntimeError("缺口搜索区域宽度不足")
        scores = cv2.matchTemplate(search, template, cv2.TM_CCOEFF_NORMED)
        _, confidence, _, location = cv2.minMaxLoc(scores)
        # 缺口覆盖层会改变整体亮度。直方图均衡和边缘匹配只在与灰度结果位置
        # 一致时用于提高质量分，避免高纹理背景中的孤立高分把终点带偏。
        consensus_tolerance = max(3, round(piece_width * 0.04))
        variants = (
            (
                cv2.equalizeHist(template),
                cv2.equalizeHist(search),
            ),
            (
                cv2.Canny(template, 40, 120),
                cv2.Canny(search, 40, 120),
            ),
        )
        for variant_template, variant_search in variants:
            variant_scores = cv2.matchTemplate(
                variant_search,
                variant_template,
                cv2.TM_CCOEFF_NORMED,
            )
            _, variant_confidence, _, variant_location = cv2.minMaxLoc(
                variant_scores
            )
            if abs(variant_location[0] - location[0]) <= consensus_tolerance:
                confidence = max(confidence, variant_confidence)
        target_x = search_left + location[0] - margin_x
        target_y = piece_y
        target_rect = (target_x, target_y, piece_width, piece_height)
        if (
            target_x <= piece_x + piece_width
            or target_x + piece_width > width
            or target_y < 0
            or target_y + piece_height > height
        ):
            raise RuntimeError(f"缺口匹配边界异常：rect={target_rect}")
        return target_rect, float(confidence)

    def _detect_slider_start(
        self,
        screen: Any,
        modal_bbox: PixelBBox,
        image_bbox: PixelBBox,
        cv2: Any,
        np: Any,
    ) -> PixelPoint:
        """通过滑块圆钮内的三条蓝色竖线定位触摸起点。"""
        modal_left, _, modal_right, modal_bottom = modal_bbox
        image_bottom = image_bbox[3]
        roi = screen[image_bottom:modal_bottom, modal_left:modal_right]
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        blue = cv2.inRange(
            hsv,
            np.array([90, 80, 100], dtype=np.uint8),
            np.array([130, 255, 255], dtype=np.uint8),
        )
        count, _, stats, _ = cv2.connectedComponentsWithStats(blue)
        components = [
            tuple(int(value) for value in stats[index])
            for index in range(1, count)
            if stats[index, cv2.CC_STAT_AREA] >= 20
            and stats[index, cv2.CC_STAT_HEIGHT] >= 20
        ]
        components = [
            item
            for item in components
            if item[0] < (modal_right - modal_left) * 0.25
        ]
        if len(components) < 3:
            raise RuntimeError("未检测到滑块起点内的三条蓝色竖线")
        components.sort(key=lambda item: item[4], reverse=True)
        bars = components[:3]
        left = min(item[0] for item in bars)
        top = min(item[1] for item in bars)
        right = max(item[0] + item[2] for item in bars)
        bottom = max(item[1] + item[3] for item in bars)
        return (
            modal_left + round((left + right) / 2),
            image_bottom + round((top + bottom) / 2),
        )

    def _detect_refresh(
        self,
        screen: Any,
        modal_bbox: PixelBBox,
        image_bbox: PixelBBox,
        cv2: Any,
        np: Any,
    ) -> PixelPoint:
        """在弹窗底部右侧图标区定位刷新箭头中心。"""
        modal_left, _, modal_right, modal_bottom = modal_bbox
        modal_width = modal_right - modal_left
        left = modal_left + round(modal_width * 0.14)
        right = modal_left + round(modal_width * 0.27)
        top = image_bbox[3] + round(modal_width * 0.24)
        bottom = modal_bottom - round(modal_width * 0.02)
        roi = screen[top:bottom, left:right]
        if roi.size == 0:
            raise RuntimeError("刷新按钮搜索区域为空")
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        dark = (gray < 180).astype(np.uint8) * 255
        points = cv2.findNonZero(dark)
        if points is None or len(points) < 80:
            raise RuntimeError("未检测到登录验证码刷新按钮")
        x, y, width, height = cv2.boundingRect(points)
        if width < 25 or height < 20:
            raise RuntimeError(
                f"登录验证码刷新按钮轮廓尺寸异常：rect={(x, y, width, height)}"
            )
        return left + x + round(width / 2), top + y + round(height / 2)
