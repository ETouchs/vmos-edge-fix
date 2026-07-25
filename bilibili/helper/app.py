"""哔哩哔哩 App 的跨任务公共操作。"""

from __future__ import annotations

import logging

from vmos_helper import ControlApiClient


LOGGER = logging.getLogger(__name__)
BILIBILI_PACKAGE_NAME = "tv.danmaku.bili"


class BilibiliApp:
    """基于 VMOS Control API 封装所有 B 站任务都会使用的基础操作。"""

    def __init__(self, device: ControlApiClient) -> None:
        self.device = device

    def start(self) -> None:
        """仅按包名启动哔哩哔哩，保留 Android 已有任务栈中的页面状态。"""
        LOGGER.info(
            "按包名启动哔哩哔哩 App：package=%s endpoint=/activity/start",
            BILIBILI_PACKAGE_NAME,
        )
        self.device.start_app(BILIBILI_PACKAGE_NAME)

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
