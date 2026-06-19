from __future__ import annotations

import sqlite3
from contextvars import ContextVar, Token

from config import settings
from data_batch_store import _connect_postgres, _connect_sqlite, _ensure_sqlite_tables, ensure_data_batch_tables
from request_context import get_current_org_id

_request_data_version_cache: ContextVar[dict[str, int] | None] = ContextVar(
    "request_data_version_cache",
    default=None,
)


def begin_request_data_version_cache() -> "Token[dict[str, int] | None]":
    return _request_data_version_cache.set({})


def end_request_data_version_cache(token: "Token[dict[str, int] | None]") -> None:
    _request_data_version_cache.reset(token)


def _is_postgres() -> bool:
    return str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres"


def _resolved_org_id(org_id: str | None = None) -> str:
    resolved = str(org_id or "").strip()
    if resolved:
        return resolved
    return str(get_current_org_id() or "default").strip() or "default"


def _read_current_org_data_version(org_id: str) -> int:
    ensure_data_batch_tables()

    if _is_postgres():
        with _connect_postgres() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(version), 0) AS version FROM org_data_versions WHERE org_id = %s",
                (org_id,),
            ).fetchone()
    else:
        conn = _connect_sqlite()
        try:
            _ensure_sqlite_tables(conn)
            row = conn.execute(
                "SELECT COALESCE(MAX(version), 0) AS version FROM org_data_versions WHERE org_id = ?",
                (org_id,),
            ).fetchone()
        finally:
            conn.close()

    if not row:
        return 0
    if isinstance(row, sqlite3.Row):
        return int(row["version"] or 0)
    return int((row.get("version") if isinstance(row, dict) else row[0]) or 0)


def record_version_event(org_id: str, event: str, batch_id: str | None) -> int:
    ensure_data_batch_tables()
    resolved_org_id = _resolved_org_id(org_id)
    resolved_batch_id = str(batch_id or "").strip() or None

    if _is_postgres():
        with _connect_postgres() as conn:
            row = conn.execute(
                """
                INSERT INTO org_data_versions (org_id, event, batch_id)
                VALUES (%s, %s, %s)
                RETURNING version
                """,
                (resolved_org_id, event, resolved_batch_id),
            ).fetchone()
            version = int((row.get("version") if isinstance(row, dict) else row[0]) or 0)
    else:
        conn = _connect_sqlite()
        try:
            _ensure_sqlite_tables(conn)
            cursor = conn.execute(
                """
                INSERT INTO org_data_versions (org_id, event, batch_id)
                VALUES (?, ?, ?)
                """,
                (resolved_org_id, event, resolved_batch_id),
            )
            conn.commit()
            version = int(cursor.lastrowid or 0)
        finally:
            conn.close()

    cache = _request_data_version_cache.get()
    if cache is not None:
        cache[resolved_org_id] = version
    return version


def current_org_data_version(org_id: str | None = None) -> int:
    resolved_org_id = _resolved_org_id(org_id)
    cache = _request_data_version_cache.get()
    if cache is not None and resolved_org_id in cache:
        return cache[resolved_org_id]

    version = _read_current_org_data_version(resolved_org_id)
    if cache is not None:
        cache[resolved_org_id] = version
    return version
