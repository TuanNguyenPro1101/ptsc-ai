"""Regression guards for the template-agnostic P0 narrative port pack."""

from __future__ import annotations

import asyncio
from pathlib import Path

from insight import (
    _build_chart_description,
    _fallback_chart_configs,
    build_deterministic_insight_payload,
)
from metric_registry import template_metric_labels
from operational_store import OperationalStore
from planner_intent import is_ascending_rank_question
from request_context import RequestContext, request_context_scope
from request_intent import default_suggested_questions
from routers import ops
from schemas import QueryPlan
from semantic import field_label
from sql_engine import _decision_metadata


def test_ascending_rank_allows_measured_noun_between_choosing_words() -> None:
    assert is_ascending_rank_question("Đơn vị nào có ít nhiệm vụ nhất?") is True
    assert is_ascending_rank_question("Máy nào có ít lỗi nhất?") is True


def test_ascending_insight_headline_uses_the_minimum() -> None:
    response = build_deterministic_insight_payload(
        "Đơn vị nào có ít doanh thu nhất?",
        [{"unit_name": "A", "revenue": 100}, {"unit_name": "B", "revenue": 10}],
        ["unit_name", "revenue"],
        ["fact_project_finance"],
    )
    assert "B có doanh thu thấp nhất" in response.summary
    assert "A đang dẫn đầu" not in response.summary


def test_list_insight_has_no_numeric_filler_cause_or_action() -> None:
    response = build_deterministic_insight_payload(
        "Danh sách dự án đang mở",
        [{"project_name": "A", "status": "open"}],
        ["project_name", "status"],
        ["dim_project"],
    )
    assert "Xem bảng chi tiết" in response.summary
    assert response.causes == []
    assert response.actions == []


def test_categorical_bar_description_describes_rank_not_time_trend() -> None:
    description = _build_chart_description(
        "bar",
        "unit_name",
        ["revenue"],
        [{"unit_name": "A", "revenue": 100}, {"unit_name": "B", "revenue": 10}],
        {"unit_name": "đơn vị", "revenue": "doanh thu"},
    )
    assert "cao nhất" in description
    assert "thấp nhất" in description
    assert "điểm đầu" not in description
    assert "tăng " not in description
    assert "theo theo" not in description


def test_chart_fallback_skips_single_row_and_labels_multirow_metric() -> None:
    assert _fallback_chart_configs(
        "Tổng doanh thu", [{"revenue": 10}], ["revenue"], {"revenue": "Doanh thu"}
    ) == []
    charts = _fallback_chart_configs(
        "Doanh thu theo đơn vị",
        [{"unit_name": "A", "revenue": 100}, {"unit_name": "B", "revenue": 10}],
        ["unit_name", "revenue"],
        {"unit_name": "đơn vị", "revenue": "Doanh thu"},
    )
    assert charts
    assert charts[0].title == "Doanh thu theo đơn vị"


def test_decision_explanation_uses_template_neutral_dimensions() -> None:
    decision = _decision_metadata(QueryPlan(kpis=["revenue"]), "Doanh thu thế nào?")
    assert decision["mode"] == "auto_with_explain"
    assert all(term not in decision["explanation"] for term in ("máy", "khách hàng", "sản phẩm"))


def test_metric_display_label_falls_back_to_template_metrics() -> None:
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        labels = template_metric_labels()
        assert labels["mtbf_hours"] == "MTBF (giờ giữa hai sự cố)"
        assert field_label("mtbf_hours") == labels["mtbf_hours"]


def _audit_row(org_id: str, question: str) -> dict[str, object]:
    return {
        "tenant_id": org_id,
        "query_id": f"q-{org_id}-{question}",
        "user_id": "u",
        "user_role": "Admin",
        "session_id": "s",
        "question": question,
        "sql": "",
        "tables_used": "[]",
        "row_count": 1,
        "duration_ms": 1,
        "connector": "sqlite",
        "status": "success",
        "created_at": "2026-09-12T00:00:00Z",
    }


def test_learned_suggestions_are_tenant_scoped(tmp_path: Path) -> None:
    store = OperationalStore(str(tmp_path / "ops.db"))
    store.ensure_tables()
    with request_context_scope(RequestContext(org_id="org-a")):
        store.append_audit_log(_audit_row("org-a", "Doanh thu của A là bao nhiêu?"))
    with request_context_scope(RequestContext(org_id="org-b")):
        store.append_audit_log(_audit_row("org-b", "Doanh thu của B là bao nhiêu?"))

    with request_context_scope(RequestContext(org_id="org-a")):
        assert store.recent_questions() == ["Doanh thu của A là bao nhiêu?"]
    with request_context_scope(RequestContext(org_id="org-b")):
        assert store.recent_questions() == ["Doanh thu của B là bao nhiêu?"]


def test_template_starters_precede_learned_suggestions(monkeypatch) -> None:
    class Store:
        def recent_questions(self, limit: int = 200) -> list[str]:
            return ["Top 5 khách hàng theo doanh thu hiện tại"]

    async def allow(_request):
        return {"org_id": "mechanical_manufacturing", "user_id": "u", "role": "Admin"}

    monkeypatch.setattr(ops, "_require_authenticated_access", allow)
    monkeypatch.setattr(ops, "_ops_store", lambda: Store())
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        result = asyncio.run(ops.suggestions(object()))

    starters = default_suggested_questions("mechanical_manufacturing")
    assert result["suggestions"][:3] == starters[:3]


def test_percentages_use_vietnamese_decimal_notation():
    """Narrative text sits next to values formatted by format_value_for_column,
    which uses a comma. An f-string "%.1f" printed "53.7%" beside "1.234" in the
    same sentence."""
    from units import format_percent_vi

    assert format_percent_vi(53.7) == "53,7%"
    assert format_percent_vi(25.0) == "25,0%"
    # Vietnamese groups thousands with a dot and separates decimals with a comma.
    assert format_percent_vi(1234.5) == "1.234,5%"


def test_narrative_never_calls_the_whole_result_a_top_group():
    """"nhóm top 27" when all 27 departments are on screen is wrong, and the
    default action promised early reaction to a trend reversal on data that
    holds a single period."""
    import insight as insight_module

    source = Path(insight_module.__file__).read_text(encoding="utf-8")
    for phrase in ("nhóm top", "phản ứng sớm", "xu hướng đảo chiều"):
        assert phrase not in source, phrase
