from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

from config import settings
from data_batch_store import get_latest_committed_batch
from data_issue import DataIssue, severity_for, stable_issue_id
from metric_registry import load_effective_metric_records
from observability import utcnow_iso
from postgres_pool import acquire

_READINESS_CACHE_TTL_SECONDS = 60.0
_READINESS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}

_PRIMARY_FACT_TABLE_CANDIDATES: dict[str, tuple[str, ...]] = {
    "heavy_industry": ("fact_project_finance",),
    "commerce_logistics": ("fact_sales_order", "fact_sales"),
    "real_estate_services": ("fact_revenue", "fact_sales"),
    "mechanical_manufacturing": ("fact_production_run", "fact_sales_order"),
}


def build_readiness_data_issues(org: dict[str, Any] | None, *, public_demo_mode: bool | None = None) -> list[dict[str, Any]]:
    payload = build_org_readiness(org, public_demo_mode=public_demo_mode)
    if payload.get("is_ready"):
        return []

    org_payload = dict(org or {})
    template_slug = str(org_payload.get("industry") or "").strip()
    checked_at = str(payload.get("checked_at") or utcnow_iso())
    latest_batch = get_latest_committed_batch(str(org_payload.get("org_id") or "default"))
    source_batch_id = str((latest_batch or {}).get("batch_id") or "").strip() or None
    candidate_tables = _PRIMARY_FACT_TABLE_CANDIDATES.get(template_slug, ())
    metric_records = load_effective_metric_records(template_name=template_slug) if template_slug else []
    metric_ids = tuple(
        str(record.get("name") or "").strip()
        for record in metric_records
        if str(record.get("name") or "").strip()
    )

    issues: list[DataIssue] = []
    if not bool(payload.get("template_applied")):
        issues.append(
            DataIssue(
                id=stable_issue_id("readiness", "template_missing", org_payload.get("org_id") or ""),
                title="Workspace chưa chọn template dữ liệu nên ORCA chưa thể xác định bộ KPI áp dụng.",
                severity=severity_for(100.0, "workspace"),
                scope={"table": None, "field": None, "period": None, "entity": None},
                impacted={"count": 1, "pct": 100.0},
                sample_values=(),
                affected_kpis=(),
                business_impact=None,
                likely_cause="Org chưa hoàn tất bước chọn template/ngành dữ liệu trong Setup.",
                remediation_steps=(
                    "Vào Setup để chọn đúng template ngành.",
                    "Upload batch dữ liệu đầu tiên cho template đã chọn.",
                    "Chạy lại kiểm tra readiness.",
                ),
                actions=({"type": "recheck"},),
                owner=None,
                status="open",
                source_batch_id=source_batch_id,
                created_at=checked_at,
                resolved_at=None,
                evidence=(),
            )
        )

    if not bool(payload.get("has_data")):
        issues.append(
            DataIssue(
                id=stable_issue_id("readiness", "data_missing", org_payload.get("org_id") or "", template_slug),
                title="Workspace chưa có dữ liệu đủ để ORCA trả lời các câu hỏi vận hành hiện tại.",
                severity=severity_for(100.0, "readiness"),
                scope={"table": candidate_tables[0] if candidate_tables else None, "field": None, "period": None, "entity": None},
                impacted={"count": len(candidate_tables) or 1, "pct": 100.0},
                sample_values=(),
                affected_kpis=metric_ids,
                business_impact=None,
                likely_cause="Batch gần nhất chưa nạp dữ liệu fact chính hoặc workspace chưa import dữ liệu riêng.",
                remediation_steps=(
                    "Kiểm tra file import đã chứa bảng fact chính của template.",
                    "Upload lại batch dữ liệu hoặc chạy batch sửa.",
                    "Chạy lại kiểm tra readiness sau khi import xong.",
                ),
                actions=({"type": "recheck"},),
                owner=None,
                status="open",
                source_batch_id=source_batch_id,
                created_at=checked_at,
                resolved_at=None,
                evidence=(),
            )
        )

    return [issue.to_dict() for issue in issues]


