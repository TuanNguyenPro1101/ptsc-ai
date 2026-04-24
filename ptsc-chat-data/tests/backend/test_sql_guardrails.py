import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from schemas import QueryRequest
from sql_engine import (
    _detect_primary_dimension_intent,
    _prepare_entities_for_prompt,
    _sql_matches_followup_context,
    _sql_matches_intent,
    validate_sql_or_raise,
)
from schemas import EntityResolution
from conversation_context import SessionContextStore


def test_validate_sql_adds_limit_when_missing() -> None:
    sql = validate_sql_or_raise("SELECT project_name FROM dim_project")
    assert sql.endswith("LIMIT 100")


def test_validate_sql_rejects_multiple_statements() -> None:
    with pytest.raises(ValueError, match="Only one SQL statement is allowed"):
        validate_sql_or_raise("SELECT * FROM dim_project; SELECT * FROM dim_contract")


def test_validate_sql_rejects_non_select() -> None:
    with pytest.raises(ValueError, match="Only SELECT queries are allowed"):
        validate_sql_or_raise("DELETE FROM dim_project")


def test_validate_sql_rejects_disallowed_table() -> None:
    with pytest.raises(ValueError, match="Disallowed table access"):
        validate_sql_or_raise("SELECT * FROM sqlite_master")


def test_query_request_rejects_invalid_session_id() -> None:
    with pytest.raises(ValidationError):
        QueryRequest(question="Doanh thu", session_id="bad session id")


def test_query_request_accepts_valid_payload() -> None:
    req = QueryRequest(question="Doanh thu theo tháng", session_id="session_123")
    assert req.session_id == "session_123"


def test_detect_primary_dimension_customer_intent() -> None:
    assert _detect_primary_dimension_intent("top 4 khách hàng") == "customer"


def test_sql_matches_intent_rejects_project_for_customer_query() -> None:
    sql = (
        "SELECT p.project_name, SUM(f.revenue) AS revenue "
        "FROM dim_project p JOIN fact_project_finance f ON f.project_id = p.project_id "
        "GROUP BY p.project_name LIMIT 4"
    )
    assert _sql_matches_intent(sql, "customer") is False


def test_prepare_entities_for_prompt_filters_low_confidence_and_short_ngrams() -> None:
    entities = [
        EntityResolution(
            raw_input="top 4 khách",
            canonical="Dự án A",
            entity_type="project",
            confidence=0.855,
            resolution_method="fuzzy",
        ),
        EntityResolution(
            raw_input="án",
            canonical="Dự án B",
            entity_type="project",
            confidence=0.91,
            resolution_method="fuzzy",
        ),
        EntityResolution(
            raw_input="bình minh",
            canonical="Dự án Năng lượng Bình Minh",
            entity_type="project",
            confidence=1.0,
            resolution_method="alias",
        ),
    ]

    filtered = _prepare_entities_for_prompt(entities, "doanh thu dự án bình minh")
    assert len(filtered) == 1
    assert filtered[0].canonical == "Dự án Năng lượng Bình Minh"


def test_sql_matches_followup_context_requires_previous_scope() -> None:
    context = {
        "focus_dimension": "project_name",
        "focus_values": ["Dự án A", "Dự án B"],
    }
    sql_ok = (
        "SELECT p.project_name, SUM(f.revenue) AS revenue "
        "FROM dim_project p JOIN fact_project_finance f ON f.project_id = p.project_id "
        "WHERE p.project_name IN ('Dự án A', 'Dự án B') "
        "GROUP BY p.project_name"
    )
    sql_bad = (
        "SELECT p.project_name, SUM(f.revenue) AS revenue "
        "FROM dim_project p JOIN fact_project_finance f ON f.project_id = p.project_id "
        "GROUP BY p.project_name"
    )

    assert _sql_matches_followup_context(sql_ok, context) is True
    assert _sql_matches_followup_context(sql_bad, context) is False


def test_session_context_store_builds_followup_scope() -> None:
    store = SessionContextStore()
    store.record_turn(
        session_id="session_123",
        question="top 5 dự án có doanh thu cao nhất",
        sql="SELECT p.project_name, SUM(f.revenue) AS revenue FROM dim_project p ... LIMIT 5",
        columns=["project_name", "revenue"],
        rows=[
            {"project_name": "Dự án A", "revenue": 10},
            {"project_name": "Dự án B", "revenue": 9},
            {"project_name": "Dự án C", "revenue": 8},
        ],
    )

    context = store.get_followup_context("session_123", "so sánh chi tiết các dự án này")
    assert context is not None
    assert context["focus_dimension"] == "project_name"
    assert context["focus_values"][:2] == ["Dự án A", "Dự án B"]


def test_session_context_store_detects_dang_nhac_toi_for_customers() -> None:
    store = SessionContextStore()
    store.record_turn(
        session_id="session_customer",
        question="top 5 khách hàng theo doanh thu hiện tại",
        sql="SELECT c.customer_name, SUM(f.revenue) AS revenue FROM dim_customer c ... LIMIT 5",
        columns=["customer_name", "revenue"],
        rows=[
            {"customer_name": "Công ty A", "revenue": 100},
            {"customer_name": "Công ty B", "revenue": 90},
            {"customer_name": "Công ty C", "revenue": 80},
            {"customer_name": "Công ty D", "revenue": 70},
            {"customer_name": "Công ty E", "revenue": 60},
        ],
    )

    context = store.get_followup_context(
        "session_customer",
        "So sánh doanh thu theo tháng của nhóm khách hàng đang nhắc tới",
    )

    assert context is not None
    assert context["focus_dimension"] == "customer_name"
    assert len(context["focus_values"]) == 5
    assert context["focus_values"][:2] == ["Công ty A", "Công ty B"]


@pytest.mark.parametrize(
    "followup_question",
    [
        "So sánh theo quý các khách hàng kể trên",
        "Phân tích biên lợi nhuận của danh sách khách hàng vừa liệt kê",
        "Đối chiếu nhóm khách hàng ở câu trước theo tháng",
        "Compare these customers by monthly revenue",
        "Phân rã doanh thu của same group theo đơn vị kinh doanh",
    ],
)
def test_session_context_store_detects_multiple_followup_phrases(followup_question: str) -> None:
    store = SessionContextStore()
    store.record_turn(
        session_id="session_followup_phrases",
        question="top 5 khách hàng theo doanh thu hiện tại",
        sql="SELECT c.customer_name, SUM(f.revenue) AS revenue FROM dim_customer c ... LIMIT 5",
        columns=["customer_name", "revenue"],
        rows=[
            {"customer_name": "Công ty A", "revenue": 100},
            {"customer_name": "Công ty B", "revenue": 90},
            {"customer_name": "Công ty C", "revenue": 80},
            {"customer_name": "Công ty D", "revenue": 70},
            {"customer_name": "Công ty E", "revenue": 60},
        ],
    )

    context = store.get_followup_context("session_followup_phrases", followup_question)

    assert context is not None
    assert context["focus_dimension"] == "customer_name"
    assert len(context["focus_values"]) == 5
