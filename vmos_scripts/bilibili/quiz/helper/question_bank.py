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

    def __init__(self, path: Path, timeout: float = 5.0) -> None:
        self.path = path.expanduser().resolve()
        self.timeout = timeout
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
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

    def lookup(self, identity: QuestionIdentity) -> BankHit | None:
        """优先按完整键查询，再按相同题干保守匹配可唯一映射的已确认答案。"""
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT question_key, answer_normalized, answer_status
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
                    "题库完整键答案无法唯一映射到当前选项：key=%s answer=%s",
                    identity.key,
                    row["answer_normalized"],
                )
                return None

            candidates = connection.execute(
                """
                SELECT question_key, answer_normalized
                FROM questions
                WHERE question_normalized = ?
                  AND answer_status = 'confirmed'
                  AND answer_normalized IS NOT NULL
                  AND question_key <> ?
                ORDER BY updated_at DESC
                """,
                (identity.question_normalized, identity.key),
            ).fetchall()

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
                "题库相同题干存在冲突答案，拒绝二级匹配：key=%s "
                "candidate_keys=%s",
                identity.key,
                [hit.key for hit in mapped],
            )
            return None

        reason = (
            "key_absent"
            if row is None
            else f"exact_status_{row['answer_status'] or 'empty'}"
        )
        LOGGER.info(
            "题库未命中，将由模型兜底：key=%s reason=%s question=%s "
            "options=%s normalized_candidates=%d",
            identity.key,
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
            "题库命中已确认答案：stored_key=%s match_type=%s "
            "answer_index=%d answer=%s",
            hit.key,
            hit.match_type,
            hit.answer_index,
            hit.answer_text,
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
                    "题库错误答案字段损坏，跳过该变体：key=%s",
                    row["question_key"],
                )
        return wrong

    def stage(
        self,
        identity: QuestionIdentity,
        answer_index: int,
        source: str,
    ) -> None:
        """点击成功后把答案写为 provisional，等待页面跳转确认。"""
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
            "题库暂存答案：key=%s answer_index=%d answer=%s source=%s",
            identity.key,
            answer_index,
            answer_raw,
            source,
        )

    def confirm(self, key: str, answer_normalized: str) -> bool:
        """页面跳转后确认指定 provisional 答案，返回是否更新成功。"""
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
        LOGGER.info("题库确认答案：key=%s confirmed=%s", key, confirmed)
        return confirmed

    def mark_wrong(self, key: str, answer_normalized: str) -> None:
        """记录错误答案，并清除指向该答案的当前缓存。"""
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            row = connection.execute(
                "SELECT known_wrong_json FROM questions WHERE question_key = ?",
                (key,),
            ).fetchone()
            if row is None:
                LOGGER.warning("题库中不存在待纠错题目：key=%s", key)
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
            "题库已标记错误答案并清除缓存：key=%s answer=%s",
            key,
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
