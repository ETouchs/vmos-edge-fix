"""普通题归一化与共享 SQLite 可纠错题库。"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


LOGGER = logging.getLogger(__name__)
SCHEMA_VERSION = 1


def normalize_quiz_text(text: str) -> str:
    """保留中英文与数字，删除标点空白并统一英文大小写。"""
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return "".join(character for character in normalized if character.isalnum())


@dataclass(frozen=True)
class QuestionIdentity:
    """一道题的稳定键、原始文本及归一化文本。"""

    key: str
    question_raw: str
    options_raw: tuple[str, ...]
    question_normalized: str
    options_normalized: tuple[str, ...]


@dataclass(frozen=True)
class BankHit:
    """题库中已确认答案映射到当前选项后的结果。"""

    key: str
    answer_index: int
    answer_text: str
    match_type: str = "exact_key"


def build_question_identity(
    question: str,
    options: list[str] | tuple[str, ...],
) -> QuestionIdentity:
    """构造与选项显示顺序无关的稳定题目标识。"""
    normalized_question = normalize_quiz_text(question)
    normalized_options = tuple(normalize_quiz_text(option) for option in options)
    if not normalized_question:
        raise RuntimeError("题目归一化后为空，禁止写入题库")
    if len(normalized_options) < 2 or any(not option for option in normalized_options):
        raise RuntimeError("题目选项归一化后为空或不足 2 项")
    if len(set(normalized_options)) != len(normalized_options):
        raise RuntimeError("题目存在归一化后重复的选项，禁止建立歧义索引")
    canonical = json.dumps(
        {
            "question": normalized_question,
            "options": sorted(normalized_options),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    key = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return QuestionIdentity(
        key=key,
        question_raw=question,
        options_raw=tuple(options),
        question_normalized=normalized_question,
        options_normalized=normalized_options,
    )


class QuestionBank:
    """支持多进程共享、答案确认和答错纠正的 SQLite 题库。"""

    def __init__(
        self,
        path: Path,
        timeout: float = 5.0,
        read_only: bool = False,
    ) -> None:
        """打开共享题库；只读模式禁止创建文件和执行任何状态写入。"""
        self.path = path.expanduser().resolve()
        self.timeout = timeout
        self.read_only = read_only
        if self.read_only:
            if not self.path.is_file():
                raise RuntimeError(f"只读题库文件不存在：{self.path}")
            LOGGER.info("以只读模式打开共享题库：path=%s", self.path)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        if self.read_only:
            connection = sqlite3.connect(
                self.path.as_uri() + "?mode=ro",
                uri=True,
                timeout=self.timeout,
            )
        else:
            connection = sqlite3.connect(self.path, timeout=self.timeout)
        connection.row_factory = sqlite3.Row
        connection.execute(f"PRAGMA busy_timeout={round(self.timeout * 1000)}")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS questions (
                    question_key TEXT PRIMARY KEY,
                    question_normalized TEXT NOT NULL,
                    options_normalized_json TEXT NOT NULL,
                    question_raw TEXT NOT NULL,
                    options_raw_json TEXT NOT NULL,
                    answer_normalized TEXT,
                    answer_raw TEXT,
                    answer_index INTEGER,
                    answer_status TEXT
                        CHECK(answer_status IN ('provisional', 'confirmed')
                              OR answer_status IS NULL),
                    answer_source TEXT,
                    known_wrong_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    confirmed_at TEXT
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_questions_normalized "
                "ON questions(question_normalized)"
            )
            connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        LOGGER.info("共享题库初始化完成：path=%s", self.path)

    def lookup(
        self,
        identity: QuestionIdentity,
        update_mismatch: bool = True,
    ) -> BankHit | None:
        """优先按完整键查询，再按相同题干保守匹配已确认答案。

        题干已经命中但历史答案无法映射到当前 OCR 选项时，会清除历史答案并
        记录当前题目变体，让后续模型答案可以重新写回题库。答错反馈场景由工作流
        绕过此方法，避免把正常的错误选项重试误判成 OCR 变体。
        """
        # 防御性地覆盖调用参数，确保只读实例即使被误用也不会进入失效写回。
        update_mismatch = update_mismatch and not self.read_only
        exact_unmapped: sqlite3.Row | None = None
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT *
                FROM questions
                WHERE question_key = ?
                """,
                (identity.key,),
            ).fetchone()
            if (
                row is not None
                and row["answer_status"] == "confirmed"
                and row["answer_normalized"]
            ):
                hit = _map_bank_answer(
                    identity,
                    row["question_key"],
                    row["answer_normalized"],
                    "exact_key",
                )
                if hit is not None:
                    self._log_hit(hit)
                    return hit
                LOGGER.warning(
                    "题库完整题目命中但答案无法唯一映射到当前选项：answer=%s",
                    row["answer_normalized"],
                )
                exact_unmapped = row
                candidates = []
            else:
                candidates = connection.execute(
                    """
                    SELECT *
                    FROM questions
                    WHERE question_normalized = ?
                      AND answer_status = 'confirmed'
                      AND answer_normalized IS NOT NULL
                      AND question_key <> ?
                    ORDER BY updated_at DESC
                    """,
                    (identity.question_normalized, identity.key),
                ).fetchall()

        if exact_unmapped is not None:
            self._invalidate_unmapped_answers(
                identity,
                [exact_unmapped],
                update_mismatch,
            )
            return None

        mapped = [
            hit
            for candidate in candidates
            if (
                hit := _map_bank_answer(
                    identity,
                    candidate["question_key"],
                    candidate["answer_normalized"],
                    "normalized_question",
                )
            )
            is not None
        ]
        resolved = {
            (hit.answer_index, normalize_quiz_text(hit.answer_text))
            for hit in mapped
        }
        if len(resolved) == 1:
            hit = mapped[0]
            self._log_hit(hit)
            return hit
        if len(resolved) > 1:
            LOGGER.warning(
                "题库相同题干存在冲突答案，拒绝二级匹配：answers=%s",
                [hit.answer_text for hit in mapped],
            )
            return None

        if candidates:
            self._invalidate_unmapped_answers(
                identity,
                candidates,
                update_mismatch,
            )
            return None

        reason = (
            "question_absent"
            if row is None
            else f"exact_status_{row['answer_status'] or 'empty'}"
        )
        LOGGER.info(
            "题库未命中，将由模型兜底：reason=%s question=%s "
            "options=%s normalized_candidates=%d",
            reason,
            identity.question_raw,
            list(identity.options_raw),
            len(candidates),
        )
        return None

    @staticmethod
    def _log_hit(hit: BankHit) -> None:
        """输出能区分完整键和题干二级匹配的命中日志。"""
        LOGGER.info(
            "题库命中已确认答案：match_type=%s "
            "answer_index=%d answer=%s",
            hit.match_type,
            hit.answer_index,
            hit.answer_text,
        )

    def _invalidate_unmapped_answers(
        self,
        identity: QuestionIdentity,
        rows: list[sqlite3.Row],
        update_mismatch: bool,
    ) -> None:
        """失效无法映射的历史答案，并保存当前题目/选项变体。"""
        bank_info = [
            {
                "question": row["question_raw"],
                "options": _load_string_list(row["options_raw_json"]),
                "answer": row["answer_raw"] or row["answer_normalized"],
            }
            for row in rows
        ]
        if not update_mismatch:
            LOGGER.warning(
                "题库题干命中但答案选项无法匹配：bank_info=%s "
                "current_question=%s current_options=%s dry_run=true，未更新题库",
                bank_info,
                identity.question_raw,
                list(identity.options_raw),
            )
            return

        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            for row in rows:
                connection.execute(
                    """
                    UPDATE questions
                    SET answer_normalized=NULL, answer_raw=NULL,
                        answer_index=NULL, answer_status=NULL, answer_source=NULL,
                        confirmed_at=NULL, updated_at=?
                    WHERE question_key=?
                    """,
                    (now, row["question_key"]),
                )

            existing = connection.execute(
                "SELECT known_wrong_json, created_at FROM questions "
                "WHERE question_key = ?",
                (identity.key,),
            ).fetchone()
            wrong = set()
            created_at = now
            if existing is not None:
                created_at = existing["created_at"]
                try:
                    wrong = set(json.loads(existing["known_wrong_json"]))
                except (TypeError, json.JSONDecodeError):
                    wrong = set()

            connection.execute(
                """
                INSERT INTO questions (
                    question_key, question_normalized, options_normalized_json,
                    question_raw, options_raw_json, answer_normalized, answer_raw,
                    answer_index, answer_status, answer_source, known_wrong_json,
                    created_at, updated_at, confirmed_at
                ) VALUES (?, ?, ?, ?, ?, NULL, NULL, NULL, NULL, NULL, ?, ?, ?, NULL)
                ON CONFLICT(question_key) DO UPDATE SET
                    question_normalized=excluded.question_normalized,
                    options_normalized_json=excluded.options_normalized_json,
                    question_raw=excluded.question_raw,
                    options_raw_json=excluded.options_raw_json,
                    answer_normalized=NULL,
                    answer_raw=NULL,
                    answer_index=NULL,
                    answer_status=NULL,
                    answer_source=NULL,
                    known_wrong_json=excluded.known_wrong_json,
                    updated_at=excluded.updated_at,
                    confirmed_at=NULL
                """,
                (
                    identity.key,
                    identity.question_normalized,
                    json.dumps(sorted(identity.options_normalized), ensure_ascii=False),
                    identity.question_raw,
                    json.dumps(identity.options_raw, ensure_ascii=False),
                    json.dumps(sorted(wrong), ensure_ascii=False),
                    created_at,
                    now,
                ),
            )
        LOGGER.warning(
            "题库题干命中但答案选项无法匹配，已失效旧答案并记录当前变体："
            "bank_info=%s current_question=%s current_options=%s",
            bank_info,
            identity.question_raw,
            list(identity.options_raw),
        )

    def known_wrong(self, identity: QuestionIdentity) -> set[str]:
        """聚合同一归一化题干下已确认错误的答案文本。"""
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT question_key, known_wrong_json
                FROM questions
                WHERE question_key = ? OR question_normalized = ?
                """,
                (identity.key, identity.question_normalized),
            ).fetchall()
        wrong: set[str] = set()
        for row in rows:
            try:
                wrong.update(str(value) for value in json.loads(row["known_wrong_json"]))
            except (TypeError, json.JSONDecodeError):
                LOGGER.warning(
                    "题库错误答案字段损坏，跳过该变体",
                )
        return wrong

    def stage(
        self,
        identity: QuestionIdentity,
        answer_index: int,
        source: str,
    ) -> None:
        """点击成功后把答案写为 provisional，等待页面跳转确认。"""
        if self.read_only:
            raise RuntimeError("只读题库禁止暂存答案")
        answer_raw = identity.options_raw[answer_index]
        answer_normalized = identity.options_normalized[answer_index]
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT known_wrong_json, created_at FROM questions "
                "WHERE question_key = ?",
                (identity.key,),
            ).fetchone()
            wrong = set()
            created_at = now
            if existing is not None:
                created_at = existing["created_at"]
                try:
                    wrong = set(json.loads(existing["known_wrong_json"]))
                except (TypeError, json.JSONDecodeError):
                    wrong = set()
            if answer_normalized in wrong:
                raise RuntimeError("准备暂存的答案已经被题库标记为错误")
            connection.execute(
                """
                INSERT INTO questions (
                    question_key, question_normalized, options_normalized_json,
                    question_raw, options_raw_json, answer_normalized, answer_raw,
                    answer_index, answer_status, answer_source, known_wrong_json,
                    created_at, updated_at, confirmed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'provisional', ?, ?, ?, ?, NULL)
                ON CONFLICT(question_key) DO UPDATE SET
                    question_normalized=excluded.question_normalized,
                    options_normalized_json=excluded.options_normalized_json,
                    question_raw=excluded.question_raw,
                    options_raw_json=excluded.options_raw_json,
                    answer_normalized=excluded.answer_normalized,
                    answer_raw=excluded.answer_raw,
                    answer_index=excluded.answer_index,
                    answer_status='provisional',
                    answer_source=excluded.answer_source,
                    known_wrong_json=excluded.known_wrong_json,
                    updated_at=excluded.updated_at,
                    confirmed_at=NULL
                """,
                (
                    identity.key,
                    identity.question_normalized,
                    json.dumps(sorted(identity.options_normalized), ensure_ascii=False),
                    identity.question_raw,
                    json.dumps(identity.options_raw, ensure_ascii=False),
                    answer_normalized,
                    answer_raw,
                    answer_index,
                    source,
                    json.dumps(sorted(wrong), ensure_ascii=False),
                    created_at,
                    now,
                ),
            )
        LOGGER.info(
            "题库暂存答案：answer_index=%d answer=%s source=%s",
            answer_index,
            answer_raw,
            source,
        )

    def confirm(self, key: str, answer_normalized: str) -> bool:
        """页面跳转后确认指定 provisional 答案，返回是否更新成功。"""
        if self.read_only:
            raise RuntimeError("只读题库禁止确认答案")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE questions
                SET answer_status='confirmed', confirmed_at=?, updated_at=?
                WHERE question_key=? AND answer_status='provisional'
                  AND answer_normalized=?
                """,
                (now, now, key, answer_normalized),
            )
        confirmed = cursor.rowcount == 1
        LOGGER.info("题库确认答案：confirmed=%s", confirmed)
        return confirmed

    def mark_wrong(self, key: str, answer_normalized: str) -> None:
        """记录错误答案，并清除指向该答案的当前缓存。"""
        if self.read_only:
            raise RuntimeError("只读题库禁止更新错误答案")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            row = connection.execute(
                "SELECT known_wrong_json FROM questions WHERE question_key = ?",
                (key,),
            ).fetchone()
            if row is None:
                LOGGER.warning("题库中不存在待纠错题目")
                return
            try:
                wrong = set(json.loads(row["known_wrong_json"]))
            except (TypeError, json.JSONDecodeError):
                wrong = set()
            wrong.add(answer_normalized)
            connection.execute(
                """
                UPDATE questions
                SET known_wrong_json=?, answer_normalized=NULL, answer_raw=NULL,
                    answer_index=NULL, answer_status=NULL, answer_source=NULL,
                    confirmed_at=NULL, updated_at=?
                WHERE question_key=?
                """,
                (json.dumps(sorted(wrong), ensure_ascii=False), now, key),
            )
        LOGGER.warning(
            "题库已标记错误答案并清除缓存：answer=%s",
            answer_normalized,
        )


