import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from conversation_context import SessionContextStore


def test_scope_stack_backtrack_to_root_anchor() -> None:
    store = SessionContextStore(max_values=5)
    store.record_turn(
        session_id="session_backtrack",
        question="top 3 dự án theo lợi nhuận",
        sql="SELECT project_id, project_name FROM dim_project LIMIT 3",
        columns=["project_id", "project_name"],
        rows=[
            {"project_id": "P001", "project_name": "Project A"},
            {"project_id": "P002", "project_name": "Project B"},
            {"project_id": "P003", "project_name": "Project C"},
        ],
        planner={"intent": "project", "dimensions": ["project_name"]},
    )

    store.record_turn(
        session_id="session_backtrack",
        question="các dự án này liên quan khách hàng nào",
        sql="SELECT project_name, customer_id, customer_name FROM dim_customer",
        columns=["project_name", "customer_id", "customer_name"],
        rows=[
            {"project_name": "Project A", "customer_id": "C001", "customer_name": "Customer X"},
            {"project_name": "Project C", "customer_id": "C002", "customer_name": "Customer Y"},
        ],
        resolved_reference={
            "source_entity_type": "project",
            "target_entity_type": "customer",
            "operation": "relationship_lookup",
            "source_scope": {"key_field": "project_id", "scope_ids": ["P001", "P002", "P003"]},
        },
    )

    context = store.get_followup_context("session_backtrack", "quay lại các dự án ban đầu")
    assert context is not None
    assert context.get("focus_dimension") == "project_id"
    assert context.get("focus_values") == ["P001", "P002", "P003"]
    assert context.get("scope_stack")


def test_session_store_evicts_expired_sessions() -> None:
    store = SessionContextStore(max_sessions=5, session_ttl_seconds=60)

    store.record_turn(
        session_id="expired_session",
        question="top dự án",
        sql="SELECT project_id, project_name FROM dim_project",
        columns=["project_id", "project_name"],
        rows=[{"project_id": "P001", "project_name": "Project A"}],
    )
    assert "expired_session" in store._history

    store._last_access["expired_session"] = time.time() - 3600

    store.record_turn(
        session_id="active_session",
        question="top khách hàng",
        sql="SELECT customer_id, customer_name FROM dim_customer",
        columns=["customer_id", "customer_name"],
        rows=[{"customer_id": "C001", "customer_name": "Customer A"}],
    )

    assert "expired_session" not in store._history
    assert "active_session" in store._history


def test_session_store_evicts_lru_when_max_sessions_exceeded() -> None:
    store = SessionContextStore(max_sessions=2, session_ttl_seconds=7200)

    store.record_turn(
        session_id="s1",
        question="top dự án",
        sql="SELECT project_id, project_name FROM dim_project",
        columns=["project_id", "project_name"],
        rows=[{"project_id": "P001", "project_name": "Project A"}],
    )
    store.record_turn(
        session_id="s2",
        question="top khách hàng",
        sql="SELECT customer_id, customer_name FROM dim_customer",
        columns=["customer_id", "customer_name"],
        rows=[{"customer_id": "C001", "customer_name": "Customer A"}],
    )

    # Make s1 oldest, then create s3 to trigger LRU eviction.
    store._last_access["s1"] = time.time() - 120
    store._last_access["s2"] = time.time()

    store.record_turn(
        session_id="s3",
        question="top hợp đồng",
        sql="SELECT contract_id, contract_name FROM dim_contract",
        columns=["contract_id", "contract_name"],
        rows=[{"contract_id": "CT001", "contract_name": "Contract A"}],
    )

    assert "s1" not in store._history
    assert "s2" in store._history
    assert "s3" in store._history


def test_followup_context_drops_when_dataset_version_changes() -> None:
    store = SessionContextStore()
    store.record_turn(
        session_id="dataset_guard",
        question="top khách hàng theo doanh thu",
        sql="SELECT customer_id, customer_name FROM dim_customer",
        columns=["customer_id", "customer_name"],
        rows=[{"customer_id": "C001", "customer_name": "Customer A"}],
        planner={"intent": "customer", "dimensions": ["customer_name"]},
        dataset_version="batch-a",
    )

    same_dataset = store.get_followup_context(
        "dataset_guard",
        "các khách hàng này có doanh thu bao nhiêu",
        current_dataset_version="batch-a",
    )
    assert same_dataset is not None
    assert same_dataset.get("dataset_version") == "batch-a"

    stale_dataset = store.get_followup_context(
        "dataset_guard",
        "các khách hàng này có doanh thu bao nhiêu",
        current_dataset_version="batch-b",
    )
    assert stale_dataset is None
