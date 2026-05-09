import sys
import os
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import settings
from operational_store import OperationalStore


def test_sqlite_operational_store_round_trip(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "OPERATIONS_STORE", "sqlite")
    store = OperationalStore(str(tmp_path / "ops.db"))
    store.ensure_tables()

    store.append_audit_log(
        {
            "query_id": "q1",
            "user_id": "u1",
            "user_role": "Finance Analyst",
            "session_id": "s1",
            "question": "top dự án",
            "sql": "SELECT 1",
            "tables_used": ["fact_project_finance"],
            "row_count": 1,
            "duration_ms": 20,
            "connector": "postgres",
            "status": "success",
            "llm_tier": "sql",
            "estimated_cost_usd": 0.001,
        }
    )
    assert store.find_audit_log("q1")["question"] == "top dự án"
    assert store.cost_summary()["cost_total_usd_7d"] == 0.001

    store.save_feedback(
        {
            "query_id": "q1",
            "session_id": "s1",
            "question": "top dự án",
            "sql": "SELECT 1",
            "rating": "up",
            "user_id": "u1",
        }
    )
    assert store.feedback_summary()["feedback_positive"] == 1
    assert store.recent_positive_feedback(limit=5)[0]["query_id"] == "q1"


def test_postgres_operational_store_smoke(monkeypatch) -> None:
    database_url = os.environ.get("PTSC_TEST_POSTGRES_URL")
    if not database_url:
        pytest.skip("PTSC_TEST_POSTGRES_URL not set")

    monkeypatch.setattr(settings, "OPERATIONS_STORE", "postgres")
    monkeypatch.setattr(settings, "OPERATIONS_DATABASE_URL", database_url)
    store = OperationalStore(":unused:")
    store.ensure_tables()

    store.append_audit_log(
        {
            "query_id": "ops_pg_q1",
            "user_id": "u1",
            "user_role": "Finance Analyst",
            "session_id": "s1",
            "question": "postgres ops smoke",
            "sql": "SELECT 1",
            "tables_used": [],
            "row_count": 1,
            "duration_ms": 1,
            "connector": "postgres",
            "status": "success",
        }
    )
    assert store.find_audit_log("ops_pg_q1")["question"] == "postgres ops smoke"
    from postgres_pool import close_all_pools

    close_all_pools()
