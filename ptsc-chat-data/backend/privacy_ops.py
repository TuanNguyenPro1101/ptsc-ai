from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from config import settings
from pii import detect, mask
from request_context import get_current_org_id

_MIN_RETENTION_DAYS = 90

_SCOPED_PUBLIC_TABLES = (
    "audit_log",
    "feedback",
    "few_shot_examples",
    "semantic_sql_cache",
    "documents",
    "document_chunks",
)


def pii_mask_payload(text: str, *, placeholder: str | None = None) -> dict[str, Any]:
    spans = detect(text)
    return {
        "original_text": text,
        "masked_text": mask(text, placeholder=placeholder),
        "has_pii": bool(spans),
        "spans": [
            {"start": span.start, "end": span.end, "pii_type": span.pii_type}
            for span in spans
        ],
    }


def _sqlite_connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _postgres_connect(org_id: str | None = None):
    from postgres_pool import acquire

    return acquire(settings.DATABASE_URL, org_id=org_id, include_public=org_id is None)


def _sqlite_table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None


def export_org_bundle(*, org_id: str | None = None, mask_pii: bool = False) -> dict[str, Any]:
    resolved_org_id = str(org_id or get_current_org_id() or "").strip() or "default"
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        return _export_postgres_bundle(resolved_org_id, mask_pii=mask_pii)
    return _export_sqlite_bundle(resolved_org_id, mask_pii=mask_pii)


def _mask_value(value: Any) -> Any:
    if isinstance(value, str):
        return mask(value)
    if isinstance(value, list):
        return [_mask_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _mask_value(item) for key, item in value.items()}
    return value


def _maybe_mask_rows(rows: list[dict[str, Any]], *, mask_pii: bool) -> list[dict[str, Any]]:
    if not mask_pii:
        return rows
    return [_mask_value(row) for row in rows]


def _export_sqlite_bundle(org_id: str, *, mask_pii: bool) -> dict[str, Any]:
    conn = _sqlite_connect()
    try:
        export: dict[str, Any] = {
            "org_id": org_id,
            "data_connector": "sqlite",
            "scope_model": "shared_demo_db",
            "mask_pii": mask_pii,
            "org": None,
            "members": [],
            "scoped_tables": {},
            "notes": [
                "SQLite mode does not isolate analytics fact/dimension tables per tenant.",
                "Export includes org-scoped control-plane and support tables only.",
            ],
        }

        if _sqlite_table_exists(conn, "orgs"):
            row = conn.execute("SELECT * FROM orgs WHERE org_id = ?", (org_id,)).fetchone()
            export["org"] = dict(row) if row else None
        if _sqlite_table_exists(conn, "org_members"):
            rows = conn.execute("SELECT * FROM org_members WHERE org_id = ? ORDER BY joined_at ASC", (org_id,)).fetchall()
            export["members"] = _maybe_mask_rows([dict(row) for row in rows], mask_pii=mask_pii)

        for table_name in _SCOPED_PUBLIC_TABLES:
            if not _sqlite_table_exists(conn, table_name):
                continue
            columns = {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}
            if "tenant_id" not in columns:
                continue
            rows = conn.execute(
                f"SELECT * FROM {table_name} WHERE tenant_id = ? ORDER BY rowid ASC LIMIT 5000",
                (org_id,),
            ).fetchall()
            export["scoped_tables"][table_name] = _maybe_mask_rows([dict(row) for row in rows], mask_pii=mask_pii)
        return export
    finally:
        conn.close()


