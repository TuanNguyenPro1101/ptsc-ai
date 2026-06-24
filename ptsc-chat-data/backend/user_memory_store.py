"""User Memory store — per-user, private, capture-only signals (Phase 1 M1).

The 4th memory layer (after session context, org memory, and few-shot corpus).
Records lightweight query signals — which KPIs a user asks about, which
dimensions they slice by, what kind of questions they ask — so the user can
inspect and delete what ORCA has learned about how they work.

Capture-only for Phase 1: nothing here is injected into answers. The capture
path is fail-open (a store error must never block or slow a query), and writes
are gated by the USER_MEMORY_ENABLED flag.

Mirrors org_memory_store.py: SQLite + Postgres dual-path, auto-CREATE TABLE,
per-process Postgres ensure guard.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from typing import Any

from config import settings

logger = logging.getLogger(__name__)

_VALID_KINDS = frozenset(
    {
        "question_pattern",
        "kpi_affinity",
        "dimension_affinity",
        "persona_lens",
        "followup_style",
    }
)


def _enabled() -> bool:
    """USER_MEMORY_ENABLED gate. Tolerates bool or string config values."""
    value = settings.USER_MEMORY_ENABLED
    if isinstance(value, str):
        return value.strip().lower() not in ("false", "0", "no", "off", "")
    return bool(value)


def _generate_id() -> str:
    return f"umem_{uuid.uuid4().hex}"


def _is_postgres() -> bool:
    return str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres"


# ---------------------------------------------------------------------------
# SQLite backend
# ---------------------------------------------------------------------------

def _connect_sqlite() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_user_memory_table_sqlite(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_memory (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('question_pattern','kpi_affinity','dimension_affinity','persona_lens','followup_style')),
            key TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}',
            hits INTEGER NOT NULL DEFAULT 1,
            last_seen_at TEXT NOT NULL DEFAULT (datetime('now')),
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_user_memory_uq ON user_memory(org_id, user_id, kind, key)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_user_memory_user ON user_memory(org_id, user_id)"
    )


# ---------------------------------------------------------------------------
# Postgres backend
# ---------------------------------------------------------------------------

# Postgres DDL (mirrors infra/postgres/init/022_user_memory.sql). The init
# script only runs on a FRESH Postgres; existing prod tenants need the table
# ensured at runtime — same pattern org_memory_store.py uses.
_PG_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS public.user_memory (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('question_pattern','kpi_affinity','dimension_affinity','persona_lens','followup_style')),
    key TEXT NOT NULL,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    hits INTEGER NOT NULL DEFAULT 1,
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_user_memory_uq ON public.user_memory(org_id, user_id, kind, key);
CREATE INDEX IF NOT EXISTS idx_user_memory_user ON public.user_memory(org_id, user_id);
"""

_pg_tables_ensured = False


def _ensure_pg_tables(database_url: str) -> None:
    """Create user_memory table on Postgres if missing (idempotent, once/process)."""
    global _pg_tables_ensured
    if _pg_tables_ensured:
        return
    from postgres_pool import acquire_public
    with acquire_public(database_url) as conn:
        conn.execute(_PG_TABLES_SQL)
    _pg_tables_ensured = True


