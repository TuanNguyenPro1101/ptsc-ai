"""P1 #6 — Golden set eval for non-heavy templates.

Each template has 10 representative questions that cover the core intent
categories (ranking, trend, breakdown, document lookup). These tests verify
that the planner produces sensible plans and that the intent classifier
routes correctly.

Run: pytest tests/backend/test_template_eval_golden.py -v
"""

from __future__ import annotations

import pytest
from unittest.mock import patch

from planner import heuristic_plan
from planner_intent import detect_kpis, SUPPORTED_INTENTS
from request_intent import classify_request_intent


# ---------------------------------------------------------------------------
# Golden questions per template
# ---------------------------------------------------------------------------

MECHANICAL_MANUFACTURING_QUESTIONS = [
    ("doanh thu tháng này bao nhiêu", "analytics_query", "revenue"),
    ("top 5 sản phẩm có doanh thu cao nhất", "analytics_query", "revenue"),
    ("tỷ lệ lỗi sản xuất theo tháng", "analytics_query", None),
    ("máy nào có downtime cao nhất", "analytics_query", "asset_downtime_hours"),
    ("hợp đồng nào có công nợ cao nhất", "analytics_query", "billing_gap"),
    ("so sánh doanh thu quý 1 và quý 2", "analytics_query", "revenue"),
    ("điều khoản thanh toán trong hợp đồng là gì", "document_lookup", None),
    ("các báo giá gần nhất có giá trị bao nhiêu", "document_lookup", None),
    ("quy trình kiểm tra chất lượng", "document_lookup", None),
    ("xu hướng công nợ 6 tháng gần nhất", "analytics_query", "billing_gap"),
]

COMMERCE_LOGISTICS_QUESTIONS = [
    ("top 10 SKU theo doanh thu", "analytics_query", "revenue"),
    ("tồn kho theo kênh bán", "analytics_query", None),
    ("tuyến giao hàng nào chậm nhất", "analytics_query", None),
    ("so sánh doanh thu online vs offline", "analytics_query", "revenue"),
    ("tài xế nào có nhiều đơn nhất", "analytics_query", None),
    ("biên lợi nhuận theo danh mục sản phẩm", "analytics_query", "margin"),
    ("chính sách đổi trả hàng", "document_lookup", None),
    ("điều khoản giao hàng trong hợp đồng vận chuyển", "document_lookup", None),
    ("xu hướng đơn hàng theo tháng", "analytics_query", None),
    ("khách hàng nào có công nợ cao nhất", "analytics_query", "billing_gap"),
]

REAL_ESTATE_QUESTIONS = [
    ("công suất phòng tháng này", "analytics_query", None),
    ("top dự án theo doanh thu", "analytics_query", "revenue"),
    ("doanh thu theo quý", "analytics_query", "revenue"),
    ("khách hàng nào có doanh thu cao nhất", "analytics_query", "revenue"),
    ("so sánh doanh thu 2 dự án", "analytics_query", "revenue"),
    ("căn hộ nào chưa bán được", "analytics_query", None),
    ("hợp đồng mua bán có điều khoản phạt gì", "document_lookup", None),
    ("quy chế quản lý tòa nhà", "document_lookup", None),
    ("xu hướng chi phí theo tháng", "analytics_query", "cost"),
    ("danh sách khách hàng tiềm năng", "analytics_query", None),
]

HEAVY_INDUSTRY_QUESTIONS = [
    ("top 5 dự án lợi nhuận cao nhất", "analytics_query", "profit"),
    ("khách hàng nào có billing gap lớn nhất", "analytics_query", "billing_gap"),
    ("so sánh doanh thu 3 đơn vị kinh doanh", "analytics_query", "revenue"),
    ("dự án nào đang trễ tiến độ", "analytics_query", "project_progress"),
    ("tổng doanh thu năm 2024", "analytics_query", "revenue"),
    ("nhà thầu nào có giá trị PO lớn nhất", "analytics_query", "procurement_value"),
    ("chi tiết hợp đồng PVN", "analytics_query", None),
    ("điều khoản bảo lãnh thực hiện", "document_lookup", None),
    ("xu hướng chi phí theo quý", "analytics_query", "cost"),
    ("tài sản nào có utilization thấp", "analytics_query", "asset_utilization_rate"),
]


