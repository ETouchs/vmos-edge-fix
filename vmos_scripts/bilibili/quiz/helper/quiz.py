"""转正答题页面的 RapidOCR 结果解析与点击点生成。"""

from __future__ import annotations

import logging
import random
import re
from io import BytesIO
from dataclasses import dataclass
from statistics import median
from typing import Any

from common_helper import OcrLine, run_ocr


LOGGER = logging.getLogger(__name__)
CAPTCHA_TRIGGER_TEXT = "请在下图依次点击"
CAPTCHA_TRIGGER_RE = re.compile(r"(?:请.*下图.*点击|下图.*点击)")
EARLY_SUBMIT_RE = re.compile(r"提\s*前\s*交\s*卷")
PROMOTION_SUCCESS_RE = re.compile(
    r"(?:晋\s*级\s*大\s*成\s*功|Promoted)",
    re.IGNORECASE,
)
OFFICIAL_USER_RE = re.compile(
    r"(?:恭\s*喜.*成\s*为.*哔\s*哩\s*哔\s*哩.*正\s*式\s*用\s*户|"
    r"Welcome\s+to\s+bilibili\s+Membership[!.]?)",
    re.IGNORECASE,
)
EXIT_QUIZ_RE = re.compile(r"(?:退\s*出\s*答\s*题|Exit\s+Quiz)", re.IGNORECASE)
SET_NICKNAME_RE = re.compile(
    r"(?:设\s*置\s*昵\s*称|(?:Set|Unlock\s+with)\s+Nickname)",
    re.IGNORECASE,
)
UNLOCK_WITH_NICKNAME_RE = re.compile(
    r"Unlock\s+with\s+Nickname",
    re.IGNORECASE,
)
NICKNAME_DIALOG_TITLE_RE = re.compile(
    r"(?:设\s*置\s*昵\s*称|Set\s+Nickname)",
    re.IGNORECASE,
)
NICKNAME_INPUT_RE = re.compile(r"[输輸]\s*入\s*昵\s*称")
NICKNAME_DESCRIPTION_RE = re.compile(
    r"(?:解锁.*特权|Set\s+nickname\s+to\s+unlock\s+remaining|^privileges$)",
    re.IGNORECASE,
)
CONFIRM_RE = re.compile(r"(?:确\s*定|Confirm)", re.IGNORECASE)
CANCEL_RE = re.compile(r"(?:取\s*消|Cancel)", re.IGNORECASE)
QUIZ_INTRO_TITLE_RE = re.compile(r"bilibili\s+Certification\s+Quiz", re.IGNORECASE)
QUIZ_INTRO_START_RE = re.compile(r"Start", re.IGNORECASE)
QUESTION_MARK_RE = re.compile(r"[?？]\s*$")
QUESTION_INDEX_RE = re.compile(
    r"(?:第\s*\d+\s*/\s*\d+\s*题|Question\s+\d+\s*/\s*\d+)",
    re.IGNORECASE,
)
QUESTION_PROGRESS_RE = re.compile(
    r"(?:第\s*(\d+)\s*/\s*(\d+)\s*题|Question\s+(\d+)\s*/\s*(\d+))",
    re.IGNORECASE,
)
WRONG_ANSWER_FEEDBACK_RE = re.compile(r"别\s*气\s*馁")
IGNORED_OPTION_RE = re.compile(
    r"(?:当前得分|得分超过|规则说明|使用邀请码|小电视校长|^\d+\s*分$|"
    r"^Process(?:\s+\d+)?$|^Goal\s*:\s*\d+$|"
    r"Become\s+a\s+full\s+member\s+after)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class NicknameDialog:
    """昵称弹窗中可安全操作的输入框、已填文本和确定按钮锚点。"""

    input_anchor: OcrLine
    input_text_line: OcrLine | None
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
    promotion_target = detect_promotion_success(lines)
    if promotion_target is not None:
        return promotion_target.text
    if has_captcha_trigger(lines):
        LOGGER.debug("答题页面判断命中验证码组合文本特征")
        return CAPTCHA_TRIGGER_TEXT
    intro_line = detect_quiz_intro(lines)
    if intro_line is not None:
        return intro_line.text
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
    if detect_promotion_success(lines) is not None:
        return "promotion_success"
    if has_captcha_trigger(lines):
        return "captcha"
    if detect_quiz_intro(lines) is not None:
        return "quiz_intro"
    if detect_early_submit(lines, screen_height) is not None:
        return "early_submit"
    if any(QUESTION_INDEX_RE.search(line.text) for line in lines):
        return "question"
    return "unknown"


def detect_quiz_intro(lines: list[OcrLine]) -> OcrLine | None:
    """识别英文答题欢迎弹窗，并返回可安全点击的 Start OCR 行。"""
    if not any(QUIZ_INTRO_TITLE_RE.search(line.text) for line in lines):
        return None
    starts = [line for line in lines if QUIZ_INTRO_START_RE.fullmatch(line.text)]
    return max(starts, key=lambda line: line.top) if starts else None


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
    """返回晋级成功页中可安全点击的“设置昵称”入口 OCR 行。

    英文结果页的 ``Promoted`` 可能被背景图干扰而漏识别；完整动作文案
    ``Unlock with Nickname`` 本身足以唯一确认入口。普通 ``Set Nickname`` 仍要求
    同屏存在晋级成功文案，避免把昵称弹窗标题误当成入口。
    """
    matches = [line for line in lines if SET_NICKNAME_RE.search(line.text)]
    if not matches:
        return None
    if any(PROMOTION_SUCCESS_RE.search(line.text) for line in lines):
        return max(matches, key=lambda line: line.top)
    unlock_matches = [
        line
        for line in matches
        if UNLOCK_WITH_NICKNAME_RE.fullmatch(line.text.strip())
    ]
    return max(unlock_matches, key=lambda line: line.top) if unlock_matches else None


def recover_unlock_with_nickname(
    image: bytes,
    lines: list[OcrLine],
    min_score: float,
    ocr_engine: Any,
) -> OcrLine | None:
    """对英文结果页按钮区域局部复检，并返回映射到整屏的昵称入口锚点。

    RapidOCR 会缩放超长整屏截图，日志中出现过标题和退出按钮均命中、橙色昵称按钮
    却只被识别成单个字母的情况。这里只在晋级标题、正式会员文案和退出按钮三项均已
    命中时裁剪它们之间的区域再次识别；结果仍须完整匹配动作文案，不能按固定坐标猜点。
    """
    promotion_lines = [
        line for line in lines if PROMOTION_SUCCESS_RE.search(line.text)
    ]
    official_lines = [line for line in lines if OFFICIAL_USER_RE.search(line.text)]
    exit_lines = [line for line in lines if EXIT_QUIZ_RE.search(line.text)]
    if not promotion_lines or not official_lines or not exit_lines:
        return None
    crop_top = max(
        max(line.bottom for line in promotion_lines),
        max(line.bottom for line in official_lines),
    )
    crop_bottom = min(line.top for line in exit_lines)
    if crop_bottom <= crop_top:
        return None
    try:
        from PIL import Image

        with Image.open(BytesIO(image)) as source:
            crop = source.convert("RGB").crop(
                (0, crop_top, source.width, crop_bottom)
            )
            encoded = BytesIO()
            crop.save(encoded, format="PNG")
    except (OSError, ValueError) as exc:
        LOGGER.warning("英文晋级页昵称入口局部复检无法裁剪截图：error=%s", exc)
        return None
    recovered_lines = run_ocr(encoded.getvalue(), min_score, ocr_engine)
    matches = [
        line
        for line in recovered_lines
        if UNLOCK_WITH_NICKNAME_RE.fullmatch(line.text.strip())
    ]
    if not matches:
        LOGGER.warning(
            "英文晋级页昵称入口局部复检仍未命中：crop=(0,%d,%d,%d) ocr_texts=%s",
            crop_top,
            crop.width,
            crop_bottom,
            [line.text for line in recovered_lines[:20]],
        )
        return None
    target = max(matches, key=lambda line: line.top)
    mapped = OcrLine(
        target.text,
        target.score,
        [[point[0], point[1] + crop_top] for point in target.box],
    )
    LOGGER.info(
        "英文晋级页昵称入口局部复检成功：text=%s score=%.3f "
        "crop=(0,%d,%d,%d) mapped_bbox=(%d,%d,%d,%d)",
        mapped.text,
        mapped.score,
        crop_top,
        crop.width,
        crop_bottom,
        mapped.left,
        mapped.top,
        mapped.right,
        mapped.bottom,
    )
    return mapped


def detect_nickname_dialog(lines: list[OcrLine]) -> NicknameDialog | None:
    """同时识别昵称弹窗标题和确定按钮，并返回输入框安全锚点。

    中文弹窗优先使用“输入昵称”占位语；英文空输入框没有 OCR 文本，因此根据标题、
    说明文案和 Cancel/Confirm 按钮的当轮位置推导输入框中心。若说明文案和按钮之间
    出现额外 OCR 行，则把它作为已经输入的昵称文本及输入锚点。
    """
    title_lines = [
        line for line in lines if NICKNAME_DIALOG_TITLE_RE.search(line.text)
    ]
    if not title_lines:
        return None
    confirm_lines = [line for line in lines if CONFIRM_RE.fullmatch(line.text)]
    if not confirm_lines:
        return None
    title_line = min(title_lines, key=lambda line: line.top)
    confirm_line = max(confirm_lines, key=lambda line: line.top)
    input_lines = [line for line in lines if NICKNAME_INPUT_RE.search(line.text)]
    if input_lines:
        input_anchor = min(input_lines, key=lambda line: line.top)
        return NicknameDialog(input_anchor, None, confirm_line)

    between = [
        line
        for line in lines
        if line.top > title_line.bottom
        and line.bottom < confirm_line.top
        and not CONFIRM_RE.fullmatch(line.text)
        and not CANCEL_RE.fullmatch(line.text)
        and not NICKNAME_DIALOG_TITLE_RE.fullmatch(line.text)
    ]
    entered_lines = [
        line
        for line in between
        if not NICKNAME_DESCRIPTION_RE.search(line.text)
    ]
    if entered_lines:
        input_text_line = max(entered_lines, key=lambda line: line.top)
        return NicknameDialog(input_text_line, input_text_line, confirm_line)

    reference_bottom = max(
        (line.bottom for line in between),
        default=title_line.bottom,
    )
    if reference_bottom >= confirm_line.top:
        return None
    cancel_lines = [line for line in lines if CANCEL_RE.fullmatch(line.text)]
    horizontal_anchors = [title_line, confirm_line, *cancel_lines, *between]
    center_x = round(
        (
            min(line.left for line in horizontal_anchors)
            + max(line.right for line in horizontal_anchors)
        )
        / 2
    )
    center_y = round((reference_bottom + confirm_line.top) / 2)
    input_anchor = OcrLine(
        "昵称输入框组合锚点",
        min(line.score for line in (title_line, confirm_line)),
        [
            [center_x - 20, center_y - 20],
            [center_x + 20, center_y - 20],
            [center_x + 20, center_y + 20],
            [center_x - 20, center_y + 20],
        ],
    )
    return NicknameDialog(input_anchor, None, confirm_line)


def detect_wrong_answer_options(
    options: list[OcrLine],
    image: bytes | None = None,
) -> set[int]:
    """返回中文文字或英文红色高亮明确标记的错误选项索引。

    英文页没有答错文案，只会把错误选项变红并显示红色叉号。颜色识别只在没有中文
    文字反馈时启用，并要求恰好一个选项达到红色像素门槛；多处红色噪声时拒绝猜测。
    """
    indices = {
        index
        for index, option in enumerate(options)
        if WRONG_ANSWER_FEEDBACK_RE.search(option.text)
    }
    if not indices and image is not None:
        indices = _detect_red_wrong_option(options, image)
    if indices:
        LOGGER.debug(
            "识别到答错反馈选项：indices=%s texts=%s",
            sorted(indices),
            [options[index].text for index in sorted(indices)],
        )
    return indices


def _detect_red_wrong_option(
    options: list[OcrLine],
    image: bytes,
) -> set[int]:
    """使用英文错误态的高饱和红色文字和叉号检测唯一错误选项。"""
    try:
        import cv2
        import numpy as np
    except ImportError as exc:
        raise RuntimeError("缺少 OpenCV/numpy，无法识别英文答错反馈") from exc
    screen = cv2.imdecode(np.frombuffer(image, dtype=np.uint8), cv2.IMREAD_COLOR)
    if screen is None:
        raise RuntimeError("无法解码截图以识别英文答错反馈")
    screen_height, screen_width = screen.shape[:2]
    matched: list[int] = []
    summaries: list[dict[str, Any]] = []
    for index, option in enumerate(options):
        margin_y = max(8, round(option.height * 0.5))
        top = max(0, option.top - margin_y)
        bottom = min(screen_height, option.bottom + margin_y)
        left = max(0, round(screen_width * 0.05))
        right = min(screen_width, round(screen_width * 0.95))
        if bottom <= top or right <= left:
            continue
        hsv = cv2.cvtColor(screen[top:bottom, left:right], cv2.COLOR_BGR2HSV)
        hue, saturation, value = cv2.split(hsv)
        red = (
            ((hue <= 10) | (hue >= 170))
            & (saturation > 80)
            & (value > 100)
        )
        red_count = int(red.sum())
        required = max(100, round(red.size * 0.005))
        summaries.append(
            {
                "index": index,
                "red_pixels": red_count,
                "required": required,
            }
        )
        if red_count >= required:
            matched.append(index)
    LOGGER.debug("英文答错红色区域检测摘要：%s", summaries)
    if len(matched) != 1:
        if matched:
            LOGGER.warning(
                "英文答错红色区域命中不唯一，本轮不据此排除选项：indices=%s",
                matched,
            )
        return set()
    return {matched[0]}


def question_progress(lines: list[OcrLine]) -> tuple[int, int] | None:
    """从 OCR 行中提取当前题号和总题数，用于流程日志展示。"""
    for line in lines:
        match = QUESTION_PROGRESS_RE.search(line.text)
        if match is not None:
            groups = match.groups()
            current = groups[0] or groups[2]
            total = groups[1] or groups[3]
            return int(current), int(total)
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
    typical_height = median(line.height for line in candidates)
    max_section_gap = max(screen_height * 0.12, typical_height * 5)
    option_lines = [candidates[0]]
    for candidate in candidates[1:]:
        if candidate.top - option_lines[-1].top > max_section_gap:
            break
        option_lines.append(candidate)

    continuation_gap = max(8, typical_height * 0.75)
    groups: list[list[OcrLine]] = [[option_lines[0]]]
    for candidate in option_lines[1:]:
        vertical_gap = candidate.top - groups[-1][-1].bottom
        if vertical_gap <= continuation_gap:
            groups[-1].append(candidate)
        else:
            groups.append([candidate])
        if len(groups) > 6:
            break
    options = [_merge_ocr_lines(group) for group in groups[:option_count or 6]]
    if option_count is not None and len(options) != option_count:
        raise RuntimeError(
            "固定选项数未完整识别："
            f"expected={option_count} actual={len(options)}"
        )
    LOGGER.debug(
        "题目解析完成：question_lines=%d candidates=%d options=%d",
        len(question_lines),
        len(candidates),
        len(options),
    )
    return question_lines, options


def _merge_ocr_lines(lines: list[OcrLine]) -> OcrLine:
    """把同一英文选项被 OCR 拆出的多行合并为一个文本与点击框。"""
    left = min(line.left for line in lines)
    top = min(line.top for line in lines)
    right = max(line.right for line in lines)
    bottom = max(line.bottom for line in lines)
    return OcrLine(
        " ".join(line.text for line in lines),
        min(line.score for line in lines),
        [[left, top], [right, top], [right, bottom], [left, bottom]],
    )


def quiz_payload(
    question_lines: list[OcrLine],
    options: list[OcrLine],
    excluded_option_indices: set[int] | None = None,
) -> dict[str, Any]:
    """构造文本答题模型使用的最小题目数据。"""
    excluded = excluded_option_indices or set()
    return {
        "question": join_ocr_text(question_lines),
        "options": [
            {"index": index, "text": line.text}
            for index, line in enumerate(options)
            if index not in excluded
        ],
    }


def join_ocr_text(lines: list[OcrLine]) -> str:
    """用空格连接 OCR 多行文本，避免英文换行处单词直接粘连。"""
    return " ".join(line.text for line in lines)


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