def _export_postgres_bundle(org_id: str, *, mask_pii: bool) -> dict[str, Any]:
    export: dict[str, Any] = {
        "org_id": org_id,
        "data_connector": "postgres",
        "scope_model": "tenant_schema_plus_public_scoped_tables",
        "mask_pii": mask_pii,
        "org": None,
        "members": [],
        "tenant_schema_tables": {},
        "scoped_public_tables": {},
    }
    with _postgres_connect() as conn:
        org_row = conn.execute(
            "SELECT * FROM public.orgs WHERE org_id = %s",
            (org_id,),
        ).fetchone()
        if org_row:
            export["org"] = _mask_value(dict(org_row)) if mask_pii else dict(org_row)
        member_rows = conn.execute(
            "SELECT * FROM public.org_members WHERE org_id = %s ORDER BY joined_at ASC",
            (org_id,),
        ).fetchall()
        export["members"] = _maybe_mask_rows([dict(row) for row in member_rows], mask_pii=mask_pii)

    with _postgres_connect(org_id=org_id) as tenant_conn:
        table_rows = tenant_conn.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = current_schema()
              AND table_type = 'BASE TABLE'
            ORDER BY table_name
            """
        ).fetchall()
        for row in table_rows:
            table_name = str(row["table_name"])
            rows = tenant_conn.execute(f"SELECT * FROM {table_name} LIMIT 5000").fetchall()
            export["tenant_schema_tables"][table_name] = _maybe_mask_rows([dict(item) for item in rows], mask_pii=mask_pii)

    with _postgres_connect() as conn:
        for table_name in _SCOPED_PUBLIC_TABLES:
            rows = conn.execute(
                f"SELECT * FROM public.{table_name} WHERE tenant_id = %s ORDER BY created_at NULLS LAST LIMIT 5000",
                (org_id,),
            ).fetchall()
            export["scoped_public_tables"][table_name] = _maybe_mask_rows([dict(row) for row in rows], mask_pii=mask_pii)
    return export


def prune_audit_log(*, org_id: str | None = None, dry_run: bool = False) -> dict[str, Any]:
    """C7.6 — Delete audit_log rows older than the org's retention window.

    Retention floor is _MIN_RETENTION_DAYS (90). Admin can extend (never shorten)
    via org.audit_retention_days. GCS archiving is a future Phase 3 addition.
    """
    resolved_org_id = str(org_id or get_current_org_id() or "").strip() or "default"
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        return _prune_audit_log_postgres(resolved_org_id, dry_run=dry_run)
    return _prune_audit_log_sqlite(resolved_org_id, dry_run=dry_run)


def _get_retention_days(conn: Any, org_id: str, *, is_sqlite: bool) -> int:
    try:
        if is_sqlite:
            row = conn.execute("SELECT audit_retention_days FROM orgs WHERE org_id = ?", (org_id,)).fetchone()
        else:
            row = conn.execute("SELECT audit_retention_days FROM orgs WHERE org_id = %s", (org_id,)).fetchone()
        days = int((row["audit_retention_days"] or _MIN_RETENTION_DAYS) if row else _MIN_RETENTION_DAYS)
    except Exception:
        days = _MIN_RETENTION_DAYS
    return max(days, _MIN_RETENTION_DAYS)


def _prune_audit_log_sqlite(org_id: str, *, dry_run: bool) -> dict[str, Any]:
    conn = _sqlite_connect()
    try:
        retention_days = _get_retention_days(conn, org_id, is_sqlite=True)
        cutoff = (datetime.now(timezone.utc) - timedelta(days=retention_days)).strftime("%Y-%m-%d %H:%M:%S")
        if not _sqlite_table_exists(conn, "audit_log"):
            return {"org_id": org_id, "deleted": 0, "dry_run": dry_run, "cutoff_date": cutoff, "retention_days": retention_days}
        count_row = conn.execute(
            "SELECT COUNT(*) AS n FROM audit_log WHERE tenant_id = ? AND created_at < ?", (org_id, cutoff)
        ).fetchone()
        count = int(count_row["n"] or 0) if count_row else 0
        if not dry_run and count > 0:
            conn.execute("DELETE FROM audit_log WHERE tenant_id = ? AND created_at < ?", (org_id, cutoff))
            conn.commit()
        return {"org_id": org_id, "deleted": count, "dry_run": dry_run, "cutoff_date": cutoff, "retention_days": retention_days}
    finally:
        conn.close()


def _prune_audit_log_postgres(org_id: str, *, dry_run: bool) -> dict[str, Any]:
    retention_days = _MIN_RETENTION_DAYS
    with _postgres_connect() as conn:
        retention_days = _get_retention_days(conn, org_id, is_sqlite=False)
        cutoff = (datetime.now(timezone.utc) - timedelta(days=retention_days)).isoformat()
        count_row = conn.execute(
            "SELECT COUNT(*) AS n FROM public.audit_log WHERE tenant_id = %s AND created_at < %s", (org_id, cutoff)
        ).fetchone()
        count = int(count_row["n"] or 0) if count_row else 0
        if not dry_run and count > 0:
            conn.execute(
                "DELETE FROM public.audit_log WHERE tenant_id = %s AND created_at < %s", (org_id, cutoff)
            )
    return {"org_id": org_id, "deleted": count, "dry_run": dry_run, "cutoff_date": cutoff, "retention_days": retention_days}


def delete_org_bundle(*, org_id: str | None = None) -> dict[str, Any]:
    resolved_org_id = str(org_id or get_current_org_id() or "").strip() or "default"
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        return _delete_postgres_bundle(resolved_org_id)
    return _delete_sqlite_bundle(resolved_org_id)


def _delete_sqlite_bundle(org_id: str) -> dict[str, Any]:
    conn = _sqlite_connect()
    deleted_counts: dict[str, int] = {}
    try:
        for table_name in _SCOPED_PUBLIC_TABLES:
            if not _sqlite_table_exists(conn, table_name):
                continue
            columns = {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}
            if "tenant_id" not in columns:
                continue
            cursor = conn.execute(f"DELETE FROM {table_name} WHERE tenant_id = ?", (org_id,))
            deleted_counts[table_name] = int(cursor.rowcount or 0)
        if _sqlite_table_exists(conn, "org_members"):
            cursor = conn.execute("DELETE FROM org_members WHERE org_id = ?", (org_id,))
            deleted_counts["org_members"] = int(cursor.rowcount or 0)
        if _sqlite_table_exists(conn, "orgs"):
            cursor = conn.execute("DELETE FROM orgs WHERE org_id = ?", (org_id,))
            deleted_counts["orgs"] = int(cursor.rowcount or 0)
        conn.commit()
    finally:
        conn.close()
    return {
        "org_id": org_id,
        "data_connector": "sqlite",
        "deleted": True,
        "deleted_counts": deleted_counts,
        "notes": [
            "SQLite mode cannot safely delete shared analytics fact/dimension rows per tenant.",
            "Only org-scoped control-plane and support tables were removed.",
        ],
    }


def _delete_postgres_bundle(org_id: str) -> dict[str, Any]:
    # SEC-12.1 / P4: soft-delete — set deleted_at instead of hard-deleting immediately.
    # Cron job (cron_cleanup.py) hard-deletes orgs where deleted_at < NOW() - 30 days.
    from datetime import datetime, timezone
    now_iso = datetime.now(timezone.utc).isoformat()
    with _postgres_connect() as conn:
        cursor = conn.execute(
            "UPDATE public.orgs SET deleted_at = %s WHERE org_id = %s AND deleted_at IS NULL",
            (now_iso, org_id),
        )
        updated = int(cursor.rowcount or 0)
    try:
        from org_store import org_cache_invalidate
        org_cache_invalidate(org_id)
    except Exception:
        pass
    return {
        "org_id": org_id,
        "data_connector": "postgres",
        "deleted": True,
        "soft_deleted": True,
        "grace_period_days": 30,
        "deleted_counts": {"orgs": updated},
        "notes": [
            "Org soft-deleted (deleted_at set). Data will be permanently removed after 30 days.",
            "To cancel deletion within the grace period, set deleted_at = NULL.",
        ],
    }
