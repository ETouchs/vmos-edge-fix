"""执行经过本地布局和视觉字形匹配校验的验证码操作。"""

from __future__ import annotations

import logging
import random
import time

from bilibili.quiz.helper.captcha_vision import (
    CaptchaLayout,
    CaptchaMatchResult,
    random_pixel_click,
)
from vmos_helper import ControlApiClient


LOGGER = logging.getLogger(__name__)
MAX_CAPTCHA_ATTEMPTS = 5
_CLICK_DELAY_RANGE = (1.0, 2.0)


def submit_captcha(
    layout: CaptchaLayout,
    result: CaptchaMatchResult,
    screen_width: int,
    screen_height: int,
    device: ControlApiClient,
    jitter: int,
    dry_run: bool,
) -> bool:
    """按模型给出的候选 ID 顺序点击，再点击本地检测的确认按钮。"""
    candidates = {
        candidate.candidate_id: candidate for candidate in layout.candidates
    }
    for position, match in enumerate(result.matches):
        candidate = candidates.get(match.candidate_id)
        if candidate is None:
            LOGGER.error("验证码候选 ID 在执行阶段不存在：%s", match.candidate_id)
            return False
        x, y = random_pixel_click(
            candidate.bbox,
            candidate.anchor,
            jitter,
            screen_width,
            screen_height,
        )
        LOGGER.info(
            "验证码点击计划：order=%d candidate_id=%s bbox=%s "
            "confidence=%.3f click=(%d,%d) dry_run=%s",
            match.order,
            match.candidate_id,
            candidate.bbox,
            match.confidence,
            x,
            y,
            dry_run,
        )
        if dry_run:
            continue
        if position > 0:
            delay = random.uniform(*_CLICK_DELAY_RANGE)
            LOGGER.info("验证码连续点击前等待：seconds=%.2f", delay)
            time.sleep(delay)
        try:
            device.click(x, y)
        except RuntimeError as exc:
            LOGGER.error(
                "验证码候选点击失败：candidate_id=%s click=(%d,%d) error=%s",
                match.candidate_id,
                x,
                y,
                exc,
            )
            return False

    confirm_x, confirm_y = random_pixel_click(
        layout.confirm_bbox,
        None,
        jitter,
        screen_width,
        screen_height,
    )
    LOGGER.info(
        "验证码确认点击计划：bbox=%s click=(%d,%d) dry_run=%s",
        layout.confirm_bbox,
        confirm_x,
        confirm_y,
        dry_run,
    )
    if dry_run:
        return True
    time.sleep(random.uniform(*_CLICK_DELAY_RANGE))
    try:
        device.click(confirm_x, confirm_y)
    except RuntimeError as exc:
        LOGGER.error("验证码确认点击失败：error=%s", exc)
        return False
    return True


def refresh_captcha(
    layout: CaptchaLayout,
    screen_width: int,
    screen_height: int,
    device: ControlApiClient,
    jitter: int,
    dry_run: bool,
    reason: str,
) -> bool:
    """仅使用通过轮廓校验的刷新按钮安全刷新验证码。"""
    x, y = random_pixel_click(
        layout.refresh_bbox,
        None,
        jitter,
        screen_width,
        screen_height,
    )
    LOGGER.warning(
        "验证码触发安全刷新：reason=%s bbox=%s click=(%d,%d) dry_run=%s",
        reason,
        layout.refresh_bbox,
        x,
        y,
        dry_run,
    )
    if dry_run:
        return True
    try:
        device.click(x, y)
    except RuntimeError as exc:
        LOGGER.error("验证码刷新点击失败：error=%s", exc)
        return False
    time.sleep(random.uniform(1.0, 1.5))
    return True
