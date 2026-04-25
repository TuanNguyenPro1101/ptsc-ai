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


def test_sql_matches_followup_context_supports_resolved_reference_by_id() -> None:
    context = {
        "focus_dimension": "project_id",
        "focus_values": ["P001", "P002"],
        "resolved_reference": {
            "source_key_field": "project_id",
            "source_values": ["P001", "P002"],
        },
    }
    sql_ok = (
        "SELECT p.project_name, cu.customer_name "
        "FROM dim_project p "
        "JOIN dim_contract ct ON ct.project_id = p.project_id "
        "JOIN dim_customer cu ON cu.customer_id = ct.customer_id "
        "WHERE p.project_id IN ('P001', 'P002')"
    )
    sql_bad = (
        "SELECT p.project_name, cu.customer_name "
        "FROM dim_project p "
        "JOIN dim_contract ct ON ct.project_id = p.project_id "
        "JOIN dim_customer cu ON cu.customer_id = ct.customer_id"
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


def test_session_context_store_builds_resolved_reference_and_lineage() -> None:
    store = SessionContextStore(max_values=3)
    store.record_turn(
        session_id="session_lineage",
        question="chi tiết thông tin 3 dự án có lợi nhuận cao nhất",
        sql="SELECT p.project_id, p.project_name FROM dim_project p LIMIT 3",
        columns=["project_id", "project_name", "profit"],
        rows=[
            {"project_id": "P001", "project_name": "Project A", "profit": 10},
            {"project_id": "P002", "project_name": "Project B", "profit": 9},
            {"project_id": "P003", "project_name": "Project C", "profit": 8},
        ],
    )

    q2_context = store.get_followup_context("session_lineage", "các dự án này là của các khách hàng nào")
    assert q2_context is not None
    resolved = q2_context.get("resolved_reference") or {}
    assert resolved.get("source_entity_type") == "project"
    assert resolved.get("target_entity_type") == "customer"
    assert resolved.get("operation") == "relationship_lookup"
    assert resolved.get("source_key_field") == "project_id"
    assert resolved.get("source_values") == ["P001", "P002", "P003"]

    store.record_turn(
        session_id="session_lineage",
        question="các dự án này là của các khách hàng nào",
        sql="SELECT p.project_name, cu.customer_name FROM dim_project p JOIN dim_contract ct ON ct.project_id = p.project_id JOIN dim_customer cu ON cu.customer_id = ct.customer_id",
        columns=["project_name", "customer_name"],
        rows=[
            {"project_name": "Project A", "customer_name": "Customer X"},
            {"project_name": "Project B", "customer_name": "Customer Y"},
        ],
        resolved_reference=resolved,
    )

    q3_context = store.get_followup_context("session_lineage", "chi tiết thông tin các khách hàng này")
    assert q3_context is not None
    q3_resolved = q3_context.get("resolved_reference") or {}
    assert q3_resolved.get("source_entity_type") == "customer"
    assert q3_resolved.get("operation") == "detail_lookup"
    assert q3_resolved.get("source_entity_set_id") == "turn_2.customer"


def test_session_context_store_keeps_full_scope_values_for_followup() -> None:
    store = SessionContextStore(max_values=3)
    rows = [{"customer_name": f"Customer {i}"} for i in range(1, 13)]
    store.record_turn(
        session_id="session_scope_full",
        question="liệt kê khách hàng",
        sql="SELECT customer_name FROM dim_customer LIMIT 12",
        columns=["customer_name"],
        rows=rows,
    )

    context = store.get_followup_context("session_scope_full", "chi tiết thông tin các khách hàng này")
    assert context is not None
    assert context["scope_size"] == 12
    assert len(context["focus_values"]) == 12
    assert len(context["preview_focus_values"]) == 3


def test_session_context_store_uses_row_level_ids_even_if_not_in_columns() -> None:
    store = SessionContextStore(max_values=2)
    store.record_turn(
        session_id="session_hidden_ids",
        question="top dự án",
        sql="SELECT project_name, profit FROM dim_project LIMIT 3",
        columns=["project_name", "profit"],
        rows=[
            {"project_name": "Project A", "profit": 100, "project_id": "P001"},
            {"project_name": "Project B", "profit": 90, "project_id": "P002"},
            {"project_name": "Project C", "profit": 80, "project_id": "P003"},
        ],
    )

    context = store.get_followup_context("session_hidden_ids", "các dự án này là của các khách hàng nào")
    assert context is not None
    resolved = context.get("resolved_reference") or {}
    assert resolved.get("source_key_field") == "project_id"
    assert resolved.get("source_values") == ["P001", "P002", "P003"]


def test_session_context_store_marks_ambiguous_generic_reference_for_clarification() -> None:
    store = SessionContextStore()
    store.record_turn(
        session_id="session_amb",
        question="top dự án",
        sql="SELECT project_name FROM dim_project LIMIT 2",
        columns=["project_name"],
        rows=[{"project_name": "Project A"}, {"project_name": "Project B"}],
    )
    store.record_turn(
        session_id="session_amb",
        question="top khách hàng",
        sql="SELECT customer_name FROM dim_customer LIMIT 2",
        columns=["customer_name"],
        rows=[{"customer_name": "Customer X"}, {"customer_name": "Customer Y"}],
    )

    context = store.get_followup_context("session_amb", "các cái này đang tốt hơn theo doanh thu?")
    assert context is not None
    ambiguity = context.get("ambiguity") or {}
    assert ambiguity.get("is_ambiguous") is True
    assert ambiguity.get("requires_clarification") is True
    assert len(ambiguity.get("candidates") or []) >= 2


def test_session_context_store_policy_autopicks_above_threshold() -> None:
    store = SessionContextStore(clarify_confidence_threshold=0.75)
    store.record_turn(
        session_id="session_policy_pick",
        question="top dự án",
        sql="SELECT project_name FROM dim_project LIMIT 2",
        columns=["project_name"],
        rows=[{"project_name": "Project A"}, {"project_name": "Project B"}],
    )
    store.record_turn(
        session_id="session_policy_pick",
        question="top khách hàng",
        sql="SELECT customer_name FROM dim_customer LIMIT 2",
        columns=["customer_name"],
        rows=[{"customer_name": "Customer X"}, {"customer_name": "Customer Y"}],
    )

    context = store.get_followup_context("session_policy_pick", "so sánh các cái này theo doanh thu")
    assert context is not None
    ambiguity = context.get("ambiguity") or {}
    assert ambiguity.get("is_ambiguous") is True
    assert ambiguity.get("requires_clarification") is False
    resolved = context.get("resolved_reference") or {}
    # Auto-pick uses most recent active focus when confidence passes threshold.
    assert resolved.get("source_entity_type") == "customer"


def test_session_context_store_policy_clarifies_below_threshold() -> None:
    store = SessionContextStore(clarify_confidence_threshold=0.95)
    store.record_turn(
        session_id="session_policy_clarify",
        question="top dự án",
        sql="SELECT project_name FROM dim_project LIMIT 2",
        columns=["project_name"],
        rows=[{"project_name": "Project A"}, {"project_name": "Project B"}],
    )
    store.record_turn(
        session_id="session_policy_clarify",
        question="top khách hàng",
        sql="SELECT customer_name FROM dim_customer LIMIT 2",
        columns=["customer_name"],
        rows=[{"customer_name": "Customer X"}, {"customer_name": "Customer Y"}],
    )

    context = store.get_followup_context("session_policy_clarify", "so sánh các cái này theo doanh thu")
    assert context is not None
    ambiguity = context.get("ambiguity") or {}
    assert ambiguity.get("is_ambiguous") is True
    assert ambiguity.get("requires_clarification") is True
