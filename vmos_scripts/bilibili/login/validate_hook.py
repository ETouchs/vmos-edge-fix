#!/usr/bin/env python3
"""BI 站接码登录场景的固定配置校验 Hook。"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bilibili.login.helper import load_config  # noqa: E402


def validate_config(config_path: Path) -> None:
    """校验配置结构以及运行前必须存在的两类认证信息。"""
    config = load_config(config_path)
    if not config.sms.api_key and not os.getenv("GRIZZLY_SMS_API_KEY", "").strip():
        raise RuntimeError(
            "未配置 Grizzly SMS API Key：请填写 sms.api_key 或设置 GRIZZLY_SMS_API_KEY"
        )
    if not config.captcha_model.api_key and not os.getenv("DASHSCOPE_API_KEY", "").strip():
        raise RuntimeError(
            "未配置验证码模型 API Key：请填写 captcha_model.api_key 或设置 DASHSCOPE_API_KEY"
        )


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    """解析桌面端调用 Hook 使用的固定 ``--config`` 参数。"""
    parser = argparse.ArgumentParser(description="BI 站接码登录参数校验 Hook")
    parser.add_argument("--config", required=True, type=Path)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """执行只读校验并仅向 stdout 输出一行标准 JSON。"""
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
            {"success": True, "data": {"message": "BI 站接码登录参数校验通过"}},
            ensure_ascii=False,
            separators=(",", ":"),
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
