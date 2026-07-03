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


def test_sqlite_feedback_save_is_idempotent_per_query_user_rating(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "OPERATIONS_STORE", "sqlite")
    store = OperationalStore(str(tmp_path / "ops_feedback.db"))
    store.ensure_tables()

    first_inserted = store.save_feedback(
        {
            "tenant_id": "org_a",
            "query_id": "q_dislike",
            "session_id": "s1",
            "question": "chi tiết báo giá",
            "rating": "down",
            "reason": "",
            "user_id": "user_a",
        }
    )
    second_inserted = store.save_feedback(
        {
            "tenant_id": "org_a",
            "query_id": "q_dislike",
            "session_id": "s1",
            "question": "chi tiết báo giá",
            "rating": "down",
            "reason": "Format khó đọc",
            "user_id": "user_a",
            "query_mode": "document_lookup",
        }
    )

    assert first_inserted is True
    assert second_inserted is False

    import sqlite3

    conn = sqlite3.connect(str(tmp_path / "ops_feedback.db"))
    try:
        row = conn.execute(
            "SELECT reason, query_mode, COUNT(*) OVER () FROM feedback WHERE tenant_id = ? AND query_id = ?",
            ("org_a", "q_dislike"),
        ).fetchone()
    finally:
        conn.close()

    assert row == ("Format khó đọc", "document_lookup", 1)


@pytest.mark.postgres
def test_postgres_operational_store_smoke(monkeypatch) -> None:
    database_url = os.getenv("DATABASE_URL") or os.getenv("PTSC_TEST_POSTGRES_URL")
    if not database_url:
        pytest.skip("Postgres lane requires DATABASE_URL/PTSC_TEST_POSTGRES_URL")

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
