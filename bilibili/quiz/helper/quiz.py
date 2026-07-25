"""转正答题页面的识别结果解析。"""

from __future__ import annotations

import logging
import random
import re
from statistics import median
from typing import Any

from common_helper.image_ocr import OcrLine


LOGGER = logging.getLogger(__name__)
CAPTCHA_TRIGGER_TEXT = "请在下图依次点击"
QUESTION_MARK_RE = re.compile(r"[?？]\s*$")
QUESTION_INDEX_RE = re.compile(r"第\s*\d+\s*/\s*\d+\s*题")
IGNORED_OPTION_RE = re.compile(
    r"(当前得分|得分超过|规则说明|使用邀请码|小电视校长|^\d+\s*分$)"
)


def detect_quiz_page(lines: list[OcrLine]) -> str | None:
    """判断 OCR 结果是否属于正在进行的转正答题流程。

    返回命中的页面特征文字；没有命中时返回 ``None``。正常题目使用稳定的
    “第 X/Y 题”题号标记判断，验证码也属于答题流程，必须避免从该页面重复执行
    “我的 -> 挑战转正答题”导航。
    """
    for line in lines:
        if QUESTION_INDEX_RE.search(line.text):
            LOGGER.debug("答题页面判断命中题号标记：text=%s", line.text)
            return line.text
        if CAPTCHA_TRIGGER_TEXT in line.text:
            LOGGER.debug("答题页面判断命中验证码标记：text=%s", line.text)
            return line.text
    LOGGER.debug(
        "答题页面判断未命中特征：ocr_lines=%d expected=题号或验证码标记",
        len(lines),
    )
    return None


def extract_quiz(
    lines: list[OcrLine],
    screen_height: int,
    option_count: int | None,
) -> tuple[list[OcrLine], list[OcrLine]]:
    """从整屏 OCR 结果中提取题目行和候选答案行。"""
    marker_index = next(
        (index for index, line in enumerate(lines) if QUESTION_INDEX_RE.search(line.text)),
        -1,
    )
    search_start = marker_index + 1
    question_end = next(
        (
            index
            for index in range(search_start, len(lines))
            if QUESTION_MARK_RE.search(lines[index].text)
        ),
        -1,
    )
    if question_end < 0:
        # 部分页面的题目本身不带问号，此时以“第 X/Y 题”后的首行为题目。
        if marker_index >= 0 and search_start < len(lines):
            question_end = search_start
        else:
            raise RuntimeError(
                "OCR 已完成，但没有识别到题号标记或以“？”结尾的题目"
            )

    question_start = search_start if marker_index >= 0 else question_end
    question_lines = lines[question_start : question_end + 1]
    if not question_lines:
        question_lines = [lines[question_end]]

    # 只接受题目下方的文字，并过滤页面中固定存在的说明和得分文案。
    candidates = [
        line
        for line in lines[question_end + 1 :]
        if line.top > question_lines[-1].bottom
        and not IGNORED_OPTION_RE.search(line.text)
    ]
    if not candidates:
        raise RuntimeError("识别到了题目，但没有识别到题目下方的答案选项")

    if option_count is not None:
        if option_count <= 0:
            raise RuntimeError("配置项 ocr.option_count 必须大于 0")
        options = candidates[:option_count]
        LOGGER.debug(
            "按固定数量提取答题内容：question_lines=%d candidates=%d options=%d",
            len(question_lines),
            len(candidates),
            len(options),
        )
        return question_lines, options

    # 未指定选项数时，以相邻行间距突增作为选项区域结束标记。
    options = [candidates[0]]
    typical_height = median(line.height for line in candidates)
    max_gap = max(screen_height * 0.12, typical_height * 5)
    for candidate in candidates[1:]:
        if candidate.top - options[-1].top > max_gap:
            break
        options.append(candidate)
        if len(options) >= 6:
            break
    LOGGER.debug(
        "按行间距提取答题内容：question_lines=%d candidates=%d options=%d",
        len(question_lines),
        len(candidates),
        len(options),
    )
    return question_lines, options


def quiz_payload(
    question_lines: list[OcrLine],
    options: list[OcrLine],
) -> dict[str, Any]:
    """构造传给答题模型的最小题目数据，避免把坐标等无关信息传入模型。"""
    return {
        "question": "".join(line.text for line in question_lines),
        "options": [
            {"index": index, "text": line.text} for index, line in enumerate(options)
        ],
    }


def random_click_point(
    option: OcrLine,
    jitter: int,
    screen_width: int,
    screen_height: int,
) -> tuple[int, int]:
    """在选项文字框内生成轻微随机、且不越过屏幕边界的点击坐标。"""
    center_x = round((option.left + option.right) / 2)
    center_y = round((option.top + option.bottom) / 2)
    offset_x = random.randint(-jitter, jitter) if jitter > 0 else 0
    offset_y = random.randint(-jitter, jitter) if jitter > 0 else 0
    x = max(option.left + 1, min(option.right - 1, center_x + offset_x))
    y = max(option.top + 1, min(option.bottom - 1, center_y + offset_y))
    return (
        max(0, min(screen_width - 1, x)),
        max(0, min(screen_height - 1, y)),
    )
