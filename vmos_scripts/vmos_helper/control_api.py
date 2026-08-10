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


class ControlApiHttpError(RuntimeError):
    """保留 VMOS HTTP 错误的状态码和响应正文，供语义方法安全分类。"""

    def __init__(self, status_code: int, url: str, detail: str) -> None:
        self.status_code = status_code
        self.url = url
        self.detail = detail
        super().__init__(f"VMOS 接口返回 HTTP {status_code}：{url}；{detail}")


def _is_node_not_found(error: ControlApiHttpError) -> bool:
    """只把无障碍接口明确返回的 Node not found 视为正常未命中。"""
    if error.status_code != 404:
        return False
    try:
        payload = json.loads(error.detail)
    except json.JSONDecodeError:
        return False
    return (
        isinstance(payload, dict)
        and payload.get("code") == 404
        and str(payload.get("msg", "")).strip().casefold() == "node not found"
    )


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
            raise ControlApiHttpError(exc.code, request.full_url, detail) from exc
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

    def get(self, path: str) -> dict[str, Any]:
        """调用 JSON GET 接口并校验 VMOS 通用响应结构。"""
        url = f"{self.base_url}/{path.lstrip('/')}"
        LOGGER.debug("调用 VMOS GET 接口：path=%s", path)
        request = urllib.request.Request(
            url,
            headers={"Accept": "application/json"},
            method="GET",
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
            "VMOS GET 接口成功：path=%s request_id=%s",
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

    def get_top_activity(self) -> tuple[str, str]:
        """返回当前最上层组件的包名和 Activity 类名。

        响应契约来自 ``docs/api/vmos-control-api.txt`` 中的
        ``GET /activity/top_activity``；缺少稳定字符串字段时拒绝猜测页面状态。
        """
        result = self.get("/activity/top_activity")
        data = result.get("data")
        if not isinstance(data, dict):
            raise RuntimeError("VMOS 顶层 Activity 接口缺少 data 对象")
        package_name = data.get("package_name")
        class_name = data.get("class_name")
        if not isinstance(package_name, str) or not package_name.strip():
            raise RuntimeError("VMOS 顶层 Activity 接口缺少 package_name")
        if not isinstance(class_name, str) or not class_name.strip():
            raise RuntimeError("VMOS 顶层 Activity 接口缺少 class_name")
        LOGGER.debug(
            "读取 VMOS 顶层 Activity：package=%s activity=%s request_id=%s",
            package_name,
            class_name,
            result.get("request_id"),
        )
        return package_name.strip(), class_name.strip()

    def grant_permissions(
        self,
        package_name: str,
        permissions: list[str],
    ) -> None:
        """授予应用权限。

        使用 ``docs/api/vmos-control-api.txt`` 中的 ``POST /permission/set``；
        调用方仍需在动作后通过页面状态确认系统弹窗没有阻断业务流程。
        """
        if not package_name.strip() or not permissions:
            raise ValueError("包名和权限列表不能为空")
        self.post(
            "/permission/set",
            {
                "package_name": package_name,
                "grant": True,
                "permissions": permissions,
            },
        )
        LOGGER.info(
            "应用权限授予接口调用成功：package=%s permission_count=%d",
            package_name,
            len(permissions),
        )

    def query_nodes(
        self,
        selector: dict[str, Any],
        wait_timeout: int = 0,
        wait_interval: int = 500,
    ) -> list[dict[str, Any]]:
        """查询无障碍节点并返回结构化节点列表，不执行设备动作。"""
        payload: dict[str, Any] = {"selector": selector}
        if wait_timeout:
            payload.update(
                {"wait_timeout": wait_timeout, "wait_interval": wait_interval}
            )
        try:
            result = self.post("/accessibility/node", payload)
        except ControlApiHttpError as exc:
            if _is_node_not_found(exc):
                LOGGER.debug(
                    "无障碍节点查询未命中：selector=%s status=%d",
                    selector,
                    exc.status_code,
                )
                return []
            raise
        data = result.get("data")
        if not isinstance(data, dict):
            raise RuntimeError("无障碍节点接口缺少 data 对象")
        nodes = data.get("nodes")
        if not isinstance(nodes, list):
            raise RuntimeError("无障碍节点接口缺少 nodes 列表")
        normalized = [node for node in nodes if isinstance(node, dict)]
        LOGGER.debug(
            "无障碍节点查询完成：selector=%s count=%d request_id=%s",
            selector,
            len(normalized),
            result.get("request_id"),
        )
        return normalized

    def node_action(
        self,
        selector: dict[str, Any],
        action: str,
        *,
        action_params: dict[str, Any] | None = None,
        wait_timeout: int = 0,
        wait_interval: int = 500,
    ) -> bool:
        """对匹配节点执行动作并返回动作是否真实完成。

        VMOS 不同版本分别使用 ``action_performed`` 或 ``action_success``；只有
        任一字段明确为 ``true`` 才返回成功，节点存在本身不代表动作成功。
        """
        payload: dict[str, Any] = {"selector": selector, "action": action}
        if action_params:
            payload["action_params"] = action_params
        if wait_timeout:
            payload.update(
                {"wait_timeout": wait_timeout, "wait_interval": wait_interval}
            )
        try:
            result = self.post("/accessibility/node", payload)
        except ControlApiHttpError as exc:
            if _is_node_not_found(exc):
                LOGGER.debug(
                    "无障碍节点动作未命中，交由业务决定是否滚动或重试："
                    "selector=%s action=%s status=%d",
                    selector,
                    action,
                    exc.status_code,
                )
                return False
            raise
        data = result.get("data")
        if not isinstance(data, dict):
            raise RuntimeError("无障碍节点动作接口缺少 data 对象")
        nodes = data.get("nodes")
        if not isinstance(nodes, list):
            raise RuntimeError("无障碍节点动作接口缺少 nodes 列表")
        performed = (
            data.get("action_performed") is True
            or data.get("action_success") is True
        )
        LOGGER.debug(
            "无障碍节点动作响应：selector=%s action=%s node_count=%d "
            "action_performed=%r action_success=%r request_id=%s",
            selector,
            action,
            len(nodes),
            data.get("action_performed"),
            data.get("action_success"),
            result.get("request_id"),
        )
        return performed

    def click_node(
        self,
        selector: dict[str, Any],
        wait_timeout: int = 0,
    ) -> bool:
        """点击匹配的无障碍节点并返回动作结果。"""
        return self.node_action(
            selector,
            "click",
            wait_timeout=wait_timeout,
        )

    def set_node_text(
        self,
        selector: dict[str, Any],
        text: str,
        wait_timeout: int = 0,
    ) -> bool:
        """通过无障碍 ``set_text`` 原子设置指定输入框内容。"""
        if not text:
            raise ValueError("节点输入文本不能为空")
        return self.node_action(
            selector,
            "set_text",
            action_params={"text": text},
            wait_timeout=wait_timeout,
        )

    def scroll_node(
        self,
        selector: dict[str, Any],
        direction: str,
        *,
        speed: str | None = None,
        duration: int | None = None,
    ) -> bool:
        """滚动匹配节点，方向只能为 ``forward`` 或 ``backward``。"""
        if direction not in {"forward", "backward"}:
            raise ValueError("滚动方向必须是 forward 或 backward")
        params: dict[str, Any] = {}
        if speed is not None:
            params["speed"] = speed
        if duration is not None:
            params["duration"] = duration
        return self.node_action(
            selector,
            f"scroll_{direction}",
            action_params=params or None,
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
            try:
                result = self.post(
                    "/accessibility/node",
                    {
                        "selector": selector,
                        "action": "click",
                        "wait_timeout": wait_timeout if index == 0 else 3000,
                        "wait_interval": 500,
                    },
                )
            except ControlApiHttpError as exc:
                if not _is_node_not_found(exc):
                    raise
                LOGGER.debug(
                    "无障碍文本选择器未命中：text=%s selector=%s status=%d",
                    text,
                    selector,
                    exc.status_code,
                )
                continue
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

    def press_back(self) -> None:
        """发送 Android BACK 键，供业务从不可恢复子页面返回上一稳定页面。"""
        self.post("/input/keyevent", {"key_code": 4})
        LOGGER.info("设备 BACK 键发送成功")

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

    @property
    def screenshot_artifacts_enabled(self) -> bool:
        """返回当前任务是否启用了“保留每一步截图”。"""
        return bool(self._screenshot_storage_dir)

    def save_screenshot_artifact(self, suffix: str, content: bytes) -> str | None:
        """把当前截图关联的 PNG 诊断产物保存到同一任务目录。

        该方法只在桌面端启用截图保留时写文件；失败仅记录日志，不中断业务流程。
        ``suffix`` 只允许作为文件名片段，避免场景业务越过任务截图目录。
        """
        if not self._screenshot_storage_dir:
            return None
        clean_suffix = suffix.strip()
        if (
            not clean_suffix
            or clean_suffix in {".", ".."}
            or "/" in clean_suffix
            or "\\" in clean_suffix
        ):
            raise ValueError("截图诊断产物名称无效")
        if not content.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("截图诊断产物必须是 PNG")
        output_path = os.path.join(
            self._screenshot_storage_dir,
            f"第{self._screenshot_count}次截图-{clean_suffix}.png",
        )
        try:
            os.makedirs(self._screenshot_storage_dir, exist_ok=True)
            with open(output_path, "wb") as output:
                output.write(content)
        except Exception as exc:
            LOGGER.error(
                "保存截图诊断产物失败，继续场景执行：path=%s error=%s",
                output_path,
                exc,
            )
            return None
        LOGGER.info("截图诊断产物已保存：path=%s", output_path)
        return output_path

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
