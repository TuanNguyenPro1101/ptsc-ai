"""Guards for shared WIP changes carried by the PMO branch.

These tests keep PMO improvements from silently changing the live mechanical
pilot. They intentionally exercise the real shared helpers, not stubs.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from confidence import compute_confidence  # noqa: E402
from insight import _build_chart_description  # noqa: E402
from planner_intent import is_ascending_rank_question  # noqa: E402
from request_context import RequestContext, request_context_scope  # noqa: E402
from routers._query_pipeline import _resolve_postprocess_results  # noqa: E402
from sql_engine import _detect_primary_dimension_intent  # noqa: E402
from semantic import field_labels  # noqa: E402
from request_intent import default_suggested_questions  # noqa: E402


def test_primary_dimension_detection_keeps_mechanical_behavior() -> None:
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        assert _detect_primary_dimension_intent("Top khách hàng theo doanh thu") == "customer"


def test_fast_deterministic_postprocess_patches_confidence_for_mechanical() -> None:
    rows = [
        {"customer_name": "KH A", "sales_revenue": 120.0},
        {"customer_name": "KH B", "sales_revenue": 80.0},
    ]
    planner = {"strategy": "deterministic", "complexity": "low", "rationale": "mechanical-test"}
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        insight, _ = asyncio.run(
            _resolve_postprocess_results(
                question="Top khách hàng theo doanh thu",
                sql="SELECT customer_name, sales_revenue FROM fact_sales_order",
                rows=rows,
                columns=["customer_name", "sales_revenue"],
                tables_used=["fact_sales_order"],
                planner=planner,
            )
        )
    expected = compute_confidence(
        {"strategy": "deterministic", "has_data": True, "has_numeric_cols": True, "row_count": 2}
    ).score
    assert insight.confidence == expected


def test_chart_description_uses_categorical_ranking_wording_for_heavy_and_mechanical() -> None:
    heavy_rows = [
        {"contract_name": "HD-01", "billing_gap": 1200},
        {"contract_name": "HD-02", "billing_gap": 2200},
    ]
    heavy_description = _build_chart_description(
        chart_type="bar",
        x_key="contract_name",
        y_keys=["billing_gap"],
        rows=heavy_rows,
        labels_map=field_labels(["contract_name", "billing_gap"]),
    )
    assert "cao nhất ở" in heavy_description.lower()

    mechanical_rows = [
        {"machine_name": "Máy A", "downtime_hours": 12.0},
        {"machine_name": "Máy B", "downtime_hours": 5.0},
    ]
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        mechanical_description = _build_chart_description(
            chart_type="bar",
            x_key="machine_name",
            y_keys=["downtime_hours"],
            rows=mechanical_rows,
            labels_map=field_labels(["machine_name", "downtime_hours"]),
        )
    assert "cao nhất ở" in mechanical_description.lower()
    assert "xu hướng" not in mechanical_description.lower()


def test_mechanical_rank_phrase_with_measure_between_it_and_nhat_is_ascending() -> None:
    assert is_ascending_rank_question("Máy nào có ít lỗi nhất?") is True


def test_mechanical_starters_remain_mechanical_domain_questions() -> None:
    starters = default_suggested_questions("mechanical_manufacturing")
    text = " ".join(starters).lower()
    assert "oee" in text or "sku" in text or "downtime" in text
    assert "nhiệm vụ" not in text


def test_mechanical_heuristic_does_not_call_pmo_catalog(monkeypatch) -> None:
    import planner

    def fail_if_called():
        raise AssertionError("PMO LLM catalog must not be used for mechanical planning")

    monkeypatch.setattr(planner, "_pmo_llm_catalog", fail_if_called)
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = planner.heuristic_plan("Top máy theo OEE")
    assert plan.strategy == "deterministic"
