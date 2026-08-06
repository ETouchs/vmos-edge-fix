"""转正答题页面的 RapidOCR 结果解析与点击点生成。"""

from __future__ import annotations

import logging
import random
import re
from dataclasses import dataclass
from statistics import median
from typing import Any

from common_helper import OcrLine


LOGGER = logging.getLogger(__name__)
CAPTCHA_TRIGGER_TEXT = "请在下图依次点击"
CAPTCHA_TRIGGER_RE = re.compile(r"(?:请.*下图.*点击|下图.*点击)")
EARLY_SUBMIT_RE = re.compile(r"提\s*前\s*交\s*卷")
PROMOTION_SUCCESS_RE = re.compile(r"晋\s*级\s*大\s*成\s*功")
OFFICIAL_USER_RE = re.compile(
    r"恭\s*喜.*成\s*为.*哔\s*哩\s*哔\s*哩.*正\s*式\s*用\s*户"
)
EXIT_QUIZ_RE = re.compile(r"退\s*出\s*答\s*题")
SET_NICKNAME_RE = re.compile(r"设\s*置\s*昵\s*称")
NICKNAME_INPUT_RE = re.compile(r"[输輸]\s*入\s*昵\s*称")
CONFIRM_RE = re.compile(r"确\s*定")
QUESTION_MARK_RE = re.compile(r"[?？]\s*$")
QUESTION_INDEX_RE = re.compile(r"第\s*\d+\s*/\s*\d+\s*题")
QUESTION_PROGRESS_RE = re.compile(r"第\s*(\d+)\s*/\s*(\d+)\s*题")
WRONG_ANSWER_FEEDBACK_RE = re.compile(r"别\s*气\s*馁")
IGNORED_OPTION_RE = re.compile(
    r"(当前得分|得分超过|规则说明|使用邀请码|小电视校长|^\d+\s*分$)"
)


@dataclass(frozen=True)
class NicknameDialog:
    """昵称弹窗中可安全操作的输入框和确定按钮 OCR 锚点。"""

    input_line: OcrLine | None
    confirm_line: OcrLine


def has_captcha_trigger(lines: list[OcrLine]) -> bool:
    """兼容提示语被 OCR 拆行的情况，判断是否存在点选验证码提示。"""
    if any(CAPTCHA_TRIGGER_RE.search(line.text) for line in lines):
        return True
    combined = "".join(line.text for line in lines)
    return "点击" in combined and ("下图" in combined or "依次" in combined)


def detect_quiz_page(lines: list[OcrLine]) -> str | None:
    """判断 OCR 结果是否处于答题、结果或昵称设置流程。"""
    nickname_dialog = detect_nickname_dialog(lines)
    if nickname_dialog is not None:
        return nickname_dialog.confirm_line.text
    if detect_quiz_complete(lines):
        exit_line = next(
            line for line in lines if EXIT_QUIZ_RE.search(line.text)
        )
        return exit_line.text
    promotion_line = next(
        (line for line in lines if PROMOTION_SUCCESS_RE.search(line.text)),
        None,
    )
    if promotion_line is not None:
        return promotion_line.text
    if has_captcha_trigger(lines):
        LOGGER.debug("答题页面判断命中验证码组合文本特征")
        return CAPTCHA_TRIGGER_TEXT
    for detector in (EARLY_SUBMIT_RE, QUESTION_INDEX_RE):
        for line in lines:
            if detector.search(line.text):
                LOGGER.debug(
                    "答题页面判断命中特征：pattern=%s text=%s",
                    detector.pattern,
                    line.text,
                )
                return line.text
    return None


def page_kind(lines: list[OcrLine], screen_height: int) -> str:
    """按高风险弹窗、结果页、验证码和题目的优先级返回页面类型。"""
    if detect_nickname_dialog(lines) is not None:
        return "nickname_dialog"
    if detect_quiz_complete(lines):
        return "quiz_complete"
    if any(PROMOTION_SUCCESS_RE.search(line.text) for line in lines):
        return "promotion_success"
    if has_captcha_trigger(lines):
        return "captcha"
    if detect_early_submit(lines, screen_height) is not None:
        return "early_submit"
    if any(QUESTION_INDEX_RE.search(line.text) for line in lines):
        return "question"
    return "unknown"


def detect_quiz_complete(lines: list[OcrLine]) -> OcrLine | None:
    """联合确认昵称提交后的完成页，并返回“退出答题”OCR 锚点。

    晋级页在昵称未设置时也同时含有成功文案和“退出答题”，因此只要仍出现
    “设置昵称”入口就必须优先完成昵称流程，绝不能执行退出点击。
    """
    if not any(PROMOTION_SUCCESS_RE.search(line.text) for line in lines):
        return None
    if not any(OFFICIAL_USER_RE.search(line.text) for line in lines):
        return None
    if any(SET_NICKNAME_RE.search(line.text) for line in lines):
        return None
    exit_lines = [line for line in lines if EXIT_QUIZ_RE.search(line.text)]
    return max(exit_lines, key=lambda line: line.top) if exit_lines else None


