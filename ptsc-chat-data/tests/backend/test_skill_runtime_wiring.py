"""Pilot-facing skill wiring tests.

This locks the intended P1 integration: skills improve template-specific KPI
understanding and insight tone, while non-heavy SQL remains on the LLM path
until template-specific deterministic builders exist.
"""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest

from planner import heuristic_plan
from planner_intent import detect_kpis
from request_context import RequestContext, request_context_scope


def _template_context(template: str):
    org_id = f"skill-runtime-{template}"
    return patch(
        "org_store.get_org",
        return_value={"org_id": org_id, "industry": template, "plan": "active"},
    ), request_context_scope(RequestContext(org_id=org_id))


@pytest.mark.parametrize(
    "template,question,expected_kpi",
    [
        ("mechanical_manufacturing", "OEE tháng này của line A", "oee"),
        ("mechanical_manufacturing", "tỷ lệ lỗi theo sản phẩm", "defect_rate"),
        ("mechanical_manufacturing", "sản lượng tháng này", "production_yield"),
        ("mechanical_manufacturing", "máy nào có downtime cao nhất", "downtime_hours_by_reason"),
        ("mechanical_manufacturing", "doanh thu tháng này bao nhiêu", "sales_revenue"),
        ("commerce_logistics", "top 10 SKU theo doanh thu", "revenue_net"),
        ("commerce_logistics", "vòng quay tồn kho theo sản phẩm", "inventory_turnover"),
        ("commerce_logistics", "tỷ lệ giao đúng hạn theo tuyến", "on_time_delivery_pct"),
        ("commerce_logistics", "biên lợi nhuận theo danh mục sản phẩm", "gross_margin_pct"),
        ("real_estate_services", "công suất phòng tháng này", "occupancy_rate"),
        ("real_estate_services", "RevPAR theo dự án", "revpar"),
        ("real_estate_services", "doanh số agent nào cao nhất", "agent_productivity"),
        ("real_estate_services", "xu hướng chi phí theo tháng", "cogs_pct_fnb"),
    ],
)
def test_skill_aliases_map_to_template_metrics(template: str, question: str, expected_kpi: str) -> None:
    org_patch, ctx = _template_context(template)
    with org_patch, ctx:
        assert expected_kpi in detect_kpis(question)

        plan = heuristic_plan(question)
        assert expected_kpi in plan.kpis
        assert plan.ranking_metric == expected_kpi
        # v8.1: non-heavy questions whose KPI matches a template metric now route
        # deterministic-first (build_deterministic_sql tries a non-heavy builder,
        # falling back to LLM if none matches). Previously they were forced to LLM.
        assert plan.strategy == "deterministic"


def test_insight_prompt_includes_template_skill_context(monkeypatch) -> None:
    import insight
    from schemas import InsightResponse

    captured: dict[str, str] = {}

    async def fake_generate_structured_output(**kwargs):
        captured["system_prompt"] = kwargs["system_prompt"]
        return InsightResponse(
            summary="OEE thấp hơn ngưỡng vận hành.",
            trends=[],
            anomalies=[],
            causes=[],
            actions=[],
            confidence=0.8,
            data_sources=[],
        )

    monkeypatch.setattr(insight, "get_named_cache", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(insight, "set_named_cache", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(insight, "generate_structured_output", fake_generate_structured_output)

    org_patch, ctx = _template_context("mechanical_manufacturing")
    with org_patch, ctx:
        asyncio.run(
            insight.generate_insight_payload(
                "OEE tháng này thế nào?",
                "SELECT 0.62 AS oee",
                [{"oee": 0.62}],
                ["fact_production_run"],
            )
        )

    assert "Ngữ cảnh ngành: Cơ khí & Sản xuất" in captured["system_prompt"]
    assert "OEE < 65%" in captured["system_prompt"]
