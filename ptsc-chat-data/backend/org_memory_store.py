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
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from config import settings
from request_context import get_current_org_id, get_current_user_id

logger = logging.getLogger(__name__)

_TEMPLATE_SEED_ACTOR = "system:template_seed"
_MECHANICAL_TEMPLATE_SEED_VERSION = "mechanical_manufacturing:v1"
_TEMPLATE_SEED_DEFINITIONS: dict[str, dict[str, Any]] = {
    "mechanical_manufacturing": {
        "seed_version": _MECHANICAL_TEMPLATE_SEED_VERSION,
        "entries": (
            {
                "category": "glossary",
                "key": "phế phẩm",
                "value": "Sản lượng hỏng hoặc phải loại bỏ trong ca; thường đối chiếu với defect_qty và defect_rate.",
                "aliases": ["hang loi", "hàng lỗi", "hàng hỏng", "phe pham"],
            },
            {
                "category": "glossary",
                "key": "dừng máy",
                "value": "Tổng thời gian máy không thể chạy do sự cố hoặc changeover; dùng để đọc downtime và MTTR.",
                "aliases": ["su co", "sự cố", "ngừng máy", "downtime"],
            },
            {
                "category": "glossary",
                "key": "ca / kíp",
                "value": "Ca sản xuất dùng để so sánh day, night, overtime và phát hiện bottleneck theo ca.",
                "aliases": ["ca", "kip", "kíp", "ca sản xuất"],
            },
            {
                "category": "glossary",
                "key": "chuyền / dây chuyền",
                "value": "Nhóm máy hoặc công đoạn vận hành cùng luồng sản xuất; tương ứng production_line.",
                "aliases": ["chuyen", "chuyền", "day chuyen", "dây chuyền"],
            },
            {
                "category": "glossary",
                "key": "OEE",
                "value": "Hiệu suất thiết bị tổng thể, kết hợp availability, performance và quality để đánh giá mức chạy hiệu quả.",
                "aliases": ["hieu suat thiet bi", "hiệu suất thiết bị"],
            },
            {
                "category": "glossary",
                "key": "đúng hẹn",
                "value": "Khả năng giao hàng đúng hoặc sớm hơn ngày hứa; thường đọc qua OTD và tỷ lệ đơn trễ.",
                "aliases": ["dung hen", "đúng hạn", "otd", "giao đúng hẹn"],
            },
            {
                "category": "glossary",
                "key": "tồn kho",
                "value": "Lượng thành phẩm, WIP hoặc nguyên vật liệu đang giữ trong hệ thống; cần đọc cùng inventory_days và WIP value.",
                "aliases": ["ton", "tồn", "stock", "inventory"],
            },
            {
                "category": "metric_definition",
                "key": "đúng hẹn",
                "value": "otd_pct",
                "aliases": ["dung han", "đúng hạn", "otd", "giao đúng hẹn"],
            },
            {
                "category": "metric_definition",
                "key": "phế phẩm",
                "value": "defect_rate",
                "aliases": ["hang loi", "hàng lỗi", "hàng hỏng", "tỷ lệ lỗi"],
            },
            {
                "category": "metric_definition",
                "key": "dừng máy",
                "value": "downtime_hours_by_reason",
                "aliases": ["su co", "sự cố", "ngừng máy", "downtime"],
            },
            {
                "category": "metric_definition",
                "key": "hiệu suất thiết bị",
                "value": "oee",
                "aliases": ["oee"],
            },
            {
                "category": "metric_definition",
                "key": "độ tin cậy máy",
                "value": "mtbf_hours",
                "aliases": ["mtbf", "thời gian giữa hỏng hóc"],
            },
            {
                "category": "metric_definition",
                "key": "thời gian sửa chữa",
                "value": "mttr_hours",
                "aliases": ["mttr", "thời gian khắc phục"],
            },
            {
                "category": "metric_definition",
                "key": "tồn kho",
                "value": "inventory_on_hand_days",
                "aliases": ["ton", "inventory", "stock days"],
            },
        ),
    },
}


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
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            formula_expression TEXT NOT NULL DEFAULT '',
            value_type TEXT NOT NULL DEFAULT 'kpi_key'
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_org_memory_tenant ON org_memory(tenant_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_org_memory_tenant_cat ON org_memory(tenant_id, category)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_org_memory_tenant_status ON org_memory(tenant_id, status)")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS org_memory_seed_state (
            tenant_id TEXT NOT NULL,
            template_slug TEXT NOT NULL,
            seed_version TEXT NOT NULL,
            seeded_at TEXT NOT NULL DEFAULT (datetime('now')),
            PRIMARY KEY (tenant_id, template_slug, seed_version)
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_org_memory_seed_state_tenant ON org_memory_seed_state(tenant_id, template_slug)"
    )
    # Moat #2 dictionary columns: additive, guarded for pre-existing tables
    # (SQLite has no ADD COLUMN IF NOT EXISTS).
    existing_cols = {row[1] for row in conn.execute("PRAGMA table_info(org_memory)")}
    if "formula_expression" not in existing_cols:
        conn.execute("ALTER TABLE org_memory ADD COLUMN formula_expression TEXT NOT NULL DEFAULT ''")
    if "value_type" not in existing_cols:
        conn.execute("ALTER TABLE org_memory ADD COLUMN value_type TEXT NOT NULL DEFAULT 'kpi_key'")


