"""转正答题任务中的验证码页面处理。"""

from __future__ import annotations

import json
import logging
import random
import re
import time

from common_helper.image_ocr import OcrLine
from vmos_helper import ControlApiClient


LOGGER = logging.getLogger(__name__)

# 验证码候选区域中需要过滤的无关文本关键字（扩展"分"等常见背景字）。
_CAPTCHA_BLACKLIST = ("确认", "当前", "得分", "转正", "规则", "说明", "分", "答题", "挑战")

# 提示行与目标字行之间的 Y 轴容差（像素）。
_PROMPT_Y_TOLERANCE = 60

# 候选字区域相对提示行的最小 Y 偏移（像素）。
_CANDIDATE_Y_OFFSET = 40

# 每次点击之间的随机延迟范围（秒），模拟真实人类操作。
_CLICK_DELAY_RANGE = (1.0, 2.0)

# 验证码匹配失败后的最大刷新重试次数。
MAX_CAPTCHA_ATTEMPTS = 5


def _extract_chinese(text: str) -> str:
    """仅保留文本中的汉字。"""
    return re.sub(r"[^\u4e00-\u9fa5]", "", text)


def _find_confirm_line(lines: list[OcrLine]) -> OcrLine | None:
    """定位验证码弹窗右下角的"确认"按钮 OCR 行。"""
    for line in lines:
        if "确认" in line.text and "点击" not in line.text:
            return line
    return None


def _parse_captcha_targets(
    lines: list[OcrLine],
) -> tuple[list[str], dict[str, tuple[int, int]], OcrLine | None]:
    """从 OCR 结果中解析验证码的目标字顺序和候选字坐标。

    返回值:
        targets: 需要按顺序点击的汉字列表，例如 ``["米", "面"]``。
        candidates: 候选区域中每个汉字到其屏幕中心坐标的映射。
        confirm_line: 确认按钮的 OCR 行（若定位到）。
    """
    prompt_line: OcrLine | None = None
    prompt_y: float = -1
    raw_targets = ""
    candidates: dict[str, tuple[int, int]] = {}

    # 第一遍：寻找包含"点击"的提示语，记录其 Y 中心作为布局锚点。
    for line in lines:
        if "点击" in line.text:
            prompt_line = line
            prompt_y = (line.top + line.bottom) / 2
            # OCR 可能将提示语和目标字识别在同一行，例如"请依次点击:米面"。
            suffix = line.text.split("点击")[-1]
            if suffix:
                raw_targets += _extract_chinese(suffix)
            break

    if prompt_y < 0 or prompt_line is None:
        LOGGER.warning("验证码页面中未找到包含'点击'的提示行")
        return [], {}, None

    confirm_line = _find_confirm_line(lines)

    # 确定验证码图片卡片的边界范畴，过滤卡片外部（如背景页面得分、规则等无关字）。
    card_left = prompt_line.left - 20
    card_right = confirm_line.right + 20 if confirm_line else prompt_line.right + 400
    card_top = prompt_y + _CANDIDATE_Y_OFFSET
    card_bottom = confirm_line.top - 5 if confirm_line else prompt_y + 600

    LOGGER.debug(
        "验证码卡片图片限定范围: X=[%d, %d], Y=[%d, %d]",
        card_left,
        card_right,
        card_top,
        card_bottom,
    )

    # 第二遍：根据相对 prompt_y 的位置及卡片边界分类为'目标字'或'候选字'。
    for line in lines:
        x_center = round((line.left + line.right) / 2)
        y_center = round((line.top + line.bottom) / 2)
        clean = _extract_chinese(line.text)
        if not clean:
            continue

        # A. 与提示行同一水平线附近、且自身不含"点击"的文本 → 目标字。
        if abs(y_center - prompt_y) < _PROMPT_Y_TOLERANCE:
            if "点击" not in line.text:
                raw_targets += clean

        # B. 在提示行下方、且在验证码图片卡片边界内的区域 → 候选字（待点选图片上的文字）。
        elif (
            card_top <= y_center <= card_bottom
            and card_left <= x_center <= card_right
        ):
            if any(kw in line.text for kw in _CAPTCHA_BLACKLIST):
                continue
            for char in clean:
                candidates[char] = (x_center, y_center)

    targets = list(_extract_chinese(raw_targets))
    return targets, candidates, confirm_line


def _find_refresh_position(
    lines: list[OcrLine],
) -> tuple[int, int] | None:
    """估算验证码刷新按钮 (↻) 的屏幕坐标。"""
    confirm_line = _find_confirm_line(lines)
    prompt_line = None
    for line in lines:
        if "点击" in line.text:
            prompt_line = line
            break

    if confirm_line is None or prompt_line is None:
        return None

    # Y：与"确认"按钮同一水平线。
    y = round((confirm_line.top + confirm_line.bottom) / 2)

    # X：刷新按钮在弹窗底部左侧。
    card_left = prompt_line.left
    card_width = confirm_line.right - card_left
    if card_width <= 0:
        return None
    x = card_left + round(card_width * 0.15)

    return x, y


