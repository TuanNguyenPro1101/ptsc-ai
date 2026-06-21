"""Investigation Agent — constrained period-over-period variance + single-hop driver
decomposition with classified evidence, bounded and degrade-safe execution.

Workflow (NO multi-hop / NO query decomposer):
1. Parse metric + period (deterministic)
2. PG-safe variance current vs previous (deterministic SQL via ``data_connector``)
3. Single-hop driver decomposition + ranking (``investigation_decomposition.rank_drivers``)
4. Classified evidence: observed / inferred / unknown + RAG + data-health exclusion
   (``investigation_evidence.gather_evidence`` — reuses Brief C ``DataIssue``)
5. 6-part output (Observed / Drivers / Evidence / Confidence / Actions / Unknowns)
6. Create artifact(type='investigation') — ADDITIVE to the existing artifact shape.

Guarantees:
- **No LLM-invented numbers** — every figure comes from guarded, deterministic SQL.
- **Postgres-safe** — all SQL goes through ``data_connector`` (portable ANSI strings,
  double-quoted identifiers, half-open date windows; no PRAGMA / sqlite_master / ``[]``).
- **Bounded** — <=3 drivers, <=3 actions, a query-count cap and a wall-clock budget.
- **Degrade-to-original** — any failure/timeout in the enrichment layer returns the
  baseline variance answer UNCORRUPTED (never a half-built artifact).
"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from artifact_store import create_artifact
from cache import CACHE_KEY_VERSION
from config import settings
from data_connector import build_data_connector
from request_context import get_current_org_id
from template_profile import profile_for

from agents.investigation_decomposition import DriverContribution, rank_drivers
from agents.investigation_evidence import EvidenceBundle, gather_evidence

# Single-hop dimension columns per fact table (Postgres-safe; introspection-free —
# verified against templates/*/schema.sql). At most 3 compatible dims each.
_GROUP_COLUMNS_BY_TABLE: dict[str, tuple[str, ...]] = {
    # mechanical_manufacturing (pilot)
    "fact_production_run": ("machine_id", "product_id", "shift"),
    "fact_sales_order": ("product_id", "customer_id", "channel"),
    "fact_downtime": ("machine_id", "reason_code", "shift"),
    "fact_inventory_on_hand": ("product_id",),
    "fact_ar_aging": ("customer_id", "bucket"),
    # heavy_industry (keeps existing investigation coverage)
    "fact_project_finance": ("project_id",),
    "fact_contract_billing": ("contract_id",),
}

_MAX_DRIVERS = 3
_MAX_ACTIONS = 3
_QUERY_CAP = 12            # hard cap on guarded SQL queries per investigation
_WALLCLOCK_BUDGET_S = 12.0  # degrade-to-original beyond this


class _Budget:
    """Cooperative query-count + wall-clock guard. Raises to trigger degrade."""

    def __init__(self, query_cap: int, deadline: float) -> None:
        self.queries = 0
        self.query_cap = query_cap
        self.deadline = deadline

    def tick(self) -> None:
        self.queries += 1
        if self.queries > self.query_cap:
            raise RuntimeError(f"investigation query cap ({self.query_cap}) exceeded")
        if time.monotonic() > self.deadline:
            raise TimeoutError("investigation wall-clock budget exceeded")


def _make_run_sql(db_path: str | None, budget: _Budget) -> Callable[[str], list[dict[str, Any]]]:
    """Build a PG-safe SQL runner over ``data_connector`` (mirrors dashboard.py).

    A fresh connector per call keeps each ``asyncio.run`` event loop self-contained
    (the run_investigation entrypoints are sync and dispatched via ``to_thread``).
    """

    connector_type = str(getattr(settings, "DATA_CONNECTOR", "") or "sqlite").strip().lower() or "sqlite"
    resolved_path = db_path or str(getattr(settings, "DB_PATH", "") or "")

    def run_sql(sql: str) -> list[dict[str, Any]]:
        budget.tick()
        connector = build_data_connector(resolved_path, connector_type=connector_type)
        rows, _columns = asyncio.run(connector.execute(sql))
        return rows

    return run_sql


def _resolve_metric_table(template: str, metric: str) -> tuple[str, str, str]:
    metric_map = profile_for(template).metric_to_table
    metric_key = re.sub(r"[^a-z0-9]+", "_", str(metric or "").strip().lower()).strip("_")

    if metric_key in metric_map:
        return metric_map[metric_key]

    for key, spec in metric_map.items():
        if key in metric_key or metric_key in key:
            return spec

    raise ValueError(f"Unsupported metric '{metric}' for template '{template}'")


def _get_template(run_sql: Callable[[str], list[dict[str, Any]]], org_id: str) -> str:
    """Resolve the tenant template: request-context first, then the workspace ``orgs``
    table (PG-safe via run_sql), defaulting to heavy_industry."""

    try:
        from metric_registry import get_current_org_template
        template = get_current_org_template()
        if template and template != "heavy_industry":
            return template
    except Exception:
        template = "heavy_industry"

    # Fallback: query the workspace orgs table (covers tests / context-less calls).
    try:
        if org_id and org_id != "default":
            safe = org_id.replace("'", "''")
            rows = run_sql(f"SELECT industry FROM orgs WHERE org_id = '{safe}' LIMIT 1")
        else:
            rows = run_sql("SELECT industry FROM orgs ORDER BY created_at DESC LIMIT 1")
        if rows:
            industry = str(rows[0].get("industry") or "").strip()
            if industry:
                return industry
    except Exception:
        pass
    return template or "heavy_industry"


def _parse_period(period: str) -> tuple[str, str, str, str]:
    """Parse period string and return (current_start, current_end, prev_start, prev_end).

    Supports: 'Q1 2024', '2024-Q1', 'tháng 3/2024', '03/2024', '2024'.
    Returns INCLUSIVE-end ISO date strings (callers convert to half-open windows).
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
    curr_end_dt = now
    curr_start_dt = now - timedelta(days=30)
    prev_end_dt = curr_start_dt - timedelta(days=1)
    prev_start_dt = prev_end_dt - timedelta(days=30)
    return (
        curr_start_dt.strftime("%Y-%m-%d"), curr_end_dt.strftime("%Y-%m-%d"),
        prev_start_dt.strftime("%Y-%m-%d"), prev_end_dt.strftime("%Y-%m-%d"),
    )


