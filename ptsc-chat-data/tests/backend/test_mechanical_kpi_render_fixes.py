"""Regression guards for the 3 findings from the live authenticated v88 smoke
(2026-07-03, GenG QA tenant on prod). All three were on the mechanical demo
surface and were invisible to CI/evals (which check SQL validity + unit-family,
not semantic value-bounds or table/insight consistency)."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from insight import _metric_preferences_from_question
from planner import heuristic_plan
from planner_sql_nonheavy import build_nonheavy_deterministic_sql
from request_context import RequestContext, request_context_scope


def _mechanical_context():
    org_id = "mech-kpi-render"
    return patch(
        "org_store.get_org",
        return_value={"org_id": org_id, "industry": "mechanical_manufacturing", "plan": "growth"},
    ), request_context_scope(RequestContext(org_id=org_id))


def test_oee_clamps_performance_so_oee_cannot_exceed_100pct() -> None:
    # Smoke found OEE=4.3776 (438%, mathematically impossible). Performance
    # (actual_qty / theoretical-capacity) was unclamped; every OEE builder must cap it.
    org_patch, ctx = _mechanical_context()
    with org_patch, ctx:
        plan = heuristic_plan("OEE theo máy")
        assert plan.kpis[0] == "oee"
        sql = build_nonheavy_deterministic_sql(plan, None)
    assert sql and "AS oee" in sql
    assert "THEN 1.0 ELSE pr.actual_qty / NULLIF(m.capacity_per_hour" in sql
    # the raw (unclamped) performance factor must no longer appear on its own
    assert "* (pr.actual_qty / NULLIF(m.capacity_per_hour * pr.run_time_minutes / 60.0, 0)) *" not in sql


def test_otd_by_month_is_deterministic_and_percentage_points() -> None:
    # Smoke found "OTD theo tháng" fell to the LLM path → raw 0.8 → rendered
    # "0,80%". It must hit the deterministic trend builder and emit 0-100 points.
    org_patch, ctx = _mechanical_context()
    with org_patch, ctx:
        plan = heuristic_plan("tỷ lệ giao hàng đúng hạn theo tháng")
        sql = build_nonheavy_deterministic_sql(plan, None)
    assert sql, "by-month OTD must be deterministic (trend builder), not the LLM path"
    assert "AS otd_pct" in sql
    assert "AS period" in sql
    assert "* 100.0" in sql  # 0-100 points → renders 80% not 0,80%


def test_margin_by_sku_field_recognized_so_insight_does_not_false_abstain() -> None:
    # Smoke: margin-by-SKU table rendered 45,17% but the insight abstained
    # ("thiếu gross_margin_pct/…") — the field-list omitted the actual output
    # column gross_margin_by_sku, so the pipeline saw the metric as unsatisfied.
    fields = _metric_preferences_from_question("biên lợi nhuận theo sản phẩm")
    assert "gross_margin_by_sku" in fields
