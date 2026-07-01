"""Investigation Agent — constrained period-over-period variance analysis.

Workflow (single-hop only):
1. Parse metric + period (deterministic)
2. Compute variance current vs previous period (deterministic SQL)
3. Additive driver decomposition + classified evidence (degrade-safe)
4. RAG evidence (fusion.py/document_store if ENABLE_RAG=true)
5. Deterministic narrative + recommendations
6. Create artifact(type='investigation')
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any

from artifact_store import create_artifact
from agents.investigation_decomposition import DriverContribution, rank_drivers
from agents.investigation_evidence import EvidenceBundle, gather_evidence
from cache import CACHE_KEY_VERSION
from config import settings
from request_context import get_current_org_id
from workspace_dataset import resolve_workspace_db_path

_GROUP_COLUMNS_BY_TABLE: dict[str, tuple[str, ...]] = {
    "fact_production_run": ("machine_id", "product_id", "shift"),
    "fact_sales_order": ("product_id", "customer_id", "channel"),
    "fact_downtime": ("machine_id", "reason_code", "shift"),
    "fact_inventory_on_hand": ("product_id",),
    "fact_ar_aging": ("customer_id", "bucket"),
    "fact_project_finance": ("project_id",),
    "fact_contract_billing": ("contract_id",),
}


def _connect_tenant_db(db_path: str | None = None) -> sqlite3.Connection:
    path = db_path or settings.DB_PATH
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def _is_postgres() -> bool:
    return str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres"


def _connect_postgres(tenant_id: str):
    from postgres_pool import acquire

    database_url = str(settings.DATABASE_URL or "").strip()
    if not database_url:
        raise RuntimeError("Investigation requires DATABASE_URL when DATA_CONNECTOR=postgres")
    return acquire(database_url, org_id=tenant_id, include_public=False)


def _quote_ident(identifier: str) -> str:
    return '"' + str(identifier or "").replace('"', '""') + '"'


def _table_exists(conn: Any, table: str, *, connector: str) -> bool:
    if connector == "postgres":
        row = conn.execute(
            """
            SELECT EXISTS (
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = current_schema()
                  AND table_name = %s
            ) AS present
            """,
            (table,),
        ).fetchone()
        return bool(row and row["present"])
    return bool(
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (table,),
        ).fetchone()
    )


def _get_template(conn: Any) -> str:
    # Use request context first (most reliable — set by middleware per-request)
    try:
        from metric_registry import get_current_org_template
        template = get_current_org_template()
        if template and template != "heavy_industry":
            return template
        # If heavy_industry, still verify via DB in case context is default
        if template == "heavy_industry":
            org_id = get_current_org_id()
            if not org_id or org_id == "default":
                return template
    except Exception:
        pass
    # Fallback: query DB filtered by current org_id
    try:
        org_id = get_current_org_id()
        if org_id and org_id != "default":
            row = conn.execute(
                "SELECT industry FROM orgs WHERE org_id = ? LIMIT 1", (org_id,)
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT industry FROM orgs ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
        if row:
            return str(row[0] or "heavy_industry").strip()
    except Exception:
        pass
    return "heavy_industry"


def _resolve_metric_table(template: str, metric: str) -> tuple[str, str, str]:
    """Resolve metric to (table, value_column, date_column) based on template.

    Returns best-effort mapping for common KPIs across templates.
    """
    # Common mappings per template — table names must match templates/*/schema.sql exactly
    mappings: dict[str, dict[str, tuple[str, str, str]]] = {
        "heavy_industry": {
            "revenue": ("fact_project_finance", "revenue", "period_date"),
            "cost": ("fact_project_finance", "cost", "period_date"),
            "profit": ("fact_project_finance", "profit", "period_date"),
            "contract_value": ("fact_contract_billing", "installment_amount", "due_date"),
        },
        "commerce_logistics": {
            "revenue": ("fact_sales", "total_amount", "order_date"),
            "cost": ("fact_sales", "cost", "order_date"),
            "quantity": ("fact_sales", "quantity", "order_date"),
        },
        "real_estate_services": {
            "revenue": ("fact_transactions", "amount", "transaction_date"),
            "occupancy": ("fact_occupancy", "occupancy_rate", "period_date"),
        },
        "mechanical_manufacturing": {
            # Table names match templates/mechanical_manufacturing/schema.sql
            "revenue": ("fact_sales_order", "revenue", "order_date"),
            "sales_revenue": ("fact_sales_order", "revenue", "order_date"),
            "doanh_thu": ("fact_sales_order", "revenue", "order_date"),
            "sales_by_customer": ("fact_sales_order", "revenue", "order_date"),
            "gross_margin_by_sku": ("fact_sales_order", "revenue", "order_date"),
            "cost": ("fact_production_run", "actual_qty", "run_date"),
            "production": ("fact_production_run", "actual_qty", "run_date"),
            "production_yield": ("fact_production_run", "actual_qty", "run_date"),
            "defect_rate": ("fact_production_run", "defect_qty", "run_date"),
            "san_luong": ("fact_production_run", "actual_qty", "run_date"),
            "downtime_hours_by_reason": ("fact_downtime", "duration_minutes", "incident_date"),
            "inventory": ("fact_inventory_on_hand", "qty_on_hand", "snapshot_date"),
            "inventory_on_hand_days": ("fact_inventory_on_hand", "qty_on_hand", "snapshot_date"),
            "wip_value": ("fact_inventory_on_hand", "qty_wip", "snapshot_date"),
            "ar_days_outstanding": ("fact_ar_aging", "outstanding_amount", "snapshot_date"),
        },
    }

    template_map = mappings.get(template, mappings["heavy_industry"])
    metric_lower = metric.lower().replace(" ", "_")

    if metric_lower in template_map:
        return template_map[metric_lower]

    # Fallback: try matching partial
    for key, val in template_map.items():
        if key in metric_lower or metric_lower in key:
            return val

    # Default fallback
    first = next(iter(template_map.values()), ("fact_project_finance", "revenue", "period_date"))
    return first


def _exclusive_end(iso_date: str) -> str:
    try:
        from datetime import date, timedelta

        return (date.fromisoformat(iso_date) + timedelta(days=1)).isoformat()
    except ValueError:
        return iso_date


def _drivers_to_contributors(drivers: list[DriverContribution]) -> list[dict[str, Any]]:
    return [
        {
            "dimension": driver.dimension,
            "value": driver.member,
            "current": driver.current_value,
            "previous": driver.previous_value,
            "change": driver.contribution,
            "share_pct": driver.share_pct,
            "evidence_sql": driver.evidence_sql,
        }
        for driver in drivers
    ]


def _evidence_bundle_payload(bundle: EvidenceBundle) -> dict[str, Any]:
    return {
        "items": [
            {
                "evidence_class": item.evidence_class,
                "statement": item.statement,
                "sql": item.sql,
                "document_ref": item.document_ref,
            }
            for item in bundle.items
        ],
        "data_health_exclusions": list(bundle.data_health_exclusions),
        "missing": list(bundle.missing),
    }


def _parse_period(period: str) -> tuple[str, str, str, str]:
    """Parse period string and return (current_start, current_end, prev_start, prev_end).

    Supports: 'Q1 2024', '2024-Q1', 'tháng 3/2024', '03/2024', '2024'.
    Returns ISO date strings.
    """
    import re
    period = period.strip()

    # Quarter patterns
    q_match = re.match(r"Q(\d)\s*(\d{4})", period, re.IGNORECASE) or \
              re.match(r"(\d{4})[-\s]*Q(\d)", period, re.IGNORECASE)
    if q_match:
        groups = q_match.groups()
        if groups[0].isdigit() and len(groups[0]) == 4:
            year, quarter = int(groups[0]), int(groups[1])
        else:
            quarter, year = int(groups[0]), int(groups[1])
        q_start_month = (quarter - 1) * 3 + 1
        q_end_month = q_start_month + 2
        curr_start = f"{year}-{q_start_month:02d}-01"
        if q_end_month in (1, 3, 5, 7, 8, 10, 12):
            curr_end = f"{year}-{q_end_month:02d}-31"
        elif q_end_month in (4, 6, 9, 11):
            curr_end = f"{year}-{q_end_month:02d}-30"
        else:
            curr_end = f"{year}-{q_end_month:02d}-28"

        # Previous quarter
        prev_q = quarter - 1 if quarter > 1 else 4
        prev_year = year if quarter > 1 else year - 1
        prev_start_month = (prev_q - 1) * 3 + 1
        prev_end_month = prev_start_month + 2
        prev_start = f"{prev_year}-{prev_start_month:02d}-01"
        if prev_end_month in (1, 3, 5, 7, 8, 10, 12):
            prev_end = f"{prev_year}-{prev_end_month:02d}-31"
        elif prev_end_month in (4, 6, 9, 11):
            prev_end = f"{prev_year}-{prev_end_month:02d}-30"
        else:
            prev_end = f"{prev_year}-{prev_end_month:02d}-28"

        return curr_start, curr_end, prev_start, prev_end

    # Month pattern: 'tháng 3/2024', '03/2024', '2024-03'
    m_match = re.match(r"(?:tháng\s*)?(\d{1,2})\s*/\s*(\d{4})", period, re.IGNORECASE) or \
              re.match(r"(\d{4})-(\d{1,2})", period)
    if m_match:
        groups = m_match.groups()
        if len(groups[0]) == 4:
            year, month = int(groups[0]), int(groups[1])
        else:
            month, year = int(groups[0]), int(groups[1])
        curr_start = f"{year}-{month:02d}-01"
        if month in (1, 3, 5, 7, 8, 10, 12):
            curr_end = f"{year}-{month:02d}-31"
        elif month in (4, 6, 9, 11):
            curr_end = f"{year}-{month:02d}-30"
        else:
            curr_end = f"{year}-{month:02d}-28"

        prev_month = month - 1 if month > 1 else 12
        prev_year = year if month > 1 else year - 1
        prev_start = f"{prev_year}-{prev_month:02d}-01"
        if prev_month in (1, 3, 5, 7, 8, 10, 12):
            prev_end = f"{prev_year}-{prev_month:02d}-31"
        elif prev_month in (4, 6, 9, 11):
            prev_end = f"{prev_year}-{prev_month:02d}-30"
        else:
            prev_end = f"{prev_year}-{prev_month:02d}-28"

        return curr_start, curr_end, prev_start, prev_end

    # Year pattern
    y_match = re.match(r"(\d{4})", period)
    if y_match:
        year = int(y_match.group(1))
        return f"{year}-01-01", f"{year}-12-31", f"{year-1}-01-01", f"{year-1}-12-31"

    # Default: last 30 days vs previous 30 days
    now = datetime.now(timezone.utc)
    from datetime import timedelta
    curr_end_dt = now
    curr_start_dt = now - timedelta(days=30)
    prev_end_dt = curr_start_dt - timedelta(days=1)
    prev_start_dt = prev_end_dt - timedelta(days=30)
    return (
        curr_start_dt.strftime("%Y-%m-%d"), curr_end_dt.strftime("%Y-%m-%d"),
        prev_start_dt.strftime("%Y-%m-%d"), prev_end_dt.strftime("%Y-%m-%d"),
    )


def _compute_variance(conn: Any, table: str, value_col: str, date_col: str,
                       curr_start: str, curr_end: str, prev_start: str, prev_end: str) -> dict[str, Any]:
    """Compute period-over-period variance using deterministic SQL."""
    quoted_table = _quote_ident(table)
    quoted_date = _quote_ident(date_col)
    quoted_value = _quote_ident(value_col)
    sql = f"""
        SELECT
            COALESCE(SUM(CASE WHEN {quoted_date} BETWEEN '{curr_start}' AND '{curr_end}' THEN {quoted_value} ELSE 0 END), 0) AS current_value,
            COALESCE(SUM(CASE WHEN {quoted_date} BETWEEN '{prev_start}' AND '{prev_end}' THEN {quoted_value} ELSE 0 END), 0) AS previous_value
        FROM {quoted_table}
        WHERE {quoted_date} BETWEEN '{prev_start}' AND '{curr_end}'
    """
    try:
        row = conn.execute(sql).fetchone()
        current = float(row["current_value"] or 0)
        previous = float(row["previous_value"] or 0)
        abs_change = current - previous
        pct_change = ((abs_change / previous) * 100) if previous != 0 else 0.0
        return {
            "current_value": current,
            "previous_value": previous,
            "absolute_change": abs_change,
            "percent_change": round(pct_change, 2),
            "sql": sql,
        }
    except Exception as e:
        return {"current_value": 0, "previous_value": 0, "absolute_change": 0, "percent_change": 0, "sql": sql, "error": str(e)}


def _top_contributors(conn: Any, table: str, value_col: str, date_col: str,
                       curr_start: str, curr_end: str, prev_start: str, prev_end: str,
                       template: str, *, connector: str = "sqlite") -> list[dict[str, Any]]:
    """Find top contributors to the variance by dimension."""
    # Try to find a dimension column (project, customer, product, etc.)
    try:
        if connector == "postgres":
            rows = conn.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = %s
                ORDER BY ordinal_position
                """,
                (table,),
            ).fetchall()
            cols = [str(row["column_name"]) for row in rows]
        else:
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({_quote_ident(table)})").fetchall()]
    except Exception:
        return []

    dim_candidates = [c for c in cols if any(
        dim in c.lower()
        for dim in (
            "project", "customer", "product", "machine", "reason", "shift",
            "category", "channel", "region", "department",
        )
    ) and c.lower() != date_col.lower() and c.lower() != value_col.lower()]

    if not dim_candidates:
        return []

    dim_col = dim_candidates[0]
    quoted_table = _quote_ident(table)
    quoted_date = _quote_ident(date_col)
    quoted_value = _quote_ident(value_col)
    quoted_dimension = _quote_ident(dim_col)
    current_expr = f"SUM(CASE WHEN {quoted_date} BETWEEN '{curr_start}' AND '{curr_end}' THEN {quoted_value} ELSE 0 END)"
    previous_expr = f"SUM(CASE WHEN {quoted_date} BETWEEN '{prev_start}' AND '{prev_end}' THEN {quoted_value} ELSE 0 END)"
    change_expr = f"{current_expr} - {previous_expr}"

    sql = f"""
        SELECT
            {quoted_dimension} AS dimension_value,
            {current_expr} AS current_val,
            {previous_expr} AS previous_val,
            {change_expr} AS change
        FROM {quoted_table}
        WHERE {quoted_date} BETWEEN '{prev_start}' AND '{curr_end}'
        GROUP BY {quoted_dimension}
        ORDER BY ABS({change_expr}) DESC
        LIMIT 5
    """
    try:
        rows = conn.execute(sql).fetchall()
        return [
            {
                "dimension": dim_col,
                "value": row["dimension_value"],
                "current": float(row["current_val"] or 0),
                "previous": float(row["previous_val"] or 0),
                "change": float(row["change"] or 0),
            }
            for row in rows
        ]
    except Exception:
        return []