def _exclusive_end(iso_date: str) -> str:
    """Convert an inclusive ISO end-date to a half-open exclusive bound (+1 day)."""
    try:
        return (date.fromisoformat(iso_date) + timedelta(days=1)).isoformat()
    except ValueError:
        return iso_date


def _quote_ident(identifier: str) -> str:
    return '"' + str(identifier).replace('"', '""') + '"'


def _compute_variance(
    run_sql: Callable[[str], list[dict[str, Any]]],
    table: str,
    value_col: str,
    date_col: str,
    period_current: tuple[str, str],
    period_previous: tuple[str, str],
) -> dict[str, Any]:
    """Portable, half-open period-over-period variance (Postgres + SQLite)."""

    t, v, d = _quote_ident(table), _quote_ident(value_col), _quote_ident(date_col)
    cur_s, cur_e = period_current
    prev_s, prev_e = period_previous
    sql = (
        f"SELECT "
        f"SUM(CASE WHEN {d} >= '{cur_s}' AND {d} < '{cur_e}' THEN {v} END) AS current_value, "
        f"SUM(CASE WHEN {d} >= '{prev_s}' AND {d} < '{prev_e}' THEN {v} END) AS previous_value "
        f"FROM {t} "
        f"WHERE {d} >= '{prev_s}' AND {d} < '{cur_e}'"
    )
    rows = run_sql(sql)
    row = rows[0] if rows else {}
    current = float(row.get("current_value") or 0)
    previous = float(row.get("previous_value") or 0)
    abs_change = current - previous
    pct_change = ((abs_change / previous) * 100) if previous != 0 else 0.0
    return {
        "current_value": current,
        "previous_value": previous,
        "absolute_change": abs_change,
        "percent_change": round(pct_change, 2),
        "sql": sql,
    }


def _contributors_from_drivers(drivers: list[DriverContribution]) -> list[dict[str, Any]]:
    """Map ranked drivers to the legacy ``contributors`` shape (backward compatible)."""
    return [
        {
            "dimension": driver.dimension,
            "value": driver.member,
            "current": driver.current_value,
            "previous": driver.previous_value,
            "change": driver.contribution,
        }
        for driver in drivers
    ]


