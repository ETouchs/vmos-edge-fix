"""VMOS 接口调用封装。"""

from .control_api import ControlApiClient, build_control_base_url, format_host

__all__ = ["ControlApiClient", "build_control_base_url", "format_host"]