def _fetch_rag_evidence(metric: str, period: str) -> list[dict[str, Any]]:
    """Fetch RAG evidence related to the metric and period."""
    if not settings.ENABLE_RAG:
        return []
    try:
        from document_store import search_documents
        query = f"{metric} {period} thay đổi biến động"
        results = search_documents(query, top_k=3)
        return [
            {"source_type": "rag", "source_ref": r.get("doc_id", ""),
             "citation": r.get("citation", ""), "confidence": r.get("score", 0.0)}
            for r in results
        ]
    except Exception:
        return []


def _search_rag_hits(metric: str, period: str) -> list[dict[str, Any]]:
    if not settings.ENABLE_RAG:
        return []
    try:
        from document_store import search_documents

        query = f"{metric} {period} thay đổi biến động"
        return search_documents(query, top_k=3) or []
    except Exception:
        return []


def run_investigation(
    *,
    metric: str,
    period: str,
    db_path: str | None = None,
    tenant_id: str | None = None,
    template_slug: str | None = None,
) -> dict[str, Any]:
    """Run a constrained investigation and return structured findings."""
    resolved_tenant = tenant_id or get_current_org_id("default")
    connector = "postgres" if _is_postgres() else "sqlite"
    resolved_db_path = db_path
    if connector == "sqlite" and not resolved_db_path:
        resolved_db_path = resolve_workspace_db_path(str(settings.DB_PATH or ""), resolved_tenant)

    def _run(conn: Any) -> tuple[str, dict[str, Any], list[dict[str, Any]], dict[str, Any], str, str]:
        template = str(template_slug or "").strip() or _get_template(conn)
        table, value_col, date_col = _resolve_metric_table(template, metric)

        if not _table_exists(conn, table, connector=connector):
            return (
                template,
                {"error": f"Table '{table}' not found for metric '{metric}' in template '{template}'"},
                [],
                {"degraded": True, "degrade_reason": "missing_metric_table", "driver_decomposition": [], "evidence_bundle": _evidence_bundle_payload(EvidenceBundle(items=(), data_health_exclusions=(), missing=("không có dữ liệu nền",)))},
                "",
                "",
            )

        curr_start, curr_end, prev_start, prev_end = _parse_period(period)
        variance = _compute_variance(conn, table, value_col, date_col, curr_start, curr_end, prev_start, prev_end)
        baseline_contributors = _top_contributors(
            conn,
            table,
            value_col,
            date_col,
            curr_start,
            curr_end,
            prev_start,
            prev_end,
            template,
            connector=connector,
        )
        enrichment: dict[str, Any] = {
            "degraded": False,
            "degrade_reason": "",
            "driver_decomposition": [],
            "evidence_bundle": _evidence_bundle_payload(
                EvidenceBundle(items=(), data_health_exclusions=(), missing=())
            ),
        }
        contributors = baseline_contributors
        try:
            group_columns = _GROUP_COLUMNS_BY_TABLE.get(table, ())
            if group_columns:
                period_current = (curr_start, _exclusive_end(curr_end))
                period_previous = (prev_start, _exclusive_end(prev_end))

                def _run_sql(sql: str) -> list[dict[str, Any]]:
                    rows = conn.execute(sql).fetchall()
                    return [dict(row) for row in rows]

                drivers = rank_drivers(
                    table=table,
                    value_column=value_col,
                    date_column=date_col,
                    group_columns=group_columns,
                    period_current=period_current,
                    period_previous=period_previous,
                    run_sql=_run_sql,
                )
                if drivers:
                    contributors = _drivers_to_contributors(drivers)
                evidence_bundle = gather_evidence(
                    org_id=resolved_tenant,
                    template=template,
                    metric_id=metric,
                    drivers=drivers,
                    involved_tables=(table,),
                    period_label=period,
                    data_health_findings=None,
                    rag_search=lambda query: _search_rag_hits(metric, period),
                )
                enrichment = {
                    "degraded": False,
                    "degrade_reason": "",
                    "driver_decomposition": contributors,
                    "evidence_bundle": _evidence_bundle_payload(evidence_bundle),
                }
        except Exception as exc:
            enrichment = {
                "degraded": True,
                "degrade_reason": str(exc),
                "driver_decomposition": [],
                "evidence_bundle": _evidence_bundle_payload(
                    EvidenceBundle(
                        items=(),
                        data_health_exclusions=(),
                        missing=("enrichment_failed",),
                    )
                ),
            }
        return template, variance, contributors, enrichment, prev_start, prev_end

    if connector == "postgres":
        with _connect_postgres(resolved_tenant) as conn:
            template, variance, contributors, enrichment, prev_start, prev_end = _run(conn)
    else:
        conn = _connect_tenant_db(resolved_db_path)
        try:
            template, variance, contributors, enrichment, prev_start, prev_end = _run(conn)
        finally:
            conn.close()

    if "error" in variance:
        return variance

    # 3. RAG evidence
    rag_evidence = _fetch_rag_evidence(metric, period)

    # 4. Build narrative
    direction = "tăng" if variance["percent_change"] > 0 else "giảm"
    narrative = (
        f"{metric.capitalize()} {direction} {abs(variance['percent_change']):.1f}% "
        f"so với kỳ trước ({prev_start} → {prev_end}). "
        f"Giá trị kỳ hiện tại: {variance['current_value']:,.0f}, kỳ trước: {variance['previous_value']:,.0f}."
    )
    if contributors:
        top = contributors[0]
        narrative += f" Yếu tố đóng góp lớn nhất: {top['value']} ({top['dimension']}) với biến động {top['change']:,.0f}."

    # Recommendations
    recommendations = []
    if variance["percent_change"] < -10:
        recommendations.append(f"Xem xét nguyên nhân {metric} giảm mạnh trong kỳ {period}")
    if contributors:
        recommendations.append(f"Phân tích chi tiết {contributors[0]['dimension']} = '{contributors[0]['value']}'")
    if rag_evidence:
        recommendations.append("Tham khảo tài liệu nội bộ liên quan đã được trích dẫn")
    if enrichment["degraded"]:
        recommendations.append("Kiểm tra bổ sung driver/evidence vì lớp enrichment đã degrade an toàn.")

    return {
        "metric": metric,
        "period": period,
        "template": template,
        "variance": variance,
        "contributors": contributors,
        "rag_evidence": rag_evidence,
        "narrative": narrative,
        "recommendations": recommendations,
        "degraded": bool(enrichment["degraded"]),
        "degrade_reason": str(enrichment["degrade_reason"] or ""),
        "driver_decomposition": list(enrichment["driver_decomposition"] or []),
        "evidence_bundle": dict(enrichment["evidence_bundle"] or {}),
        "tenant_id": resolved_tenant,
        "connector": connector,
    }


