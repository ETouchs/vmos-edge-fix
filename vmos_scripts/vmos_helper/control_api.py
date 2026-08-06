"""VMOS Edge Control API 客户端。

接口定义以 ``docs/api/vmos-control-api.txt`` 为准。业务脚本不应自行拼接
接口路径或直接发送 VMOS HTTP 请求。
"""

from __future__ import annotations

import io
import ipaddress
import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


SCREENSHOT_PATH = "/screenshot/format?format=png&quality=100"
SCREENSHOT_STORAGE_ENV = "VMOS_SCENE_SCREENSHOT_DIR"
LOGGER = logging.getLogger(__name__)


def format_host(host: str) -> str:
    """格式化主机名或 IP，IPv6 地址会自动补方括号。"""
    value = host.strip().strip("[]")
    try:
        return f"[{value}]" if ipaddress.ip_address(value).version == 6 else value
    except ValueError:
        return value


def build_control_base_url(device_host: str, device_id: str) -> str:
    """构造云机外部调用所需的 Control API 基础地址。

    地址格式来自 ``docs/api/vmos-control-api.txt`` 的“云机外 HTTP 调用”章节。
    """
    clean_host = device_host.strip()
    if not clean_host:
        raise ValueError("device_host 不能为空")
    quoted_device_id = urllib.parse.quote(device_id.strip(), safe="")
    if not quoted_device_id:
        raise ValueError("device_id 不能为空")
    return (
        f"http://{format_host(clean_host)}:18182"
        f"/android_api/v2/{quoted_device_id}"
    )


