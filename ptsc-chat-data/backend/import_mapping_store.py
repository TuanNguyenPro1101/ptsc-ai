"""Tenant-scoped storage for import mapping plans.

Mapping plans are preview-time artifacts used to bridge messy customer files
into ORCA's canonical import schema. They live in the control plane
(main SQLite DB locally, public schema on Postgres in prod) and are keyed by
org_id + plan_id so commit-time checksum validation can reject stale plans.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from config import settings
from request_context import get_current_org_id, get_current_user_id

_PLAN_TTL_HOURS = 24


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().isoformat()


def _default_expiry_iso(hours: int = _PLAN_TTL_HOURS) -> str:
    return (_now() + timedelta(hours=hours)).isoformat()


def _generate_id() -> str:
    return f"imp_{uuid.uuid4().hex[:16]}"


def _resolved_org_id(org_id: str | None = None) -> str:
    resolved = str(org_id or "").strip()
    if resolved:
        return resolved
    resolved = str(get_current_org_id() or "").strip()
    return resolved or "default"


def _resolved_user_id(user_id: str | None = None) -> str:
    resolved = str(user_id or "").strip()
    if resolved:
        return resolved
    return str(get_current_user_id("system") or "system")


def _connect_sqlite() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _is_postgres() -> bool:
    return str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres"


def _pg_tables_sql() -> str:
    return """
CREATE TABLE IF NOT EXISTS public.import_mapping_plans (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    template_slug TEXT NOT NULL,
    source_signature TEXT NOT NULL DEFAULT '',
    file_hashes_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    plan_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'draft',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    applied_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_import_mapping_plans_org ON public.import_mapping_plans(org_id);
CREATE INDEX IF NOT EXISTS idx_import_mapping_plans_org_status ON public.import_mapping_plans(org_id, status);
CREATE INDEX IF NOT EXISTS idx_import_mapping_plans_org_template ON public.import_mapping_plans(org_id, template_slug);
ALTER TABLE public.import_mapping_plans ADD COLUMN IF NOT EXISTS source_signature TEXT NOT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS idx_import_mapping_plans_org_template_signature ON public.import_mapping_plans(org_id, template_slug, source_signature);
"""


_pg_tables_ensured = False


def _ensure_sqlite_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS import_mapping_plans (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            template_slug TEXT NOT NULL,
            source_signature TEXT NOT NULL DEFAULT '',
            file_hashes_json TEXT NOT NULL DEFAULT '[]',
            plan_json TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'draft',
            created_by TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            expires_at TEXT NOT NULL,
            applied_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_import_mapping_plans_org ON import_mapping_plans(org_id);
        CREATE INDEX IF NOT EXISTS idx_import_mapping_plans_org_status ON import_mapping_plans(org_id, status);
        CREATE INDEX IF NOT EXISTS idx_import_mapping_plans_org_template ON import_mapping_plans(org_id, template_slug);
        CREATE INDEX IF NOT EXISTS idx_import_mapping_plans_org_template_signature
            ON import_mapping_plans(org_id, template_slug, source_signature);
        """
    )


def _ensure_postgres_tables(database_url: str) -> None:
    global _pg_tables_ensured
    if _pg_tables_ensured:
        return
    from postgres_pool import acquire_public

    with acquire_public(database_url) as conn:
        conn.execute(_pg_tables_sql())
    _pg_tables_ensured = True


def _connect_postgres():
    from postgres_pool import acquire_public

    database_url = str(settings.DATABASE_URL or "").strip()
    if not database_url:
        raise RuntimeError("Import mapping store requires DATABASE_URL for Postgres mode")
    _ensure_postgres_tables(database_url)
    return acquire_public(database_url)