def run_and_create_artifact(
    *,
    metric: str,
    period: str,
    db_path: str | None = None,
    tenant_id: str | None = None,
    template_slug: str | None = None,
) -> dict[str, Any]:
    """Run investigation and persist as an artifact."""
    results = run_investigation(
        metric=metric,
        period=period,
        db_path=db_path,
        tenant_id=tenant_id,
        template_slug=template_slug,
    )

    if "error" in results:
        return results

    # Build evidence
    evidence: list[dict[str, Any]] = []
    # SQL evidence
    if results["variance"].get("sql"):
        evidence.append({
            "source_type": "sql",
            "source_ref": results["variance"]["sql"],
            "citation": f"Variance SQL: {results['metric']} period {results['period']}",
            "confidence": 1.0,
        })
    # RAG evidence
    for rag in results.get("rag_evidence", []):
        evidence.append(rag)

    lineage = {
        "query_id": f"inv_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}",
        "semantic_version": CACHE_KEY_VERSION,
        "dataset_version": results["template"],
        "cache_key": CACHE_KEY_VERSION,
        "prompt_version": "investigation-v1",
    }

    artifact = create_artifact(
        type="investigation",
        title=f"Investigation: {results['metric']} — {results['period']}",
        summary=results["narrative"],
        content_json={
            "narrative": results["narrative"],
            "findings": [
                f"{results['metric']} {'tăng' if results['variance']['percent_change'] > 0 else 'giảm'} "
                f"{abs(results['variance']['percent_change']):.1f}% so với kỳ trước",
            ] + [
                f"Top contributor: {c['value']} ({c['dimension']}), change: {c['change']:,.0f}"
                for c in results.get("contributors", [])[:3]
            ],
            "recommendations": results.get("recommendations", []),
            "variance": results["variance"],
            "contributors": results["contributors"],
            "degraded": bool(results.get("degraded")),
            "degrade_reason": results.get("degrade_reason", ""),
            "driver_decomposition": results.get("driver_decomposition", []),
            "evidence_bundle": results.get("evidence_bundle", {}),
        },
        generated_by_capability="business_investigation",
        model="deterministic+rag",
        prompt_version="investigation-v1",
        evidence=evidence,
        lineage=lineage,
        tenant_id=str(results["tenant_id"]),
        created_by="agent:investigation",
    )

    return artifact.to_dict()