def build_org_readiness(org: dict[str, Any] | None, *, public_demo_mode: bool | None = None) -> dict[str, Any]:
    if bool(settings.PUBLIC_DEMO_MODE if public_demo_mode is None else public_demo_mode):
        return {
            "is_ready": True,
            "template_applied": True,
            "has_data": True,
            "missing_steps": [],
            "checked_at": utcnow_iso(),
        }

    org_payload = dict(org or {})
    org_id = str(org_payload.get("org_id") or "default").strip() or "default"
    template_slug = str(org_payload.get("industry") or "").strip()
    signature = _cache_signature(org_payload, template_slug)
    cached = _READINESS_CACHE.get(signature)
    now = time.monotonic()
    if cached and now - cached[0] <= _READINESS_CACHE_TTL_SECONDS:
        return dict(cached[1])

    template_applied = bool(template_slug)
    # Trial orgs query the shared read-only demo dataset rather than their own
    # workspace, so they are always "ready" — checking their (empty/absent)
    # per-tenant store would falsely report has_data=False and gate the UI.
    is_trial = str(org_payload.get("plan") or "").strip().lower() == "trial"
    if is_trial and template_applied:
        has_data = True
    else:
        has_data = _has_workspace_data(
            org_id=org_id,
            template_slug=template_slug,
            active_sqlite_db_path=str(org_payload.get("active_sqlite_db_path") or "").strip(),
        ) if template_applied else False

    missing_steps: list[str] = []
    if not template_applied:
        missing_steps.append("template")
    if not has_data:
        missing_steps.append("data")

    payload = {
        "is_ready": bool(template_applied and has_data),
        "template_applied": template_applied,
        "has_data": has_data,
        "missing_steps": missing_steps,
        "checked_at": utcnow_iso(),
    }
    _READINESS_CACHE[signature] = (now, payload)
    return dict(payload)


def _cache_signature(org: dict[str, Any], template_slug: str) -> str:
    parts = (
        str(org.get("org_id") or "default").strip() or "default",
        template_slug,
        str(org.get("active_sqlite_db_path") or "").strip(),
        str(org.get("active_imported_at") or "").strip(),
        str(org.get("updated_at") or "").strip(),
        str(settings.DATA_CONNECTOR or "sqlite").strip().lower(),
        str(bool(settings.PUBLIC_DEMO_MODE)),
    )
    return "|".join(parts)


def _has_workspace_data(*, org_id: str, template_slug: str, active_sqlite_db_path: str) -> bool:
    tables = _PRIMARY_FACT_TABLE_CANDIDATES.get(template_slug, ())
    if not tables:
        return False

    connector = str(settings.DATA_CONNECTOR or "sqlite").strip().lower()
    if connector == "postgres":
        return _postgres_has_data(org_id=org_id, candidate_tables=tables)
    return _sqlite_has_data(active_sqlite_db_path=active_sqlite_db_path, candidate_tables=tables)


def get_populated_tables_map(
    *,
    org_id: str,
    template_slug: str,
    active_sqlite_db_path: str,
) -> dict[str, bool]:
    """Return {table_name: has_rows} for all import tables of the template.
    Used by data-coverage endpoint (D.2) and can replace _has_workspace_data callers over time."""
    from import_specs import build_import_table_specs

    try:
        specs = build_import_table_specs(template_slug)
    except Exception:
        return {}

    all_tables = tuple(spec.table_name for spec in specs)
    connector = str(settings.DATA_CONNECTOR or "sqlite").strip().lower()

    if connector == "postgres":
        if not str(settings.DATABASE_URL or "").strip():
            return {t: False for t in all_tables}
        populated: dict[str, bool] = {}
        with acquire(settings.DATABASE_URL, org_id=org_id, include_public=False) as conn:
            for table_name in all_tables:
                try:
                    row = conn.execute(f"SELECT 1 FROM {table_name} LIMIT 1").fetchone()
                    populated[table_name] = row is not None
                except Exception:
                    populated[table_name] = False
        return populated
    else:
        if not active_sqlite_db_path:
            return {t: False for t in all_tables}
        db_path = Path(active_sqlite_db_path)
        if not db_path.exists():
            return {t: False for t in all_tables}
        conn = sqlite3.connect(str(db_path))
        populated = {}
        try:
            for table_name in all_tables:
                if not _sqlite_table_exists(conn, table_name):
                    populated[table_name] = False
                    continue
                row = conn.execute(f"SELECT 1 FROM {table_name} LIMIT 1").fetchone()
                populated[table_name] = row is not None
        finally:
            conn.close()
        return populated


