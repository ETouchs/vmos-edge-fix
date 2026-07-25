"""哔哩哔哩 App 的跨任务公共操作。"""

from __future__ import annotations

import logging

from vmos_helper import ControlApiClient


LOGGER = logging.getLogger(__name__)
BILIBILI_PACKAGE_NAME = "tv.danmaku.bili"
BILIBILI_MAIN_ACTIVITY = "tv.danmaku.bili.MainActivityV2"


class BilibiliApp:
    """基于 VMOS Control API 封装所有 B 站任务都会使用的基础操作。"""

    def __init__(self, device: ControlApiClient) -> None:
        self.device = device

    def start(self) -> None:
        """启动哔哩哔哩主 Activity。"""
        LOGGER.info(
            "启动哔哩哔哩 App：package=%s activity=%s",
            BILIBILI_PACKAGE_NAME,
            BILIBILI_MAIN_ACTIVITY,
        )
        self.device.start_activity(
            BILIBILI_PACKAGE_NAME,
            BILIBILI_MAIN_ACTIVITY,
        )

    def click_text(self, text: str, wait_timeout: int) -> None:
        """执行 B 站页面导航，目标节点已选中时直接视为导航完成。"""
        LOGGER.info("查找并点击 B 站文本节点：text=%s", text)
        # B 站会恢复上次停留的底部标签；已选中即表示导航目标满足，不应因重复
        # click 返回 false 而中断整个任务。
        self.device.click_text(
            text,
            wait_timeout,
            accept_selected=True,
        )