def create_mapping_plan(
    *,
    template_slug: str,
    source_signature: str,
    file_hashes: list[dict[str, Any]],
    plan_json: dict[str, Any],
    org_id: str | None = None,
    created_by: str | None = None,
    status: str = "draft",
    expires_at: str | None = None,
) -> dict[str, Any]:
    resolved_org_id = _resolved_org_id(org_id)
    resolved_created_by = _resolved_user_id(created_by)
    plan_id = _generate_id()
    now = _now_iso()
    expiry = str(expires_at or _default_expiry_iso()).strip()

    if _is_postgres():
        with _connect_postgres() as conn:
            conn.execute(
                """
                INSERT INTO public.import_mapping_plans (
                    id, org_id, template_slug, source_signature, file_hashes_json, plan_json,
                    status, created_by, created_at, expires_at
                ) VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s::timestamptz, %s::timestamptz)
                """,
                (
                    plan_id,
                    resolved_org_id,
                    template_slug,
                    str(source_signature or "").strip(),
                    json.dumps(file_hashes, ensure_ascii=False),
                    json.dumps(plan_json, ensure_ascii=False),
                    status,
                    resolved_created_by,
                    now,
                    expiry,
                ),
            )
    else:
        conn = _connect_sqlite()
        try:
            _ensure_sqlite_tables(conn)
            conn.execute(
                """
                INSERT INTO import_mapping_plans (
                    id, org_id, template_slug, source_signature, file_hashes_json, plan_json,
                    status, created_by, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    plan_id,
                    resolved_org_id,
                    template_slug,
                    str(source_signature or "").strip(),
                    json.dumps(file_hashes, ensure_ascii=False),
                    json.dumps(plan_json, ensure_ascii=False),
                    status,
                    resolved_created_by,
                    now,
                    expiry,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    return {
        "id": plan_id,
        "org_id": resolved_org_id,
        "template_slug": template_slug,
        "source_signature": str(source_signature or "").strip(),
        "file_hashes": file_hashes,
        "plan_json": plan_json,
        "status": status,
        "created_by": resolved_created_by,
        "created_at": now,
        "expires_at": expiry,
    }


def get_mapping_plan(plan_id: str, *, org_id: str | None = None) -> dict[str, Any] | None:
    resolved_org_id = _resolved_org_id(org_id)

    if _is_postgres():
        with _connect_postgres() as conn:
            row = conn.execute(
                "SELECT * FROM public.import_mapping_plans WHERE id = %s AND org_id = %s",
                (plan_id, resolved_org_id),
            ).fetchone()
    else:
        conn = _connect_sqlite()
        try:
            _ensure_sqlite_tables(conn)
            row = conn.execute(
                "SELECT * FROM import_mapping_plans WHERE id = ? AND org_id = ?",
                (plan_id, resolved_org_id),
            ).fetchone()
        finally:
            conn.close()

    if not row:
        return None

    file_hashes_raw = row["file_hashes_json"] if not isinstance(row, dict) else row.get("file_hashes_json")
    plan_raw = row["plan_json"] if not isinstance(row, dict) else row.get("plan_json")
    file_hashes = file_hashes_raw if isinstance(file_hashes_raw, list) else json.loads(file_hashes_raw or "[]")
    plan_json = plan_raw if isinstance(plan_raw, dict) else json.loads(plan_raw or "{}")
    created_at = row["created_at"] if not isinstance(row, dict) else row.get("created_at")
    expires_at = row["expires_at"] if not isinstance(row, dict) else row.get("expires_at")
    applied_at = row["applied_at"] if not isinstance(row, dict) else row.get("applied_at")

    return {
        "id": row["id"],
        "org_id": row["org_id"],
        "template_slug": row["template_slug"],
        "source_signature": str(row["source_signature"] if not isinstance(row, dict) else row.get("source_signature", "")),
        "file_hashes": file_hashes,
        "plan_json": plan_json,
        "status": row["status"],
        "created_by": row["created_by"],
        "created_at": str(created_at),
        "expires_at": str(expires_at),
        "applied_at": str(applied_at) if applied_at else None,
    }


def update_mapping_plan(
    plan_id: str,
    *,
    org_id: str | None = None,
    status: str | None = None,
    source_signature: str | None = None,
    plan_json: dict[str, Any] | None = None,
    file_hashes: list[dict[str, Any]] | None = None,
    applied: bool = False,
) -> dict[str, Any] | None:
    current = get_mapping_plan(plan_id, org_id=org_id)
    if not current:
        return None

    next_status = str(status or current["status"]).strip() or current["status"]
    next_signature = str(source_signature if source_signature is not None else current.get("source_signature") or "").strip()
    next_plan = plan_json if plan_json is not None else current["plan_json"]
    next_hashes = file_hashes if file_hashes is not None else current["file_hashes"]
    applied_at = _now_iso() if applied else current.get("applied_at")

    resolved_org_id = _resolved_org_id(org_id)
    if _is_postgres():
        with _connect_postgres() as conn:
            conn.execute(
                """
                UPDATE public.import_mapping_plans
                SET status = %s,
                    source_signature = %s,
                    plan_json = %s::jsonb,
                    file_hashes_json = %s::jsonb,
                    applied_at = %s::timestamptz
                WHERE id = %s AND org_id = %s
                """,
                (
                    next_status,
                    next_signature,
                    json.dumps(next_plan, ensure_ascii=False),
                    json.dumps(next_hashes, ensure_ascii=False),
                    applied_at,
                    plan_id,
                    resolved_org_id,
                ),
            )
    else:
        conn = _connect_sqlite()
        try:
            _ensure_sqlite_tables(conn)
            conn.execute(
                """
                UPDATE import_mapping_plans
                SET status = ?, source_signature = ?, plan_json = ?, file_hashes_json = ?, applied_at = ?
                WHERE id = ? AND org_id = ?
                """,
                (
                    next_status,
                    next_signature,
                    json.dumps(next_plan, ensure_ascii=False),
                    json.dumps(next_hashes, ensure_ascii=False),
                    applied_at,
                    plan_id,
                    resolved_org_id,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    return get_mapping_plan(plan_id, org_id=resolved_org_id)


def find_reusable_mapping_plan(
    *,
    template_slug: str,
    source_signature: str,
    org_id: str | None = None,
) -> dict[str, Any] | None:
    resolved_org_id = _resolved_org_id(org_id)
    resolved_signature = str(source_signature or "").strip()
    if not resolved_signature:
        return None

    if _is_postgres():
        with _connect_postgres() as conn:
            row = conn.execute(
                """
                SELECT * FROM public.import_mapping_plans
                WHERE org_id = %s
                  AND template_slug = %s
                  AND source_signature = %s
                  AND status IN ('draft', 'applied')
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (resolved_org_id, template_slug, resolved_signature),
            ).fetchone()
    else:
        conn = _connect_sqlite()
        try:
            _ensure_sqlite_tables(conn)
            row = conn.execute(
                """
                SELECT * FROM import_mapping_plans
                WHERE org_id = ?
                  AND template_slug = ?
                  AND source_signature = ?
                  AND status IN ('draft', 'applied')
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (resolved_org_id, template_slug, resolved_signature),
            ).fetchone()
        finally:
            conn.close()

    if not row:
        return None

    plan = get_mapping_plan(str(row["id"]), org_id=resolved_org_id)
    if not plan or is_mapping_plan_expired(plan):
        return None
    return plan


def is_mapping_plan_expired(plan: dict[str, Any] | None) -> bool:
    if not plan:
        return True
    expires_at = str(plan.get("expires_at") or "").strip()
    if not expires_at:
        return True
    try:
        return datetime.fromisoformat(expires_at.replace("Z", "+00:00")) <= _now()
    except ValueError:
        return True
