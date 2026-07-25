"""通用 PNG 解析和 RapidOCR 封装。"""

from __future__ import annotations

import logging
import struct
from dataclasses import dataclass
from typing import Any


LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class OcrLine:
    """单行 OCR 结果及其在原图中的四点边界。"""

    text: str
    score: float
    box: list[list[int]]

    @property
    def left(self) -> int:
        """边界框最左侧的 X 坐标。"""
        return min(point[0] for point in self.box)

    @property
    def top(self) -> int:
        """边界框最上侧的 Y 坐标。"""
        return min(point[1] for point in self.box)

    @property
    def right(self) -> int:
        """边界框最右侧的 X 坐标。"""
        return max(point[0] for point in self.box)

    @property
    def bottom(self) -> int:
        """边界框最下侧的 Y 坐标。"""
        return max(point[1] for point in self.box)

    @property
    def height(self) -> int:
        """返回至少为 1 的边界框高度，供行间距阈值计算使用。"""
        return max(1, self.bottom - self.top)

    def as_dict(self) -> dict[str, Any]:
        """输出便于日志记录或 JSON 序列化的 OCR 行数据。"""
        return {
            "text": self.text,
            "score": round(self.score, 5),
            "box": self.box,
            "clickPoint": {
                "x": round((self.left + self.right) / 2),
                "y": round((self.top + self.bottom) / 2),
            },
        }


def png_size(image: bytes) -> tuple[int, int]:
    """直接读取 PNG 文件头中的宽高，不额外解码整张图片。"""
    if len(image) < 24 or not image.startswith(b"\x89PNG\r\n\x1a\n"):
        raise RuntimeError("输入内容不是有效的 PNG 图片")
    return struct.unpack(">II", image[16:24])


def create_ocr_engine() -> Any:
    """创建 RapidOCR 引擎，并在缺少可选依赖时给出安装提示。"""
    try:
        from rapidocr import RapidOCR
    except ImportError as exc:
        raise RuntimeError(
            "未找到 RapidOCR，请先执行：python3 -m pip install rapidocr onnxruntime"
        ) from exc

    logging.getLogger("RapidOCR").setLevel(logging.ERROR)
    return RapidOCR()


def run_ocr(
    image: bytes, min_score: float, engine: Any | None = None
) -> list[OcrLine]:
    """执行 OCR，兼容 RapidOCR 新旧两种返回结构并按屏幕位置排序。"""
    result = (engine or create_ocr_engine())(image, text_score=min_score)

    # RapidOCR 3.x 返回 RapidOCROutput；兼容旧版的 (result, elapsed) 返回值。
    if hasattr(result, "txts"):
        texts = result.txts or ()
        scores = result.scores or ()
        boxes = result.boxes if result.boxes is not None else ()
    else:
        records = result[0] if isinstance(result, tuple) else result
        if not records:
            LOGGER.debug("OCR 完成：min_score=%.3f line_count=0", min_score)
            return []
        lines = sorted(
            (
                OcrLine(
                    text=str(record[1]).strip(),
                    score=float(record[2]),
                    box=[[round(float(x)), round(float(y))] for x, y in record[0]],
                )
                for record in records
                if str(record[1]).strip() and float(record[2]) >= min_score
            ),
            key=lambda line: (line.top, line.left),
        )
        LOGGER.debug("OCR 完成：min_score=%.3f line_count=%d", min_score, len(lines))
        return lines

    lines = []
    for box, text, score in zip(boxes, texts, scores):
        clean_text = str(text).strip()
        if clean_text and float(score) >= min_score:
            lines.append(
                OcrLine(
                    text=clean_text,
                    score=float(score),
                    box=[[round(float(x)), round(float(y))] for x, y in box],
                )
            )
    sorted_lines = sorted(lines, key=lambda line: (line.top, line.left))
    LOGGER.debug(
        "OCR 完成：min_score=%.3f line_count=%d",
        min_score,
        len(sorted_lines),
    )
    return sorted_lines
