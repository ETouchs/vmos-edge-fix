#!/usr/bin/env python3
"""哔哩哔哩登录滑块验证码场景的唯一可执行入口。"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from dataclasses import dataclass
from pathlib import Path

# 同时支持 `python -m bilibili.login.main` 和直接执行此文件。
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bilibili.helper import BilibiliApp  # noqa: E402
from bilibili.login.helper import LoginConfig, load_config  # noqa: E402
from common_helper import CaptchaSolver, CaptchaType, SliderCaptchaResult  # noqa: E402
from vmos_helper import ControlApiClient, build_control_base_url  # noqa: E402


DEFAULT_CONFIG_PATH = Path(__file__).with_name("config.yaml")


@dataclass(frozen=True)
class RuntimeDevice:
    """Electron 为当前场景进程传入的 VMOS 设备连接参数。"""

    device_id: str
    device_host: str
    request_timeout: float


def parse_arguments(argv: list[str] | None = None) -> tuple[Path, RuntimeDevice]:
    """解析场景标准参数，返回配置路径和当前设备信息。"""
    parser = argparse.ArgumentParser(description="哔哩哔哩登录滑块验证码场景")
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help="用户业务配置文件路径",
    )
    parser.add_argument("--device-id", required=True, help="VMOS 云机 ID")
    parser.add_argument(
        "--device-host",
        required=True,
        help="VMOS 主机 IPv4、IPv6 或域名",
    )
    parser.add_argument(
        "--request-timeout",
        required=True,
        type=float,
        help="单次 VMOS HTTP 请求超时秒数",
    )
    args = parser.parse_args(argv)
    device_id = args.device_id.strip()
    device_host = args.device_host.strip()
    if not device_id:
        parser.error("--device-id 不能为空")
    if not device_host:
        parser.error("--device-host 不能为空")
    if args.request_timeout <= 0:
        parser.error("--request-timeout 必须大于 0")
    return args.config.resolve(), RuntimeDevice(
        device_id,
        device_host,
        args.request_timeout,
    )


def configure_logging(level: str) -> None:
    """把场景日志统一写入 stdout，并避免图片库输出大段调试内容。"""
    logging.basicConfig(
        level=getattr(logging, level),
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
        force=True,
    )
    for logger_name in ("PIL",):
        logging.getLogger(logger_name).setLevel(logging.WARNING)


def run(config: LoginConfig, runtime_device: RuntimeDevice) -> int:
    """恢复 B 站页面，识别当前滑块验证码，并按配置决定是否执行滑动。"""
    device_base_url = build_control_base_url(
        runtime_device.device_host,
        runtime_device.device_id,
    )
    device = ControlApiClient(device_base_url, runtime_device.request_timeout)
    app = BilibiliApp(device)
    logging.info(
        "启动登录滑块场景：device_base_url=%s start_app=%s delay=%.1f "
        "min_confidence=%.3f duration_ms=%d dry_run=%s",
        device_base_url,
        config.navigation.start_app,
        config.navigation.delay,
        config.captcha.min_confidence,
        config.swipe.duration_ms,
        config.execution.dry_run,
    )
    if config.navigation.start_app:
        app.start()
        if config.navigation.delay:
            time.sleep(config.navigation.delay)

    screenshot = device.screenshot_png()
    result = CaptchaSolver().solve(screenshot, CaptchaType.SLIDER)
    assert isinstance(result, SliderCaptchaResult)
    if result.confidence < config.captcha.min_confidence:
        raise RuntimeError(
            "滑块缺口匹配分数低于安全阈值，拒绝滑动："
            f"confidence={result.confidence:.3f} "
            f"required={config.captcha.min_confidence:.3f}"
        )
    if config.execution.dry_run:
        logging.info(
            "dry-run 仅输出识别结果，不执行滑动：start=%s end=%s "
            "target=%s refresh=%s",
            result.start,
            result.end,
            result.target_point,
            result.refresh_point,
        )
        return 0

    logging.info(
        "执行登录验证码滑动：start=%s end=%s duration_ms=%d",
        result.start,
        result.end,
        config.swipe.duration_ms,
    )
    device.swipe(
        result.start[0],
        result.start[1],
        result.end[0],
        result.end[1],
        config.swipe.duration_ms,
    )
    logging.info("登录验证码滑动接口调用成功")
    return 0


def main(argv: list[str] | None = None) -> int:
    """加载配置并处理登录场景顶层异常。"""
    config_path, runtime_device = parse_arguments(argv)
    try:
        config = load_config(config_path)
    except RuntimeError as exc:
        configure_logging("INFO")
        logging.error("加载配置失败：path=%s error=%s", config_path, exc)
        return 1
    configure_logging(config.logging.level)
    try:
        return run(config, runtime_device)
    except KeyboardInterrupt:
        logging.info("收到中断，脚本已停止")
        return 130
    except RuntimeError as exc:
        logging.error("登录滑块场景执行失败：%s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
