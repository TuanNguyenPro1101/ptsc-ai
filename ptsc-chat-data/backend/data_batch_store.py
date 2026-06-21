from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from config import settings
from request_context import get_current_org_id, get_current_user_id

_PG_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS data_batches (
    batch_id        TEXT PRIMARY KEY,
    org_id          TEXT NOT NULL,
    template        TEXT NOT NULL,
    mode            TEXT NOT NULL,
    target_tables   TEXT NOT NULL,
    period_scope    TEXT,
    status          TEXT NOT NULL DEFAULT 'staged',
    row_counts      TEXT,
    file_hash       TEXT,
    parent_batch_id TEXT,
    created_by      TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    committed_at    TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_data_batches_org_status ON data_batches(org_id, status);

CREATE TABLE IF NOT EXISTS data_batch_snapshots (
    snapshot_id  TEXT PRIMARY KEY,
    batch_id     TEXT NOT NULL,
    org_id       TEXT NOT NULL,
    table_name   TEXT NOT NULL,
    scope_key    TEXT,
    payload      TEXT NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_dbs_batch ON data_batch_snapshots(batch_id);

CREATE TABLE IF NOT EXISTS org_data_versions (
    version     BIGSERIAL PRIMARY KEY,
    org_id      TEXT NOT NULL,
    event       TEXT NOT NULL,
    batch_id    TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_odv_org ON org_data_versions(org_id, version DESC);
"""

_SQLITE_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS data_batches (
    batch_id        TEXT PRIMARY KEY,
    org_id          TEXT NOT NULL,
    template        TEXT NOT NULL,
    mode            TEXT NOT NULL,
    target_tables   TEXT NOT NULL,
    period_scope    TEXT,
    status          TEXT NOT NULL DEFAULT 'staged',
    row_counts      TEXT,
    file_hash       TEXT,
    parent_batch_id TEXT,
    created_by      TEXT,
    created_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    committed_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_data_batches_org_status ON data_batches(org_id, status);

CREATE TABLE IF NOT EXISTS data_batch_snapshots (
    snapshot_id  TEXT PRIMARY KEY,
    batch_id     TEXT NOT NULL,
    org_id       TEXT NOT NULL,
    table_name   TEXT NOT NULL,
    scope_key    TEXT,
    payload      TEXT NOT NULL,
    created_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_dbs_batch ON data_batch_snapshots(batch_id);

CREATE TABLE IF NOT EXISTS org_data_versions (
    version     INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id      TEXT NOT NULL,
    event       TEXT NOT NULL,
    batch_id    TEXT,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_odv_org ON org_data_versions(org_id, version DESC);
"""

_pg_tables_ensured = False


def _is_postgres() -> bool:
    return str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres"


def _connect_sqlite() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _connect_postgres():
    from postgres_pool import acquire

    database_url = str(settings.DATABASE_URL or "").strip()
    if not database_url:
        raise RuntimeError("Data batch store requires DATABASE_URL in Postgres mode")
    _ensure_postgres_tables(database_url)
    return acquire(database_url)


def _ensure_sqlite_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(_SQLITE_TABLES_SQL)


def _ensure_postgres_tables(database_url: str) -> None:
    global _pg_tables_ensured
    if _pg_tables_ensured:
        return
    from postgres_pool import acquire

    with acquire(database_url) as conn:
        conn.execute(_PG_TABLES_SQL)
    _pg_tables_ensured = True


def ensure_data_batch_tables() -> None:
    if _is_postgres():
        _ensure_postgres_tables(str(settings.DATABASE_URL or "").strip())
        return

    conn = _connect_sqlite()
    try:
        _ensure_sqlite_tables(conn)
        conn.commit()
    finally:
        conn.close()


def generate_batch_id() -> str:
    return str(uuid.uuid4())


def generate_snapshot_id() -> str:
    return str(uuid.uuid4())


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolved_org_id(org_id: str | None = None) -> str:
    resolved = str(org_id or "").strip()
    if resolved:
        return resolved
    return str(get_current_org_id() or "default").strip() or "default"


def _resolved_user_id(user_id: str | None = None) -> str:
    resolved = str(user_id or "").strip()
    if resolved:
        return resolved
    return str(get_current_user_id("system") or "system")


def create_data_batch(
    *,
    org_id: str | None = None,
    template: str,
    mode: str,
    target_tables: list[str],
    period_scope: dict[str, Any] | None = None,
    status: str = "staged",
    row_counts: dict[str, Any] | None = None,
    file_hash: str = "",
    parent_batch_id: str | None = None,
    created_by: str | None = None,
    batch_id: str | None = None,
) -> dict[str, Any]:
    ensure_data_batch_tables()
    resolved_org_id = _resolved_org_id(org_id)
    resolved_created_by = _resolved_user_id(created_by)
    resolved_batch_id = str(batch_id or generate_batch_id()).strip() or generate_batch_id()
    target_tables_json = json.dumps(list(target_tables), ensure_ascii=False)
    period_scope_json = json.dumps(period_scope, ensure_ascii=False) if period_scope is not None else None
    row_counts_json = json.dumps(row_counts, ensure_ascii=False) if row_counts is not None else None
    file_hash_value = str(file_hash or "").strip() or None
    parent_batch_value = str(parent_batch_id or "").strip() or None

    if _is_postgres():
        with _connect_postgres() as conn:
            conn.execute(
                """
                INSERT INTO data_batches (
                    batch_id, org_id, template, mode, target_tables, period_scope,
                    status, row_counts, file_hash, parent_batch_id, created_by
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    resolved_batch_id,
                    resolved_org_id,
                    template,
                    mode,
                    target_tables_json,
                    period_scope_json,
                    status,
                    row_counts_json,
                    file_hash_value,
                    parent_batch_value,
                    resolved_created_by,
                ),
            )
    else:
        conn = _connect_sqlite()
        try:
            _ensure_sqlite_tables(conn)
            conn.execute(
                """
                INSERT INTO data_batches (
                    batch_id, org_id, template, mode, target_tables, period_scope,
                    status, row_counts, file_hash, parent_batch_id, created_by
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    resolved_batch_id,
                    resolved_org_id,
                    template,
                    mode,
                    target_tables_json,
                    period_scope_json,
                    status,
                    row_counts_json,
                    file_hash_value,
                    parent_batch_value,
                    resolved_created_by,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    return {
        "batch_id": resolved_batch_id,
        "org_id": resolved_org_id,
        "template": template,
        "mode": mode,
        "target_tables": list(target_tables),
        "period_scope": period_scope,
        "status": status,
        "row_counts": row_counts,
        "file_hash": file_hash_value,
        "parent_batch_id": parent_batch_value,
        "created_by": resolved_created_by,
    }


def _decode_json(value: Any) -> Any:
    if value in {None, ""}:
        return None
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(str(value))
    except Exception:
        return value


def _row_to_batch_payload(row: Any) -> dict[str, Any] | None:
    if not row:
        return None
    payload = dict(row) if not isinstance(row, sqlite3.Row) else {key: row[key] for key in row.keys()}
    payload["target_tables"] = _decode_json(payload.get("target_tables")) or []
    payload["period_scope"] = _decode_json(payload.get("period_scope"))
    payload["row_counts"] = _decode_json(payload.get("row_counts"))
    return payload


def _row_to_snapshot_payload(row: Any) -> dict[str, Any] | None:
    if not row:
        return None
    payload = dict(row) if not isinstance(row, sqlite3.Row) else {key: row[key] for key in row.keys()}
    payload["payload"] = _decode_json(payload.get("payload")) or []
    return payload


def write_batch_snapshot(
    batch_id: str,
    org_id: str,
    table_name: str,
    scope_key: str,
    rows: list[dict[str, Any]],
) -> str:
    ensure_data_batch_tables()
    resolved_batch_id = str(batch_id or "").strip()
    resolved_org_id = _resolved_org_id(org_id)
    resolved_table_name = str(table_name or "").strip()
    resolved_scope_key = str(scope_key or "").strip() or None
    if not resolved_batch_id:
        raise ValueError("batch_id is required")
    if not resolved_table_name:
        raise ValueError("table_name is required")
    snapshot_id = generate_snapshot_id()
    payload_json = json.dumps(list(rows or []), ensure_ascii=False)

    if _is_postgres():
        with _connect_postgres() as conn:
            conn.execute(
                """
                INSERT INTO data_batch_snapshots (
                    snapshot_id, batch_id, org_id, table_name, scope_key, payload
                ) VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    snapshot_id,
                    resolved_batch_id,
                    resolved_org_id,
                    resolved_table_name,
                    resolved_scope_key,
                    payload_json,
                ),
            )
    else:
        conn = _connect_sqlite()
        try:
            _ensure_sqlite_tables(conn)
            conn.execute(
                """
                INSERT INTO data_batch_snapshots (
                    snapshot_id, batch_id, org_id, table_name, scope_key, payload
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot_id,
                    resolved_batch_id,
                    resolved_org_id,
                    resolved_table_name,
                    resolved_scope_key,
                    payload_json,
                ),
            )
            conn.commit()
        finally:
            conn.close()
    return snapshot_id


def read_batch_snapshots(batch_id: str) -> list[dict[str, Any]]:
    ensure_data_batch_tables()
    resolved_batch_id = str(batch_id or "").strip()
    if not resolved_batch_id:
        return []

    if _is_postgres():
        with _connect_postgres() as conn:
            rows = conn.execute(
                """
                SELECT snapshot_id, batch_id, org_id, table_name, scope_key, payload, created_at
                FROM data_batch_snapshots
                WHERE batch_id = %s
                ORDER BY created_at ASC, snapshot_id ASC
                """,
                (resolved_batch_id,),
            ).fetchall()
    else:
        conn = _connect_sqlite()
        try:
            _ensure_sqlite_tables(conn)
            rows = conn.execute(
                """
                SELECT snapshot_id, batch_id, org_id, table_name, scope_key, payload, created_at
                FROM data_batch_snapshots
                WHERE batch_id = ?
                ORDER BY created_at ASC, snapshot_id ASC
                """,
                (resolved_batch_id,),
            ).fetchall()
        finally:
            conn.close()
    return [item for item in (_row_to_snapshot_payload(row) for row in rows) if item is not None]


def get_data_batch(batch_id: str, *, org_id: str | None = None) -> dict[str, Any] | None:
    ensure_data_batch_tables()
    resolved_batch_id = str(batch_id or "").strip()
    if not resolved_batch_id:
        return None
    resolved_org_id = _resolved_org_id(org_id)

    if _is_postgres():
        with _connect_postgres() as conn:
            row = conn.execute(
                """
                SELECT batch_id, org_id, template, mode, target_tables, period_scope, status,
                       row_counts, file_hash, parent_batch_id, created_by, created_at, committed_at
                FROM data_batches
                WHERE batch_id = %s AND org_id = %s
                """,
                (resolved_batch_id, resolved_org_id),
            ).fetchone()
    else:
        conn = _connect_sqlite()
        try:
            _ensure_sqlite_tables(conn)
            row = conn.execute(
                """
                SELECT batch_id, org_id, template, mode, target_tables, period_scope, status,
                       row_counts, file_hash, parent_batch_id, created_by, created_at, committed_at
                FROM data_batches
                WHERE batch_id = ? AND org_id = ?
                """,
                (resolved_batch_id, resolved_org_id),
            ).fetchone()
        finally:
            conn.close()
    return _row_to_batch_payload(row)


def update_batch_status(
    batch_id: str,
    *,
    status: str,
    org_id: str | None = None,
    row_counts: dict[str, Any] | None = None,
    committed_at: str | None = None,
) -> dict[str, Any] | None:
    ensure_data_batch_tables()
    resolved_batch_id = str(batch_id or "").strip()
    if not resolved_batch_id:
        return None
    resolved_org_id = _resolved_org_id(org_id)
    row_counts_json = json.dumps(row_counts, ensure_ascii=False) if row_counts is not None else None
    committed_value = str(committed_at or "").strip() or None

    if _is_postgres():
        with _connect_postgres() as conn:
            conn.execute(
                """
                UPDATE data_batches
                SET status = %s,
                    row_counts = COALESCE(%s, row_counts),
                    committed_at = COALESCE(%s, committed_at)
                WHERE batch_id = %s AND org_id = %s
                """,
                (status, row_counts_json, committed_value, resolved_batch_id, resolved_org_id),
            )
    else:
        conn = _connect_sqlite()
        try:
            _ensure_sqlite_tables(conn)
            conn.execute(
                """
                UPDATE data_batches
                SET status = ?,
                    row_counts = COALESCE(?, row_counts),
                    committed_at = COALESCE(?, committed_at)
                WHERE batch_id = ? AND org_id = ?
                """,
                (status, row_counts_json, committed_value, resolved_batch_id, resolved_org_id),
            )
            conn.commit()
        finally:
            conn.close()
    return get_data_batch(resolved_batch_id, org_id=resolved_org_id)


def update_data_batch_status(
    batch_id: str,
    *,
    status: str,
    org_id: str | None = None,
    row_counts: dict[str, Any] | None = None,
    committed_at: str | None = None,
) -> dict[str, Any] | None:
    return update_batch_status(
        batch_id,
        status=status,
        org_id=org_id,
        row_counts=row_counts,
        committed_at=committed_at,
    )


def mark_data_batch_committed(
    batch_id: str,
    *,
    org_id: str | None = None,
    row_counts: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    return update_batch_status(
        batch_id,
        status="committed",
        org_id=org_id,
        row_counts=row_counts,
        committed_at=utcnow_iso(),
    )


def find_committed_batch_by_file_hash(org_id: str, file_hash: str, *, mode: str) -> dict[str, Any] | None:
    ensure_data_batch_tables()
    resolved_org_id = _resolved_org_id(org_id)
    resolved_file_hash = str(file_hash or "").strip()
    resolved_mode = str(mode or "").strip()
    if not resolved_file_hash or not resolved_mode:
        return None

    if _is_postgres():
        with _connect_postgres() as conn:
            row = conn.execute(
                """
                SELECT batch_id, org_id, template, mode, target_tables, period_scope, status,
                       row_counts, file_hash, parent_batch_id, created_by, created_at, committed_at
                FROM data_batches
                WHERE org_id = %s AND file_hash = %s AND mode = %s AND status = 'committed'
                ORDER BY committed_at DESC NULLS LAST, created_at DESC
                LIMIT 1
                """,
                (resolved_org_id, resolved_file_hash, resolved_mode),
            ).fetchone()
    else:
        conn = _connect_sqlite()
        try:
            _ensure_sqlite_tables(conn)
            row = conn.execute(
                """
                SELECT batch_id, org_id, template, mode, target_tables, period_scope, status,
                       row_counts, file_hash, parent_batch_id, created_by, created_at, committed_at
                FROM data_batches
                WHERE org_id = ? AND file_hash = ? AND mode = ? AND status = 'committed'
                ORDER BY COALESCE(committed_at, created_at) DESC, created_at DESC
                LIMIT 1
                """,
                (resolved_org_id, resolved_file_hash, resolved_mode),
            ).fetchone()
        finally:
            conn.close()
    return _row_to_batch_payload(row)


def get_latest_committed_batch(org_id: str) -> dict[str, Any] | None:
    ensure_data_batch_tables()
    resolved_org_id = _resolved_org_id(org_id)
    if _is_postgres():
        with _connect_postgres() as conn:
            row = conn.execute(
                """
                SELECT batch_id, org_id, template, mode, target_tables, period_scope, status,
                       row_counts, file_hash, parent_batch_id, created_by, created_at, committed_at
                FROM data_batches
                WHERE org_id = %s AND status = 'committed'
                ORDER BY committed_at DESC NULLS LAST, created_at DESC
                LIMIT 1
                """,
                (resolved_org_id,),
            ).fetchone()
    else:
        conn = _connect_sqlite()
        try:
            _ensure_sqlite_tables(conn)
            row = conn.execute(
                """
                SELECT batch_id, org_id, template, mode, target_tables, period_scope, status,
                       row_counts, file_hash, parent_batch_id, created_by, created_at, committed_at
                FROM data_batches
                WHERE org_id = ? AND status = 'committed'
                ORDER BY COALESCE(committed_at, created_at) DESC, created_at DESC
                LIMIT 1
                """,
                (resolved_org_id,),
            ).fetchone()
        finally:
            conn.close()
    return _row_to_batch_payload(row)