def _confidence(
    drivers: list[DriverContribution],
    bundle: EvidenceBundle,
    variance: dict[str, Any],
) -> dict[str, str]:
    if not drivers or float(variance.get("current_value") or 0) == 0:
        return {"level": "low", "reason": "Chưa đủ dữ liệu để xác định driver rõ ràng."}
    if bundle.data_health_exclusions:
        return {"level": "medium", "reason": "Có vấn đề dữ liệu cần loại trừ trước khi kết luận."}
    top = drivers[0]
    if top.share_pct is not None and abs(top.share_pct) >= 50.0:
        return {"level": "high", "reason": "Một driver chiếm phần lớn thay đổi, bằng chứng từ SQL."}
    return {"level": "medium", "reason": "Thay đổi phân tán trên nhiều driver."}


def _actions(drivers: list[DriverContribution], metric: str) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = []
    for driver in drivers[:_MAX_ACTIONS]:
        share = "?" if driver.share_pct is None else f"{round(driver.share_pct, 1)}%"
        actions.append({
            "priority": "cao" if len(actions) == 0 else "trung bình",
            "owner_role": "COO / Quản đốc",
            "next_step": (
                f"Rà soát {driver.dimension} = '{driver.member}' — đóng góp {share} vào "
                f"thay đổi {metric}."
            ),
            "success_measure": f"Thu hẹp chênh lệch {metric} ở kỳ kế tiếp.",
        })
    return actions[:_MAX_ACTIONS]


def _rag_search(query: str) -> list[dict[str, Any]]:
    if not getattr(settings, "ENABLE_RAG", False):
        return []
    try:
        from document_store import search_documents
        return list(search_documents(query, top_k=3) or [])
    except Exception:
        return []


def _fetch_data_health_findings(org_id: str) -> list[dict[str, Any]] | None:
    try:
        from artifact_store import get_artifact, list_artifacts
        for item in list_artifacts(type="data_health", tenant_id=org_id):
            artifact_id = str(item.get("id") or "").strip()
            if not artifact_id:
                continue
            artifact = get_artifact(artifact_id, tenant_id=org_id)
            if artifact is not None:
                return list((getattr(artifact, "content", None) or {}).get("data_issues") or [])
    except Exception:
        return None
    return None


