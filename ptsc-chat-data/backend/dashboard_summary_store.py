"""Durable per-tenant cache for the AI dashboard overview summary.

One row per org. The summary is regenerated only when ``import_key`` changes
(the org's ``active_imported_at`` — i.e. on re-import), so the LLM runs at most
once per import. Postgres path mirrors document_store/feature_settings_store:
control-plane ``public`` table, qualified everywhere (immune to a tenant
search_path), auto-CREATE on first use. SQLite path for local/tests.
"""

from __future__ import annotations

import sqlite3
import threading
from typing import Any

from config import settings
from observability import utcnow_iso

_pg_tables_ensured = False
_pg_tables_lock = threading.Lock()


def _is_postgres() -> bool:
    return str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres"


def _connect_sqlite() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_sqlite_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS org_dashboard_summary (
            org_id TEXT PRIMARY KEY,
            import_key TEXT NOT NULL DEFAULT '',
            summary TEXT NOT NULL DEFAULT '',
            generated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )


def _pg_tables_sql() -> str:
    return """
CREATE TABLE IF NOT EXISTS public.org_dashboard_summary (
    org_id TEXT PRIMARY KEY,
    import_key TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    generated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def _ensure_postgres_tables(database_url: str) -> None:
    global _pg_tables_ensured
    if _pg_tables_ensured:
        return
    from postgres_pool import acquire

    with _pg_tables_lock:
        if _pg_tables_ensured:
            return
        with acquire(database_url) as conn:
            conn.execute("SET search_path TO public")
            conn.execute(_pg_tables_sql())
        _pg_tables_ensured = True


def _connect_postgres():
    from postgres_pool import acquire

    database_url = str(settings.DATABASE_URL or "").strip()
    if not database_url:
        raise RuntimeError("Dashboard summary cache requires DATABASE_URL for Postgres mode")
    _ensure_postgres_tables(database_url)
    return acquire(database_url)


def get_cached_summary(org_id: str) -> dict[str, Any] | None:
    resolved = str(org_id or "default").strip() or "default"
    if _is_postgres():
        with _connect_postgres() as conn:
            conn.execute("SET search_path TO public")
            row = conn.execute(
                "SELECT import_key, summary FROM public.org_dashboard_summary WHERE org_id = %s",
                (resolved,),
            ).fetchone()
            if not row:
                return None
            return {"import_key": row["import_key"], "summary": row["summary"]}
    conn = _connect_sqlite()
    try:
        _ensure_sqlite_tables(conn)
        row = conn.execute(
            "SELECT import_key, summary FROM org_dashboard_summary WHERE org_id = ?",
            (resolved,),
        ).fetchone()
        if not row:
            return None
        return {"import_key": row["import_key"], "summary": row["summary"]}
    finally:
        conn.close()


def upsert_summary(org_id: str, *, import_key: str, summary: str) -> None:
    resolved = str(org_id or "default").strip() or "default"
    key = str(import_key or "")
    text = str(summary or "")
    if _is_postgres():
        with _connect_postgres() as conn:
            conn.execute("SET search_path TO public")
            conn.execute(
                """
                INSERT INTO public.org_dashboard_summary (org_id, import_key, summary, generated_at)
                VALUES (%s, %s, %s, now())
                ON CONFLICT (org_id)
                DO UPDATE SET import_key = EXCLUDED.import_key,
                              summary = EXCLUDED.summary,
                              generated_at = now()
                """,
                (resolved, key, text),
            )
        return
    conn = _connect_sqlite()
    try:
        _ensure_sqlite_tables(conn)
        conn.execute(
            """
            INSERT INTO org_dashboard_summary (org_id, import_key, summary, generated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(org_id)
            DO UPDATE SET import_key = excluded.import_key,
                          summary = excluded.summary,
                          generated_at = excluded.generated_at
            """,
            (resolved, key, text, utcnow_iso()),
        )
        conn.commit()
    finally:
        conn.close()