def _connect_postgres():
    from postgres_pool import acquire_public
    database_url = str(settings.DATABASE_URL or "").strip()
    if not database_url:
        raise RuntimeError("User Memory store requires DATABASE_URL for Postgres mode")
    _ensure_pg_tables(database_url)
    return acquire_public(database_url)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def upsert_signal(
    *,
    org_id: str,
    user_id: str,
    kind: str,
    key: str,
    payload: dict[str, Any] | None = None,
) -> None:
    """Upsert a signal — creates a row or increments hits + bumps last_seen_at.

    No-ops if USER_MEMORY_ENABLED is false, the kind is unknown, or org/user/key
    are blank. Capture is fail-open: callers wrap this so a store error can never
    block the query hot path.
    """
    if not _enabled():
        return
    kind = str(kind or "").strip()
    if kind not in _VALID_KINDS:
        return
    org_id = str(org_id or "").strip()
    user_id = str(user_id or "").strip()
    key = str(key or "").strip()
    if not org_id or not user_id or not key:
        return

    entry_id = _generate_id()
    payload_json = json.dumps(payload or {}, ensure_ascii=False)

    if _is_postgres():
        with _connect_postgres() as conn:
            conn.execute(
                """
                INSERT INTO public.user_memory (id, org_id, user_id, kind, key, payload_json)
                VALUES (%s, %s, %s, %s, %s, %s::jsonb)
                ON CONFLICT (org_id, user_id, kind, key)
                DO UPDATE SET hits = public.user_memory.hits + 1, last_seen_at = now()
                """,
                (entry_id, org_id, user_id, kind, key, payload_json),
            )
        return

    conn = _connect_sqlite()
    try:
        _ensure_user_memory_table_sqlite(conn)
        conn.execute(
            """
            INSERT OR IGNORE INTO user_memory (id, org_id, user_id, kind, key, payload_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (entry_id, org_id, user_id, kind, key, payload_json),
        )
        conn.execute(
            """
            UPDATE user_memory
            SET hits = hits + 1, last_seen_at = datetime('now')
            WHERE org_id = ? AND user_id = ? AND kind = ? AND key = ? AND id != ?
            """,
            (org_id, user_id, kind, key, entry_id),
        )
        conn.commit()
    finally:
        conn.close()


def list_entries(*, org_id: str, user_id: str) -> list[dict[str, Any]]:
    """List a user's memory entries within an org, ordered by hits DESC."""
    org_id = str(org_id or "").strip()
    user_id = str(user_id or "").strip()
    if not org_id or not user_id:
        return []

    if _is_postgres():
        with _connect_postgres() as conn:
            rows = conn.execute(
                """
                SELECT id, org_id, user_id, kind, key, payload_json, hits, last_seen_at, created_at
                FROM public.user_memory
                WHERE org_id = %s AND user_id = %s
                ORDER BY hits DESC, last_seen_at DESC
                """,
                (org_id, user_id),
            ).fetchall()
    else:
        conn = _connect_sqlite()
        try:
            _ensure_user_memory_table_sqlite(conn)
            rows = conn.execute(
                """
                SELECT id, org_id, user_id, kind, key, payload_json, hits, last_seen_at, created_at
                FROM user_memory
                WHERE org_id = ? AND user_id = ?
                ORDER BY hits DESC, last_seen_at DESC
                """,
                (org_id, user_id),
            ).fetchall()
        finally:
            conn.close()

    return [_row_to_dict(r) for r in rows]


def delete_entry(*, org_id: str, user_id: str, entry_id: str) -> bool:
    """Delete one entry scoped to (org_id, user_id). Returns True if found."""
    org_id = str(org_id or "").strip()
    user_id = str(user_id or "").strip()
    entry_id = str(entry_id or "").strip()
    if not org_id or not user_id or not entry_id:
        return False

    if _is_postgres():
        with _connect_postgres() as conn:
            cur = conn.execute(
                "DELETE FROM public.user_memory WHERE id = %s AND org_id = %s AND user_id = %s",
                (entry_id, org_id, user_id),
            )
            return cur.rowcount > 0

    conn = _connect_sqlite()
    try:
        _ensure_user_memory_table_sqlite(conn)
        cur = conn.execute(
            "DELETE FROM user_memory WHERE id = ? AND org_id = ? AND user_id = ?",
            (entry_id, org_id, user_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def delete_all(*, org_id: str, user_id: str) -> int:
    """Delete all entries for a user within an org. Returns the deleted count."""
    org_id = str(org_id or "").strip()
    user_id = str(user_id or "").strip()
    if not org_id or not user_id:
        return 0

    if _is_postgres():
        with _connect_postgres() as conn:
            cur = conn.execute(
                "DELETE FROM public.user_memory WHERE org_id = %s AND user_id = %s",
                (org_id, user_id),
            )
            return int(cur.rowcount or 0)

    conn = _connect_sqlite()
    try:
        _ensure_user_memory_table_sqlite(conn)
        cur = conn.execute(
            "DELETE FROM user_memory WHERE org_id = ? AND user_id = ?",
            (org_id, user_id),
        )
        conn.commit()
        return int(cur.rowcount or 0)
    finally:
        conn.close()


def _row_to_dict(row) -> dict[str, Any]:
    d = dict(row)
    payload_raw = d.get("payload_json", "{}")
    if isinstance(payload_raw, str):
        try:
            payload = json.loads(payload_raw)
        except (json.JSONDecodeError, TypeError):
            payload = {}
    elif isinstance(payload_raw, dict):
        payload = payload_raw
    else:
        payload = {}

    return {
        "id": d["id"],
        "org_id": d["org_id"],
        "user_id": d["user_id"],
        "kind": d["kind"],
        "key": d["key"],
        "payload": payload,
        "hits": int(d.get("hits", 0) or 0),
        "last_seen_at": str(d.get("last_seen_at", "")),
        "created_at": str(d.get("created_at", "")),
    }
