"""C5 + side-findings (QA re-test 2026-07-12) — the OTD/OEE-class divergence class.

Root cause: build_query_plan uses the offline-correct heuristic (deterministic)
plan only when _heuristic_confidence > 0.9; otherwise it calls the LLM planner,
which can re-plan an audited mechanical KPI into a divergent answer (OTD rendered
as a 0–1 ratio 0.50 instead of 44.4; "OEE tháng 5" empty). The deterministic
builders are correct and mirror the dashboard, so for these KPIs the runtime
forces the deterministic builder at the LAST decision point before SQL generation
(_should_force_audited_deterministic), covering both the LLM-planner and the
temporal-refinement→llm flip. Plus: a month with no year ("tháng 5") and a plain
space between month and year ("tháng 5 2026") must resolve to a concrete period.
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from planner import _extract_explicit_month, build_deterministic_sql, heuristic_plan  # noqa: E402
from request_context import RequestContext, request_context_scope  # noqa: E402
from schemas import QueryPlan  # noqa: E402
from sql_engine import _should_force_audited_deterministic  # noqa: E402


def _mech_plan(kpi: str, strategy: str = "llm") -> QueryPlan:
    # Simulate a plan the LLM planner / refinement flip produced with strategy="llm".
    return QueryPlan(
        intent="generic", query_mode="generic", strategy=strategy,
        kpis=[kpi], ranking_metric=kpi, dimensions=[], limit=20,
    )


# --- the guard decision (covers both divergence paths) --------------------------

def test_force_deterministic_for_audited_mechanical_kpis_even_when_strategy_is_llm():
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        for kpi in ("otd_pct", "oee", "downtime_hours_by_reason", "ar_days_outstanding"):
            assert _should_force_audited_deterministic(_mech_plan(kpi, strategy="llm")), kpi


def test_do_not_force_deterministic_for_non_audited_kpi():
    # Revenue has its own routing already (QA C1/C7/D2 all passed); don't steal it.
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        assert not _should_force_audited_deterministic(_mech_plan("sales_revenue"))
        assert not _should_force_audited_deterministic(_mech_plan("gross_margin_by_sku"))


def test_do_not_force_deterministic_for_non_mechanical_template():
    # Scoped to the current pilot template; commerce/real_estate keep existing routing.
    with request_context_scope(RequestContext(org_id="commerce_logistics")):
        assert not _should_force_audited_deterministic(_mech_plan("otd_pct"))
    with request_context_scope(RequestContext(org_id="heavy_industry")):
        assert not _should_force_audited_deterministic(_mech_plan("oee"))


def test_real_otd_question_resolves_to_audited_kpi_and_is_forced():
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = heuristic_plan("Tỷ lệ giao hàng đúng hạn tháng 5 2026")
        assert plan.kpis[:1] == ["otd_pct"]
        assert _should_force_audited_deterministic(plan)


# --- period parsing: plain-space year + bare month (no year) --------------------

def test_explicit_month_accepts_plain_space_between_month_and_year():
    # "tháng 5 2026" (no slash, no "năm") previously did NOT parse.
    assert _extract_explicit_month("doanh thu tháng 5 2026") == "2026-05"
    assert _extract_explicit_month("Tỷ lệ giao hàng đúng hạn tháng 5/2026") == "2026-05"
    assert _extract_explicit_month("báo cáo tháng 3 năm 2025") == "2025-03"


def test_explicit_month_bare_month_resolves_to_current_year():
    assert _extract_explicit_month("OEE theo máy tháng 5") == f"{date.today().year}-05"


def test_explicit_month_no_false_positive_on_top_n():
    # "top 5 sản phẩm" must NOT be read as a month.
    assert _extract_explicit_month("top 5 sản phẩm theo doanh thu") is None
    assert _extract_explicit_month("Top 5 SKU theo doanh thu") is None


def test_explicit_month_invalid_month_ignored():
    assert _extract_explicit_month("mã hàng 77 tháng 13") is None


# --- OEE builder now honors an explicit month -----------------------------------

def test_oee_builder_applies_explicit_month_filter():
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = heuristic_plan("OEE theo máy tháng 5 2026")
        sql = build_deterministic_sql(plan, None)
    assert sql is not None
    assert "explicit_month=2026-05" in plan.rationale
    assert "2026-05-01" in sql and "2026-06-01" in sql
    assert "pr.run_date" in sql


def test_oee_builder_no_month_filter_without_period():
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = heuristic_plan("OEE theo máy")
        sql = build_deterministic_sql(plan, None)
    assert sql is not None
    assert "2026-" not in sql  # no hard-coded month bound when no period asked
