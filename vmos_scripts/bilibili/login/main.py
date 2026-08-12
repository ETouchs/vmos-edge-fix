#!/usr/bin/env python3
"""BI 站接码登录场景的唯一可执行入口。"""

from __future__ import annotations

import argparse
import logging
import math
import os
import random
import signal
import sys
from dataclasses import dataclass
from pathlib import Path

# 同时支持 `python -m bilibili.login.main` 和场景包直接执行。
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bilibili.helper import BilibiliApp  # noqa: E402
from bilibili.login.helper import (  # noqa: E402
    GrizzlySmsClient,
    LoginConfig,
    LoginWorkflow,
    load_config,
    load_runtime_parameters,
)
from common_helper import (  # noqa: E402
    CaptchaSolver,
    DashScopeImageModel,
    create_ocr_engine,
)
from vmos_helper import ControlApiClient, build_control_base_url  # noqa: E402


DEFAULT_CONFIG_PATH = Path(__file__).with_name("config.yaml")


@dataclass(frozen=True)
class RuntimeDevice:
    """Electron 为单个场景进程传入的 VMOS 设备连接参数。"""

    device_id: str
    device_host: str
    request_timeout: float


def parse_arguments(argv: list[str] | None = None) -> tuple[Path, RuntimeDevice]:
    """解析四个标准参数，返回配置路径和当前设备信息。"""
    parser = argparse.ArgumentParser(description="BI 站接码登录场景")
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help="用户业务配置文件路径",
    )
    parser.add_argument("--device-id", required=True, help="VMOS 云机 ID")
    parser.add_argument("--device-host", required=True, help="VMOS 主机 IPv4、IPv6 或域名")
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
    if not math.isfinite(args.request_timeout) or args.request_timeout <= 0:
        parser.error("--request-timeout 必须是大于 0 的有限数字")
    return args.config.resolve(), RuntimeDevice(
        device_id=device_id,
        device_host=device_host,
        request_timeout=args.request_timeout,
    )


def configure_logging(level: str) -> None:
    """把业务日志写入 stdout，并限制第三方库输出敏感请求正文。"""
    logging.basicConfig(
        level=getattr(logging, level),
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
        force=True,
    )
    for logger_name in (
        "dashscope",
        "urllib3",
        "requests",
        "httpx",
        "httpcore",
        "PIL",
        "RapidOCR",
    ):
        logging.getLogger(logger_name).setLevel(logging.WARNING)


def run(config: LoginConfig, runtime_device: RuntimeDevice) -> int:
    """初始化公共依赖并执行单设备接码登录工作流。"""
    if config.execution.random_seed is not None:
        random.seed(config.execution.random_seed)

    runtime = load_runtime_parameters()
    sms_key = config.sms.api_key or os.getenv("GRIZZLY_SMS_API_KEY", "")
    sms_client = GrizzlySmsClient(sms_key, config.sms.request_timeout)
    country = sms_client.resolve_country(runtime.country_code)

    captcha_key = config.captcha_model.api_key or os.getenv("DASHSCOPE_API_KEY", "")
    image_model = DashScopeImageModel(
        api_key=captcha_key,
        base_url=config.captcha_model.base_url,
        model=config.captcha_model.name,
        timeout=config.captcha_model.timeout,
    )
    ocr_engine = create_ocr_engine()
    captcha_solver = CaptchaSolver(
        image_model,
        ocr_engine,
        config.ocr.min_score,
    )

    device_base_url = build_control_base_url(
        runtime_device.device_host,
        runtime_device.device_id,
    )
    device = ControlApiClient(device_base_url, runtime_device.request_timeout)
    logging.info(
        "启动 BI 站接码登录：device_base_url=%s country=%s country_code=%s "
        "service=zs dry_run=%s number_total=%d sms_rounds=%d poll_attempts=%d "
        "activation_timeout=%.1fs max_price=%.4f",
        device_base_url,
        country.name,
        country.code,
        config.execution.dry_run,
        config.sms.number_retry_limit + 1,
        config.sms.verification_round_limit,
        config.sms.poll_attempts,
        config.sms.activation_timeout,
        config.sms.max_price,
    )
    workflow = LoginWorkflow(
        BilibiliApp(device),
        device,
        config,
        country,
        sms_client,
        captcha_solver,
        ocr_engine,
    )
    return workflow.run()


def _install_signal_handlers() -> None:
    """把正常终止信号转换为可执行 ``finally`` 激活清理的中断。"""
    def handle_termination(signum: int, frame: object) -> None:
        del signum, frame
        raise KeyboardInterrupt

    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, handle_termination)


def main(argv: list[str] | None = None) -> int:
    """加载配置与运行参数，并映射稳定退出码。"""
    config_path, runtime_device = parse_arguments(argv)
    try:
        config = load_config(config_path)
    except RuntimeError as exc:
        configure_logging("INFO")
        logging.error("加载配置失败：path=%s error=%s", config_path, exc)
        return 1
    configure_logging(config.logging.level)
    logging.info("场景日志级别已生效：level=%s", config.logging.level)
    _install_signal_handlers()
    try:
        return run(config, runtime_device)
    except KeyboardInterrupt:
        logging.info("收到停止信号，脚本已停止；激活清理由租约日志单独记录")
        return 130
    except RuntimeError as exc:
        logging.error("BI 站接码登录失败：%s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