def lookup_question_bank_read_only(
    path: Path,
    identity: QuestionIdentity,
) -> BankHit | None:
    """不创建、不迁移文件地读取已确认答案，供本地图测试使用。"""
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        return None
    uri = resolved.as_uri() + "?mode=ro"
    try:
        with sqlite3.connect(uri, uri=True, timeout=1.0) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                """
                SELECT question_key, answer_normalized
                FROM questions
                WHERE question_key=? AND answer_status='confirmed'
                """,
                (identity.key,),
            ).fetchone()
            candidates = (
                []
                if row is not None
                else connection.execute(
                    """
                    SELECT question_key, answer_normalized
                    FROM questions
                    WHERE question_normalized=?
                      AND answer_status='confirmed'
                      AND answer_normalized IS NOT NULL
                    """,
                    (identity.question_normalized,),
                ).fetchall()
            )
    except sqlite3.Error as exc:
        LOGGER.warning("只读查询题库失败，测试按未命中处理：%s", exc)
        return None
    if row is not None:
        return _map_bank_answer(
            identity,
            row["question_key"],
            row["answer_normalized"],
            "exact_key",
        )
    mapped = [
        hit
        for candidate in candidates
        if (
            hit := _map_bank_answer(
                identity,
                candidate["question_key"],
                candidate["answer_normalized"],
                "normalized_question",
            )
        )
        is not None
    ]
    resolved = {
        (hit.answer_index, normalize_quiz_text(hit.answer_text))
        for hit in mapped
    }
    return mapped[0] if len(resolved) == 1 else None


def _map_bank_answer(
    identity: QuestionIdentity,
    stored_key: str,
    answer_normalized: str,
    match_type: str,
) -> BankHit | None:
    """仅在已存答案能唯一映射到当前 OCR 选项时构造安全命中。"""
    indices = [
        index
        for index, value in enumerate(identity.options_normalized)
        if value == answer_normalized
    ]
    if len(indices) != 1:
        return None
    index = indices[0]
    return BankHit(
        stored_key,
        index,
        identity.options_raw[index],
        match_type,
    )


def _load_string_list(value: str | None) -> list[str]:
    """读取题库 JSON 文本列表，损坏时返回可打印的兜底值。"""
    try:
        parsed = json.loads(value or "[]")
    except (TypeError, json.JSONDecodeError):
        return [str(value)] if value else []
    if not isinstance(parsed, list):
        return [str(parsed)]
    return [str(item) for item in parsed]
