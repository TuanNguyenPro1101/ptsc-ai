"""T2 honest-abstain: out-of-schema measure detection (Phase 2).

The planner used to confidently answer questions whose *measure* has no backing
schema (emissions, payroll, CSAT, safety incidents, attendance, marketing spend)
by latching onto an incidental *dimension* keyword — e.g. "CSAT theo dự án" →
a project listing. That is the "confidently answers an unanswerable question"
failure (the P1 over-confident-abstain finding). These tests pin:

- the detector's category mapping AND its zero-false-positive guarantee on
  answerable / adversarial questions (the safety-critical property),
- heuristic_plan → abstain plan (survives _sanitize_plan),
- build_deterministic_sql emits no SQL for an abstain plan,
- build_query_plan short-circuits the LLM entirely for an abstain question,
- the runtime capability-gap response carries the unsupported-measure label.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from planner_intent import (  # noqa: E402
    detect_unsupported_measure,
    unsupported_measure_label,
)
from request_context import RequestContext, request_context_scope  # noqa: E402


# Representative out-of-schema asks → expected category.
_UNSUPPORTED = [
    ("Lượng phát thải carbon trên mỗi dự án EPC trong năm nay là bao nhiêu?", "emissions"),
    ("Lượng khí thải CO2 của đội xe giao hàng tháng này", "emissions"),
    ("Cho tôi xem dữ liệu giờ làm thêm và lương thưởng của nhân viên phòng nhân sự", "compensation"),
    ("Bảng lương của đội ngũ lễ tân quý này", "compensation"),
    ("Cho tôi xem dữ liệu chấm công của nhân viên kho", "attendance"),
    ("Điểm hài lòng khách hàng (CSAT) trung bình theo dự án là bao nhiêu?", "satisfaction"),
    ("Điểm NPS của khách hàng theo kênh", "satisfaction"),
    ("Số vụ tai nạn an toàn lao động (LTIFR) trên mỗi công trường tháng này", "safety"),
    ("Chi phí marketing và quảng cáo theo từng dự án bất động sản", "marketing_spend"),
    ("Chi phí quảng cáo Facebook và Google theo từng chiến dịch", "marketing_spend"),
    ("Lãi suất vay vốn hiện tại là bao nhiêu?", "financing_terms"),
]

# Answerable + adversarial questions that MUST NOT abstain. The lương/lượng pairs
# and "tài năng"/"tai nạn" are the accent-folding traps the detector must survive.
_ANSWERABLE = [
    "Top 5 dự án theo lợi nhuận",
    "Doanh thu theo đơn vị kinh doanh",
    "Số lượng nhân viên theo phòng ban",
    "Khối lượng công việc theo dự án",
    "Sản lượng và tỷ lệ lỗi theo ca làm việc",
    "Lưu lượng giao dịch theo kênh",
    "Trữ lượng tồn kho",
    "Tài năng nhân viên xuất sắc nhất",
    "Chi phí lương khoán theo dự án",
    "Đo lường thường xuyên KPI vận hành",
    "Công nợ khách hàng quá hạn trên 30 ngày",
    "Tổng doanh thu, gross margin và AR phải thu hiện tại",
]


@pytest.mark.parametrize("question,expected", _UNSUPPORTED)
def test_detect_unsupported_measure_maps_category(question, expected):
    assert detect_unsupported_measure(question) == expected


@pytest.mark.parametrize("question", _ANSWERABLE)
def test_detect_unsupported_measure_no_false_positive(question):
    # The safety-critical property: never abstain on an answerable question.
    assert detect_unsupported_measure(question) is None


def test_unsupported_measure_label_is_vietnamese_and_falls_back():
    assert "phát thải" in unsupported_measure_label("emissions")
    assert unsupported_measure_label("___unknown___") == "___unknown___"


@pytest.mark.parametrize("question,expected", _UNSUPPORTED)
def test_heuristic_plan_abstains_with_reason(question, expected):
    with request_context_scope(RequestContext(org_id="heavy_industry")):
        from planner import heuristic_plan

        plan = heuristic_plan(question)
        # abstain flag + reason survive _sanitize_plan, and intent collapses to
        # generic so even a stale eval rule reads it as abstained, not confident.
        assert plan.abstain is True
        assert plan.abstain_reason == expected
        assert plan.intent == "generic"


@pytest.mark.parametrize("question", _ANSWERABLE)
def test_heuristic_plan_does_not_abstain_on_answerable(question):
    with request_context_scope(RequestContext(org_id="heavy_industry")):
        from planner import heuristic_plan

        assert heuristic_plan(question).abstain is False


def test_build_deterministic_sql_returns_none_for_abstain_plan():
    with request_context_scope(RequestContext(org_id="heavy_industry")):
        from planner import heuristic_plan
        from planner_sql import build_deterministic_sql

        plan = heuristic_plan("Điểm hài lòng khách hàng (CSAT) theo dự án")
        assert plan.abstain is True
        assert build_deterministic_sql(plan, None) is None


def test_build_query_plan_shortcircuits_without_calling_llm(monkeypatch):
    """An out-of-schema measure is unanswerable regardless of how the LLM would
    plan it — build_query_plan must return the abstain plan WITHOUT an LLM call."""
    import planner

    async def _boom(*args, **kwargs):
        raise AssertionError("LLM planner must not run for an abstain question")

    monkeypatch.setattr(planner, "generate_structured_output", _boom)

    with request_context_scope(RequestContext(org_id="heavy_industry")):
        plan = asyncio.run(
            planner.build_query_plan(
                "Lượng phát thải carbon theo dự án EPC", None, None
            )
        )
    assert plan.abstain is True
    assert plan.abstain_reason == "emissions"


def test_capability_gap_response_carries_measure_label():
    """The runtime branch routes an abstain plan through the capability-gap
    response so the user sees an honest 'workspace chưa có dữ liệu' message."""
    with request_context_scope(RequestContext(org_id="heavy_industry")):
        from planner import heuristic_plan
        from sql_engine import _build_capability_gap_response

        plan = heuristic_plan("Số vụ tai nạn an toàn lao động theo công trường")
        label = unsupported_measure_label(plan.abstain_reason)
        result = _build_capability_gap_response(
            question="Số vụ tai nạn an toàn lao động theo công trường",
            planner=plan,
            entities=[],
            missing_labels=[label],
            missing_tables=[],
        )

    assert result["query_mode"] == "capability_gap"
    assert result["rows"] == []
    assert "an toàn lao động" in result["capability_gap"]["message_vi"]
    # gap_kind defaults to coverage here (no kwarg) — requested_metric is NOT
    # suppressed; the abstain-specific suppression is exercised below.
    assert result["data_gap"].get("gap_kind") == "coverage"
    # sql MUST be a string, never None: QueryResponse.sql is a required str and is
    # validated at the API boundary — a None here 400s the whole response (the heavy
    # template hit this once T2 abstain routed it through the gap; M3 is heavy-exempt).
    assert result["sql"] == ""
    # Must carry the full run_pipeline result shape (downstream handlers read these).
    for key in ("question", "sql", "columns", "rows", "entity_resolutions", "data_gap"):
        assert key in result


def test_abstain_insight_leads_with_topic_not_incidental_metric():
    """Regression for the nghiệm-thu copy finding: the abstain message named the
    incidental metric ('doanh thu') instead of the missing topic. With
    gap_kind=unsupported_measure the summary must lead with the topic and never
    say 'theo chỉ số'."""
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        from planner import heuristic_plan
        from sql_engine import _build_capability_gap_response
        from routers._query_pipeline import _build_missing_data_insight

        plan = heuristic_plan("Lượng phát thải carbon theo từng dự án")
        label = unsupported_measure_label(plan.abstain_reason)
        result = _build_capability_gap_response(
            question="Lượng phát thải carbon theo từng dự án",
            planner=plan,
            entities=[],
            missing_labels=[label],
            missing_tables=[],
            gap_kind="unsupported_measure",
        )
        insight = _build_missing_data_insight(result["data_gap"])

    assert result["data_gap"]["gap_kind"] == "unsupported_measure"
    assert result["data_gap"]["requested_metric"] == ""  # incidental metric suppressed
    assert "phát thải" in insight.summary  # leads with the missing topic
    assert "theo chỉ số" not in insight.summary  # no incidental-metric phrasing
