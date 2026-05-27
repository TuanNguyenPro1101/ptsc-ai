"""Organization Memory store — tenant-scoped semantic knowledge.

Stores glossary terms, entity aliases, and metric definitions that tenant
admins curate. Only 'approved' entries are injected into runtime (planner,
MDM, insight prompts). Mirrors document_store.py tenant-scoping pattern.

Categories:
- glossary: term → definition (injected into insight narrative context)
- entity_alias: alias term → canonical entity value (feeds mdm.ENTITY_ALIASES)
- metric_definition: term → canonical KPI key (prioritized in planner_intent.detect_kpis)
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

from config import settings
from request_context import get_current_org_id, get_current_user_id

logger = logging.getLogger(__name__)


def _current_tenant_id(tenant_id: str | None = None) -> str:
    resolved = str(tenant_id or "").strip()
    if resolved:
        return resolved
    resolved = str(get_current_org_id() or "").strip()
    return resolved or "default"


def _generate_id() -> str:
    return f"mem_{uuid.uuid4().hex[:16]}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# SQLite backend
# ---------------------------------------------------------------------------

def _connect_sqlite() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_org_memory_table_sqlite(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS org_memory (
            id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            category TEXT NOT NULL,
            key TEXT NOT NULL,
            value TEXT NOT NULL DEFAULT '',
            aliases_json TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'proposed',
            confidence REAL,
            source TEXT NOT NULL DEFAULT '',
            created_by TEXT NOT NULL DEFAULT '',
            approved_by TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_org_memory_tenant ON org_memory(tenant_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_org_memory_tenant_cat ON org_memory(tenant_id, category)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_org_memory_tenant_status ON org_memory(tenant_id, status)")


# ---------------------------------------------------------------------------
# Postgres backend
# ---------------------------------------------------------------------------

# Postgres DDL (mirrors infra/postgres/init/015_org_memory.sql). The init script
# only runs on a FRESH Postgres; existing prod tenants (Supabase) need the table
# ensured at runtime — same proven pattern document_store.py uses for `documents`.
_PG_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS org_memory (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('glossary', 'entity_alias', 'metric_definition')),
    key TEXT NOT NULL,
    value TEXT NOT NULL DEFAULT '',
    aliases_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed', 'approved', 'deprecated')),
    confidence REAL,
    source TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    approved_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_org_memory_tenant ON org_memory(tenant_id);
CREATE INDEX IF NOT EXISTS idx_org_memory_tenant_cat ON org_memory(tenant_id, category);
CREATE INDEX IF NOT EXISTS idx_org_memory_tenant_status ON org_memory(tenant_id, status);
"""

_pg_tables_ensured = False


def _ensure_pg_tables(database_url: str) -> None:
    """Create org_memory table on Postgres if missing (idempotent, once/process)."""
    global _pg_tables_ensured
    if _pg_tables_ensured:
        return
    from postgres_pool import acquire
    with acquire(database_url) as conn:
        conn.execute(_PG_TABLES_SQL)
    _pg_tables_ensured = True


def _connect_postgres():
    from postgres_pool import acquire
    database_url = str(settings.DATABASE_URL or "").strip()
    if not database_url:
        raise RuntimeError("Org Memory store requires DATABASE_URL for Postgres mode")
    _ensure_pg_tables(database_url)
    return acquire(database_url)


def _is_postgres() -> bool:
    return str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres"


# ---------------------------------------------------------------------------
# Per-tenant approved cache (invalidated on approve/deprecate)
# ---------------------------------------------------------------------------

_approved_cache: dict[str, list[dict[str, Any]]] = {}


def _invalidate_cache(tenant_id: str) -> None:
    _approved_cache.pop(tenant_id, None)


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------

