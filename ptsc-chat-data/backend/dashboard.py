from __future__ import annotations

import asyncio
import re
from calendar import monthrange
from datetime import datetime
from typing import Any

from agents.investigation import investigation_supported
from artifact_store import get_artifact, list_artifacts
from config import settings
from dashboard_summary import resolve_dashboard_summary
from data_connector import build_data_connector
from metric_registry import load_effective_metric_records
from observability import utcnow_iso
from planner_sql_nonheavy import build_nonheavy_deterministic_sql
from readiness import build_org_readiness
from schemas import QueryPlan
from semantic import field_labels
from sql_engine import validate_sql_or_raise
from units import build_metric_unit, build_unit_metadata
from workspace_dataset import resolve_workspace_db_path, trial_demo_db_path

_MECHANICAL_TEMPLATE = "mechanical_manufacturing"
_SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}

_CARD_SPECS: tuple[dict[str, Any], ...] = (
    {
        "metric_id": "oee",
        "label": "OEE",
        "question": "Xu hướng OEE theo tháng",
        "plan": {
            "query_mode": "trend",
            "kpis": ["oee"],
            "time_grain": "month",
            "limit": 6,
        },
        "value_column": "oee",
        "comparison_kind": "trend",
    },
    {
        "metric_id": "production_yield",
        "label": "Sản lượng thực xuất",
        "question": "Xu hướng sản lượng theo tháng",
        "plan": {
            "query_mode": "trend",
            "kpis": ["production_yield"],
            "time_grain": "month",
            "limit": 6,
        },
        "value_column": "actual_qty",
        "comparison_kind": "trend",
    },
    {
        "metric_id": "downtime_hours_by_reason",
        "label": "Giờ dừng máy",
        "question": "Xu hướng downtime theo tháng",
        "plan": {
            "query_mode": "trend",
            "kpis": ["downtime_hours_by_reason"],
            "time_grain": "month",
            "limit": 6,
        },
        "value_column": "downtime_hours",
        "comparison_kind": "trend",
    },
    {
        "metric_id": "defect_rate",
        "label": "Tỷ lệ lỗi",
        "question": "Xu hướng tỷ lệ lỗi theo tháng",
        "plan": {
            "query_mode": "trend",
            "kpis": ["defect_rate"],
            "time_grain": "month",
            "limit": 6,
        },
        "value_column": "defect_rate_pct",
        "comparison_kind": "trend",
    },
    {
        "metric_id": "otd_pct",
        "label": "Giao hàng đúng hạn",
        "question": "Tỷ lệ giao hàng đúng hạn hiện tại",
        "plan": {
            "query_mode": "risk",
            "kpis": ["otd_pct"],
            "limit": 20,
        },
        "value_column": "otd_pct",
        "comparison_kind": "snapshot",
        "state_note": "Tỷ lệ giao hàng đúng hạn ở thời điểm hiện tại. Chưa có so sánh với kỳ trước.",
    },
    {
        "metric_id": "sales_revenue",
        "label": "Doanh thu",
        "question": "Xu hướng doanh thu theo tháng",
        "plan": {
            "query_mode": "trend",
            "kpis": ["sales_revenue"],
            "time_grain": "month",
            "limit": 6,
        },
        "value_column": "sales_revenue",
        "comparison_kind": "trend",
    },
    {
        "metric_id": "gross_margin_by_sku",
        "label": "Biên lợi nhuận",
        "question": "Top SKU theo biên lợi nhuận gộp",
        "plan": {
            "query_mode": "ranking",
            "kpis": ["gross_margin_by_sku"],
            "dimensions": ["product_name"],
            "limit": 1,
        },
        "value_column": "gross_margin_pct",
        "comparison_kind": "snapshot",
        "entity_fields": {"value": "sku", "label": "product_name"},
        "state_note": "Đang hiển thị SKU có biên lợi nhuận cao nhất hiện tại (không phải biên trung bình). Chưa có so sánh với kỳ trước.",
    },
    {
        "metric_id": "ar_days_outstanding",
        "label": "Công nợ rủi ro (số ngày cao nhất)",
        "question": "Khách hàng nào có công nợ cần chú ý nhất",
        "plan": {
            "query_mode": "risk",
            "kpis": ["ar_days_outstanding"],
            "dimensions": ["customer_name"],
            "limit": 1,
        },
        "value_column": "max_days_outstanding",
        "comparison_kind": "snapshot",
        "entity_fields": {"value": "customer_name", "label": "bucket"},
        "state_note": "Đang hiển thị khách hàng có số ngày công nợ cao nhất hiện tại (không phải số ngày trung bình). Chưa có so sánh với kỳ trước.",
    },
    {
        "metric_id": "inventory_on_hand_days",
        "label": "Tồn kho rủi ro (giá trị)",
        "question": "Sản phẩm nào có tồn kho cần chú ý nhất",
        "plan": {
            "query_mode": "risk",
            "kpis": ["inventory_on_hand_days"],
            "dimensions": ["product_name"],
            "limit": 1,
        },
        "value_column": "inventory_value",
        "comparison_kind": "snapshot",
        "entity_fields": {"value": "product_name", "label": "category"},
        "state_note": "Đang hiển thị sản phẩm có giá trị tồn kho cao nhất hiện tại. Chưa có so sánh với kỳ trước.",
    },
)

