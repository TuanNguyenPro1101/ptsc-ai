from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from insight import _metric_preferences_from_question, _pick_dimension_column, _pick_primary_metric
from planner import build_query_plan, heuristic_plan
from planner_sql_nonheavy import build_nonheavy_deterministic_sql
from request_context import RequestContext, request_context_scope
from semantic import field_label
from sql_engine import _clamp_oee_rows


def _mech():
    org_id = "smoke-round2-mech"
    return (
        patch(
            "org_store.get_org",
            return_value={"org_id": org_id, "industry": "mechanical_manufacturing", "plan": "growth"},
        ),
        request_context_scope(RequestContext(org_id=org_id)),
    )


def test_oee_window_by_machine_is_filter_not_time_grain() -> None:
    p, scope = _mech()
    with p, scope:
        plan = heuristic_plan("OEE trung bình 6 tháng gần đây theo máy")
    assert plan.kpis[0] == "oee"
    assert plan.time_grain == "none"
    assert "relative_window=6_month" in plan.rationale


def test_oee_by_machine_builder_applies_relative_window_filter() -> None:
    p, scope = _mech()
    with p, scope:
        plan = heuristic_plan("OEE theo máy 6 tháng gần đây")
        sql = build_nonheavy_deterministic_sql(plan, None)
    assert sql
    assert "AS oee" in sql
    assert "-6 months" in sql
    assert "GROUP BY m.machine_name, m.production_line ORDER BY oee DESC" in sql


def test_defect_trend_leads_with_defect_metric() -> None:
    p, scope = _mech()
    with p, scope:
        plan = heuristic_plan("tỷ lệ lỗi theo tháng")
        sql = build_nonheavy_deterministic_sql(plan, None)
    assert sql
    assert "AS defect_rate_pct" in sql
    assert sql.index("AS defect_rate_pct") < sql.index("AS actual_qty")
    assert sql.index("AS defect_rate_pct") < sql.index("AS oee")


def test_inventory_days_builder_emits_days_metric() -> None:
    p, scope = _mech()
    with p, scope:
        plan = heuristic_plan("Số ngày tồn kho của top 10 SKU")
        sql = build_nonheavy_deterministic_sql(plan, None)
    assert sql
    assert "AS inventory_days" in sql
    assert "sold_qty_90d" in sql
    # PG-safe null ordering (a bare alias + NULLS LAST) — NOT the alias-in-CASE
    # form, which Postgres rejects (#4). NULLS LAST keeps no-recent-sales SKUs last.
    assert "ORDER BY inventory_days DESC NULLS LAST" in sql
    assert "ORDER BY CASE WHEN inventory_days" not in sql


def test_pick_dimension_prefers_entity_over_period_when_both_exist() -> None:
    rows = [
        {"period": "2026-05", "machine_name": "CNC-01", "oee": 0.84},
        {"period": "2026-06", "machine_name": "CNC-02", "oee": 0.79},
    ]
    assert _pick_dimension_column(["period", "machine_name", "oee"], rows, ["oee"]) == "machine_name"
    assert _pick_dimension_column(["period", "sales_revenue"], [{"period": "2026-05", "sales_revenue": 100}], ["sales_revenue"]) == "period"


def test_defect_questions_prefer_defect_metrics_in_insight() -> None:
    prefs = _metric_preferences_from_question("còn tỷ lệ lỗi theo máy thì sao")
    assert prefs[0] == "defect_rate_pct"
    assert _pick_primary_metric(
        ["actual_qty", "defect_rate_pct", "defect_qty"],
        question="còn tỷ lệ lỗi theo máy thì sao",
    ) == "defect_rate_pct"


def test_defect_by_machine_builder_orders_by_defect_rate() -> None:
    p, scope = _mech()
    with p, scope:
        plan = heuristic_plan("tỷ lệ lỗi theo máy")
        sql = build_nonheavy_deterministic_sql(plan, None)
    assert sql
    assert "AS defect_rate_pct" in sql
    assert "ORDER BY defect_rate_pct DESC" in sql
    assert sql.index("AS defect_rate_pct") < sql.index("AS actual_qty")


def test_followup_inherits_oee_metric_across_turns() -> None:
    p, scope = _mech()
    with p, scope:
        turn1 = heuristic_plan("OEE theo máy 6 tháng gần đây")
        turn2 = asyncio.run(
            build_query_plan(
                "chi tiết theo tháng",
                None,
                {
                    "previous_planner": turn1.model_dump(),
                    "previous_question": "OEE theo máy 6 tháng gần đây",
                    "previous_columns": ["machine_name", "oee"],
                    "enforce_scope": False,
                },
            )
        )
        turn3 = asyncio.run(
            build_query_plan(
                "máy nào thấp nhất",
                None,
                {
                    "previous_planner": turn2.model_dump(),
                    "previous_question": "chi tiết theo tháng",
                    "previous_columns": ["period", "machine_name", "oee"],
                },
            )
        )
        sql3 = build_nonheavy_deterministic_sql(turn3, None)
    assert turn2.kpis[0] == "oee"
    assert turn2.time_grain == "month"
    assert turn2.strategy == "deterministic"
    assert "implicit-metric-followup" in turn2.rationale
    assert turn3.kpis[0] == "oee"
    assert "rank_asc" in turn3.rationale
    assert sql3
    assert "ORDER BY oee ASC" in sql3


def test_curated_metric_labels_cover_smoke_columns() -> None:
    assert field_label("downtime_hours_by_reason") == "giờ dừng máy theo nguyên nhân"
    assert field_label("ar_days_outstanding") == "số ngày công nợ phải thu"
    assert field_label("otd_pct") == "tỷ lệ giao hàng đúng hạn (%)"
    assert field_label("gross_margin_by_sku") == "biên lợi nhuận theo SKU"
    assert field_label("inventory_days") == "số ngày tồn kho"


def test_oee_guard_clamps_out_of_range_values() -> None:
    rows = [
        {"period": "2026-05", "machine_name": "CNC-01", "oee": 4.23},
        {"period": "2026-06", "machine_name": "CNC-02", "oee": 0.87},
    ]
    clamped = _clamp_oee_rows(rows, ["period", "machine_name", "oee"], heuristic_plan("OEE theo máy"))
    assert clamped[0]["oee"] == 1.0
    assert clamped[1]["oee"] == 0.87
