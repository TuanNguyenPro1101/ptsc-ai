import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import document_store
from cache import cache, get_query_cache, set_query_cache
from learning_store import (
    ensure_learning_tables,
    lookup_semantic_sql_cache,
    promote_feedback_example,
    retrieve_few_shots,
    upsert_semantic_sql_cache,
)
from operational_store import OperationalStore
from request_context import RequestContext, request_context_scope


def test_query_cache_is_tenant_scoped() -> None:
    cache.clear()
    query = "Top 5 projects by revenue this month"

    with request_context_scope(RequestContext(org_id="org_alpha")):
        set_query_cache(query, {"tenant": "alpha"})
        assert get_query_cache(query)["tenant"] == "alpha"

    with request_context_scope(RequestContext(org_id="org_beta")):
        assert get_query_cache(query) is None
        set_query_cache(query, {"tenant": "beta"})
        assert get_query_cache(query)["tenant"] == "beta"

    with request_context_scope(RequestContext(org_id="org_alpha")):
        assert get_query_cache(query)["tenant"] == "alpha"


def test_operational_store_reads_are_tenant_scoped(tmp_path, monkeypatch) -> None:
    from config import settings as _settings
    monkeypatch.setattr(_settings, "OPERATIONS_STORE", "sqlite")
    store = OperationalStore(str(tmp_path / "ops.db"))
    store.ensure_tables()

    with request_context_scope(RequestContext(org_id="org_alpha", user_id="u-alpha")):
        store.append_audit_log(
            {
                "query_id": "q-shared",
                "user_id": "u-alpha",
                "user_role": "Finance Analyst",
                "session_id": "s-alpha",
                "question": "alpha question",
                "sql": "SELECT 'alpha'",
                "tables_used": [],
                "row_count": 1,
                "duration_ms": 1,
                "connector": "sqlite",
                "status": "success",
                "estimated_cost_usd": 1.25,
            }
        )
        store.save_feedback(
            {
                "query_id": "q-shared",
                "session_id": "s-alpha",
                "question": "alpha question",
                "sql": "SELECT 'alpha'",
                "rating": "up",
                "user_id": "u-alpha",
            }
        )

    with request_context_scope(RequestContext(org_id="org_beta", user_id="u-beta")):
        store.append_audit_log(
            {
                "query_id": "q-shared",
                "user_id": "u-beta",
                "user_role": "Finance Analyst",
                "session_id": "s-beta",
                "question": "beta question",
                "sql": "SELECT 'beta'",
                "tables_used": [],
                "row_count": 1,
                "duration_ms": 1,
                "connector": "sqlite",
                "status": "success",
                "estimated_cost_usd": 2.5,
            }
        )
        store.save_feedback(
            {
                "query_id": "q-shared",
                "session_id": "s-beta",
                "question": "beta question",
                "sql": "SELECT 'beta'",
                "rating": "down",
                "user_id": "u-beta",
            }
        )

    with request_context_scope(RequestContext(org_id="org_alpha")):
        row = store.find_audit_log("q-shared")
        assert row["question"] == "alpha question"
        assert store.feedback_summary()["feedback_positive"] == 1
        assert store.feedback_summary()["feedback_negative"] == 0
        assert store.cost_summary()["cost_total_usd_7d"] == 1.25

    with request_context_scope(RequestContext(org_id="org_beta")):
        row = store.find_audit_log("q-shared")
        assert row["question"] == "beta question"
        assert store.feedback_summary()["feedback_positive"] == 0
        assert store.feedback_summary()["feedback_negative"] == 1
        assert store.cost_summary()["cost_total_usd_7d"] == 2.5