def create_entry(
    *,
    category: str,
    key: str,
    value: str = "",
    aliases: list[str] | None = None,
    source: str = "",
    confidence: float | None = None,
    tenant_id: str | None = None,
    created_by: str | None = None,
    status: str = "proposed",
) -> dict[str, Any]:
    """Create a new org memory entry (default status: proposed)."""
    resolved_tenant = _current_tenant_id(tenant_id)
    resolved_creator = created_by or get_current_user_id("system")
    entry_id = _generate_id()
    now = _now_iso()
    aliases_json = json.dumps(aliases or [], ensure_ascii=False)

    if _is_postgres():
        with _connect_postgres() as conn:
            conn.execute(
                """INSERT INTO org_memory (id, tenant_id, category, key, value, aliases_json, status, confidence, source, created_by, approved_by, created_at)
                   VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, '', %s::timestamptz)""",
                (entry_id, resolved_tenant, category, key, value, aliases_json, status, confidence, source, resolved_creator, now),
            )
    else:
        conn = _connect_sqlite()
        try:
            _ensure_org_memory_table_sqlite(conn)
            conn.execute(
                """INSERT INTO org_memory (id, tenant_id, category, key, value, aliases_json, status, confidence, source, created_by, approved_by, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?)""",
                (entry_id, resolved_tenant, category, key, value, aliases_json, status, confidence, source, resolved_creator, now),
            )
            conn.commit()
        finally:
            conn.close()

    _invalidate_cache(resolved_tenant)
    return {
        "id": entry_id, "tenant_id": resolved_tenant, "category": category,
        "key": key, "value": value, "aliases": aliases or [],
        "status": status, "confidence": confidence, "source": source,
        "created_by": resolved_creator, "created_at": now,
    }


def get_entry(entry_id: str, *, tenant_id: str | None = None) -> dict[str, Any] | None:
    """Get a single org memory entry."""
    resolved_tenant = _current_tenant_id(tenant_id)

    if _is_postgres():
        with _connect_postgres() as conn:
            row = conn.execute(
                "SELECT * FROM org_memory WHERE id = %s AND tenant_id = %s",
                (entry_id, resolved_tenant),
            ).fetchone()
    else:
        conn = _connect_sqlite()
        try:
            _ensure_org_memory_table_sqlite(conn)
            row = conn.execute(
                "SELECT * FROM org_memory WHERE id = ? AND tenant_id = ?",
                (entry_id, resolved_tenant),
            ).fetchone()
        finally:
            conn.close()

    if not row:
        return None
    return _row_to_dict(row)


def list_entries(*, category: str | None = None, status: str | None = None, tenant_id: str | None = None) -> list[dict[str, Any]]:
    """List org memory entries, optionally filtered by category/status."""
    resolved_tenant = _current_tenant_id(tenant_id)

    params: list[Any] = [resolved_tenant]
    conditions = ["tenant_id = ?"] if not _is_postgres() else ["tenant_id = %s"]

    if category:
        conditions.append("category = ?" if not _is_postgres() else "category = %s")
        params.append(category)
    if status:
        conditions.append("status = ?" if not _is_postgres() else "status = %s")
        params.append(status)

    where = " AND ".join(conditions)
    sql = f"SELECT * FROM org_memory WHERE {where} ORDER BY created_at DESC"

    if _is_postgres():
        with _connect_postgres() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
    else:
        conn = _connect_sqlite()
        try:
            _ensure_org_memory_table_sqlite(conn)
            rows = conn.execute(sql, tuple(params)).fetchall()
        finally:
            conn.close()

    return [_row_to_dict(r) for r in rows]


def approve_entry(entry_id: str, *, tenant_id: str | None = None, approved_by: str | None = None) -> bool:
    """Approve a proposed entry. Returns True if found and approved."""
    resolved_tenant = _current_tenant_id(tenant_id)
    approver = approved_by or get_current_user_id("admin")

    if _is_postgres():
        with _connect_postgres() as conn:
            cur = conn.execute(
                "UPDATE org_memory SET status = 'approved', approved_by = %s WHERE id = %s AND tenant_id = %s",
                (approver, entry_id, resolved_tenant),
            )
            success = cur.rowcount > 0
    else:
        conn = _connect_sqlite()
        try:
            _ensure_org_memory_table_sqlite(conn)
            cur = conn.execute(
                "UPDATE org_memory SET status = 'approved', approved_by = ? WHERE id = ? AND tenant_id = ?",
                (approver, entry_id, resolved_tenant),
            )
            conn.commit()
            success = cur.rowcount > 0
        finally:
            conn.close()

    if success:
        _invalidate_cache(resolved_tenant)
        # Bump org cache version so planner picks up the new knowledge
        try:
            from cache import bump_org_cache_version
            bump_org_cache_version(resolved_tenant)
        except Exception:
            pass
        # Proof instrumentation
        try:
            from proof_counters import org_memory_approved
            org_memory_approved()
        except Exception:
            pass
    return success