# ---------------------------------------------------------------------------
# Tests: Intent routing correctness
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "question,expected_intent,expected_kpi",
    MECHANICAL_MANUFACTURING_QUESTIONS,
    ids=[f"mechanical_{i}" for i in range(10)],
)
def test_mechanical_intent_routing(question: str, expected_intent: str, expected_kpi: str | None) -> None:
    with patch("config.settings.ENABLE_RAG", True), \
         patch("config.settings.ENABLE_LLM_INTENT_CLASSIFIER", False):
        result = classify_request_intent(question, template_slug="mechanical_manufacturing")
        assert result.request_intent == expected_intent or result.hybrid_mode, (
            f"Question '{question}' expected {expected_intent}, got {result.request_intent}"
        )


@pytest.mark.parametrize(
    "question,expected_intent,expected_kpi",
    COMMERCE_LOGISTICS_QUESTIONS,
    ids=[f"commerce_{i}" for i in range(10)],
)
def test_commerce_intent_routing(question: str, expected_intent: str, expected_kpi: str | None) -> None:
    with patch("config.settings.ENABLE_RAG", True), \
         patch("config.settings.ENABLE_LLM_INTENT_CLASSIFIER", False):
        result = classify_request_intent(question, template_slug="commerce_logistics")
        assert result.request_intent == expected_intent or result.hybrid_mode, (
            f"Question '{question}' expected {expected_intent}, got {result.request_intent}"
        )


@pytest.mark.parametrize(
    "question,expected_intent,expected_kpi",
    REAL_ESTATE_QUESTIONS,
    ids=[f"realestate_{i}" for i in range(10)],
)
def test_real_estate_intent_routing(question: str, expected_intent: str, expected_kpi: str | None) -> None:
    with patch("config.settings.ENABLE_RAG", True), \
         patch("config.settings.ENABLE_LLM_INTENT_CLASSIFIER", False):
        result = classify_request_intent(question, template_slug="real_estate_services")
        assert result.request_intent == expected_intent or result.hybrid_mode, (
            f"Question '{question}' expected {expected_intent}, got {result.request_intent}"
        )


@pytest.mark.parametrize(
    "question,expected_intent,expected_kpi",
    HEAVY_INDUSTRY_QUESTIONS,
    ids=[f"heavy_{i}" for i in range(10)],
)
def test_heavy_industry_intent_routing(question: str, expected_intent: str, expected_kpi: str | None) -> None:
    with patch("config.settings.ENABLE_RAG", True), \
         patch("config.settings.ENABLE_LLM_INTENT_CLASSIFIER", False):
        result = classify_request_intent(question, template_slug="heavy_industry")
        assert result.request_intent == expected_intent or result.hybrid_mode, (
            f"Question '{question}' expected {expected_intent}, got {result.request_intent}"
        )


# ---------------------------------------------------------------------------
# Tests: KPI detection correctness
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "question,expected_intent,expected_kpi",
    [q for q in MECHANICAL_MANUFACTURING_QUESTIONS + COMMERCE_LOGISTICS_QUESTIONS
     + REAL_ESTATE_QUESTIONS + HEAVY_INDUSTRY_QUESTIONS if q[2] is not None],
)
def test_kpi_detection_golden(question: str, expected_intent: str, expected_kpi: str) -> None:
    """Verify that the expected KPI is detected from the question."""
    if expected_intent != "analytics_query":
        pytest.skip("KPI detection only relevant for analytics questions")
    detected = detect_kpis(question)
    assert expected_kpi in detected, (
        f"Question '{question}' expected KPI '{expected_kpi}' in {detected}"
    )


# ---------------------------------------------------------------------------
# Tests: Planner produces valid plan
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "question,expected_intent,expected_kpi",
    [q for q in MECHANICAL_MANUFACTURING_QUESTIONS + COMMERCE_LOGISTICS_QUESTIONS
     + REAL_ESTATE_QUESTIONS + HEAVY_INDUSTRY_QUESTIONS if q[1] == "analytics_query"],
)
def test_heuristic_plan_produces_valid_intent(question: str, expected_intent: str, expected_kpi: str | None) -> None:
    plan = heuristic_plan(question)
    assert plan.intent in SUPPORTED_INTENTS, (
        f"Question '{question}' produced invalid intent '{plan.intent}'"
    )
    assert plan.strategy in {"deterministic", "llm"}, (
        f"Question '{question}' produced invalid strategy '{plan.strategy}'"
    )
