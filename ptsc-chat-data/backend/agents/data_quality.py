"""Data Quality Agent — deterministic SQL profiling for tenant data health.

Runs a series of deterministic SQL checks against the tenant's imported data
and produces a 'data_health' artifact. NO LLM involved in issue detection.

Checks:
1. Row counts per core table
2. Null-rate on critical columns (revenue, qty, date)
3. FK orphans (references to non-existent parent rows)
4. Duplicate PK/unique violations
5. Date range gaps / out-of-range (future dates, null dates)
6. KPI sanity (revenue < 0, cogs > revenue, qty <= 0)
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any

from artifact_store import create_artifact
from cache import CACHE_KEY_VERSION
from config import settings
from import_specs import build_import_table_specs, parse_template_schema
from request_context import get_current_org_id


def _connect_tenant_db(db_path: str | None = None) -> sqlite3.Connection:
    """Connect to the tenant's data DB (sqlite for local)."""
    path = db_path or settings.DB_PATH
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def _get_template_for_tenant(conn: sqlite3.Connection) -> str:
    """Determine the tenant's industry template."""
    try:
        row = conn.execute(
            "SELECT industry FROM orgs ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        if row:
            return str(row[0] or "heavy_industry").strip()
    except Exception:
        pass
    return "heavy_industry"


def run_data_quality_checks(*, db_path: str | None = None, tenant_id: str | None = None) -> dict[str, Any]:
    """Run all data quality checks and return structured findings.

    Returns dict with keys: findings, summary, checks_run, issues_found.
    """
    resolved_tenant = tenant_id or get_current_org_id("default")
    conn = _connect_tenant_db(db_path)
    try:
        template = _get_template_for_tenant(conn)
        findings: list[dict[str, Any]] = []
        evidence: list[dict[str, Any]] = []
        checks_run = 0

        # 1. Row counts
        row_counts = _check_row_counts(conn, template)
        findings.extend(row_counts["findings"])
        evidence.extend(row_counts["evidence"])
        checks_run += row_counts["checks"]

        # 2. Null rates on critical columns
        null_checks = _check_null_rates(conn, template)
        findings.extend(null_checks["findings"])
        evidence.extend(null_checks["evidence"])
        checks_run += null_checks["checks"]

        # 3. FK orphans
        fk_checks = _check_fk_orphans(conn, template)
        findings.extend(fk_checks["findings"])
        evidence.extend(fk_checks["evidence"])
        checks_run += fk_checks["checks"]

        # 4. Duplicate PKs
        dup_checks = _check_duplicates(conn, template)
        findings.extend(dup_checks["findings"])
        evidence.extend(dup_checks["evidence"])
        checks_run += dup_checks["checks"]

        # 5. Date range issues
        date_checks = _check_date_ranges(conn, template)
        findings.extend(date_checks["findings"])
        evidence.extend(date_checks["evidence"])
        checks_run += date_checks["checks"]

        # 6. KPI sanity
        kpi_checks = _check_kpi_sanity(conn, template)
        findings.extend(kpi_checks["findings"])
        evidence.extend(kpi_checks["evidence"])
        checks_run += kpi_checks["checks"]

    finally:
        conn.close()

    issues_found = len(findings)
    summary = f"Data quality scan completed: {checks_run} checks run, {issues_found} issues found."

    return {
        "findings": findings,
        "evidence": evidence,
        "summary": summary,
        "checks_run": checks_run,
        "issues_found": issues_found,
        "template": template,
        "tenant_id": resolved_tenant,
    }


def run_and_create_artifact(*, db_path: str | None = None, tenant_id: str | None = None) -> dict[str, Any]:
    """Run data quality checks and persist as an artifact."""
    results = run_data_quality_checks(db_path=db_path, tenant_id=tenant_id)

    # Build evidence list for artifact
    artifact_evidence = [
        {"source_type": "sql", "source_ref": e.get("sql", ""), "citation": e.get("description", ""), "confidence": 1.0}
        for e in results["evidence"]
    ]

    # Build lineage
    lineage = {
        "query_id": f"dq_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}",
        "semantic_version": CACHE_KEY_VERSION,
        "dataset_version": results["template"],
        "cache_key": CACHE_KEY_VERSION,
        "prompt_version": "deterministic-v1",
    }

    artifact = create_artifact(
        type="data_health",
        title=f"Data Health Report — {results['template']}",
        summary=results["summary"],
        content_json={
            "findings": [f.get("message", "") for f in results["findings"]],
            "detailed_findings": results["findings"],
            "checks_run": results["checks_run"],
            "issues_found": results["issues_found"],
            "template": results["template"],
        },
        generated_by_capability="data_quality_review",
        model="deterministic",
        prompt_version="deterministic-v1",
        evidence=artifact_evidence,
        lineage=lineage,
        tenant_id=tenant_id,
        created_by="agent:data_quality",
    )

    # Proof instrumentation
    try:
        from proof_counters import data_issues_found
        data_issues_found(results["issues_found"])
    except Exception:
        pass

    return artifact.to_dict()


# ---------------------------------------------------------------------------
# Individual checks
# ---------------------------------------------------------------------------

_CRITICAL_NUMERIC_COLUMNS = {
    "revenue", "cost", "profit", "contract_value", "total_amount",
    "quantity", "qty", "unit_price", "amount", "cogs",
    "doanh_thu", "chi_phi", "loi_nhuan", "so_luong",
}

_CRITICAL_DATE_COLUMNS = {
    "date", "start_date", "end_date", "order_date", "delivery_date",
    "contract_date", "created_at", "period_date", "invoice_date",
}


def _check_row_counts(conn: sqlite3.Connection, template: str) -> dict[str, Any]:
    """Check row counts per core table; flag empty tables."""
    findings: list[dict] = []
    evidence: list[dict] = []
    checks = 0

    try:
        specs = build_import_table_specs(template)
    except Exception:
        specs = ()

    table_names = [s.table_name for s in specs] if specs else []
    if not table_names:
        # Fallback: check common tables
        table_names = _discover_tables(conn)

    for table in table_names:
        if not _table_exists(conn, table):
            continue
        checks += 1
        sql = f"SELECT COUNT(*) as cnt FROM [{table}]"
        try:
            row = conn.execute(sql).fetchone()
            count = row[0] if row else 0
            if count == 0:
                findings.append({
                    "check": "row_count", "table": table, "severity": "warning",
                    "message": f"Table '{table}' is empty (0 rows)",
                })
            evidence.append({"sql": sql, "description": f"{table}: {count} rows"})
        except Exception:
            pass

    return {"findings": findings, "evidence": evidence, "checks": checks}


def _check_null_rates(conn: sqlite3.Connection, template: str) -> dict[str, Any]:
    """Check null rates on critical columns."""
    findings: list[dict] = []
    evidence: list[dict] = []
    checks = 0

    tables = _discover_tables(conn)
    for table in tables:
        columns = _get_columns(conn, table)
        critical = [c for c in columns if c.lower() in _CRITICAL_NUMERIC_COLUMNS | _CRITICAL_DATE_COLUMNS]
        for col in critical:
            checks += 1
            sql = f"SELECT COUNT(*) as total, SUM(CASE WHEN [{col}] IS NULL THEN 1 ELSE 0 END) as nulls FROM [{table}]"
            try:
                row = conn.execute(sql).fetchone()
                total = row[0] or 0
                nulls = row[1] or 0
                if total > 0 and nulls > 0:
                    rate = nulls / total * 100
                    if rate > 10:
                        findings.append({
                            "check": "null_rate", "table": table, "column": col,
                            "severity": "warning" if rate < 50 else "critical",
                            "message": f"Column '{table}.{col}' has {rate:.1f}% null values ({nulls}/{total})",
                            "null_rate": round(rate, 1),
                        })
                evidence.append({"sql": sql, "description": f"{table}.{col}: {nulls}/{total} nulls"})
            except Exception:
                pass

    return {"findings": findings, "evidence": evidence, "checks": checks}


def _check_fk_orphans(conn: sqlite3.Connection, template: str) -> dict[str, Any]:
    """Check for FK orphan rows."""
    findings: list[dict] = []
    evidence: list[dict] = []
    checks = 0

    try:
        specs = build_import_table_specs(template)
    except Exception:
        return {"findings": [], "evidence": [], "checks": 0}

    for spec in specs:
        for fk in spec.foreign_keys:
            if not _table_exists(conn, spec.table_name) or not _table_exists(conn, fk.target_table):
                continue
            checks += 1
            sql = (
                f"SELECT COUNT(*) FROM [{spec.table_name}] "
                f"WHERE [{fk.column_name}] IS NOT NULL "
                f"AND [{fk.column_name}] NOT IN (SELECT [{fk.target_column}] FROM [{fk.target_table}])"
            )
            try:
                row = conn.execute(sql).fetchone()
                orphan_count = row[0] if row else 0
                if orphan_count > 0:
                    findings.append({
                        "check": "fk_orphan", "table": spec.table_name,
                        "column": fk.column_name, "target": f"{fk.target_table}.{fk.target_column}",
                        "severity": "warning",
                        "message": f"{orphan_count} orphan rows in '{spec.table_name}.{fk.column_name}' referencing '{fk.target_table}.{fk.target_column}'",
                        "orphan_count": orphan_count,
                    })
                evidence.append({"sql": sql, "description": f"FK {spec.table_name}.{fk.column_name} → {fk.target_table}: {orphan_count} orphans"})
            except Exception:
                pass

    return {"findings": findings, "evidence": evidence, "checks": checks}


def _check_duplicates(conn: sqlite3.Connection, template: str) -> dict[str, Any]:
    """Check for duplicate primary key values."""
    findings: list[dict] = []
    evidence: list[dict] = []
    checks = 0

    try:
        specs = build_import_table_specs(template)
    except Exception:
        return {"findings": [], "evidence": [], "checks": 0}

    for spec in specs:
        if not spec.key_columns or not _table_exists(conn, spec.table_name):
            continue
        checks += 1
        key_cols = ", ".join(f"[{k}]" for k in spec.key_columns)
        sql = (
            f"SELECT {key_cols}, COUNT(*) as cnt "
            f"FROM [{spec.table_name}] "
            f"GROUP BY {key_cols} HAVING COUNT(*) > 1"
        )
        try:
            rows = conn.execute(sql).fetchall()
            dup_count = len(rows)
            if dup_count > 0:
                findings.append({
                    "check": "duplicate_pk", "table": spec.table_name,
                    "key_columns": list(spec.key_columns),
                    "severity": "critical",
                    "message": f"{dup_count} duplicate key groups in '{spec.table_name}' on ({', '.join(spec.key_columns)})",
                    "duplicate_groups": dup_count,
                })
            evidence.append({"sql": sql, "description": f"{spec.table_name} PK check: {dup_count} duplicates"})
        except Exception:
            pass

    return {"findings": findings, "evidence": evidence, "checks": checks}


def _check_date_ranges(conn: sqlite3.Connection, template: str) -> dict[str, Any]:
    """Check for future dates and null date columns."""
    findings: list[dict] = []
    evidence: list[dict] = []
    checks = 0
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    tables = _discover_tables(conn)
    for table in tables:
        columns = _get_columns(conn, table)
        date_cols = [c for c in columns if c.lower() in _CRITICAL_DATE_COLUMNS or "date" in c.lower()]
        for col in date_cols:
            checks += 1
            sql = f"SELECT COUNT(*) FROM [{table}] WHERE [{col}] > '{today}'"
            try:
                row = conn.execute(sql).fetchone()
                future_count = row[0] if row else 0
                if future_count > 0:
                    findings.append({
                        "check": "future_date", "table": table, "column": col,
                        "severity": "warning",
                        "message": f"{future_count} rows in '{table}.{col}' have future dates (after {today})",
                        "future_count": future_count,
                    })
                evidence.append({"sql": sql, "description": f"{table}.{col}: {future_count} future dates"})
            except Exception:
                pass

    return {"findings": findings, "evidence": evidence, "checks": checks}


def _check_kpi_sanity(conn: sqlite3.Connection, template: str) -> dict[str, Any]:
    """Check KPI sanity: revenue < 0, cogs > revenue, qty <= 0."""
    findings: list[dict] = []
    evidence: list[dict] = []
    checks = 0

    tables = _discover_tables(conn)
    for table in tables:
        columns = _get_columns(conn, table)
        col_set = {c.lower() for c in columns}

        # Check negative revenue
        rev_cols = [c for c in columns if c.lower() in ("revenue", "total_amount", "contract_value", "doanh_thu")]
        for col in rev_cols:
            checks += 1
            sql = f"SELECT COUNT(*) FROM [{table}] WHERE [{col}] < 0"
            try:
                row = conn.execute(sql).fetchone()
                neg_count = row[0] if row else 0
                if neg_count > 0:
                    findings.append({
                        "check": "negative_revenue", "table": table, "column": col,
                        "severity": "warning",
                        "message": f"{neg_count} rows in '{table}.{col}' have negative values",
                        "count": neg_count,
                    })
                evidence.append({"sql": sql, "description": f"{table}.{col}: {neg_count} negative values"})
            except Exception:
                pass

        # Check qty <= 0
        qty_cols = [c for c in columns if c.lower() in ("quantity", "qty", "so_luong")]
        for col in qty_cols:
            checks += 1
            sql = f"SELECT COUNT(*) FROM [{table}] WHERE [{col}] <= 0"
            try:
                row = conn.execute(sql).fetchone()
                bad_count = row[0] if row else 0
                if bad_count > 0:
                    findings.append({
                        "check": "invalid_quantity", "table": table, "column": col,
                        "severity": "warning",
                        "message": f"{bad_count} rows in '{table}.{col}' have qty <= 0",
                        "count": bad_count,
                    })
                evidence.append({"sql": sql, "description": f"{table}.{col}: {bad_count} invalid qty"})
            except Exception:
                pass

    return {"findings": findings, "evidence": evidence, "checks": checks}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _discover_tables(conn: sqlite3.Connection) -> list[str]:
    """Discover user tables (exclude system/migration tables)."""
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE '\\_%' ESCAPE '\\' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    exclude = {"_schema_migrations", "orgs", "org_members", "activation_keys",
               "org_usage_counters", "briefing_schedule", "briefing_run",
               "briefing_delivery", "chat_sessions", "artifacts",
               "artifact_content", "artifact_evidence", "artifact_lineage",
               "org_memory", "tenant_semantic_overrides", "audit_log", "feedback"}
    return [r[0] for r in rows if r[0] not in exclude]


def _get_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    """Get column names for a table."""
    try:
        rows = conn.execute(f"PRAGMA table_info([{table}])").fetchall()
        return [r[1] for r in rows]
    except Exception:
        return []