_CHART_SPECS: tuple[dict[str, Any], ...] = (
    {
        "chart_id": "oee_trend",
        "title": "Xu hướng OEE",
        "description": "OEE 6 tháng gần nhất từ deterministic metric path.",
        "question": "Xu hướng OEE theo tháng",
        "plan": {
            "query_mode": "trend",
            "kpis": ["oee"],
            "time_grain": "month",
            "limit": 6,
        },
        "chart": {
            "type": "line",
            "x_key": "period",
            "y_keys": ["oee"],
            "title": "Xu hướng OEE",
            "description": "Theo dõi OEE 6 tháng gần nhất.",
            "colors": ["#0f766e"],
            "brushable": True,
        },
        "column_labels": {"period": "Tháng", "oee": "OEE"},
        "drill_metric": "oee",
    },
    {
        "chart_id": "oee_by_machine",
        "title": "OEE Theo Máy",
        "description": "So sánh OEE hiện tại theo từng máy/dây chuyền.",
        "question": "Máy nào có OEE thấp nhất hiện tại",
        "plan": {
            "query_mode": "ranking",
            "kpis": ["oee"],
            "dimensions": ["machine_name"],
            "limit": 8,
        },
        "chart": {
            "type": "bar",
            "x_key": "machine_name",
            "y_keys": ["oee"],
            "title": "OEE Theo Máy",
            "description": "Máy có OEE thấp cần điều tra trước.",
            "colors": ["#0f766e"],
        },
        "column_labels": {
            "machine_name": "Máy",
            "production_line": "Dây chuyền",
            "oee": "OEE",
            "actual_qty": "Sản lượng thực tế",
            "defect_qty": "Số lỗi",
        },
        "drill_metric": "oee",
    },
    {
        "chart_id": "production_line_output",
        "title": "Sản lượng Theo Dây Chuyền",
        "description": "So sánh thực tế và kế hoạch theo production line.",
        "question": "Sản lượng thực tế so với kế hoạch theo dây chuyền",
        "plan": {
            "query_mode": "comparison",
            "kpis": ["production_yield"],
            "dimensions": ["production_line"],
            "limit": 8,
        },
        "chart": {
            "type": "bar",
            "x_key": "production_line",
            "y_keys": ["output_actual", "output_planned"],
            "title": "Sản lượng Theo Dây Chuyền",
            "description": "Thực tế vs kế hoạch theo dây chuyền sản xuất.",
            "colors": ["#0f766e", "#f59e0b"],
        },
        "column_labels": {"production_line": "Dây chuyền", "output_actual": "Thực tế", "output_planned": "Kế hoạch"},
        "drill_metric": "production_yield",
    },
    {
        "chart_id": "downtime_pareto",
        "title": "Pareto Dừng Máy Theo Lý Do",
        "description": "Giờ dừng máy được gom theo reason code và sắp xếp giảm dần.",
        "question": "Downtime theo nguyên nhân hiện tại",
        "plan": {
            "query_mode": "ranking",
            "kpis": ["downtime_hours_by_reason"],
            "limit": 20,
        },
        "chart": {
            "type": "combo",
            "x_key": "reason_code",
            "y_keys": ["downtime_hours", "cumulative_share_pct"],
            "title": "Pareto Dừng Máy Theo Lý Do",
            "description": "Bar = giờ dừng máy, line = % cộng dồn.",
            "colors": ["#b45309", "#0f766e"],
        },
        "column_labels": {
            "reason_code": "Nguyên nhân",
            "downtime_hours": "Giờ dừng máy",
            "incident_count": "Số sự cố",
            "cumulative_share_pct": "% cộng dồn",
            "reason_rank": "Thứ hạng",
        },
        "drill_metric": "downtime_hours_by_reason",
        "transform_rows": lambda rows: _downtime_pareto_rows(rows),
    },
    {
        "chart_id": "defect_by_line",
        "title": "Lỗi Theo Dây Chuyền",
        "description": "Theo dõi tỷ lệ lỗi và số lỗi thực tế theo production line.",
        "question": "Tỷ lệ lỗi theo dây chuyền hiện tại",
        "plan": {
            "query_mode": "comparison",
            "kpis": ["defect_rate"],
            "dimensions": ["production_line"],
            "limit": 8,
        },
        "chart": {
            "type": "combo",
            "x_key": "production_line",
            "y_keys": ["defect_rate_pct", "defect_qty"],
            "title": "Lỗi Theo Dây Chuyền",
            "description": "Bar = tỷ lệ lỗi, line = số lượng lỗi.",
            "colors": ["#dc2626", "#0f766e"],
        },
        "column_labels": {
            "production_line": "Dây chuyền",
            "defect_rate_pct": "Tỷ lệ lỗi",
            "defect_qty": "Số lỗi",
            "output_actual": "Sản lượng thực tế",
            "output_planned": "Kế hoạch",
        },
        "drill_metric": "defect_rate",
    },
    {
        "chart_id": "defect_by_product",
        "title": "Lỗi Theo Sản Phẩm",
        "description": "SKU nào đang kéo tỷ lệ lỗi tăng lên.",
        "question": "Tỷ lệ lỗi theo sản phẩm hiện tại",
        "plan": {
            "query_mode": "ranking",
            "kpis": ["defect_rate"],
            "dimensions": ["product_name"],
            "limit": 8,
        },
        "chart": {
            "type": "combo",
            "x_key": "product_name",
            "y_keys": ["defect_rate_pct", "defect_qty"],
            "title": "Lỗi Theo Sản Phẩm",
            "description": "Bar = tỷ lệ lỗi, line = số lượng lỗi theo SKU.",
            "colors": ["#ea580c", "#1d4ed8"],
        },
        "column_labels": {
            "product_name": "Sản phẩm",
            "defect_rate_pct": "Tỷ lệ lỗi",
            "defect_qty": "Số lỗi",
            "actual_qty": "Sản lượng thực tế",
        },
        "drill_metric": "defect_rate",
    },
    {
        "chart_id": "sales_channel_mom",
        "title": "Doanh Thu Theo Kênh",
        "description": "Tháng này so với tháng trước theo kênh bán hàng.",
        "question": "Doanh thu theo kênh tháng này so với tháng trước",
        "plan": {
            "query_mode": "comparison",
            "kpis": ["sales_revenue"],
            "dimensions": ["channel"],
            "time_grain": "month",
            "limit": 6,
        },
        "chart": {
            "type": "bar",
            "x_key": "channel",
            "y_keys": ["revenue_this_month", "revenue_prev_month"],
            "title": "Doanh Thu Theo Kênh",
            "description": "So sánh doanh thu tháng này và tháng trước.",
            "colors": ["#0f766e", "#1d4ed8"],
        },
        "column_labels": {"channel": "Kênh", "revenue_this_month": "Doanh thu tháng này", "revenue_prev_month": "Doanh thu tháng trước"},
        "drill_metric": "sales_revenue",
    },
    {
        "chart_id": "revenue_margin_by_sku",
        "title": "Doanh Thu vs Biên Theo SKU",
        "description": "Xếp hạng SKU theo doanh thu và biên lợi nhuận gộp từ cùng metric path xác định.",
        "question": "Doanh thu và biên lợi nhuận theo SKU hiện tại",
        "plan": {
            "query_mode": "ranking",
            "kpis": ["gross_margin_by_sku"],
            "dimensions": ["product_name"],
            "limit": 8,
        },
        "chart": {
            "type": "combo",
            "x_key": "product_name",
            "y_keys": ["sales_revenue", "gross_margin_pct"],
            "title": "Doanh Thu vs Biên Theo SKU",
            "description": "Bar = doanh thu, line = biên lợi nhuận gộp.",
            "colors": ["#0f766e", "#7c3aed"],
        },
        "column_labels": {
            "product_name": "SKU / Sản phẩm",
            "sales_revenue": "Doanh thu",
            "gross_margin_pct": "Biên lợi nhuận",
            "gross_profit": "Lợi nhuận gộp",
            "total_qty": "Số lượng bán",
        },
        "drill_metric": "gross_margin_by_sku",
    },
)