def get_column_coverage_map(
    *,
    org_id: str,
    template_slug: str,
    active_sqlite_db_path: str,
) -> dict[str, dict[str, bool]]:
    """Return {table_name: {column_name: has_non_null_data}} for import/runtime columns.

    A table is 'effectively empty' for a column if that column has only NULL values
    even when the table has rows. This is the foundation for column-level answerable
    classification in data-coverage and the answer-time guardrail (Task B requirement #2).

    Data-coverage consumers decide which columns gate a specific metric; this helper
    reports broad runtime availability so optional-but-semantic columns (e.g.
    actual_ship_date, defect_reason) can be checked when a metric needs them.
    """
    from import_specs import build_import_table_specs

    try:
        specs = build_import_table_specs(template_slug)
    except Exception:
        return {}

    connector = str(settings.DATA_CONNECTOR or "sqlite").strip().lower()

    if connector == "postgres":
        if not str(settings.DATABASE_URL or "").strip():
            return {}
        result: dict[str, dict[str, bool]] = {}
        with acquire(settings.DATABASE_URL, org_id=org_id, include_public=False) as conn:
            for spec in specs:
                col_coverage: dict[str, bool] = {}
                for col in spec.columns:
                    try:
                        # Savepoint per probe: a missing table/column (schema drift,
                        # un-provisioned table) raises and would otherwise abort the whole
                        # transaction, making every later column report False (Postgres-only).
                        with conn.transaction():
                            row = conn.execute(
                                f"SELECT 1 FROM {spec.table_name} WHERE {col.column_name} IS NOT NULL LIMIT 1"
                            ).fetchone()
                        col_coverage[col.column_name] = row is not None
                    except Exception:
                        col_coverage[col.column_name] = False
                result[spec.table_name] = col_coverage
        return result
    else:
        if not active_sqlite_db_path:
            return {}
        db_path = Path(active_sqlite_db_path)
        if not db_path.exists():
            return {}
        conn_sqlite = sqlite3.connect(str(db_path))
        result = {}
        try:
            for spec in specs:
                if not _sqlite_table_exists(conn_sqlite, spec.table_name):
                    result[spec.table_name] = {c.column_name: False for c in spec.columns}
                    continue
                col_coverage = {}
                for col in spec.columns:
                    try:
                        row = conn_sqlite.execute(
                            f"SELECT 1 FROM {spec.table_name} WHERE {col.column_name} IS NOT NULL LIMIT 1"
                        ).fetchone()
                        col_coverage[col.column_name] = row is not None
                    except Exception:
                        col_coverage[col.column_name] = False
                result[spec.table_name] = col_coverage
        finally:
            conn_sqlite.close()
        return result


def _sqlite_has_data(*, active_sqlite_db_path: str, candidate_tables: tuple[str, ...]) -> bool:
    if not active_sqlite_db_path:
        return False
    db_path = Path(active_sqlite_db_path)
    if not db_path.exists():
        return False

    conn = sqlite3.connect(str(db_path))
    try:
        for table_name in candidate_tables:
            if not _sqlite_table_exists(conn, table_name):
                continue
            row = conn.execute(f"SELECT 1 FROM {table_name} LIMIT 1").fetchone()
            if row is not None:
                return True
        return False
    finally:
        conn.close()


def _sqlite_table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ? LIMIT 1",
        (table_name,),
    ).fetchone()
    return row is not None


def _postgres_has_data(*, org_id: str, candidate_tables: tuple[str, ...]) -> bool:
    if not str(settings.DATABASE_URL or "").strip():
        return False

    with acquire(settings.DATABASE_URL, org_id=org_id, include_public=False) as conn:
        for table_name in candidate_tables:
            try:
                row = conn.execute(f"SELECT 1 FROM {table_name} LIMIT 1").fetchone()
            except Exception:
                # After a Postgres exception the transaction is aborted — rollback to
                # allow subsequent queries in the same connection to proceed.
                try:
                    conn.rollback()
                except Exception:
                    pass
                continue
            if row is not None:
                return True
    return False