def detect_promotion_success(lines: list[OcrLine]) -> OcrLine | None:
    """晋级成功时返回位置最低的“设置昵称”入口 OCR 行。"""
    if not any(PROMOTION_SUCCESS_RE.search(line.text) for line in lines):
        return None
    matches = [line for line in lines if SET_NICKNAME_RE.search(line.text)]
    return max(matches, key=lambda line: line.top) if matches else None


def detect_nickname_dialog(lines: list[OcrLine]) -> NicknameDialog | None:
    """同时识别昵称弹窗标题和确定按钮，并返回可选输入框锚点。

    输入框已有文本时占位语会消失，因此它不能作为弹窗分类的必需条件；确定按钮和
    “设置昵称”标题同时存在即可判定，输入框锚点仅在首次输入时强制要求。
    """
    if not any(SET_NICKNAME_RE.search(line.text) for line in lines):
        return None
    confirm_lines = [line for line in lines if CONFIRM_RE.fullmatch(line.text)]
    if not confirm_lines:
        return None
    input_lines = [line for line in lines if NICKNAME_INPUT_RE.search(line.text)]
    input_line = min(input_lines, key=lambda line: line.top) if input_lines else None
    confirm_line = max(confirm_lines, key=lambda line: line.top)
    return NicknameDialog(input_line, confirm_line)


def detect_wrong_answer_options(options: list[OcrLine]) -> set[int]:
    """返回已经显示“别气馁”反馈的选项索引。"""
    indices = {
        index
        for index, option in enumerate(options)
        if WRONG_ANSWER_FEEDBACK_RE.search(option.text)
    }
    if indices:
        LOGGER.debug(
            "识别到答错反馈选项：indices=%s texts=%s",
            sorted(indices),
            [options[index].text for index in sorted(indices)],
        )
    return indices


def question_progress(lines: list[OcrLine]) -> tuple[int, int] | None:
    """从 OCR 行中提取当前题号和总题数，用于流程日志展示。"""
    for line in lines:
        match = QUESTION_PROGRESS_RE.search(line.text)
        if match is not None:
            return int(match.group(1)), int(match.group(2))
    return None


def detect_early_submit(
    lines: list[OcrLine],
    screen_height: int,
) -> OcrLine | None:
    """返回屏幕下半部分位置最低的“提前交卷”OCR 行。"""
    matches = [
        line
        for line in lines
        if line.top >= screen_height * 0.55
        and EARLY_SUBMIT_RE.search(line.text)
    ]
    return max(matches, key=lambda line: line.top) if matches else None


def next_retry_option_index(
    option_count: int,
    excluded_indices: set[int],
    last_clicked_index: int | None,
) -> int | None:
    """从上次点击位置后开始寻找下一未尝试选项。"""
    if option_count <= 0:
        return None
    start = 0 if last_clicked_index is None else last_clicked_index + 1
    for offset in range(option_count):
        index = (start + offset) % option_count
        if index not in excluded_indices:
            return index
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
        if marker_index >= 0 and search_start < len(lines):
            question_end = search_start
        else:
            raise RuntimeError("OCR 没有识别到题号标记或题目")
    question_start = search_start if marker_index >= 0 else question_end
    question_lines = lines[question_start : question_end + 1]
    if not question_lines:
        raise RuntimeError("OCR 题目内容为空")

    candidates = [
        line
        for line in lines[question_end + 1 :]
        if line.top > question_lines[-1].bottom
        and not IGNORED_OPTION_RE.search(line.text)
    ]
    if not candidates:
        raise RuntimeError("识别到题目，但没有识别到答案选项")
    if option_count is not None:
        options = candidates[:option_count]
    else:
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
        "题目解析完成：question_lines=%d candidates=%d options=%d",
        len(question_lines),
        len(candidates),
        len(options),
    )
    return question_lines, options


def quiz_payload(
    question_lines: list[OcrLine],
    options: list[OcrLine],
    excluded_option_indices: set[int] | None = None,
) -> dict[str, Any]:
    """构造文本答题模型使用的最小题目数据。"""
    excluded = excluded_option_indices or set()
    return {
        "question": "".join(line.text for line in question_lines),
        "options": [
            {"index": index, "text": line.text}
            for index, line in enumerate(options)
            if index not in excluded
        ],
    }


def random_ocr_click_point(
    line: OcrLine,
    jitter: int,
    screen_width: int,
    screen_height: int,
) -> tuple[int, int]:
    """在 OCR 文字框内生成轻微随机且不越界的点击坐标。"""
    center_x = round((line.left + line.right) / 2)
    center_y = round((line.top + line.bottom) / 2)
    offset_x = random.randint(-jitter, jitter) if jitter > 0 else 0
    offset_y = random.randint(-jitter, jitter) if jitter > 0 else 0
    x = max(line.left + 1, min(line.right - 1, center_x + offset_x))
    y = max(line.top + 1, min(line.bottom - 1, center_y + offset_y))
    return (
        max(0, min(screen_width - 1, x)),
        max(0, min(screen_height - 1, y)),
    )