def _metric_records_by_name(template_slug: str) -> dict[str, dict[str, Any]]:
    return {
        str(item.get("name") or "").strip(): dict(item)
        for item in load_effective_metric_records(template_name=template_slug)
        if str(item.get("name") or "").strip()
    }


def _validate_metric_catalog(metric_catalog: dict[str, dict[str, Any]]) -> None:
    required_metric_ids = {
        str(spec.get("metric_id") or "").strip()
        for spec in _CARD_SPECS
        if str(spec.get("metric_id") or "").strip()
    }
    missing = sorted(metric_id for metric_id in required_metric_ids if metric_id not in metric_catalog)
    if missing:
        raise ValueError(
            "Dashboard metric config references unknown template metrics: "
            + ", ".join(missing)
        )


def _build_plan(spec: dict[str, Any]) -> QueryPlan:
    plan_kwargs = dict(spec.get("plan") or {})
    return QueryPlan(
        intent="generic",
        query_mode=str(plan_kwargs.pop("query_mode", "generic")),
        strategy="deterministic",
        complexity="low",
        detail_level="summary",
        dimensions=list(plan_kwargs.pop("dimensions", [])),
        kpis=list(plan_kwargs.pop("kpis", [])),
        ranking_metric=plan_kwargs.pop("ranking_metric", None),
        requested_fields=[],
        coverage_profile=[],
        time_grain=str(plan_kwargs.pop("time_grain", "none")),
        limit=int(plan_kwargs.pop("limit", 20)),
        hard_reasoning=False,
        rationale=str(plan_kwargs.pop("rationale", "")),
    )


