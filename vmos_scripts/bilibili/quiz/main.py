#!/usr/bin/env python3
"""哔哩哔哩转正答题场景的唯一可执行入口。"""

from __future__ import annotations

import argparse
import logging
import math
import os
import random
import sys
from dataclasses import dataclass
from pathlib import Path

# 同时支持 `python -m bilibili.quiz.main` 和直接执行此文件。
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bilibili.helper import BilibiliApp  # noqa: E402
from bilibili.quiz.helper import (  # noqa: E402
    QuestionBank,
    QuizAnswerModel,
    load_config,
)
from bilibili.quiz.helper.config import QuizConfig  # noqa: E402
from bilibili.quiz.helper.workflow import QuizWorkflow  # noqa: E402
from common_helper import CaptchaSolver, DashScopeImageModel, create_ocr_engine  # noqa: E402
from vmos_helper import ControlApiClient, build_control_base_url  # noqa: E402


DEFAULT_CONFIG_PATH = Path(__file__).with_name("config.yaml")


@dataclass(frozen=True)
class RuntimeDevice:
    """Electron 为单个场景进程传入的 VMOS 设备连接参数。"""

    device_id: str
    device_host: str
    request_timeout: float


def parse_arguments(argv: list[str] | None = None) -> tuple[Path, RuntimeDevice]:
    """解析场景标准参数，返回配置路径与当前进程绑定的设备信息。"""
    parser = argparse.ArgumentParser(description="哔哩哔哩转正答题场景")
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
    if not math.isfinite(args.request_timeout) or args.request_timeout <= 0:
        parser.error("--request-timeout 必须是大于 0 的有限数字")
    return args.config.resolve(), RuntimeDevice(
        device_id=device_id,
        device_host=device_host,
        request_timeout=args.request_timeout,
    )


def configure_logging(level: str) -> None:
    """把场景日志统一写入 stdout，避免 INFO 被桌面端标记为 stderr。"""
    logging.basicConfig(
        level=getattr(logging, level),
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
        force=True,
    )
    # 第三方库的 DEBUG 可能输出完整 HTTP 请求体，其中包含截图 Base64。
    # 只保留本项目自己的 DEBUG 日志，第三方网络与图片库仅记录警告和错误。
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


def run(config: QuizConfig, runtime_device: RuntimeDevice) -> int:
    """初始化公共客户端并运行单设备答题工作流。"""
    if config.execution.random_seed is not None:
        random.seed(config.execution.random_seed)

    fallback_api_key = os.getenv("DASHSCOPE_API_KEY", "")
    answer_model = QuizAnswerModel(
        api_key=config.answer_model.api_key or fallback_api_key,
        base_url=config.answer_model.base_url,
        model=config.answer_model.name,
        timeout=config.answer_model.timeout,
    )
    captcha_image_model = DashScopeImageModel(
        api_key=config.captcha_model.api_key or fallback_api_key,
        base_url=config.captcha_model.base_url,
        model=config.captcha_model.name,
        timeout=config.captcha_model.timeout,
    )
    ocr_engine = create_ocr_engine()
    captcha_solver = CaptchaSolver(
        captcha_image_model,
        ocr_engine,
        config.ocr.min_score,
    )
    try:
        # dry-run 只能读取既有题库，不能因初始化连接创建目录、数据库或表结构。
        question_bank: QuestionBank | None = QuestionBank(
            config.question_bank.path,
            read_only=config.execution.dry_run,
        )
    except Exception as exc:
        question_bank = None
        logging.warning(
            "共享题库初始化失败，本进程将继续使用答题模型：path=%s error=%s",
            config.question_bank.path,
            exc,
        )

    device_base_url = build_control_base_url(
        runtime_device.device_host,
        runtime_device.device_id,
    )
    device = ControlApiClient(device_base_url, runtime_device.request_timeout)
    app = BilibiliApp(device)
    logging.info(
        "启动答题任务：device_base_url=%s answer_model=%s captcha_model=%s "
        "api_key_source=%s dry_run=%s once=%s skip_navigation=%s "
        "answer_min_confidence=%.3f captcha_min_confidence=%.3f "
        "page_transition_delay_ms=%d retry_interval_range=%.1f-%.1f "
        "max_questions=%d question_bank=%s",
        device_base_url,
        config.answer_model.name,
        config.captcha_model.name,
        (
            "config"
            if config.answer_model.api_key or config.captcha_model.api_key
            else "DASHSCOPE_API_KEY"
        ),
        config.execution.dry_run,
        config.execution.once,
        config.navigation.skip,
        config.answer_model.min_confidence,
        config.captcha_model.min_confidence,
        config.click.page_transition_delay_ms,
        config.execution.retry_interval_range[0],
        config.execution.retry_interval_range[1],
        config.execution.max_questions,
        config.question_bank.path,
    )
    workflow = QuizWorkflow(
        app,
        device,
        config,
        ocr_engine,
        answer_model,
        captcha_solver,
        question_bank,
    )
    workflow.navigate_to_quiz()
    return workflow.run()


def main(argv: list[str] | None = None) -> int:
    """加载配置、设置日志并处理场景顶层异常。"""
    config_path, runtime_device = parse_arguments(argv)
    try:
        config = load_config(config_path)
    except RuntimeError as exc:
        configure_logging("INFO")
        logging.error("加载配置失败：path=%s error=%s", config_path, exc)
        return 1

    configure_logging(config.logging.level)
    logging.info(
        "配置及设备参数加载成功：path=%s device_id=%s device_host=%s "
        "request_timeout=%.1f",
        config_path,
        runtime_device.device_id,
        runtime_device.device_host,
        runtime_device.request_timeout,
    )
    logging.debug(
        "模型配置摘要：answer_base_url=%s answer_name=%s "
        "captcha_base_url=%s captcha_name=%s api_key_configured=%s",
        config.answer_model.base_url,
        config.answer_model.name,
        config.captcha_model.base_url,
        config.captcha_model.name,
        bool(
            config.answer_model.api_key
            or config.captcha_model.api_key
            or os.getenv("DASHSCOPE_API_KEY")
        ),
    )
    try:
        return run(config, runtime_device)
    except KeyboardInterrupt:
        logging.info("收到中断，脚本已停止")
        return 130
    except RuntimeError as exc:
        logging.error("任务执行失败：%s", exc)
        return 1
    except Exception:
        logging.exception("任务执行发生未预期异常")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
