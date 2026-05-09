from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from typing import Any

from config import settings
from observability import utcnow_iso

LOCAL_EMBEDDING_MODEL = "local-hash-v1"
LOCAL_EMBEDDING_DIMENSIONS = 256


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


def local_text_embedding(text: str, *, dimensions: int = LOCAL_EMBEDDING_DIMENSIONS) -> list[float]:
    vector = [0.0] * dimensions
    tokens = re.findall(r"[A-Za-z0-9_À-ỹ]+", str(text or "").lower())
    for token in tokens:
        if len(token) < 2:
            continue
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=4).digest()
        index = int.from_bytes(digest[:2], "big") % dimensions
        sign = 1.0 if digest[2] % 2 == 0 else -1.0
        vector[index] += sign

    norm = math.sqrt(sum(value * value for value in vector))
    if norm <= 0:
        return vector
    return [round(value / norm, 6) for value in vector]


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    return sum(a * b for a, b in zip(left, right))


def _embedding_json(text: str) -> str:
    return json.dumps(local_text_embedding(text), separators=(",", ":"))


def _embedding_pgvector(text: str) -> str:
    return "[" + ",".join(str(value) for value in local_text_embedding(text)) + "]"


def _load_embedding(raw: Any) -> list[float]:
    try:
        payload = json.loads(str(raw or "[]"))
    except Exception:
        return []
    if not isinstance(payload, list):
        return []
    try:
        return [float(item) for item in payload]
    except Exception:
        return []


def _ensure_columns(conn: sqlite3.Connection, table_name: str, columns: dict[str, str]) -> None:
    existing = {
        str(row[1])
        for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    }
    for column_name, column_ddl in columns.items():
        if column_name not in existing:
            conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_ddl}")


def ensure_learning_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS few_shot_examples (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            query_id TEXT NOT NULL,
            question TEXT NOT NULL,
            sql TEXT NOT NULL,
            tables_used TEXT NOT NULL DEFAULT '[]',
            question_embedding TEXT NOT NULL DEFAULT '[]',
            embedding_model TEXT NOT NULL DEFAULT 'local-hash-v1',
            user_id TEXT NOT NULL DEFAULT 'anonymous',
            source TEXT NOT NULL DEFAULT 'feedback',
            created_at TEXT NOT NULL
        )
        """
    )
    _ensure_columns(
        conn,
        "few_shot_examples",
        {
            "question_embedding": "TEXT NOT NULL DEFAULT '[]'",
            "embedding_model": "TEXT NOT NULL DEFAULT 'local-hash-v1'",
        },
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_fewshot_created_at ON few_shot_examples(created_at)")
    conn.execute(
        """
        DELETE FROM few_shot_examples
         WHERE id NOT IN (SELECT MAX(id) FROM few_shot_examples GROUP BY query_id)
        """
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_fewshot_query_id_unique ON few_shot_examples(query_id)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS semantic_sql_cache (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question TEXT NOT NULL,
            sql TEXT NOT NULL,
            tables_used TEXT NOT NULL DEFAULT '[]',
            question_embedding TEXT NOT NULL DEFAULT '[]',
            embedding_model TEXT NOT NULL DEFAULT 'local-hash-v1',
            schema_version TEXT NOT NULL DEFAULT '',
            hit_count INTEGER NOT NULL DEFAULT 0,
            last_used_at TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    _ensure_columns(
        conn,
        "semantic_sql_cache",
        {
            "question_embedding": "TEXT NOT NULL DEFAULT '[]'",
            "embedding_model": "TEXT NOT NULL DEFAULT 'local-hash-v1'",
            "hit_count": "INTEGER NOT NULL DEFAULT 0",
            "last_used_at": "TEXT",
        },
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_semantic_cache_created_at ON semantic_sql_cache(created_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_semantic_cache_schema ON semantic_sql_cache(schema_version)")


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
        INSERT OR IGNORE INTO few_shot_examples (
            query_id, question, sql, tables_used, question_embedding, embedding_model, user_id, source, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, 'feedback', ?)
        """,
        (
            query_id,
            question,
            sql,
            tables_used or "[]",
            _embedding_json(question),
            LOCAL_EMBEDDING_MODEL,
            user_id or "anonymous",
            utcnow_iso(),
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
    query_embedding = local_text_embedding(question)
    rows = conn.execute(
        """
        SELECT question, sql, tables_used, question_embedding, embedding_model, created_at
        FROM few_shot_examples
        ORDER BY id DESC
        LIMIT 500
        """
    ).fetchall()
    ranked: list[tuple[float, dict[str, Any]]] = []
    for row in rows:
        tables_text = str(row["tables_used"] or "").lower()
        if required and not any(table in tables_text for table in required):
            continue

        stored_embedding = _load_embedding(row["question_embedding"])
        vector_score = cosine_similarity(query_embedding, stored_embedding)
        lexical_score = lexical_similarity(question, str(row["question"] or ""))
        score = max(vector_score, lexical_score * 0.85)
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
                    "embedding_model": row["embedding_model"] or LOCAL_EMBEDDING_MODEL,
                },
            )
        )

    ranked.sort(key=lambda item: item[0], reverse=True)
    return [item for _score, item in ranked[:top_k]]