def _resolve_query_db_path(org: dict[str, Any], access_context: dict[str, Any]) -> str:
    if str(access_context.get("role") or "").strip().lower() == "trial":
        return trial_demo_db_path()
    return resolve_workspace_db_path(str(settings.DB_PATH or ""), str(org.get("org_id") or "default"))


def _execute_rows(*, org: dict[str, Any], access_context: dict[str, Any], plan: QueryPlan) -> dict[str, Any]:
    sql = build_nonheavy_deterministic_sql(plan, None)
    if not sql:
        return {"sql": "", "rows": [], "columns": [], "column_labels": {}, "unit_metadata": {}}
    validated_sql = validate_sql_or_raise(sql)
    connector_type = "sqlite" if str(access_context.get("role") or "").strip().lower() == "trial" else None
    connector = build_data_connector(_resolve_query_db_path(org, access_context), connector_type=connector_type)
    rows, columns = asyncio.run(connector.execute(validated_sql))
    return {
        "sql": validated_sql,
        "rows": rows,
        "columns": columns,
        "column_labels": field_labels(columns),
        "unit_metadata": build_unit_metadata(rows, columns) if rows and columns else {},
    }


def _latest_data_health_artifact(org_id: str) -> Any | None:
    for item in list_artifacts(type="data_health", tenant_id=org_id):
        artifact_id = str(item.get("id") or "").strip()
        if not artifact_id:
            continue
        artifact = get_artifact(artifact_id, tenant_id=org_id)
        if artifact is not None:
            return artifact
    return None


