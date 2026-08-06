#!/usr/bin/env python3
"""B 站答题场景的配置参数校验 Hook。

桌面端在运行场景前调用本文件，Hook 只读取配置、不访问设备和大模型，并向 stdout
输出一行标准 JSON。具体字段、类型和范围校验统一复用答题任务的 ``load_config``。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# 同时支持源码目录和场景包 payload 中直接执行固定 Hook。
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bilibili.quiz.helper import load_config  # noqa: E402


def validate_config(config_path: Path) -> None:
    """校验 Quiz 配置及运行前必须具备的模型认证参数。"""
    config = load_config(config_path)
    fallback_api_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    if not config.answer_model.api_key and not fallback_api_key:
        raise RuntimeError(
            "未配置答题模型 API Key：请填写 answer_model.api_key 或设置 DASHSCOPE_API_KEY"
        )
    if not config.captcha_model.api_key and not fallback_api_key:
        raise RuntimeError(
            "未配置视觉模型 API Key：请填写 captcha_model.api_key 或设置 DASHSCOPE_API_KEY"
        )


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    """解析桌面端调用校验 Hook 时使用的固定配置参数。"""
    parser = argparse.ArgumentParser(description="B 站答题场景参数校验 Hook")
    parser.add_argument("--config", required=True, type=Path, help="用户业务配置文件路径")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """执行参数校验，并仅向 stdout 输出一行标准 JSON。"""
    try:
        args = parse_arguments(argv)
        validate_config(args.config)
    except Exception as exc:
        print(
            json.dumps(
                {"success": False, "error": str(exc)},
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
        return 1
    print(
        json.dumps(
            {"success": True, "data": {"message": "Quiz 参数校验通过"}},
            ensure_ascii=False,
            separators=(",", ":"),
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