def lookup_semantic_sql_cache(
    conn: sqlite3.Connection,
    *,
    question: str,
    required_tables: list[str] | None = None,
    schema_version: str = "",
    threshold: float | None = None,
    limit: int = 500,
) -> dict[str, Any] | None:
    min_score = settings.SEMANTIC_CACHE_SIMILARITY_THRESHOLD if threshold is None else threshold
    required = {str(t).strip().lower() for t in (required_tables or []) if str(t).strip()}
    query_embedding = local_text_embedding(question)
    rows = conn.execute(
        """
        SELECT id, question, sql, tables_used, question_embedding, embedding_model, schema_version
        FROM semantic_sql_cache
        WHERE schema_version = ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (schema_version or "", limit),
    ).fetchall()

    best: tuple[float, sqlite3.Row] | None = None
    for row in rows:
        tables_text = str(row["tables_used"] or "").lower()
        if required and not any(table in tables_text for table in required):
            continue
        score = cosine_similarity(query_embedding, _load_embedding(row["question_embedding"]))
        if score >= min_score and (best is None or score > best[0]):
            best = (score, row)

    if best is None:
        return None

    score, row = best
    conn.execute(
        """
        UPDATE semantic_sql_cache
        SET hit_count = hit_count + 1, last_used_at = ?
        WHERE id = ?
        """,
        (utcnow_iso(), row["id"]),
    )
    return {
        "question": row["question"],
        "sql": row["sql"],
        "tables_used": row["tables_used"],
        "similarity": round(score, 4),
        "embedding_model": row["embedding_model"] or LOCAL_EMBEDDING_MODEL,
    }


def upsert_semantic_sql_cache(
    conn: sqlite3.Connection,
    *,
    question: str,
    sql: str,
    tables_used: str,
    schema_version: str = "",
) -> None:
    if not question.strip() or not sql.strip():
        return
    now = utcnow_iso()
    conn.execute(
        """
        INSERT INTO semantic_sql_cache (
            question, sql, tables_used, question_embedding, embedding_model, schema_version, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            question,
            sql,
            tables_used or "[]",
            _embedding_json(question),
            LOCAL_EMBEDDING_MODEL,
            schema_version or "",
            now,
        ),
    )


def _pg_connect():
    """Yield a pooled Postgres connection for the learning store.

    Returns the same context-manager shape as the previous `psycopg.connect()`
    so existing `with _pg_connect() as conn:` call sites are unchanged.
    """
    from postgres_pool import acquire
    return acquire(settings.LEARNING_DATABASE_URL)


def ensure_postgres_learning_tables() -> None:
    ddl = """
    CREATE EXTENSION IF NOT EXISTS vector;

    CREATE TABLE IF NOT EXISTS few_shot_examples (
        id BIGSERIAL PRIMARY KEY,
        query_id TEXT NOT NULL,
        question TEXT NOT NULL,
        sql TEXT NOT NULL,
        tables_used TEXT NOT NULL DEFAULT '[]',
        question_embedding vector(256) NOT NULL,
        embedding_model TEXT NOT NULL DEFAULT 'local-hash-v1',
        user_id TEXT NOT NULL DEFAULT 'anonymous',
        source TEXT NOT NULL DEFAULT 'feedback',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );

    CREATE INDEX IF NOT EXISTS idx_fewshot_created_at ON few_shot_examples(created_at);
    CREATE UNIQUE INDEX IF NOT EXISTS idx_fewshot_query_id_unique ON few_shot_examples(query_id);
    CREATE INDEX IF NOT EXISTS idx_fewshot_embedding
        ON few_shot_examples USING ivfflat (question_embedding vector_cosine_ops)
        WITH (lists = 32);

    CREATE TABLE IF NOT EXISTS semantic_sql_cache (
        id BIGSERIAL PRIMARY KEY,
        question TEXT NOT NULL,
        sql TEXT NOT NULL,
        tables_used TEXT NOT NULL DEFAULT '[]',
        question_embedding vector(256) NOT NULL,
        embedding_model TEXT NOT NULL DEFAULT 'local-hash-v1',
        schema_version TEXT NOT NULL DEFAULT '',
        hit_count INTEGER NOT NULL DEFAULT 0,
        last_used_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );

    CREATE INDEX IF NOT EXISTS idx_semantic_cache_schema ON semantic_sql_cache(schema_version);
    CREATE INDEX IF NOT EXISTS idx_semantic_cache_created_at ON semantic_sql_cache(created_at);
    CREATE INDEX IF NOT EXISTS idx_semantic_cache_embedding
        ON semantic_sql_cache USING ivfflat (question_embedding vector_cosine_ops)
        WITH (lists = 32);
    """
    with _pg_connect() as conn:
        conn.execute(ddl)


