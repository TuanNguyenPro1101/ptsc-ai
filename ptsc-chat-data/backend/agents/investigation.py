"""Investigation Agent — constrained period-over-period variance analysis.

Workflow (NO multi-hop/decomposer):
1. Parse metric + period (deterministic)
2. Compute variance current vs previous period (deterministic SQL)
3. Top contributors by dimension (deterministic breakdown)
4. RAG evidence (fusion.py/document_store if ENABLE_RAG=true)
5. insight.py narrate: findings + causes + recommendations
6. Create artifact(type='investigation')
"""

from __future__ import annotations

import sqlite3
from calendar import monthrange
from datetime import datetime, timezone
from typing import Any

from artifact_store import create_artifact
from cache import CACHE_KEY_VERSION
from config import settings
from request_context import get_current_org_id
from semantic import field_label
from workspace_dataset import resolve_workspace_db_path

_INVESTIGATION_METRIC_SOURCES: dict[str, dict[str, tuple[str, str, str]]] = {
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
    },
    "mechanical_manufacturing": {
        "revenue": ("fact_sales_order", "revenue", "order_date"),
        "sales_revenue": ("fact_sales_order", "revenue", "order_date"),
        "doanh_thu": ("fact_sales_order", "revenue", "order_date"),
        "downtime_hours_by_reason": ("fact_downtime", "duration_minutes", "incident_date"),
        "downtime_hours": ("fact_downtime", "duration_minutes", "incident_date"),
        "defect_qty": ("fact_production_run", "defect_qty", "run_date"),
        "production": ("fact_production_run", "actual_qty", "run_date"),
        "actual_qty": ("fact_production_run", "actual_qty", "run_date"),
        "san_luong": ("fact_production_run", "actual_qty", "run_date"),
    },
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


def _get_template(conn: sqlite3.Connection) -> str:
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


def _normalize_metric(metric: str) -> str:
    return str(metric or "").strip().lower().replace(" ", "_")


def _supported_metric_map(template: str) -> dict[str, tuple[str, str, str]]:
    return _INVESTIGATION_METRIC_SOURCES.get(str(template or "").strip(), _INVESTIGATION_METRIC_SOURCES["heavy_industry"])


def resolve_investigation_metric_source(template: str, metric: str) -> tuple[str, str, str] | None:
    return _supported_metric_map(template).get(_normalize_metric(metric))


def investigation_supported(template: str, metric: str) -> bool:
    return resolve_investigation_metric_source(template, metric) is not None


def _month_bounds(year: int, month: int) -> tuple[str, str]:
    last_day = monthrange(year, month)[1]
    return f"{year}-{month:02d}-01", f"{year}-{month:02d}-{last_day:02d}"


def _parse_period(period: str) -> tuple[str, str, str, str]:
    """Parse period string and return (current_start, current_end, prev_start, prev_end).

    Supports: 'Q1 2024', '2024-Q1', 'tháng 3/2024', '03/2024', '2024'.
    Returns ISO date strings.
    """
    import re
    period = period.strip()

    # Quarter patterns
    q_match = re.match(r"Q(\d)\s*(\d{4})", period, re.IGNORECASE) or \
              re.match(r"(\d{4})[-\s]*Q(\d)", period, re.IGNORECASE) or \
              re.match(r"quý\s*(\d)\s*(\d{4})", period, re.IGNORECASE)
    if q_match:
        groups = q_match.groups()
        if groups[0].isdigit() and len(groups[0]) == 4:
            year, quarter = int(groups[0]), int(groups[1])
        else:
            quarter, year = int(groups[0]), int(groups[1])
        q_start_month = (quarter - 1) * 3 + 1
        q_end_month = q_start_month + 2
        curr_start = f"{year}-{q_start_month:02d}-01"
        _, curr_end = _month_bounds(year, q_end_month)

        # Previous quarter
        prev_q = quarter - 1 if quarter > 1 else 4
        prev_year = year if quarter > 1 else year - 1
        prev_start_month = (prev_q - 1) * 3 + 1
        prev_end_month = prev_start_month + 2
        prev_start = f"{prev_year}-{prev_start_month:02d}-01"
        _, prev_end = _month_bounds(prev_year, prev_end_month)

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
        curr_start, curr_end = _month_bounds(year, month)

        prev_month = month - 1 if month > 1 else 12
        prev_year = year if month > 1 else year - 1
        prev_start, prev_end = _month_bounds(prev_year, prev_month)

        return curr_start, curr_end, prev_start, prev_end

    # Year pattern
    y_match = re.match(r"(\d{4})", period)
    if y_match:
        year = int(y_match.group(1))
        return f"{year}-01-01", f"{year}-12-31", f"{year-1}-01-01", f"{year-1}-12-31"

    raise ValueError("unrecognized_period")


