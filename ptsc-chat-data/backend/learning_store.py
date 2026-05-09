from __future__ import annotations

import re
import sqlite3
from datetime import datetime
from typing import Any

from config import settings


def _tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[A-Za-z0-9_À-ỹ]+", str(text or "").lower())
        if len(token) >= 2
    }


def lexical_similarity(a: str, b: str) -> float:
    left = _tokens(a)
    right = _tokens(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def ensure_learning_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS few_shot_examples (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            query_id TEXT NOT NULL,
            question TEXT NOT NULL,
            sql TEXT NOT NULL,
            tables_used TEXT NOT NULL DEFAULT '[]',
            user_id TEXT NOT NULL DEFAULT 'anonymous',
            source TEXT NOT NULL DEFAULT 'feedback',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_fewshot_created_at ON few_shot_examples(created_at)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS semantic_sql_cache (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question TEXT NOT NULL,
            sql TEXT NOT NULL,
            tables_used TEXT NOT NULL DEFAULT '[]',
            schema_version TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_semantic_cache_created_at ON semantic_sql_cache(created_at)")


def promote_feedback_example(
    conn: sqlite3.Connection,
    *,
    query_id: str,
    question: str,
    sql: str,
    tables_used: str,
    user_id: str,
) -> None:
    if not question.strip() or not sql.strip():
        return
    conn.execute(
        """
        INSERT INTO few_shot_examples (query_id, question, sql, tables_used, user_id, source, created_at)
        VALUES (?, ?, ?, ?, ?, 'feedback', ?)
        """,
        (
            query_id,
            question,
            sql,
            tables_used or "[]",
            user_id or "anonymous",
            datetime.utcnow().isoformat() + "Z",
        ),
    )


def promote_recent_positive_feedback(conn: sqlite3.Connection, *, limit: int = 500) -> int:
    rows = conn.execute(
        """
        SELECT f.query_id, f.question, f.sql, f.user_id
        FROM feedback f
        WHERE f.rating = 'up'
          AND COALESCE(f.question, '') <> ''
          AND COALESCE(f.sql, '') <> ''
          AND NOT EXISTS (
              SELECT 1 FROM few_shot_examples e WHERE e.query_id = f.query_id
          )
        ORDER BY f.id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    promoted = 0
    for row in rows:
        promote_feedback_example(
            conn,
            query_id=str(row["query_id"]),
            question=str(row["question"]),
            sql=str(row["sql"]),
            tables_used="[]",
            user_id=str(row["user_id"] or "anonymous"),
        )
        promoted += 1
    return promoted


def retrieve_few_shots(
    conn: sqlite3.Connection,
    *,
    question: str,
    required_tables: list[str] | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    top_k = settings.FEWSHOT_TOP_K if limit is None else limit
    if top_k <= 0:
        return []

    required = {str(t).strip().lower() for t in (required_tables or []) if str(t).strip()}
    rows = conn.execute(
        "SELECT question, sql, tables_used, created_at FROM few_shot_examples ORDER BY id DESC LIMIT 200"
    ).fetchall()
    ranked: list[tuple[float, dict[str, Any]]] = []
    for row in rows:
        tables_text = str(row["tables_used"] or "").lower()
        if required and not any(table in tables_text for table in required):
            continue
        score = lexical_similarity(question, str(row["question"] or ""))
        if score <= 0:
            continue
        ranked.append(
            (
                score,
                {
                    "question": row["question"],
                    "sql": row["sql"],
                    "tables_used": row["tables_used"],
                    "similarity": round(score, 4),
                },
            )
        )

    ranked.sort(key=lambda item: item[0], reverse=True)
    return [item for _score, item in ranked[:top_k]]
