import json
import asyncio
import sqlite3
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import sql_engine
from fna_data_contract import contract_as_dict, validate_fna_schema
from learning_store import (
    ensure_learning_tables,
    lookup_semantic_sql_cache,
    promote_feedback_example,
    retrieve_few_shots,
    upsert_semantic_sql_cache,
)
from mock_data import init_db
from schemas import QueryPlan


def _run(coro):
    return asyncio.run(coro)


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_learning_tables(conn)
    return conn


def test_few_shot_retrieval_uses_vector_similarity_and_table_filter() -> None:
    conn = _connect()
    try:
        promote_feedback_example(
            conn,
            query_id="q1",
            question="top khách hàng theo doanh thu quý 1",
            sql="SELECT customer_name, SUM(revenue) AS revenue FROM fact_project_finance LIMIT 5",
            tables_used=json.dumps(["fact_project_finance", "dim_customer"]),
            user_id="u1",
        )
        promote_feedback_example(
            conn,
            query_id="q2",
            question="dự án trễ tiến độ",
            sql="SELECT project_name, progress_gap FROM dim_project LIMIT 5",
            tables_used=json.dumps(["dim_project"]),
            user_id="u1",
        )
        conn.commit()

        examples = retrieve_few_shots(
            conn,
            question="khách hàng nào có doanh thu cao nhất q1",
            required_tables=["fact_project_finance"],
            limit=1,
        )

        assert len(examples) == 1
        assert "customer_name" in examples[0]["sql"]
        assert examples[0]["embedding_model"] == "local-hash-v1"
        assert examples[0]["similarity"] > 0
    finally:
        conn.close()


def test_promote_feedback_example_is_idempotent_for_same_query_id() -> None:
    conn = _connect()
    try:
        for _ in range(3):
            promote_feedback_example(
                conn,
                query_id="dup-q",
                question="top khách hàng theo doanh thu quý 1",
                sql="SELECT customer_name, SUM(revenue) FROM fact_project_finance LIMIT 5",
                tables_used=json.dumps(["fact_project_finance"]),
                user_id="u1",
            )
        conn.commit()

        rows = conn.execute(
            "SELECT COUNT(*) AS n FROM few_shot_examples WHERE query_id = 'dup-q'"
        ).fetchone()
        assert rows["n"] == 1
    finally:
        conn.close()


def test_semantic_sql_cache_returns_similar_sql_and_tracks_hits() -> None:
    conn = _connect()
    try:
        upsert_semantic_sql_cache(
            conn,
            question="top 5 dự án có lợi nhuận cao nhất",
            sql="SELECT project_name, profit FROM fact_project_finance ORDER BY profit DESC LIMIT 5",
            tables_used=json.dumps(["fact_project_finance"]),
            schema_version="test-schema",
        )
        conn.commit()

        hit = lookup_semantic_sql_cache(
            conn,
            question="cho tôi top dự án lợi nhuận cao",
            required_tables=["fact_project_finance"],
            schema_version="test-schema",
            threshold=0.2,
        )
        conn.commit()

        assert hit is not None
        assert "ORDER BY profit DESC" in hit["sql"]
        hit_count = conn.execute("SELECT hit_count FROM semantic_sql_cache").fetchone()["hit_count"]
        assert hit_count == 1
    finally:
        conn.close()


def test_fna_contract_accepts_minimum_schema_and_reports_gaps() -> None:
    valid_schema = {
        table_name: payload["required_fields"]
        for table_name, payload in contract_as_dict().items()
    }
    assert validate_fna_schema(valid_schema) == []

    invalid_schema = dict(valid_schema)
    invalid_schema.pop("fact_ar_aging")
    invalid_schema["dim_project"] = ["project_id", "project_name"]

    errors = validate_fna_schema(invalid_schema)
    assert "Missing table: fact_ar_aging" in errors
    assert "Missing columns in dim_project: business_unit_id" in errors


def test_pipeline_uses_semantic_sql_cache_without_calling_llm(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    ensure_learning_tables(conn)
    upsert_semantic_sql_cache(
        conn,
        question="so sánh dự án theo doanh thu",
        sql=(
            "SELECT p.project_name, SUM(f.revenue) AS revenue "
            "FROM fact_project_finance f "
            "JOIN dim_project p ON p.project_id = f.project_id "
            "GROUP BY p.project_name ORDER BY revenue DESC LIMIT 5"
        ),
        tables_used=json.dumps(["fact_project_finance", "dim_project"]),
        schema_version="semantic-sql-v1",
    )
    conn.commit()
    conn.close()

    original_enable_semantic = sql_engine.settings.ENABLE_SEMANTIC_SQL_CACHE
    original_threshold = sql_engine.settings.SEMANTIC_CACHE_SIMILARITY_THRESHOLD
    original_generate_sql = sql_engine.generate_sql
    original_build_query_plan = sql_engine.build_query_plan

    async def fake_build_query_plan(_question: str, _primary_intent: str | None, _context):
        return QueryPlan(
            intent="project",
            query_mode="comparison",
            strategy="llm",
            complexity="medium",
            dimensions=["project_name"],
            kpis=["revenue"],
            time_grain="none",
            limit=5,
            hard_reasoning=False,
            rationale="test-semantic-cache",
        )

    async def should_not_call_generate_sql(_system_prompt: str, _user_prompt: str) -> str:
        raise AssertionError("semantic SQL cache hit should bypass LLM SQL generation")

    sql_engine.settings.ENABLE_SEMANTIC_SQL_CACHE = True
    sql_engine.settings.SEMANTIC_CACHE_SIMILARITY_THRESHOLD = 0.2
    sql_engine.build_query_plan = fake_build_query_plan
    sql_engine.generate_sql = should_not_call_generate_sql

    try:
        result = _run(sql_engine.run_pipeline("dự án nào có doanh thu cao nhất", db_path))
        assert result["rows"]
        assert result["sql_generation_attempts"] == 0
        assert result["semantic_sql_cache_hit"]["similarity"] >= 0.2
    finally:
        sql_engine.settings.ENABLE_SEMANTIC_SQL_CACHE = original_enable_semantic
        sql_engine.settings.SEMANTIC_CACHE_SIMILARITY_THRESHOLD = original_threshold
        sql_engine.generate_sql = original_generate_sql
        sql_engine.build_query_plan = original_build_query_plan
