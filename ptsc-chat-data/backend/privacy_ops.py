from __future__ import annotations

import sqlite3
from typing import Any

from config import settings
from pii import detect, mask
from request_context import get_current_org_id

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

    return acquire(settings.DATABASE_URL, org_id=org_id)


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
    from tenant_provisioner import drop_tenant

    deleted_counts: dict[str, int] = {}
    with _postgres_connect() as conn:
        for table_name in _SCOPED_PUBLIC_TABLES:
            cursor = conn.execute(
                f"DELETE FROM public.{table_name} WHERE tenant_id = %s",
                (org_id,),
            )
            deleted_counts[table_name] = int(cursor.rowcount or 0)
        cursor = conn.execute("DELETE FROM public.org_members WHERE org_id = %s", (org_id,))
        deleted_counts["org_members"] = int(cursor.rowcount or 0)
    drop_tenant(org_id)
    deleted_counts["tenant_schema"] = 1
    return {
        "org_id": org_id,
        "data_connector": "postgres",
        "deleted": True,
        "deleted_counts": deleted_counts,
        "notes": [
            "Tenant schema was dropped.",
            "Tenant-scoped public support tables were deleted.",
        ],
    }