def run_investigation(
    *,
    metric: str,
    period: str,
    db_path: str | None = None,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Run a constrained, bounded, degrade-safe investigation and return findings."""
    resolved_tenant = tenant_id or get_current_org_id("default")
    budget = _Budget(_QUERY_CAP, time.monotonic() + _WALLCLOCK_BUDGET_S)
    run_sql = _make_run_sql(db_path, budget)

    template = _get_template(run_sql, resolved_tenant)
    try:
        table, value_col, date_col = _resolve_metric_table(template, metric)
    except ValueError as exc:
        return {"error": str(exc)}

    curr_start, curr_end, prev_start, prev_end = _parse_period(period)
    period_current = (curr_start, _exclusive_end(curr_end))
    period_previous = (prev_start, _exclusive_end(prev_end))

    # --- Baseline (must succeed; this is the degrade target) -------------------
    try:
        variance = _compute_variance(run_sql, table, value_col, date_col, period_current, period_previous)
    except Exception as exc:  # baseline failure -> structured error (as before)
        return {"error": f"variance computation failed: {exc}"}

    direction = "tăng" if variance["percent_change"] > 0 else "giảm"
    narrative = (
        f"{metric.capitalize()} {direction} {abs(variance['percent_change']):.1f}% "
        f"so với kỳ trước ({prev_start} → {prev_end}). "
        f"Giá trị kỳ hiện tại: {variance['current_value']:,.0f}, kỳ trước: {variance['previous_value']:,.0f}."
    )

    baseline = {
        "metric": metric,
        "period": period,
        "template": template,
        "variance": variance,
        "contributors": [],
        "rag_evidence": [],
        "narrative": narrative,
        "recommendations": [],
        "tenant_id": resolved_tenant,
        # 6-part (baseline-only fields populated on degrade)
        "observed": {k: variance[k] for k in ("current_value", "previous_value", "absolute_change", "percent_change")},
        "drivers": [],
        "evidence": [],
        "confidence": {"level": "low", "reason": "Chỉ có biến động tổng; chưa phân rã được driver."},
        "actions": [],
        "unknowns": [],
        "degraded": False,
    }

    # --- Enrichment (bounded; any failure degrades to baseline) ---------------
    try:
        group_columns = _GROUP_COLUMNS_BY_TABLE.get(table, ())
        drivers = rank_drivers(
            table=table,
            value_column=value_col,
            date_column=date_col,
            group_columns=group_columns,
            period_current=period_current,
            period_previous=period_previous,
            run_sql=run_sql,
            max_drivers=_MAX_DRIVERS,
        ) if group_columns else []

        data_health_findings = _fetch_data_health_findings(resolved_tenant)
        bundle = gather_evidence(
            org_id=resolved_tenant,
            template=template,
            metric_id=metric,
            drivers=drivers,
            involved_tables=(table,),
            period_label=period,
            data_health_findings=data_health_findings,
            rag_search=_rag_search if getattr(settings, "ENABLE_RAG", False) else None,
        )

        contributors = _contributors_from_drivers(drivers)
        if drivers:
            top = drivers[0]
            share = "?" if top.share_pct is None else f"{abs(round(top.share_pct, 1))}%"
            narrative += f" Driver lớn nhất: {top.member} ({top.dimension}), đóng góp {share} vào thay đổi."

        rag_evidence = [
            {"source_type": "rag", "source_ref": (it.document_ref or {}).get("doc_id"),
             "citation": (it.document_ref or {}).get("title"), "confidence": 0.0}
            for it in bundle.items if it.document_ref
        ]

        recommendations: list[str] = []
        if variance["percent_change"] < -10:
            recommendations.append(f"Xem xét nguyên nhân {metric} giảm mạnh trong kỳ {period}")
        if drivers:
            recommendations.append(f"Phân tích chi tiết {drivers[0].dimension} = '{drivers[0].member}'")
        if rag_evidence:
            recommendations.append("Tham khảo tài liệu nội bộ liên quan đã được trích dẫn")

        unknowns = list(bundle.missing) + [
            str(excl.get("title") or excl.get("id") or "vấn đề dữ liệu")
            for excl in bundle.data_health_exclusions
        ]

        baseline.update({
            "contributors": contributors,
            "rag_evidence": rag_evidence,
            "narrative": narrative,
            "recommendations": recommendations,
            "drivers": [
                {"dimension": d.dimension, "member": d.member, "contribution": d.contribution,
                 "share_pct": d.share_pct, "current_value": d.current_value,
                 "previous_value": d.previous_value, "evidence_sql": d.evidence_sql}
                for d in drivers
            ],
            "evidence": [
                {"evidence_class": it.evidence_class, "statement": it.statement,
                 "sql": it.sql, "document_ref": it.document_ref}
                for it in bundle.items
            ],
            "confidence": _confidence(drivers, bundle, variance),
            "actions": _actions(drivers, metric),
            "unknowns": unknowns,
            "degraded": False,
        })
    except Exception:
        # Degrade-to-original: return the baseline answer UNCORRUPTED.
        baseline["degraded"] = True

    return baseline


def run_and_create_artifact(
    *,
    metric: str,
    period: str,
    db_path: str | None = None,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Run the investigation and persist it as an artifact (additive 6-part content)."""
    results = run_investigation(metric=metric, period=period, db_path=db_path, tenant_id=tenant_id)

    if "error" in results:
        return results

    evidence: list[dict[str, Any]] = []
    if results["variance"].get("sql"):
        evidence.append({
            "source_type": "sql",
            "source_ref": results["variance"]["sql"],
            "citation": f"Variance SQL: {results['metric']} period {results['period']}",
            "confidence": 1.0,
        })
    for driver in results.get("drivers", []):
        if driver.get("evidence_sql"):
            evidence.append({
                "source_type": "sql",
                "source_ref": driver["evidence_sql"],
                "citation": f"Driver breakdown: {driver.get('dimension')}",
                "confidence": 1.0,
            })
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
            # --- 6-part investigation output (additive) ---
            "observed": results.get("observed", {}),
            "drivers": results.get("drivers", []),
            "evidence_items": results.get("evidence", []),
            "confidence": results.get("confidence", {}),
            "actions": results.get("actions", []),
            "unknowns": results.get("unknowns", []),
            "degraded": results.get("degraded", False),
        },
        generated_by_capability="business_investigation",
        model="deterministic+rag",
        prompt_version="investigation-v1",
        evidence=evidence,
        lineage=lineage,
        tenant_id=tenant_id,
        created_by="agent:investigation",
    )

    return artifact.to_dict()