def deprecate_entry(entry_id: str, *, tenant_id: str | None = None) -> bool:
    """Deprecate an entry. Returns True if found."""
    resolved_tenant = _current_tenant_id(tenant_id)

    if _is_postgres():
        with _connect_postgres() as conn:
            cur = conn.execute(
                "UPDATE org_memory SET status = 'deprecated' WHERE id = %s AND tenant_id = %s",
                (entry_id, resolved_tenant),
            )
            success = cur.rowcount > 0
    else:
        conn = _connect_sqlite()
        try:
            _ensure_org_memory_table_sqlite(conn)
            cur = conn.execute(
                "UPDATE org_memory SET status = 'deprecated' WHERE id = ? AND tenant_id = ?",
                (entry_id, resolved_tenant),
            )
            conn.commit()
            success = cur.rowcount > 0
        finally:
            conn.close()

    if success:
        _invalidate_cache(resolved_tenant)
    return success


def get_approved(tenant_id: str | None = None, category: str | None = None) -> list[dict[str, Any]]:
    """Get all approved entries for a tenant (cached). Used by runtime injection."""
    resolved_tenant = _current_tenant_id(tenant_id)

    if resolved_tenant in _approved_cache:
        entries = _approved_cache[resolved_tenant]
        if category:
            return [e for e in entries if e["category"] == category]
        return entries

    # Fetch from DB. FAIL-OPEN: this runs on the planner hot path (detect_kpis),
    # so a slow/unreachable control-plane DB must NOT break or error the query
    # pipeline — degrade gracefully to "no org memory". Do not cache failures so
    # it retries once the store is healthy again.
    try:
        entries = list_entries(status="approved", tenant_id=resolved_tenant)
    except Exception:
        logger.warning("org_memory get_approved failed; degrading to empty", exc_info=True)
        return []
    _approved_cache[resolved_tenant] = entries

    if category:
        return [e for e in entries if e["category"] == category]
    return entries


def suggest_from_feedback(*, term: str, tenant_id: str | None = None, source: str = "feedback_dislike") -> dict[str, Any]:
    """Create a 'proposed' org_memory entry from feedback (flywheel).

    Called when a dislike feedback identifies an unrecognized term.
    """
    return create_entry(
        category="glossary",
        key=term,
        value="",
        source=source,
        tenant_id=tenant_id,
        created_by="system:feedback_flywheel",
        status="proposed",
    )


def _row_to_dict(row) -> dict[str, Any]:
    """Convert a DB row to a dictionary."""
    if isinstance(row, dict):
        d = dict(row)
    else:
        d = dict(row)

    # Parse aliases_json
    aliases_raw = d.get("aliases_json", "[]")
    if isinstance(aliases_raw, str):
        try:
            aliases = json.loads(aliases_raw)
        except (json.JSONDecodeError, TypeError):
            aliases = []
    elif isinstance(aliases_raw, list):
        aliases = aliases_raw
    else:
        aliases = []

    return {
        "id": d["id"],
        "tenant_id": d["tenant_id"],
        "category": d["category"],
        "key": d["key"],
        "value": d["value"],
        "aliases": aliases,
        "status": d["status"],
        "confidence": d.get("confidence"),
        "source": d.get("source", ""),
        "created_by": d.get("created_by", ""),
        "approved_by": d.get("approved_by", ""),
        "created_at": str(d.get("created_at", "")),
    }