def test_learning_store_examples_and_semantic_cache_are_tenant_scoped() -> None:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(
            """
            CREATE TABLE feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL DEFAULT 'default',
                query_id TEXT NOT NULL,
                question TEXT NOT NULL DEFAULT '',
                sql TEXT NOT NULL DEFAULT '',
                rating TEXT NOT NULL,
                user_id TEXT NOT NULL DEFAULT 'anonymous'
            )
            """
        )
        ensure_learning_tables(conn)

        with request_context_scope(RequestContext(org_id="org_alpha")):
            promote_feedback_example(
                conn,
                query_id="q-alpha",
                question="Alpha revenue",
                sql="SELECT 'alpha'",
                tables_used='["fact_project_finance"]',
                user_id="u-alpha",
            )
            upsert_semantic_sql_cache(
                conn,
                question="What is alpha revenue?",
                sql="SELECT 'alpha-sql'",
                tables_used='["fact_project_finance"]',
                schema_version="semantic-sql-v1",
            )

        with request_context_scope(RequestContext(org_id="org_beta")):
            promote_feedback_example(
                conn,
                query_id="q-beta",
                question="Beta revenue",
                sql="SELECT 'beta'",
                tables_used='["fact_project_finance"]',
                user_id="u-beta",
            )
            upsert_semantic_sql_cache(
                conn,
                question="What is alpha revenue?",
                sql="SELECT 'beta-sql'",
                tables_used='["fact_project_finance"]',
                schema_version="semantic-sql-v1",
            )

        with request_context_scope(RequestContext(org_id="org_alpha")):
            few_shots = retrieve_few_shots(
                conn,
                question="Alpha revenue",
                required_tables=["fact_project_finance"],
                limit=3,
            )
            assert [row["sql"] for row in few_shots] == ["SELECT 'alpha'"]
            cache_hit = lookup_semantic_sql_cache(
                conn,
                question="What is alpha revenue?",
                required_tables=["fact_project_finance"],
                schema_version="semantic-sql-v1",
                threshold=0.0,
            )
            assert cache_hit is not None
            assert cache_hit["sql"] == "SELECT 'alpha-sql'"

        with request_context_scope(RequestContext(org_id="org_beta")):
            few_shots = retrieve_few_shots(
                conn,
                question="Beta revenue",
                required_tables=["fact_project_finance"],
                limit=3,
            )
            assert [row["sql"] for row in few_shots] == ["SELECT 'beta'"]
            cache_hit = lookup_semantic_sql_cache(
                conn,
                question="What is alpha revenue?",
                required_tables=["fact_project_finance"],
                schema_version="semantic-sql-v1",
                threshold=0.0,
            )
            assert cache_hit is not None
            assert cache_hit["sql"] == "SELECT 'beta-sql'"
    finally:
        conn.close()


def test_document_search_includes_tenant_filter(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class FakeConn:
        def execute(self, sql, params):
            captured["sql"] = sql
            captured["params"] = params
            return self

        def fetchall(self):
            return [
                {
                    "doc_id": "doc-1",
                    "chunk_id": "chunk-1",
                    "title": "Policy",
                    "doc_type": "policy",
                    "source_path": "/tmp/policy.md",
                    "doc_date": None,
                    "page": None,
                    "section": "intro",
                    "content": "tenant scoped policy",
                    "hybrid_score": 0.91,
                    "vector_score": 0.91,
                    "text_score": 0.0,
                }
            ]

    @contextmanager
    def fake_connect():
        yield FakeConn()

    monkeypatch.setattr(document_store, "ensure_document_tables", lambda: None)
    monkeypatch.setattr(document_store, "_connect", fake_connect)
    monkeypatch.setattr(document_store, "embed_query", lambda _query: [0.1, 0.2, 0.3])
    monkeypatch.setattr(document_store, "to_pgvector", lambda _vec: "[0.1,0.2,0.3]")

    with request_context_scope(RequestContext(org_id="org_alpha")):
        hits = document_store.search_documents("policy", top_k=1)

    assert hits[0]["doc_id"] == "doc-1"
    assert "c.tenant_id = %s" in str(captured["sql"])
    assert "d.tenant_id = %s" in str(captured["sql"])
    assert "org_alpha" in tuple(captured["params"])