def _compute_variance(conn: Any, table: str, value_col: str, date_col: str,
                       curr_start: str, curr_end: str, prev_start: str, prev_end: str) -> dict[str, Any]:
    """Compute period-over-period variance using deterministic SQL."""
    quoted_table = _quote_ident(table)
    quoted_date = _quote_ident(date_col)
    quoted_value = _quote_ident(value_col)
    sql = f"""
        SELECT
            COALESCE(SUM(CASE WHEN {quoted_date} BETWEEN '{curr_start}' AND '{curr_end}' THEN {quoted_value} ELSE 0 END), 0) AS current_value,
            COALESCE(SUM(CASE WHEN {quoted_date} BETWEEN '{prev_start}' AND '{prev_end}' THEN {quoted_value} ELSE 0 END), 0) AS previous_value,
            SUM(CASE WHEN {quoted_date} BETWEEN '{curr_start}' AND '{curr_end}' AND {quoted_value} IS NOT NULL THEN 1 ELSE 0 END) AS current_contributing_rows,
            SUM(CASE WHEN {quoted_date} BETWEEN '{prev_start}' AND '{prev_end}' AND {quoted_value} IS NOT NULL THEN 1 ELSE 0 END) AS previous_contributing_rows
        FROM {quoted_table}
        WHERE {quoted_date} BETWEEN '{prev_start}' AND '{curr_end}'
    """
    try:
        row = conn.execute(sql).fetchone()
        current_contributing_rows = int(row["current_contributing_rows"] or 0)
        previous_contributing_rows = int(row["previous_contributing_rows"] or 0)
        if current_contributing_rows == 0:
            return {
                "error": "no_data",
                "message": "Kỳ được chọn chưa có dữ liệu cho chỉ số này.",
                "sql": sql,
                "current_contributing_rows": current_contributing_rows,
                "previous_contributing_rows": previous_contributing_rows,
            }
        if previous_contributing_rows == 0:
            # Current window has data but there is no prior-period baseline, so a
            # period-over-period variance is undefined. Abstain instead of emitting a
            # misleading "giảm 0.0% — kỳ trước: 0" (the same fail-open F2 targets, on
            # the first period of imported data / a sparse prior window).
            return {
                "error": "no_prior_baseline",
                "message": "Kỳ trước chưa có dữ liệu để so sánh biến động cho chỉ số này.",
                "sql": sql,
                "current_contributing_rows": current_contributing_rows,
                "previous_contributing_rows": previous_contributing_rows,
            }
        current = float(row["current_value"] or 0)
        previous = float(row["previous_value"] or 0)
        abs_change = current - previous
        pct_change = ((abs_change / previous) * 100) if previous != 0 else None
        return {
            "current_value": current,
            "previous_value": previous,
            "absolute_change": abs_change,
            "percent_change": round(pct_change, 2) if pct_change is not None else None,
            "sql": sql,
            "current_contributing_rows": current_contributing_rows,
            "previous_contributing_rows": previous_contributing_rows,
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

    def _dimension_rank(col: str) -> tuple[int, int, str]:
        lowered = col.lower()
        if lowered.endswith("_name") or lowered == "name":
            return (0, 0, lowered)
        if lowered.endswith("_label"):
            return (0, 1, lowered)
        if lowered.endswith("_code"):
            return (1, 0, lowered)
        if lowered.endswith("_id"):
            return (2, 0, lowered)
        return (1, 1, lowered)

    dim_col = sorted(dim_candidates, key=_dimension_rank)[0]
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
                "dimension_label": field_label(dim_col),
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

    def _run(conn: Any) -> tuple[str, dict[str, Any], list[dict[str, Any]], str, str]:
        template = str(template_slug or "").strip() or _get_template(conn)
        source = resolve_investigation_metric_source(template, metric)
        if source is None:
            return template, {"error": "unsupported_metric", "message": f"Investigation chưa hỗ trợ chỉ số '{metric}'."}, [], "", ""
        table, value_col, date_col = source

        if not _table_exists(conn, table, connector=connector):
            return template, {"error": f"Table '{table}' not found for metric '{metric}' in template '{template}'"}, [], "", ""

        try:
            curr_start, curr_end, prev_start, prev_end = _parse_period(period)
        except ValueError:
            return template, {
                "error": "unrecognized_period",
                "message": "Định dạng kỳ chưa được nhận diện. Vui lòng nhập theo dạng Quý 1 2024, 05/2026 hoặc 2026.",
            }, [], "", ""
        variance = _compute_variance(conn, table, value_col, date_col, curr_start, curr_end, prev_start, prev_end)
        contributors = _top_contributors(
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
        return template, variance, contributors, prev_start, prev_end

    if connector == "postgres":
        with _connect_postgres(resolved_tenant) as conn:
            template, variance, contributors, prev_start, prev_end = _run(conn)
    else:
        conn = _connect_tenant_db(resolved_db_path)
        try:
            template, variance, contributors, prev_start, prev_end = _run(conn)
        finally:
            conn.close()

    if "error" in variance:
        return variance

    # 3. RAG evidence
    rag_evidence = _fetch_rag_evidence(metric, period)

    # 4. Build narrative
    metric_label = field_label(metric)
    metric_headline = metric_label[:1].upper() + metric_label[1:] if metric_label else metric
    pct_change = variance.get("percent_change")
    direction = "tăng" if (pct_change or 0) > 0 else "giảm"
    if pct_change is None:
        narrative = (
            f"{metric_headline} thay đổi {variance['absolute_change']:,.0f} "
            f"so với kỳ trước ({prev_start} → {prev_end}), nhưng không thể tính phần trăm vì kỳ trước có giá trị gốc bằng 0. "
            f"Giá trị kỳ hiện tại: {variance['current_value']:,.0f}, kỳ trước: {variance['previous_value']:,.0f}."
        )
    else:
        narrative = (
            f"{metric_headline} {direction} {abs(pct_change):.1f}% "
            f"so với kỳ trước ({prev_start} → {prev_end}). "
            f"Giá trị kỳ hiện tại: {variance['current_value']:,.0f}, kỳ trước: {variance['previous_value']:,.0f}."
        )
    if contributors:
        top = contributors[0]
        dimension_label = str(top.get("dimension_label") or field_label(str(top.get("dimension") or ""))).strip()
        narrative += f" Yếu tố đóng góp lớn nhất: {top['value']} ({dimension_label}) với biến động {top['change']:,.0f}."

    # Recommendations
    recommendations = []
    if pct_change is not None and pct_change < -10:
        recommendations.append(f"Xem xét nguyên nhân {metric} giảm mạnh trong kỳ {period}")
    if contributors:
        recommendations.append(f"Phân tích chi tiết {contributors[0]['dimension']} = '{contributors[0]['value']}'")
    if rag_evidence:
        recommendations.append("Tham khảo tài liệu nội bộ liên quan đã được trích dẫn")

    return {
        "metric": metric,
        "period": period,
        "template": template,
        "variance": variance,
        "contributors": contributors,
        "rag_evidence": rag_evidence,
        "narrative": narrative,
        "recommendations": recommendations,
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

    finding_headline = (
        f"{field_label(results['metric'])} thay đổi {results['variance']['absolute_change']:,.0f} so với kỳ trước; không tính % vì kỳ trước bằng 0"
        if results["variance"].get("percent_change") is None
        else (
            f"{field_label(results['metric'])} {'tăng' if results['variance']['percent_change'] > 0 else 'giảm'} "
            f"{abs(results['variance']['percent_change']):.1f}% so với kỳ trước"
        )
    )
    artifact = create_artifact(
        type="investigation",
        title=f"Investigation: {results['metric']} — {results['period']}",
        summary=results["narrative"],
        content_json={
            "narrative": results["narrative"],
            "findings": [finding_headline] + [
                f"Top contributor: {c['value']} ({str(c.get('dimension_label') or field_label(str(c.get('dimension') or '')))}), change: {c['change']:,.0f}"
                for c in results.get("contributors", [])[:3]
            ],
            "recommendations": results.get("recommendations", []),
            "variance": results["variance"],
            "contributors": results["contributors"],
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