def _coerce_issue_records(items: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items or []:
        issue_id = str(item.get("id") or "").strip()
        if not issue_id or issue_id in seen:
            continue
        seen.add(issue_id)
        out.append(dict(item))
    return out


def _finding_severity_to_issue_severity(value: str) -> str:
    normalized = str(value or "").strip().lower()
    if normalized == "critical":
        return "critical"
    if normalized == "warning":
        return "medium"
    return "low"


def _affected_kpis_for_finding(finding: dict[str, Any]) -> list[str]:
    table = str(finding.get("table") or "").strip().lower()
    mapping = {
        "fact_sales_order": ["sales_revenue", "gross_margin_by_sku", "otd_pct"],
        "fact_downtime": ["downtime_hours_by_reason"],
        "fact_production_run": ["oee", "production_yield", "defect_rate"],
        "fact_ar_aging": ["ar_days_outstanding"],
        "fact_invoice": ["ar_days_outstanding"],
        "fact_inventory_on_hand": ["inventory_on_hand_days"],
    }
    return list(mapping.get(table, []))


def _data_issue_from_finding(finding: dict[str, Any], *, index: int) -> dict[str, Any]:
    table = str(finding.get("table") or "").strip()
    column = str(finding.get("column") or "").strip()
    issue_id = str(finding.get("id") or "").strip() or f"dq_{str(finding.get('check') or 'issue').strip()}_{index}"
    sample_values = [str(item).strip() for item in (finding.get("sample_values") or []) if str(item).strip()]
    return {
        "id": issue_id,
        "title": str(finding.get("message_vi") or finding.get("message") or "Phát hiện vấn đề dữ liệu.").strip(),
        "severity": _finding_severity_to_issue_severity(str(finding.get("severity") or "")),
        "scope": {
            "table": table or None,
            "field": column or None,
        },
        "impacted": {},
        "sample_values": sample_values,
        "affected_kpis": _affected_kpis_for_finding(finding),
        "business_impact": str(finding.get("impact_vi") or "").strip() or None,
        "likely_cause": "",
        "remediation_steps": [str(finding.get("suggested_fix_vi") or "").strip()] if str(finding.get("suggested_fix_vi") or "").strip() else [],
        "actions": [],
        "owner": None,
        "status": "open",
        "source_batch_id": None,
        "created_at": str(finding.get("created_at") or utcnow_iso()),
        "resolved_at": None,
        "evidence": [],
    }


def _current_issues(org: dict[str, Any]) -> list[dict[str, Any]]:
    org_id = str(org.get("org_id") or "default")
    artifact = _latest_data_health_artifact(org_id)
    artifact_content = dict(getattr(artifact, "content", None) or {})
    current_issues = _coerce_issue_records(list(artifact_content.get("data_issues") or []))
    if not current_issues:
        fallback_findings = list(artifact_content.get("detailed_findings") or [])
        current_issues = _coerce_issue_records([
            _data_issue_from_finding(finding, index=index)
            for index, finding in enumerate(fallback_findings, start=1)
            if isinstance(finding, dict)
        ])
    # Readiness→DataIssue conversion (build_readiness_data_issues) belongs to the C bucket — the
    # shared DataIssue contract — which is a deferred fast-follow. The dashboard's honest locked/
    # partial states already come from readiness_ready + value-presence, so here we surface only the
    # durable data-health artifact issues; readiness gaps still drive card state, just not this list.
    issues = [item for item in current_issues if str(item.get("id") or "")]
    issues.sort(key=lambda item: (_SEVERITY_RANK.get(str(item.get("severity") or ""), 99), str(item.get("title") or "")))
    return issues


def _metric_issues(metric_id: str, issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        item for item in issues
        if metric_id in {str(kpi or "").strip() for kpi in item.get("affected_kpis") or []}
    ]


def _numeric(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _trend_change(rows: list[dict[str, Any]], value_column: str) -> tuple[float | None, float | None, str | None, dict[str, Any]]:
    if not rows:
        return None, None, None, {}
    latest = rows[-1]
    latest_value = _numeric(latest.get(value_column))
    latest_period = str(latest.get("period") or "").strip()
    comparison_scope = {"grain": "month", "current": latest_period} if latest_period else {}
    if latest_value is None:
        return None, None, None, comparison_scope
    if len(rows) < 2:
        return None, None, latest_period or None, comparison_scope
    previous = rows[-2]
    previous_value = _numeric(previous.get(value_column))
    previous_period = str(previous.get("period") or "").strip()
    comparison_scope["previous"] = previous_period
    if previous_value is None:
        return None, None, (f"So với {previous_period}" if previous_period else None), comparison_scope
    change_abs = latest_value - previous_value
    change_pct = None if previous_value == 0 else (change_abs / abs(previous_value))
    comparison_period = f"So với {previous_period}" if previous_period else None
    return change_abs, change_pct, comparison_period, comparison_scope


def _mark_partial_latest_period(
    *,
    freshness_ts: str | None,
    comparison_kind: str,
    change_abs: float | None,
    change_pct: float | None,
    comparison_period: str | None,
    period_payload: dict[str, Any],
) -> tuple[float | None, float | None, str | None, dict[str, Any], str | None]:
    if str(comparison_kind or "") != "trend":
        return change_abs, change_pct, comparison_period, period_payload, None
    latest_period = str(period_payload.get("current") or "").strip()
    if not latest_period or not re.fullmatch(r"\d{4}-\d{2}", latest_period):
        return change_abs, change_pct, comparison_period, period_payload, None
    if not freshness_ts:
        return change_abs, change_pct, comparison_period, period_payload, None
    try:
        freshness_dt = datetime.fromisoformat(str(freshness_ts).replace("Z", "+00:00"))
    except ValueError:
        return change_abs, change_pct, comparison_period, period_payload, None

    period_year, period_month = [int(part) for part in latest_period.split("-")]
    if freshness_dt.year != period_year or freshness_dt.month != period_month:
        return change_abs, change_pct, comparison_period, period_payload, None
    if freshness_dt.day >= monthrange(period_year, period_month)[1]:
        return change_abs, change_pct, comparison_period, period_payload, None

    next_payload = dict(period_payload)
    next_payload["incomplete_current_period"] = True
    note = "Kỳ hiện tại chưa trọn nên ORCA tạm ẩn delta để tránh so sánh lệch với kỳ đầy đủ trước đó."
    return None, None, "Kỳ hiện tại chưa trọn", next_payload, note


def _build_entity_payload(spec: dict[str, Any], row: dict[str, Any] | None) -> dict[str, Any]:
    if not row:
        return {}
    entity_fields = dict(spec.get("entity_fields") or {})
    value_field = str(entity_fields.get("value") or "").strip()
    label_field = str(entity_fields.get("label") or "").strip()
    if not value_field:
        return {}
    payload = {"dimension": value_field, "value": row.get(value_field)}
    if label_field:
        payload["label"] = row.get(label_field)
    return payload


def _downtime_pareto_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    totals: dict[str, dict[str, Any]] = {}
    for row in rows:
        reason_code = str(row.get("reason_code") or "unknown").strip() or "unknown"
        downtime_hours = _numeric(row.get("downtime_hours")) or 0.0
        incident_count = int(_numeric(row.get("incident_count")) or 0)
        bucket = totals.setdefault(
            reason_code,
            {"reason_code": reason_code, "downtime_hours": 0.0, "incident_count": 0},
        )
        bucket["downtime_hours"] += downtime_hours
        bucket["incident_count"] += incident_count

    ordered = sorted(totals.values(), key=lambda item: float(item["downtime_hours"]), reverse=True)
    total_hours = sum(float(item["downtime_hours"]) for item in ordered)
    cumulative_hours = 0.0
    output: list[dict[str, Any]] = []
    for index, item in enumerate(ordered, start=1):
        cumulative_hours += float(item["downtime_hours"])
        output.append(
            {
                "reason_code": item["reason_code"],
                "downtime_hours": round(float(item["downtime_hours"]), 2),
                "incident_count": int(item["incident_count"]),
                "cumulative_share_pct": round((cumulative_hours * 100.0 / total_hours), 2) if total_hours > 0 else None,
                "reason_rank": index,
            }
        )
    return output


def _card_state(
    *,
    value: float | None,
    readiness_ready: bool,
    comparison_kind: str,
    change_abs: float | None,
    metric_issues: list[dict[str, Any]],
    fallback_note: str | None,
    label: str = "",
) -> tuple[str, str | None]:
    metric_label = (label or "chỉ số này").strip()
    if not readiness_ready:
        return "locked", "Workspace chưa có dữ liệu — hãy import dữ liệu để ORCA tính được chỉ số này."
    if value is None:
        return "locked", f"Chưa đủ dữ liệu để tính '{metric_label}'. Hãy kiểm tra dữ liệu đã import cho chỉ số này rồi thử lại."
    if metric_issues:
        top_issue = metric_issues[0]
        return "partial", str(top_issue.get("title") or fallback_note or "").strip() or None
    # A valid value with no DataIssue is "ok" — even a snapshot with no prior-period delta. The
    # absence of a trend comparison is NOT a data problem (it was over-triggering "partial" on
    # legit snapshot cards); keep the spec's caveat as an informational note, not a degraded state.
    return "ok", str(fallback_note or "").strip() or None


def _build_card(
    *,
    org: dict[str, Any],
    template: str,
    access_context: dict[str, Any],
    readiness_ready: bool,
    freshness_ts: str | None,
    metric_catalog: dict[str, dict[str, Any]],
    issues: list[dict[str, Any]],
    spec: dict[str, Any],
) -> dict[str, Any]:
    metric_id = str(spec.get("metric_id") or "").strip()
    metric_record = dict(metric_catalog.get(metric_id) or {})
    # Prefer the card spec's curated label — it describes the column actually shown (value_column),
    # which for risk/snapshot cards differs from the metric's registry name. e.g. the inventory card
    # shows `inventory_value` (currency), so the registry label "Số ngày tồn kho" would mislabel it.
    label = str(spec.get("label") or metric_record.get("label") or metric_id)
    query = _execute_rows(org=org, access_context=access_context, plan=_build_plan(spec))
    rows = list(query.get("rows") or [])
    value_column = str(spec.get("value_column") or "").strip()
    row = rows[-1] if spec.get("comparison_kind") == "trend" and rows else (rows[0] if rows else None)
    value = _numeric((row or {}).get(value_column))
    unit = query["unit_metadata"].get(value_column) if value is not None else None
    if unit is None and value is not None:
        unit = build_metric_unit(metric_id, value)
    change_abs = None
    change_pct = None
    comparison_period = None
    period_payload: dict[str, Any] = {}
    if spec.get("comparison_kind") == "trend":
        change_abs, change_pct, comparison_period, period_payload = _trend_change(rows, value_column)
    else:
        period_payload = {"kind": "snapshot"}
    change_abs, change_pct, comparison_period, period_payload, partial_period_note = _mark_partial_latest_period(
        freshness_ts=freshness_ts,
        comparison_kind=str(spec.get("comparison_kind") or ""),
        change_abs=change_abs,
        change_pct=change_pct,
        comparison_period=comparison_period,
        period_payload=period_payload,
    )
    issue_hits = _metric_issues(metric_id, issues)
    state, state_note = _card_state(
        value=value,
        readiness_ready=readiness_ready,
        comparison_kind=str(spec.get("comparison_kind") or ""),
        change_abs=change_abs,
        metric_issues=issue_hits,
        fallback_note=str(spec.get("state_note") or "").strip() or None,
        label=label,
    )
    return {
        "metric_id": metric_id,
        "label": label,
        "value": value,
        "unit_metadata": unit.model_dump() if unit is not None else None,
        "comparison_period": comparison_period,
        "change_abs": change_abs,
        "change_pct": change_pct,
        "freshness_ts": freshness_ts,
        "investigation_supported": investigation_supported(template, metric_id),
        "drill_context": {
            "metric": metric_id,
            "filters": {},
            "period": period_payload,
            "entity": _build_entity_payload(spec, row),
        },
        "state": state,
        "state_note": partial_period_note or state_note,
        "ask_orca_question": str(spec.get("question") or "").strip(),
    }


def _build_chart(spec: dict[str, Any], query: dict[str, Any], *, freshness_ts: str | None, issues: list[dict[str, Any]]) -> dict[str, Any]:
    metric_id = str(spec.get("drill_metric") or "").strip()
    issue_hits = _metric_issues(metric_id, issues)
    rows = list(query.get("rows") or [])
    transformed = callable(spec.get("transform_rows"))
    if transformed:
        rows = list(spec["transform_rows"](rows))
    columns = list(spec.get("columns") or [])
    if not columns and transformed and rows:
        columns = list(rows[0].keys())
    if not columns:
        columns = list(query.get("columns") or [])
    if not columns and rows:
        columns = list(rows[0].keys())
    unit_metadata = build_unit_metadata(rows, columns) if rows and columns else {}
    state = "ok" if rows else "locked"
    state_note = None if rows else "Chưa đủ dữ liệu để vẽ biểu đồ này — hãy kiểm tra dữ liệu đã import cho chỉ số liên quan."
    if rows and issue_hits:
        state = "partial"
        state_note = str(issue_hits[0].get("title") or "").strip() or None
    if rows and not issue_hits and str(spec.get("chart_id") or "") == "downtime_pareto":
        top_three = [str(item.get("reason_code") or "").strip() for item in rows[:3] if str(item.get("reason_code") or "").strip()]
        if top_three:
            state_note = f"Top 3 nguyên nhân đang chiếm nhiều giờ dừng máy nhất: {', '.join(top_three)}."
    return {
        "chart_id": str(spec.get("chart_id") or ""),
        "title": str(spec.get("title") or ""),
        "description": str(spec.get("description") or ""),
        "state": state,
        "state_note": state_note,
        "freshness_ts": freshness_ts,
        "columns": columns,
        # Spec-provided VN labels win over the humanizer (which leaves half-translated keys
        # like "doanh thu this tháng" for revenue_this_month).
        "column_labels": {**field_labels(columns), **dict(query.get("column_labels") or {}), **dict(spec.get("column_labels") or {})},
        "rows": rows,
        "charts": [dict(spec.get("chart") or {})] if query.get("rows") else [],
        "unit_metadata": {key: unit.model_dump() for key, unit in unit_metadata.items()},
        "drill_context": {
            "metric": metric_id,
            "filters": {},
            "period": {"grain": str((_build_plan(spec)).time_grain or "none")},
            "entity": {},
        },
        "ask_orca_question": str(spec.get("question") or "").strip(),
    }


def build_dashboard(org: dict[str, Any], access_context: dict[str, Any]) -> dict[str, Any]:
    org_id = str(org.get("org_id") or "default")
    template = str(org.get("industry") or "").strip() or _MECHANICAL_TEMPLATE
    checked_at = utcnow_iso()
    # Freshness = the last committed import time, persisted durably on the orgs row
    # (active_imported_at; TEXT on SQLite, TIMESTAMPTZ on Postgres) by the import-commit endpoint and
    # selected by get_org. The B0 durable batch store is deferred for the pilot, so we read this
    # both-dialect signal straight off the org record passed in.
    freshness_ts = str((org or {}).get("active_imported_at") or "").strip() or None
    readiness = build_org_readiness(org)
    readiness_ready = bool(readiness.get("is_ready"))
    issues = _current_issues(org)

    if template != _MECHANICAL_TEMPLATE:
        return {
            "org_id": org_id,
            "template": template,
            "supported": False,
            "checked_at": checked_at,
            "freshness_ts": freshness_ts,
            "data_issue_count": len(issues),
            "issues": issues[:3],
            "cards": [],
            "charts": [],
            "note": "Dashboard curated hiện mới hỗ trợ mechanical_manufacturing.",
        }

    metric_catalog = _metric_records_by_name(template)
    _validate_metric_catalog(metric_catalog)
    cards = [
        _build_card(
            org=org,
            template=template,
            access_context=access_context,
            readiness_ready=readiness_ready,
            freshness_ts=freshness_ts,
            metric_catalog=metric_catalog,
            issues=issues,
            spec=spec,
        )
        for spec in _CARD_SPECS
    ]
    charts = []
    for spec in _CHART_SPECS:
        query = _execute_rows(org=org, access_context=access_context, plan=_build_plan(spec))
        charts.append(_build_chart(spec, query, freshness_ts=freshness_ts, issues=issues))

    # AI overview: regenerated once per import (cached on active_imported_at),
    # fail-open to a deterministic summary on any LLM/cache error.
    ai_summary, ai_summary_source = resolve_dashboard_summary(
        org_id=org_id,
        import_key=freshness_ts,
        cards=cards,
        template=template,
    )

    return {
        "org_id": org_id,
        "template": template,
        "supported": True,
        "checked_at": checked_at,
        "freshness_ts": freshness_ts,
        "data_issue_count": len(issues),
        "issues": issues[:3],
        "cards": cards,
        "charts": charts,
        "ai_summary": ai_summary,
        "ai_summary_source": ai_summary_source,
        "note": None,
    }
