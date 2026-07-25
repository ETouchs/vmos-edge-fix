"""转正答题任务中的随机等待封装。"""

from __future__ import annotations

import logging
import random
import time


LOGGER = logging.getLogger(__name__)


def wait_random_interval(
    interval_range: tuple[float, float],
    trigger: str,
    answered_count: int,
) -> float:
    """在指定秒数范围内随机等待，并返回本次实际等待时间。

    ``trigger`` 必须说明触发了什么条件以及等待后的动作，便于从持续运行日志中
    区分“答案点击后的下一题等待”和“异常或主动跳过后的重试等待”。
    """
    interval_min, interval_max = interval_range
    wait_seconds = random.uniform(interval_min, interval_max)
    LOGGER.info(
        "触发随机等待：trigger=%s range=%.1f-%.1f "
        "wait_seconds=%.3f answered_count=%d",
        trigger,
        interval_min,
        interval_max,
        wait_seconds,
        answered_count,
    )
    time.sleep(wait_seconds)
    return wait_seconds
