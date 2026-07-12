"""F3+F4 (dev brief 2026-07-11) — OTD and downtime-by-reason must never render an
implausible number to chat. The deterministic builders (_mechanical_otd,
_mechanical_downtime) are correct per the CTO's own dashboard-vs-chat diff; the
fix here is defense-in-depth: (a) close a genuine period-filter gap in
_mechanical_otd (it never applied an explicit-month filter, unlike its sibling
builders), and (b) fail loud instead of rendering a wrong number when either
metric's result shape is implausible — a sub-1 OTD percentage, or a
downtime-by-reason result missing its reason_code breakdown — regardless of
which upstream path produced it.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from planner import build_deterministic_sql, heuristic_plan  # noqa: E402
from request_context import RequestContext, request_context_scope  # noqa: E402
from schemas import QueryPlan  # noqa: E402
from sql_engine import _validate_percentage_metric_range, _validate_sql_result_against_plan  # noqa: E402


def test_otd_builder_applies_explicit_month_filter():
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = heuristic_plan("Tỷ lệ giao hàng đúng hạn tháng 5/2026")
        sql = build_deterministic_sql(plan, None)
    assert sql is not None
    assert "explicit_month=2026-05" in plan.rationale
    assert "2026-05-01" in sql and "2026-06-01" in sql


def test_otd_builder_has_no_filter_without_explicit_month():
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = heuristic_plan("Tỷ lệ giao hàng đúng hạn hiện tại")
        sql = build_deterministic_sql(plan, None)
    assert sql is not None
    assert "promised_date)::date >=" not in sql and "promised_date) >=" not in sql


def test_otd_sub_one_percentage_fails_loud():
    with pytest.raises(ValueError, match="bất thường thấp"):
        _validate_percentage_metric_range("otd_pct", [{"otd_pct": 0.50}], ["otd_pct"])


def test_otd_realistic_percentage_does_not_raise():
    _validate_percentage_metric_range("otd_pct", [{"otd_pct": 44.4}], ["otd_pct"])
    _validate_percentage_metric_range("otd_pct", [{"otd_pct": 0.0}], ["otd_pct"])


def test_other_percentage_metrics_are_not_gated_by_otd_guard():
    """defect_rate_pct can legitimately be < 1 (e.g. 0.5% defect rate) — the
    strict sub-1 guard must stay scoped to otd_pct only."""
    _validate_percentage_metric_range("defect_rate_pct", [{"defect_rate_pct": 0.5}], ["defect_rate_pct"])


def test_downtime_by_reason_scalar_result_fails_plan_validation():
    """The exact C4 symptom: a downtime_hours_by_reason answer with no
    reason_code column (a single scalar total) must be flagged, not rendered."""
    plan = QueryPlan(
        intent="generic", query_mode="generic", strategy="deterministic",
        kpis=["downtime_hours_by_reason"], ranking_metric="downtime_hours_by_reason",
        dimensions=[], limit=20,
    )
    sql = "SELECT ROUND(SUM(dt.duration_minutes) / 60.0, 2) AS downtime_hours FROM fact_downtime dt"
    violations = _validate_sql_result_against_plan(sql, ["downtime_hours"], plan, None)
    assert any("reason_code" in v for v in violations)


def test_downtime_by_reason_correct_breakdown_passes_validation():
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = heuristic_plan("Giờ dừng máy theo nguyên nhân")
        sql = build_deterministic_sql(plan, None)
    assert sql is not None
    assert "reason_code" in sql.lower()
    columns = ["machine_name", "production_line", "reason_code", "downtime_hours", "incident_count"]
    violations = _validate_sql_result_against_plan(sql, columns, plan, None)
    assert violations == []


def test_downtime_by_reason_trend_shape_is_exempt_from_reason_code_guard():
    """The dashboard's own 6-month downtime trend card legitimately groups
    downtime_hours_by_reason by MONTH, not by reason — must not be flagged."""
    plan = QueryPlan(
        intent="generic", query_mode="trend", strategy="deterministic",
        kpis=["downtime_hours_by_reason"], ranking_metric="downtime_hours_by_reason",
        dimensions=[], time_grain="month", limit=6,
    )
    sql = "SELECT period, ROUND(SUM(dt.duration_minutes) / 60.0, 2) AS downtime_hours FROM fact_downtime dt GROUP BY period ORDER BY period ASC"
    violations = _validate_sql_result_against_plan(sql, ["period", "downtime_hours"], plan, None)
    assert not any("reason_code" in v for v in violations)
