#!/usr/bin/env python3
"""B 站答题场景资源查看、导入和导出的标准 Hook。

客户端只负责调用本文件和展示 JSON 结果；题库路径、SQLite 校验、备份与替换全部由
场景脚本根据用户 config.yaml 执行，避免客户端写死具体资源格式。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

# 同时支持源码目录和场景包 payload 中直接执行固定 Hook。
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bilibili.quiz.helper import load_config


RESOURCE_ID = "question_bank"
VIEW_COLUMNS = (
    ("question_raw", "题目"),
    ("options_raw_json", "选项"),
    ("answer_raw", "答案"),
    ("answer_status", "状态"),
    ("answer_source", "来源"),
    ("updated_at", "更新时间"),
)
REQUIRED_COLUMNS = {
    "question_key",
    "question_normalized",
    "options_normalized_json",
    "question_raw",
    "options_raw_json",
    "answer_normalized",
    "answer_raw",
    "answer_status",
    "answer_source",
    "known_wrong_json",
    "updated_at",
}


def _connect_read_only(path: Path) -> sqlite3.Connection:
    """打开只读 SQLite 连接，禁止查看和导出意外创建空题库。"""
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise RuntimeError(f"题库文件不存在：{resolved}")
    connection = sqlite3.connect(
        resolved.as_uri() + "?mode=ro",
        uri=True,
        timeout=5.0,
    )
    connection.row_factory = sqlite3.Row
    return connection


@contextmanager
def _managed_connection(
    connection: sqlite3.Connection,
) -> Iterator[sqlite3.Connection]:
    """保留事务提交/回滚语义并显式关闭连接，兼容 Windows 文件锁。"""
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def _validate_question_bank(path: Path) -> None:
    """校验导入文件完整性以及答题场景所需表结构。"""
    with _managed_connection(_connect_read_only(path)) as connection:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()
        if integrity is None or integrity[0] != "ok":
            raise RuntimeError("导入文件未通过 SQLite 完整性检查")
        columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(questions)")
        }
    missing = sorted(REQUIRED_COLUMNS - columns)
    if missing:
        raise RuntimeError(f"导入文件不是兼容的答题题库，缺少字段：{missing}")


def view_question_bank(path: Path, page: int, page_size: int) -> dict[str, Any]:
    """分页返回题库展示列和记录；题库尚未生成时返回空列表。"""
    page = max(1, int(page))
    page_size = min(200, max(1, int(page_size)))
    if not path.expanduser().resolve().is_file():
        return {
            "columns": [
                {"key": key, "label": label} for key, label in VIEW_COLUMNS
            ],
            "rows": [],
            "total": 0,
            "page": page,
            "pageSize": page_size,
        }
    with _managed_connection(_connect_read_only(path)) as connection:
        total = int(
            connection.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
        )
        column_sql = ", ".join(f'"{key}"' for key, _ in VIEW_COLUMNS)
        rows = connection.execute(
            f"""
            SELECT {column_sql}
            FROM questions
            ORDER BY updated_at DESC
            LIMIT ? OFFSET ?
            """,
            (page_size, (page - 1) * page_size),
        ).fetchall()
    return {
        "columns": [
            {"key": key, "label": label} for key, label in VIEW_COLUMNS
        ],
        "rows": [
            {
                key: row[key]
                if row[key] is None or isinstance(row[key], (str, int, float))
                else str(row[key])
                for key, _ in VIEW_COLUMNS
            }
            for row in rows
        ],
        "total": total,
        "page": page,
        "pageSize": page_size,
    }


def import_question_bank(source: Path, target: Path) -> None:
    """完整校验后原子替换用户题库，失败时保留原文件。"""
    source = source.expanduser().resolve()
    target = target.expanduser().resolve()
    _validate_question_bank(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.import-{uuid.uuid4().hex}")
    backup = target.with_name(f".{target.name}.backup-{uuid.uuid4().hex}")
    replaced = False
    try:
        shutil.copyfile(source, temporary)
        _validate_question_bank(temporary)
        if target.exists():
            os.replace(target, backup)
            replaced = True
        os.replace(temporary, target)
        for suffix in ("-wal", "-shm"):
            sidecar = Path(f"{target}{suffix}")
            if sidecar.exists():
                sidecar.unlink()
        if backup.exists():
            backup.unlink()
    except Exception:
        if temporary.exists():
            temporary.unlink()
        if replaced and backup.exists():
            if target.exists():
                target.unlink()
            os.replace(backup, target)
        raise


def export_question_bank(source: Path, destination: Path) -> None:
    """使用 SQLite backup 生成一致性快照，而不是直接复制可能存在 WAL 的文件。"""
    source = source.expanduser().resolve()
    destination = destination.expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(
        f".{destination.name}.export-{uuid.uuid4().hex}"
    )
    try:
        with _managed_connection(_connect_read_only(source)) as source_connection:
            with _managed_connection(sqlite3.connect(temporary)) as target_connection:
                source_connection.backup(target_connection)
        _validate_question_bank(temporary)
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            temporary.unlink()


def execute_resource_action(
    config_path: Path,
    action: str,
    resource_id: str,
    input_path: str = "",
    output_path: str = "",
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    """读取场景配置并执行固定资源协议，返回可序列化结果。"""
    if resource_id != RESOURCE_ID:
        raise RuntimeError(f"不支持的场景资源：{resource_id}")
    config = load_config(config_path)
    bank_path = config.question_bank.path
    if action == "view":
        return view_question_bank(bank_path, page, page_size)
    if action == "import":
        if not input_path:
            raise RuntimeError("导入题库缺少 --input")
        import_question_bank(Path(input_path), bank_path)
        return {"path": str(bank_path)}
    if action == "export":
        if not output_path:
            raise RuntimeError("导出题库缺少 --output")
        export_question_bank(bank_path, Path(output_path))
        return {"path": str(Path(output_path).expanduser().resolve())}
    raise RuntimeError(f"不支持的资源动作：{action}")


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    """解析客户端调用资源 Hook 时使用的固定参数。"""
    parser = argparse.ArgumentParser(description="B 站答题场景资源 Hook")
    parser.add_argument("--config", required=True)
    parser.add_argument(
        "--action",
        required=True,
        choices=("view", "import", "export"),
    )
    parser.add_argument("--resource-id", required=True)
    parser.add_argument("--input", default="")
    parser.add_argument("--output", default="")
    parser.add_argument("--page", type=int, default=1)
    parser.add_argument("--page-size", type=int, default=50)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """执行资源动作，并仅向 stdout 输出一行标准 JSON。"""
    try:
        args = parse_arguments(argv)
        data = execute_resource_action(
            Path(args.config),
            args.action,
            args.resource_id,
            args.input,
            args.output,
            args.page,
            args.page_size,
        )
        print(
            json.dumps(
                {"success": True, "data": data},
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
        return 0
    except Exception as exc:
        print(
            json.dumps(
                {"success": False, "error": str(exc)},
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
