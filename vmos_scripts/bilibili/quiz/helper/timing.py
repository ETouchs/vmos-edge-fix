"""转正答题任务中的随机等待封装。"""

from __future__ import annotations

import logging
import random
import time


LOGGER = logging.getLogger(__name__)


def wait_page_transition(delay_ms: int, trigger: str, answered_count: int) -> float:
    """点击接口成功后按毫秒等待页面跳转，并返回实际等待秒数。

    该固定缓冲与随机重试间隔职责不同：先给 Android 页面处理点击和启动跳转的
    时间，再开始计算下一轮截图前的随机间隔。
    """
    wait_seconds = delay_ms / 1000
    LOGGER.info(
        "等待页面跳转：trigger=%s delay_ms=%d answered_count=%d",
        trigger,
        delay_ms,
        answered_count,
    )
    time.sleep(wait_seconds)
    return wait_seconds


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