# ---------------------------------------------------------------------------
# Postgres backend
# ---------------------------------------------------------------------------

# Postgres DDL (mirrors infra/postgres/init/015_org_memory.sql). The init script
# only runs on a FRESH Postgres; existing prod tenants (Supabase) need the table
# ensured at runtime — same proven pattern document_store.py uses for `documents`.
_PG_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS public.org_memory (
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
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    formula_expression TEXT NOT NULL DEFAULT '',
    value_type TEXT NOT NULL DEFAULT 'kpi_key'
);
CREATE INDEX IF NOT EXISTS idx_org_memory_tenant ON public.org_memory(tenant_id);
CREATE INDEX IF NOT EXISTS idx_org_memory_tenant_cat ON public.org_memory(tenant_id, category);
CREATE INDEX IF NOT EXISTS idx_org_memory_tenant_status ON public.org_memory(tenant_id, status);
CREATE TABLE IF NOT EXISTS public.org_memory_seed_state (
    tenant_id TEXT NOT NULL,
    template_slug TEXT NOT NULL,
    seed_version TEXT NOT NULL,
    seeded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, template_slug, seed_version)
);
CREATE INDEX IF NOT EXISTS idx_org_memory_seed_state_tenant
    ON public.org_memory_seed_state(tenant_id, template_slug);