def _click_refresh(
    lines: list[OcrLine],
    device: ControlApiClient,
) -> bool:
    """尝试点击验证码刷新按钮以获取新的验证码。"""
    pos = _find_refresh_position(lines)
    if pos is None:
        LOGGER.warning("无法定位验证码刷新按钮，跳过刷新")
        return False
    x, y = pos
    LOGGER.info("点击验证码刷新按钮：坐标=(%d, %d)", x, y)
    try:
        device.click(x, y)
        time.sleep(random.uniform(1.0, 1.5))
        return True
    except RuntimeError as exc:
        LOGGER.error("点击验证码刷新按钮失败：error=%s", exc)
        return False


def handle_captcha(
    trigger: str,
    screen_text: str,
    lines: list[OcrLine],
    screen_width: int,
    screen_height: int,
    device: ControlApiClient,
    click_jitter: int,
) -> bool:
    """识别验证码目标字并按顺序自动点击，最后点击确认。

    Returns:
        ``True`` 表示所有目标字及确认按钮均成功点击；
        ``False`` 表示解析或点击过程中存在失败。
    """
    raw_ocr = {
        "screen": {"width": screen_width, "height": screen_height},
        "fullText": screen_text,
        "lines": [line.as_dict() for line in lines],
    }
    LOGGER.warning("检测到验证码提示：%s", trigger)
    LOGGER.debug(
        "验证码 OCR：%s",
        json.dumps(raw_ocr, ensure_ascii=False),
    )

    # ---- 解析目标字与候选字 ----
    targets, candidates, confirm_line = _parse_captcha_targets(lines)

    if not targets:
        LOGGER.error(
            "验证码解析失败：未能提取目标字，可能顶栏字体扭曲过于严重；尝试刷新"
        )
        _click_refresh(lines, device)
        return False

    LOGGER.info(
        "验证码目标字提取完成：targets=%s candidates=%s",
        targets,
        list(candidates.keys()),
    )

    # 检查所有目标字是否都有对应的候选坐标。
    missing = [char for char in targets if char not in candidates]
    if missing:
        LOGGER.error(
            "验证码匹配失败：以下目标字未在候选区域找到坐标：%s "
            "（可用候选：%s）；尝试刷新",
            missing,
            list(candidates.keys()),
        )
        _click_refresh(lines, device)
        return False

    # ---- 1. 按顺序点击目标字，每次间隔 1-2 秒 ----
    for i, char in enumerate(targets):
        raw_x, raw_y = candidates[char]

        if click_jitter > 0:
            offset_x = random.randint(-click_jitter, click_jitter)
            offset_y = random.randint(-click_jitter, click_jitter)
        else:
            offset_x = 0
            offset_y = 0
        x = max(0, min(screen_width - 1, raw_x + offset_x))
        y = max(0, min(screen_height - 1, raw_y + offset_y))

        if i > 0:
            delay = random.uniform(*_CLICK_DELAY_RANGE)
            LOGGER.info(
                "验证码点击延迟：第 %d/%d 次点击前等待 %.2f 秒",
                i + 1,
                len(targets),
                delay,
            )
            time.sleep(delay)

        LOGGER.info(
            "验证码点击目标字：第 %d/%d 次，目标字='%s'，坐标=(%d, %d)",
            i + 1,
            len(targets),
            char,
            x,
            y,
        )
        try:
            device.click(x, y)
        except RuntimeError as exc:
            LOGGER.error(
                "验证码点击失败：第 %d/%d 次，目标字='%s'，error=%s；尝试刷新",
                i + 1,
                len(targets),
                char,
                exc,
            )
            _click_refresh(lines, device)
            return False

    # ---- 2. 点击确认按钮，间隔 1-2 秒 ----
    confirm_delay = random.uniform(*_CLICK_DELAY_RANGE)
    LOGGER.info("目标字点击完毕，等待 %.2f 秒后点击'确认'按钮", confirm_delay)
    time.sleep(confirm_delay)

    if confirm_line is not None:
        confirm_x = round((confirm_line.left + confirm_line.right) / 2)
        confirm_y = round((confirm_line.top + confirm_line.bottom) / 2)
    else:
        # 若未精准定位确认按钮，按刷新按钮推算右侧确认位置
        pos = _find_refresh_position(lines)
        if pos:
            # 确认按钮位于卡片右侧
            prompt_line = next((l for l in lines if "点击" in l.text), None)
            confirm_x = prompt_line.right - 40 if prompt_line else screen_width - 100
            confirm_y = pos[1]
        else:
            LOGGER.error("无法定位确认按钮坐标，提交失败")
            _click_refresh(lines, device)
            return False

    LOGGER.info("点击验证码'确认'按钮：坐标=(%d, %d)", confirm_x, confirm_y)
    try:
        device.click(confirm_x, confirm_y)
    except RuntimeError as exc:
        LOGGER.error("点击验证码确认按钮失败：error=%s", exc)
        return False

    LOGGER.info(
        "验证码自动点击及确认提交全部完成：共点击 %d 个目标字 + 确认按钮",
        len(targets),
    )
    return True