class ControlApiClient:
    """对 VMOS Edge Control API 的小型同步封装。"""

    def __init__(self, base_url: str, timeout: float = 30) -> None:
        if not base_url.strip():
            raise ValueError("base_url 不能为空")
        if timeout <= 0:
            raise ValueError("timeout 必须大于 0")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._screenshot_storage_dir = os.getenv(SCREENSHOT_STORAGE_ENV, "").strip()
        self._screenshot_count = 0
        # 局域网设备请求不应继承桌面环境中的 HTTP_PROXY。
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _request(self, request: urllib.request.Request) -> bytes:
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"VMOS 接口返回 HTTP {exc.code}：{request.full_url}；{detail}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RuntimeError(
                f"调用 VMOS 接口失败：{request.full_url}；{exc}"
            ) from exc

    def post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        """调用 JSON POST 接口并校验 VMOS 通用响应结构。"""
        url = f"{self.base_url}/{path.lstrip('/')}"
        LOGGER.debug(
            "调用 VMOS POST 接口：path=%s payload=%s",
            path,
            payload,
        )
        request = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        raw = self._request(request)
        try:
            result = json.loads(raw)
        except json.JSONDecodeError as exc:
            preview = raw[:300].decode("utf-8", errors="replace")
            raise RuntimeError(
                f"VMOS 接口未返回合法 JSON：{url}；{preview}"
            ) from exc
        if not isinstance(result, dict):
            raise RuntimeError(
                f"VMOS 接口 JSON 顶层必须是对象：{url}；"
                f"实际为 {type(result).__name__}"
            )
        if result.get("code") != 200:
            raise RuntimeError(
                f"VMOS 接口执行失败：{path}；"
                f"code={result.get('code')} msg={result.get('msg')} "
                f"request_id={result.get('request_id')}"
            )
        LOGGER.debug(
            "VMOS POST 接口成功：path=%s request_id=%s",
            path,
            result.get("request_id"),
        )
        return result

    def start_app(self, package_name: str) -> None:
        """按包名启动应用，不指定具体 Activity。

        使用 ``docs/api/vmos-control-api.txt`` 中的 ``POST /activity/start``。
        Android 会按应用启动入口或已有任务栈恢复页面，适合需要保留 App 当前页面
        状态的自动化任务。
        """
        self.post("/activity/start", {"package_name": package_name})

    def start_activity(self, package_name: str, class_name: str) -> None:
        """启动指定 Android Activity。"""
        self.post(
            "/activity/start_activity",
            {"package_name": package_name, "class_name": class_name},
        )

    def click_text(
        self,
        text: str,
        wait_timeout: int,
        accept_selected: bool = False,
    ) -> None:
        """按文本查找并点击节点，可将已选中的导航节点视为成功。

        VMOS 不同版本分别使用 ``action_performed`` 或 ``action_success`` 表示
        动作结果，两者任一明确为 ``true`` 才视为点击成功。``accept_selected``
        适用于底部标签等幂等导航：节点已经 ``selected=true`` 时无需重复点击。
        """
        text_pattern = f"{re.escape(text)}.*"
        selectors = (
            {"text": text},
            {"content_desc": text_pattern, "clickable": True},
            {"name": text_pattern, "clickable": True},
        )
        last_problem = "无障碍节点匹配为空"
        matched_node = False
        for index, selector in enumerate(selectors):
            # 首次按精确文本等待较长时间；后续选择器只作快速兼容回退。
            result = self.post(
                "/accessibility/node",
                {
                    "selector": selector,
                    "action": "click",
                    "wait_timeout": wait_timeout if index == 0 else 3000,
                    "wait_interval": 500,
                },
            )
            data = result.get("data")
            if not isinstance(data, dict):
                reason = "接口没有返回节点数据"
                if not matched_node:
                    last_problem = reason
                LOGGER.debug(
                    "无障碍选择器未完成点击：text=%s selector=%s reason=%s",
                    text,
                    selector,
                    reason,
                )
                continue
            nodes = data.get("nodes")
            if not isinstance(nodes, list) or not nodes:
                reason = "无障碍节点匹配为空"
                if not matched_node:
                    last_problem = reason
                LOGGER.debug(
                    "无障碍选择器未完成点击：text=%s selector=%s reason=%s",
                    text,
                    selector,
                    reason,
                )
                continue
            matched_node = True
            LOGGER.debug(
                "无障碍节点动作响应：text=%s selector=%s "
                "success=%r action_performed=%r action_success=%r nodes=%s",
                text,
                selector,
                data.get("success"),
                data.get("action_performed"),
                data.get("action_success"),
                nodes,
            )
            action_performed = data.get("action_performed")
            action_success = data.get("action_success")
            if action_performed is not True and action_success is not True:
                # App 可能恢复到上次选中的导航标签。此时 VMOS 能找到节点，但重复
                # click 可能返回 false；调用方允许时，selected=true 即证明目标
                # 状态已经满足。
                selected_nodes = [
                    node
                    for node in nodes
                    if isinstance(node, dict) and node.get("selected") is True
                ]
                if accept_selected and selected_nodes:
                    LOGGER.info(
                        "目标节点已处于选中状态，触发幂等导航跳过重复点击："
                        "text=%s selector_type=%s selected_count=%d",
                        text,
                        next(iter(selector)),
                        len(selected_nodes),
                    )
                    return
                last_problem = "节点存在但点击动作未执行"
                LOGGER.debug(
                    "无障碍选择器未完成点击：text=%s selector=%s reason=%s",
                    text,
                    selector,
                    last_problem,
                )
                continue
            LOGGER.info(
                "无障碍文本点击成功：text=%s selector_type=%s "
                "action_performed=%r action_success=%r request_id=%s",
                text,
                next(iter(selector)),
                action_performed,
                action_success,
                result.get("request_id"),
            )
            return
        if matched_node:
            raise RuntimeError(
                f"找到了“{text}”节点，但无法完成点击：{last_problem}"
            )
        raise RuntimeError(f"未找到“{text}”：{last_problem}")

    def click(self, x: int, y: int) -> None:
        """点击设备屏幕的原始像素坐标。"""
        LOGGER.debug("调用设备坐标点击：x=%d y=%d", x, y)
        self.post("/input/click", {"x": x, "y": y})

    def swipe(
        self,
        start_x: int,
        start_y: int,
        end_x: int,
        end_y: int,
        duration: int = 300,
    ) -> None:
        """从起点直线滑动到终点。

        使用 ``docs/api/vmos-control-api.txt`` 中的 ``POST /input/swipe``。
        调用方必须先校验坐标来自当前截图，避免页面变化后执行过期的高风险滑动。
        """
        if duration <= 0:
            raise ValueError("滑动持续时间必须大于 0")
        LOGGER.debug(
            "调用设备直线滑动：start=(%d,%d) end=(%d,%d) duration=%d",
            start_x,
            start_y,
            end_x,
            end_y,
            duration,
        )
        self.post(
            "/input/swipe",
            {
                "start_x": start_x,
                "start_y": start_y,
                "end_x": end_x,
                "end_y": end_y,
                "duration": duration,
            },
        )

    def input_text(self, text: str) -> None:
        """向当前已聚焦输入框输入文本。

        使用 ``docs/api/vmos-control-api.txt`` 中的 ``POST /input/text``。调用方
        必须先安全定位并点击目标输入框，避免把文本发送到错误控件。
        """
        value = text.strip()
        if not value:
            raise ValueError("输入文本不能为空")
        self.post("/input/text", {"text": value})
        LOGGER.info("设备文本输入成功：length=%d", len(value))

    def replace_text(self, text: str) -> None:
        """替换当前已聚焦输入框中的文本，避免重试时追加到旧内容。"""
        self.post("/input/keyevent", {"key_codes": [113, 29]})
        self.post("/input/keyevent", {"key_code": 67})
        self.input_text(text)

    def screenshot_png(self) -> bytes:
        """通过 ``GET /screenshot/format`` 获取 PNG 截图。"""
        if self._screenshot_storage_dir:
            LOGGER.info("开始第%d次截图", self._screenshot_count + 1)
        url = f"{self.base_url}{SCREENSHOT_PATH}"
        request = urllib.request.Request(url, headers={"Accept": "image/png"})
        image = self._request(request)
        if not image.startswith(b"\x89PNG\r\n\x1a\n"):
            raise RuntimeError(
                f"VMOS 截图接口未返回 PNG：{url}；响应长度 {len(image)}"
            )
        if self._screenshot_storage_dir:
            self._screenshot_count += 1
        self._save_screenshot_if_enabled(image)
        LOGGER.debug("VMOS 截图获取成功：bytes=%d", len(image))
        return image

    def _save_screenshot_if_enabled(self, image: bytes) -> None:
        """把当前截图转换为 JPEG 保存；保存失败不影响设备流程。"""
        if not self._screenshot_storage_dir:
            return
        output_path = os.path.join(
            self._screenshot_storage_dir,
            f"第{self._screenshot_count}次截图.jpg",
        )
        try:
            os.makedirs(self._screenshot_storage_dir, exist_ok=True)
            from PIL import Image

            with Image.open(io.BytesIO(image)) as source:
                source.convert("RGB").save(output_path, format="JPEG", quality=95)
        except Exception as exc:
            LOGGER.error(
                "保存第%d次截图失败，继续场景执行：path=%s error=%s",
                self._screenshot_count,
                output_path,
                exc,
            )
