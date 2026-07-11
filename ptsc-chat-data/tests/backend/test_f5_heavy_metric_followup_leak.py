"""F5 (dev brief 2026-07-11, "heavy-first instance H") — a generic-ranking follow-up
("máy nào tệ nhất?") must never route a non-heavy tenant to a heavy-only metric/profile,
and if a profile-resolution failure ever happens anyway, chat must never show the raw
planner/SQL-validator error or table names.

Three-part fix:
  1. planner.heuristic_plan: RISK_METRIC_BY_ENTITY is a heavy-only entity->metric map;
     it's now remapped through LEGACY_KPI_TEMPLATE_MAP for the current template, same
     as detect_kpis already does for text-matched KPIs.
  2. planner._sanitize_plan: plan.intent is now validated against the CURRENT
     template's supported intents (not the global heavy-industry set), so a heavy
     intent (e.g. "asset") carried forward from conversation context resets to
     "generic" for a non-heavy tenant instead of surviving into SQL generation.
  3. routers._public._sanitize_pipeline_error_detail + sql_engine._warn_if_heavy_leak_at_plan_time:
     a planner/SQL-validator ValueError never reaches chat with table/column names
     embedded, and a heavy-only required-table resolution fires a Sentry signal at
     PLAN time (before SQL is generated), closing the blind spot in the existing
     _warn_if_heavy_leak (which only inspected executed SQL).
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from planner import _apply_context_metric_inheritance_to_fallback, heuristic_plan
from request_context import RequestContext, request_context_scope
from routers._public import _sanitize_pipeline_error_detail
from schemas import QueryPlan
from sql_engine import _required_tables_for_plan, _warn_if_heavy_leak_at_plan_time


def test_risk_metric_by_entity_remaps_for_mechanical_template():
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = heuristic_plan("Thiết bị nào rủi ro nhất?", primary_intent="asset")
    assert "asset_downtime_hours" not in plan.kpis
    assert plan.ranking_metric != "asset_downtime_hours"


def test_risk_metric_by_entity_unchanged_for_heavy_industry():
    with request_context_scope(RequestContext(org_id="heavy_industry")):
        plan = heuristic_plan("hợp đồng nào đang chậm", primary_intent="contract")
    assert plan.kpis[0] == "contract_risk_score"


def test_sanitize_plan_resets_leaked_heavy_intent_for_nonheavy_template():
    previous_plan = QueryPlan(
        intent="asset", query_mode="risk", strategy="deterministic", complexity="medium",
        detail_level="summary", dimensions=["asset_name"], kpis=["asset_downtime_hours"],
        ranking_metric="asset_downtime_hours", requested_fields=["asset_name", "asset_downtime_hours"],
        coverage_profile=["asset_name", "asset_downtime_hours"], time_grain="none", limit=20,
        hard_reasoning=False, rationale="heuristic-planner",
    )
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        fresh = heuristic_plan("máy nào tệ nhất?")
        followup = _apply_context_metric_inheritance_to_fallback(
            "máy nào tệ nhất?", fresh, {"previous_planner": previous_plan.model_dump()},
        )
    assert followup.intent != "asset"
    assert "asset_downtime_hours" not in followup.kpis
    required_tables = _required_tables_for_plan(followup)
    assert "fact_asset_utilization" not in required_tables
    assert "dim_asset" not in required_tables


def test_sanitize_plan_keeps_heavy_intent_for_heavy_industry():
    previous_plan = QueryPlan(
        intent="asset", query_mode="risk", strategy="deterministic", complexity="medium",
        detail_level="summary", dimensions=["asset_name"], kpis=["asset_downtime_hours"],
        ranking_metric="asset_downtime_hours", requested_fields=["asset_name", "asset_downtime_hours"],
        coverage_profile=["asset_name", "asset_downtime_hours"], time_grain="none", limit=20,
        hard_reasoning=False, rationale="heuristic-planner",
    )
    with request_context_scope(RequestContext(org_id="heavy_industry")):
        fresh = heuristic_plan("Top thiết bị nào", primary_intent="asset")
        followup = _apply_context_metric_inheritance_to_fallback(
            "Top thiết bị nào", fresh, {"previous_planner": previous_plan.model_dump()},
        )
    assert followup.intent == "asset"
    assert followup.kpis == ["asset_downtime_hours"]


def test_sanitize_pipeline_error_detail_redacts_disallowed_table_message():
    raw = "Disallowed table access: fact_asset_utilization, dim_asset"
    sanitized = _sanitize_pipeline_error_detail(raw)
    assert "fact_asset_utilization" not in sanitized
    assert "dim_asset" not in sanitized
    assert sanitized != raw


def test_sanitize_pipeline_error_detail_redacts_unknown_column_message():
    raw = "Unknown column reference: fa.some_internal_column"
    sanitized = _sanitize_pipeline_error_detail(raw)
    assert "some_internal_column" not in sanitized


def test_sanitize_pipeline_error_detail_passes_through_honest_messages():
    honest = "Không thể tạo SQL đúng intent câu hỏi (khách hàng/dự án/hợp đồng)."
    assert _sanitize_pipeline_error_detail(honest) == honest


def test_sanitize_pipeline_error_detail_redacts_d6_exact_plan_profile_message():
    # CTO nghiệm thu 2026-07-11: the EXACT message QA saw leaked to chat is the
    # plan-profile wrapper (sql_engine.py:2774) embedding the raw required-table
    # violation (:1553) — it matched none of the lower-level markers, so it must be
    # explicitly redacted or the defense-in-depth layer misses its own target class.
    raw = (
        "Planner profile 'generic:ranking:summary:asset_downtime_hours' chưa đáp ứng: "
        "Thiếu bảng bắt buộc: dim_asset, fact_asset_utilization"
    )
    sanitized = _sanitize_pipeline_error_detail(raw)
    assert "dim_asset" not in sanitized
    assert "fact_asset_utilization" not in sanitized
    assert "asset_downtime_hours" not in sanitized
    assert sanitized != raw


def test_warn_if_heavy_leak_at_plan_time_fires_for_nonheavy_leaked_table(caplog):
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        with caplog.at_level(logging.WARNING):
            _warn_if_heavy_leak_at_plan_time(["fact_asset_utilization", "dim_asset", "dim_customer"])
    msgs = [r.getMessage() for r in caplog.records]
    assert any("heavy_leak_plan_time" in m and "fact_asset_utilization" in m for m in msgs), msgs


def test_warn_if_heavy_leak_at_plan_time_silent_when_clean(caplog):
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        with caplog.at_level(logging.WARNING):
            _warn_if_heavy_leak_at_plan_time(["fact_sales_order", "dim_customer"])
    assert not any("heavy_leak_plan_time" in r.getMessage() for r in caplog.records)


def test_warn_if_heavy_leak_at_plan_time_silent_for_heavy_tenant(caplog):
    with request_context_scope(RequestContext(org_id="heavy_industry")):
        with caplog.at_level(logging.WARNING):
            _warn_if_heavy_leak_at_plan_time(["fact_asset_utilization", "dim_asset"])
    assert not any("heavy_leak_plan_time" in r.getMessage() for r in caplog.records)