def promote_feedback_example_postgres(
    *,
    query_id: str,
    question: str,
    sql: str,
    tables_used: str,
    user_id: str,
) -> None:
    if not question.strip() or not sql.strip():
        return
    with _pg_connect() as conn:
        conn.execute(
            """
            INSERT INTO few_shot_examples (
                query_id, question, sql, tables_used, question_embedding, embedding_model, user_id, source
            )
            VALUES (%s, %s, %s, %s, %s::vector, %s, %s, 'feedback')
            ON CONFLICT (query_id) DO NOTHING
            """,
            (
                query_id,
                question,
                sql,
                tables_used or "[]",
                _embedding_pgvector(question),
                LOCAL_EMBEDDING_MODEL,
                user_id or "anonymous",
            ),
        )


def retrieve_few_shots_postgres(
    *,
    question: str,
    required_tables: list[str] | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    top_k = settings.FEWSHOT_TOP_K if limit is None else limit
    if top_k <= 0:
        return []

    required = {str(t).strip().lower() for t in (required_tables or []) if str(t).strip()}
    query_vector = _embedding_pgvector(question)
    with _pg_connect() as conn:
        rows = conn.execute(
            """
            SELECT
                question,
                sql,
                tables_used,
                embedding_model,
                1 - (question_embedding <=> %s::vector) AS similarity
            FROM few_shot_examples
            ORDER BY question_embedding <=> %s::vector
            LIMIT 200
            """,
            (query_vector, query_vector),
        ).fetchall()

    filtered: list[dict[str, Any]] = []
    for row in rows:
        tables_text = str(row.get("tables_used") or "").lower()
        if required and not any(table in tables_text for table in required):
            continue
        filtered.append(
            {
                "question": row.get("question"),
                "sql": row.get("sql"),
                "tables_used": row.get("tables_used"),
                "similarity": round(float(row.get("similarity") or 0.0), 4),
                "embedding_model": row.get("embedding_model") or LOCAL_EMBEDDING_MODEL,
            }
        )
        if len(filtered) >= top_k:
            break
    return filtered


def lookup_semantic_sql_cache_postgres(
    *,
    question: str,
    required_tables: list[str] | None = None,
    schema_version: str = "",
    threshold: float | None = None,
) -> dict[str, Any] | None:
    min_score = settings.SEMANTIC_CACHE_SIMILARITY_THRESHOLD if threshold is None else threshold
    required = {str(t).strip().lower() for t in (required_tables or []) if str(t).strip()}
    query_vector = _embedding_pgvector(question)
    with _pg_connect() as conn:
        rows = conn.execute(
            """
            SELECT
                id,
                question,
                sql,
                tables_used,
                embedding_model,
                1 - (question_embedding <=> %s::vector) AS similarity
            FROM semantic_sql_cache
            WHERE schema_version = %s
            ORDER BY question_embedding <=> %s::vector
            LIMIT 100
            """,
            (query_vector, schema_version or "", query_vector),
        ).fetchall()

        for row in rows:
            tables_text = str(row.get("tables_used") or "").lower()
            if required and not any(table in tables_text for table in required):
                continue
            similarity = float(row.get("similarity") or 0.0)
            if similarity < min_score:
                continue
            conn.execute(
                """
                UPDATE semantic_sql_cache
                SET hit_count = hit_count + 1, last_used_at = now()
                WHERE id = %s
                """,
                (row["id"],),
            )
            return {
                "question": row.get("question"),
                "sql": row.get("sql"),
                "tables_used": row.get("tables_used"),
                "similarity": round(similarity, 4),
                "embedding_model": row.get("embedding_model") or LOCAL_EMBEDDING_MODEL,
            }
    return None


def upsert_semantic_sql_cache_postgres(
    *,
    question: str,
    sql: str,
    tables_used: str,
    schema_version: str = "",
) -> None:
    if not question.strip() or not sql.strip():
        return
    with _pg_connect() as conn:
        conn.execute(
            """
            INSERT INTO semantic_sql_cache (
                question, sql, tables_used, question_embedding, embedding_model, schema_version
            )
            VALUES (%s, %s, %s, %s::vector, %s, %s)
            """,
            (
                question,
                sql,
                tables_used or "[]",
                _embedding_pgvector(question),
                LOCAL_EMBEDDING_MODEL,
                schema_version or "",
            ),
        )
