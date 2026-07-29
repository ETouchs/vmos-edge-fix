"""通用 PNG 解析、Base64 Data URL 与 DashScope 视觉模型封装。"""

from __future__ import annotations

import base64
import hashlib
import logging
import struct
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass, is_dataclass
from typing import Any


LOGGER = logging.getLogger(__name__)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def png_size(image: bytes) -> tuple[int, int]:
    """从 PNG 文件头读取宽高，不把截图落盘或额外解码整张图片。"""
    if len(image) < 24 or not image.startswith(PNG_SIGNATURE):
        raise RuntimeError("输入内容不是有效的 PNG 图片")
    width, height = struct.unpack(">II", image[16:24])
    if width <= 0 or height <= 0:
        raise RuntimeError(f"PNG 图片尺寸无效：width={width} height={height}")
    return width, height


def png_data_url(image: bytes) -> str:
    """把内存中的 PNG 字节转换为 DashScope 可接收的 Base64 Data URL。"""
    png_size(image)
    encoded = base64.b64encode(image).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def image_sha256(image: bytes) -> str:
    """返回截图内容摘要，用于相同页面结果缓存和日志关联。"""
    return hashlib.sha256(image).hexdigest()


def _field(value: Any, name: str, default: Any = None) -> Any:
    """兼容 DashScope SDK 的字典式和属性式响应对象。"""
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)


def _json_safe(value: Any) -> Any:
    """把 SDK 返回对象转换为适合 DEBUG 日志记录的基础类型。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if is_dataclass(value):
        return _json_safe(asdict(value))
    if hasattr(value, "to_dict"):
        try:
            return _json_safe(value.to_dict())
        except Exception:
            pass
    return str(value)


@dataclass(frozen=True)
class ImageModelResponse:
    """视觉模型单次调用的文本结果及可审查元数据。"""

    text: str
    request_id: str
    usage: Any
    elapsed_seconds: float
    image_hash: str


class DashScopeImageModel:
    """通过 DashScope ``MultiModalConversation`` 发送内存 PNG 截图。"""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        timeout: float,
    ) -> None:
        if not api_key.strip():
            raise RuntimeError(
                "未配置视觉模型 API Key：请填写 captcha_model.api_key "
                "或设置 DASHSCOPE_API_KEY"
            )
        if not base_url.strip():
            raise RuntimeError("视觉模型 base_url 不能为空")
        if "{WorkspaceId}" in base_url:
            raise RuntimeError(
                "配置项 captcha_model.base_url 仍包含 {WorkspaceId}，"
                "请替换为真实的百炼业务空间 ID"
            )
        if not model.strip():
            raise RuntimeError("视觉模型 name 不能为空")

        try:
            import dashscope
            from dashscope import MultiModalConversation
        except ImportError as exc:
            raise RuntimeError(
                "未安装 dashscope，请执行：python3 -m pip install -r requirements.txt"
            ) from exc

        # DashScope Python SDK 使用进程级基础地址；每个场景进程只绑定一个模型配置，
        # 因此在初始化时设置一次，不会与其他设备场景进程互相影响。
        dashscope.base_http_api_url = base_url.rstrip("/")
        self._conversation = MultiModalConversation
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def complete(self, image: bytes, prompt: str) -> ImageModelResponse:
        """发送一张 PNG 和提示词，返回模型文本与调用元数据。"""
        width, height = png_size(image)
        digest = image_sha256(image)
        data_url = png_data_url(image)
        messages = [
            {
                "role": "user",
                "content": [
                    {"image": data_url},
                    {"text": prompt},
                ],
            }
        ]
        LOGGER.info(
            "请求视觉模型：model=%s width=%d height=%d bytes=%d image_sha256=%s",
            self.model,
            width,
            height,
            len(image),
            digest,
        )
        LOGGER.debug(
            "视觉模型请求参数：base_url=%s model=%s timeout=%.1f prompt=%s",
            self.base_url,
            self.model,
            self.timeout,
            prompt,
        )
        started = time.monotonic()
        call_kwargs = {
            "api_key": self.api_key,
            "model": self.model,
            "messages": messages,
            # DashScope SDK 使用 request_timeout 控制 HTTP 总超时；
            # timeout 会被当成模型参数，不能中断底层 requests 调用。
            "request_timeout": self.timeout,
        }
        if self.model.lower().startswith(("qwen3.6-", "qwen3.7-")):
            # 这两代通用模型默认开启深度思考。页面分类、结构提取和即时答题
            # 更重视时延，关闭思考可避免同步调用长时间无输出。
            call_kwargs["enable_thinking"] = False
        try:
            response = self._conversation.call(**call_kwargs)
        except Exception as exc:
            raise RuntimeError(
                f"调用视觉模型失败：model={self.model} image_sha256={digest} error={exc}"
            ) from exc
        elapsed = time.monotonic() - started

        status_code = _field(response, "status_code")
        request_id = str(_field(response, "request_id", "") or "")
        if status_code is not None and int(status_code) != 200:
            raise RuntimeError(
                "视觉模型返回失败："
                f"status_code={status_code} code={_field(response, 'code')} "
                f"message={_field(response, 'message')} request_id={request_id}"
            )

        output = _field(response, "output")
        choices = _field(output, "choices")
        if not isinstance(choices, (list, tuple)) or not choices:
            raise RuntimeError(
                f"视觉模型响应缺少 output.choices：request_id={request_id}"
            )
        message = _field(choices[0], "message")
        content = _field(message, "content")
        if not isinstance(content, (list, tuple)) or not content:
            raise RuntimeError(
                f"视觉模型响应缺少 message.content：request_id={request_id}"
            )
        text = _field(content[0], "text")
        if not isinstance(text, str) or not text.strip():
            raise RuntimeError(f"视觉模型返回文本为空：request_id={request_id}")

        usage = _json_safe(_field(response, "usage"))
        LOGGER.info(
            "视觉模型响应完成：model=%s request_id=%s elapsed_seconds=%.3f "
            "image_sha256=%s",
            self.model,
            request_id or "-",
            elapsed,
            digest,
        )
        LOGGER.debug(
            "视觉模型原始响应：request_id=%s usage=%s text=%s",
            request_id or "-",
            usage,
            text,
        )
        return ImageModelResponse(
            text=text.strip(),
            request_id=request_id,
            usage=usage,
            elapsed_seconds=elapsed,
            image_hash=digest,
        )