-- Moat #2 dictionary columns: additive, for pre-existing tables.
ALTER TABLE public.org_memory ADD COLUMN IF NOT EXISTS formula_expression TEXT NOT NULL DEFAULT '';
ALTER TABLE public.org_memory ADD COLUMN IF NOT EXISTS value_type TEXT NOT NULL DEFAULT 'kpi_key';
"""

_pg_tables_ensured = False


def _ensure_pg_tables(database_url: str) -> None:
    """Create org_memory table on Postgres if missing (idempotent, once/process)."""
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
        raise RuntimeError("Org Memory store requires DATABASE_URL for Postgres mode")
    _ensure_pg_tables(database_url)
    return acquire_public(database_url)


def _is_postgres() -> bool:
    return str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres"


# ---------------------------------------------------------------------------
# Per-tenant approved cache (invalidated on approve/deprecate)
# ---------------------------------------------------------------------------

_approved_cache: dict[str, list[dict[str, Any]]] = {}


def _invalidate_cache(tenant_id: str) -> None:
    _approved_cache.pop(tenant_id, None)


def _resolved_template_slug(template_slug: str | None = None) -> str:
    resolved = str(template_slug or "").strip()
    if resolved:
        return resolved
    try:
        from metric_registry import get_current_org_template

        return str(get_current_org_template() or "").strip()
    except Exception:
        return ""


def _seed_bundle(template_slug: str) -> dict[str, Any] | None:
    return _TEMPLATE_SEED_DEFINITIONS.get(str(template_slug or "").strip())


def _seed_already_applied(*, tenant_id: str, template_slug: str, seed_version: str) -> bool:
    if _is_postgres():
        with _connect_postgres() as conn:
            row = conn.execute(
                """
                SELECT 1
                FROM public.org_memory_seed_state
                WHERE tenant_id = %s AND template_slug = %s AND seed_version = %s
                """,
                (tenant_id, template_slug, seed_version),
            ).fetchone()
            return bool(row)

    conn = _connect_sqlite()
    try:
        _ensure_org_memory_table_sqlite(conn)
        row = conn.execute(
            """
            SELECT 1
            FROM org_memory_seed_state
            WHERE tenant_id = ? AND template_slug = ? AND seed_version = ?
            """,
            (tenant_id, template_slug, seed_version),
        ).fetchone()
        return bool(row)
    finally:
        conn.close()


def _mark_seed_applied(*, tenant_id: str, template_slug: str, seed_version: str) -> None:
    seeded_at = _now_iso()
    if _is_postgres():
        with _connect_postgres() as conn:
            conn.execute(
                """
                INSERT INTO public.org_memory_seed_state (tenant_id, template_slug, seed_version, seeded_at)
                VALUES (%s, %s, %s, %s::timestamptz)
                ON CONFLICT (tenant_id, template_slug, seed_version) DO NOTHING
                """,
                (tenant_id, template_slug, seed_version, seeded_at),
            )
        return

    conn = _connect_sqlite()
    try:
        _ensure_org_memory_table_sqlite(conn)
        conn.execute(
            """
            INSERT OR IGNORE INTO org_memory_seed_state (tenant_id, template_slug, seed_version, seeded_at)
            VALUES (?, ?, ?, ?)
            """,
            (tenant_id, template_slug, seed_version, seeded_at),
        )
        conn.commit()
    finally:
        conn.close()


def _find_entry_id_by_category_key(*, tenant_id: str, category: str, key: str) -> str | None:
    normalized_key = str(key or "").strip().lower()
    if not normalized_key:
        return None

    if _is_postgres():
        with _connect_postgres() as conn:
            row = conn.execute(
                """
                SELECT id
                FROM public.org_memory
                WHERE tenant_id = %s AND category = %s AND lower(key) = %s
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (tenant_id, category, normalized_key),
            ).fetchone()
    else:
        conn = _connect_sqlite()
        try:
            _ensure_org_memory_table_sqlite(conn)
            row = conn.execute(
                """
                SELECT id
                FROM org_memory
                WHERE tenant_id = ? AND category = ? AND lower(key) = ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (tenant_id, category, normalized_key),
            ).fetchone()
        finally:
            conn.close()

    if not row:
        return None
    return str(row["id"] if not isinstance(row, dict) else row.get("id") or "").strip() or None


def _post_mutation_success(tenant_id: str) -> None:
    _invalidate_cache(tenant_id)
    try:
        from cache import bump_org_cache_version

        bump_org_cache_version(tenant_id)
    except Exception:
        pass


def ensure_template_seed(*, tenant_id: str | None = None, template_slug: str | None = None) -> list[dict[str, Any]]:
    """Seed approved template knowledge once per tenant/template version.

    Seed rows behave like normal org-memory rows: admin can edit or delete them.
    A separate seed-state table records that seeding already ran so deleted seed
    entries are not re-created on the next page load.
    """
    resolved_tenant = _current_tenant_id(tenant_id)
    resolved_template = _resolved_template_slug(template_slug)
    bundle = _seed_bundle(resolved_template)
    if not bundle:
        return []

    seed_version = str(bundle.get("seed_version") or "").strip()
    if not seed_version or _seed_already_applied(
        tenant_id=resolved_tenant,
        template_slug=resolved_template,
        seed_version=seed_version,
    ):
        return []

    created: list[dict[str, Any]] = []
    for spec in bundle.get("entries") or ():
        existing_id = _find_entry_id_by_category_key(
            tenant_id=resolved_tenant,
            category=str(spec.get("category") or "").strip(),
            key=str(spec.get("key") or "").strip(),
        )
        if existing_id:
            continue
        entry = create_entry(
            category=str(spec.get("category") or "").strip(),
            key=str(spec.get("key") or "").strip(),
            value=str(spec.get("value") or "").strip(),
            aliases=[str(alias).strip() for alias in (spec.get("aliases") or []) if str(alias).strip()],
            source="template_seed",
            confidence=1.0,
            tenant_id=resolved_tenant,
            created_by=_TEMPLATE_SEED_ACTOR,
            status="proposed",
        )
        approve_entry(entry["id"], tenant_id=resolved_tenant, approved_by=_TEMPLATE_SEED_ACTOR)
        seeded = get_entry(entry["id"], tenant_id=resolved_tenant)
        if seeded:
            created.append(seeded)

    _mark_seed_applied(
        tenant_id=resolved_tenant,
        template_slug=resolved_template,
        seed_version=seed_version,
    )
    _post_mutation_success(resolved_tenant)
    return created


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
    formula_expression: str = "",
    value_type: str = "kpi_key",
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
                """INSERT INTO public.org_memory (id, tenant_id, category, key, value, aliases_json, status, confidence, source, created_by, approved_by, created_at, formula_expression, value_type)
                   VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, '', %s::timestamptz, %s, %s)""",
                (entry_id, resolved_tenant, category, key, value, aliases_json, status, confidence, source, resolved_creator, now, formula_expression, value_type),
            )
    else:
        conn = _connect_sqlite()
        try:
            _ensure_org_memory_table_sqlite(conn)
            conn.execute(
                """INSERT INTO org_memory (id, tenant_id, category, key, value, aliases_json, status, confidence, source, created_by, approved_by, created_at, formula_expression, value_type)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?)""",
                (entry_id, resolved_tenant, category, key, value, aliases_json, status, confidence, source, resolved_creator, now, formula_expression, value_type),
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
        "formula_expression": formula_expression, "value_type": value_type,
    }


def get_entry(entry_id: str, *, tenant_id: str | None = None) -> dict[str, Any] | None:
    """Get a single org memory entry."""
    resolved_tenant = _current_tenant_id(tenant_id)

    if _is_postgres():
        with _connect_postgres() as conn:
            row = conn.execute(
                "SELECT * FROM public.org_memory WHERE id = %s AND tenant_id = %s",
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
    ensure_template_seed(tenant_id=resolved_tenant)

    params: list[Any] = [resolved_tenant]
    conditions = ["tenant_id = ?"] if not _is_postgres() else ["tenant_id = %s"]

    if category:
        conditions.append("category = ?" if not _is_postgres() else "category = %s")
        params.append(category)
    if status:
        conditions.append("status = ?" if not _is_postgres() else "status = %s")
        params.append(status)

    where = " AND ".join(conditions)

    if _is_postgres():
        sql = f"SELECT * FROM public.org_memory WHERE {where} ORDER BY created_at DESC"
        with _connect_postgres() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
    else:
        sql = f"SELECT * FROM org_memory WHERE {where} ORDER BY created_at DESC"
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
                "UPDATE public.org_memory SET status = 'approved', approved_by = %s WHERE id = %s AND tenant_id = %s",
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
        _post_mutation_success(resolved_tenant)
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
                "UPDATE public.org_memory SET status = 'deprecated' WHERE id = %s AND tenant_id = %s",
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
        _post_mutation_success(resolved_tenant)
    return success


def update_entry(
    entry_id: str,
    *,
    category: str | None = None,
    key: str | None = None,
    value: str | None = None,
    aliases: list[str] | None = None,
    status: str | None = None,
    confidence: float | None = None,
    source: str | None = None,
    formula_expression: str | None = None,
    value_type: str | None = None,
    tenant_id: str | None = None,
) -> dict[str, Any] | None:
    """Update an entry in-place. Returns the updated row or None if missing."""
    resolved_tenant = _current_tenant_id(tenant_id)
    current = get_entry(entry_id, tenant_id=resolved_tenant)
    if not current:
        return None

    next_category = str(category or current["category"]).strip() or current["category"]
    next_key = str(key if key is not None else current["key"]).strip() or current["key"]
    next_value = str(value if value is not None else current["value"]).strip()
    next_aliases = aliases if aliases is not None else list(current.get("aliases") or [])
    next_status = str(status or current["status"]).strip() or current["status"]
    next_source = str(source if source is not None else current.get("source") or "").strip()
    next_confidence = confidence if confidence is not None else current.get("confidence")
    next_formula_expression = str(
        formula_expression if formula_expression is not None else current.get("formula_expression") or ""
    ).strip()
    next_value_type = str(
        value_type if value_type is not None else current.get("value_type") or "kpi_key"
    ).strip() or "kpi_key"
    aliases_json = json.dumps(next_aliases, ensure_ascii=False)

    if _is_postgres():
        with _connect_postgres() as conn:
            conn.execute(
                """
                UPDATE public.org_memory
                SET category = %s,
                    key = %s,
                    value = %s,
                    aliases_json = %s::jsonb,
                    status = %s,
                    confidence = %s,
                    source = %s,
                    formula_expression = %s,
                    value_type = %s
                WHERE id = %s AND tenant_id = %s
                """,
                (
                    next_category,
                    next_key,
                    next_value,
                    aliases_json,
                    next_status,
                    next_confidence,
                    next_source,
                    next_formula_expression,
                    next_value_type,
                    entry_id,
                    resolved_tenant,
                ),
            )
    else:
        conn = _connect_sqlite()
        try:
            _ensure_org_memory_table_sqlite(conn)
            conn.execute(
                """
                UPDATE org_memory
                SET category = ?, key = ?, value = ?, aliases_json = ?, status = ?, confidence = ?, source = ?,
                    formula_expression = ?, value_type = ?
                WHERE id = ? AND tenant_id = ?
                """,
                (
                    next_category,
                    next_key,
                    next_value,
                    aliases_json,
                    next_status,
                    next_confidence,
                    next_source,
                    next_formula_expression,
                    next_value_type,
                    entry_id,
                    resolved_tenant,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    _post_mutation_success(resolved_tenant)
    return get_entry(entry_id, tenant_id=resolved_tenant)


def delete_entry(entry_id: str, *, tenant_id: str | None = None) -> bool:
    """Delete an org-memory entry permanently."""
    resolved_tenant = _current_tenant_id(tenant_id)

    if _is_postgres():
        with _connect_postgres() as conn:
            cur = conn.execute(
                "DELETE FROM public.org_memory WHERE id = %s AND tenant_id = %s",
                (entry_id, resolved_tenant),
            )
            success = cur.rowcount > 0
    else:
        conn = _connect_sqlite()
        try:
            _ensure_org_memory_table_sqlite(conn)
            cur = conn.execute(
                "DELETE FROM org_memory WHERE id = ? AND tenant_id = ?",
                (entry_id, resolved_tenant),
            )
            conn.commit()
            success = cur.rowcount > 0
        finally:
            conn.close()

    if success:
        _post_mutation_success(resolved_tenant)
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
        ensure_template_seed(tenant_id=resolved_tenant)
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


def _iter_column_mappings(plan: dict[str, Any]):
    """Yield column-mapping dicts from a (possibly multi-file) import mapping plan.

    Shape-tolerant: accepts {"sheets": [...]}, {"files": [{"sheets": [...]}]}, or
    {<filename>: {"sheets": [...]}}. Unknown shapes yield nothing (fail-open).
    """
    if not isinstance(plan, dict):
        return
    if "sheets" in plan:
        file_plans: list[Any] = [plan]
    elif isinstance(plan.get("files"), list):
        file_plans = plan["files"]
    else:
        file_plans = [v for v in plan.values() if isinstance(v, dict)]
    for fp in file_plans:
        if not isinstance(fp, dict):
            continue
        for sheet in fp.get("sheets") or []:
            if not isinstance(sheet, dict):
                continue
            for cm in sheet.get("column_mappings") or []:
                if isinstance(cm, dict):
                    yield cm


def suggest_glossary_from_import(
    *,
    mapping_plan: dict[str, Any] | None,
    tenant_id: str | None = None,
    max_terms: int = 30,
) -> int:
    """Capture admin-confirmed import header mappings as 'proposed' glossary terms (moat #2 flywheel).

    Records the customer's own header vocabulary (their header -> the canonical column it maps to)
    so it accrues into the company dictionary. Glossary is narrative-only — it never steers SQL or
    entity resolution — so an auto-captured, admin-unreviewed signal is safe here. (Deliberately NOT
    entity_alias, which mdm.resolve_entity would use to rewrite question terms → a category error.)
    Only 'confirmed' mappings with a real rename are captured; deduped against existing entries;
    per-import cap. Returns the count created. Callers should treat this as best-effort (fail-open).
    """
    if not isinstance(mapping_plan, dict):
        return 0
    resolved_tenant = _current_tenant_id(tenant_id)
    created = 0
    seen: set[str] = set()
    for cm in _iter_column_mappings(mapping_plan):
        if created >= max_terms:
            break
        if str(cm.get("decision_status") or "") != "confirmed":
            continue
        source = str(cm.get("source_column") or "").strip()
        target = str(cm.get("target_column") or "").strip()
        if not source or not target or source.lower() == target.lower():
            continue
        key_norm = source.lower()
        if key_norm in seen:
            continue
        seen.add(key_norm)
        if _find_entry_id_by_category_key(tenant_id=resolved_tenant, category="glossary", key=source):
            continue
        create_entry(
            category="glossary",
            key=source,
            value=f"Cột '{target}' trong dữ liệu đã import của bạn.",
            source="import_mapping_confirmed",
            tenant_id=resolved_tenant,
            created_by="system:import_flywheel",
            status="proposed",
        )
        created += 1
    return created


_RAG_GLOSSARY_DOC_TYPES = frozenset({"contract", "policy", "regulation"})

# Vietnamese legal defined-term pattern: a quoted term followed by a definition verb.
_DEFINED_TERM_RE = re.compile(
    r'["“”\'‘’]([^"“”\'‘’]{2,60})["“”\'‘’]\s*(?:là|nghĩa là|có nghĩa|được hiểu là|được gọi là)\b',
    re.IGNORECASE,
)
# Crude PII skip: drop candidate terms containing an @ or a long digit run.
_PII_HINT_RE = re.compile(r"@|\d{6,}")


def _extract_defined_terms(text: str, *, limit: int = 10) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for m in _DEFINED_TERM_RE.finditer(text or ""):
        term = (m.group(1) or "").strip()
        if not (2 <= len(term) <= 60) or _PII_HINT_RE.search(term):
            continue
        low = term.lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(term)
        if len(out) >= limit:
            break
    return out


def suggest_glossary_from_document(
    *,
    texts: list[str],
    doc_type: str,
    tenant_id: str | None = None,
    max_terms: int = 15,
) -> int:
    """Capture defined terms from an ingested legal document as 'proposed' glossary entries (moat #2).

    OFF by default (settings.ENABLE_RAG_GLOSSARY_CAPTURE) — the noisiest capture source. Only runs for
    contract/policy/regulation docs; conservative quoted-term-plus-definition-verb extractor; crude PII
    skip; deduped; capped. Glossary is narrative-only. Callers treat this as best-effort (fail-open).
    """
    if str(doc_type or "") not in _RAG_GLOSSARY_DOC_TYPES:
        return 0
    resolved_tenant = _current_tenant_id(tenant_id)
    created = 0
    seen: set[str] = set()
    for text in texts or []:
        if created >= max_terms:
            break
        for term in _extract_defined_terms(text):
            if created >= max_terms:
                break
            low = term.lower()
            if low in seen:
                continue
            seen.add(low)
            if _find_entry_id_by_category_key(tenant_id=resolved_tenant, category="glossary", key=term):
                continue
            create_entry(
                category="glossary",
                key=term,
                value="",
                source="rag_ingest",
                tenant_id=resolved_tenant,
                created_by="system:rag_flywheel",
                status="proposed",
            )
            created += 1
    return created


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
        "formula_expression": d.get("formula_expression", "") or "",
        "value_type": d.get("value_type", "kpi_key") or "kpi_key",
    }
