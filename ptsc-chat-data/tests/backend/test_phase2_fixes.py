import asyncio
import os
import sys
from pathlib import Path

import aiosqlite

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import sql_engine
from mdm import mdm_resolver
from mock_data import init_db


def _run(coro):
    return asyncio.run(coro)


def test_db_file_persists_and_init_is_idempotent(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")

    _run(init_db(db_path))

    async def read_counts(path: str):
        async with aiosqlite.connect(path) as db:
            async with db.execute("SELECT COUNT(1) FROM dim_project") as cursor:
                project_count = (await cursor.fetchone())[0]
            async with db.execute("SELECT COUNT(1) FROM fact_contract_billing") as cursor:
                billing_count = (await cursor.fetchone())[0]
            return project_count, billing_count

    first_project_count, first_billing_count = _run(read_counts(db_path))

    # Restart behavior: initializer should not duplicate inserts or fail.
    _run(init_db(db_path))
    second_project_count, second_billing_count = _run(read_counts(db_path))

    assert first_project_count > 0
    assert first_billing_count > 0
    assert second_project_count == first_project_count
    assert second_billing_count == first_billing_count


def test_billing_time_series_has_multiple_months(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))

    async def count_distinct_months(path: str) -> int:
        async with aiosqlite.connect(path) as db:
            async with db.execute(
                """
                SELECT COUNT(DISTINCT strftime('%Y-%m', billing_date))
                FROM fact_contract_billing
                """
            ) as cursor:
                return int((await cursor.fetchone())[0])

    distinct_months = _run(count_distinct_months(db_path))
    assert distinct_months > 1


def test_query_binh_minh_resolves_full_name(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))
    _run(mdm_resolver.load_from_db(db_path))

    original_generate_sql = sql_engine.generate_sql

    async def fake_generate_sql(_system_prompt: str, _user_prompt: str) -> str:
        return "SELECT project_name, revenue FROM fact_project_finance f JOIN dim_project p ON f.project_id = p.project_id LIMIT 5"

    sql_engine.generate_sql = fake_generate_sql
    try:
        result = _run(sql_engine.run_pipeline("dự án Bình Minh", db_path))
        assert result["rows"]
        assert any("Bình Minh" in entity["canonical"] for entity in result["entity_resolutions"])
    finally:
        sql_engine.generate_sql = original_generate_sql


def test_ngram_generation_prioritizes_multi_word_phrases() -> None:
    phrases = sql_engine.build_ngrams(["du", "an", "binh", "minh"], max_n=3)
    assert "binh minh" in phrases
    assert phrases.index("binh minh") < phrases.index("binh")


def test_billing_query_returns_multiple_month_rows(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))

    original_generate_sql = sql_engine.generate_sql

    async def fake_generate_sql(_system_prompt: str, _user_prompt: str) -> str:
        return (
            "SELECT strftime('%Y-%m', billing_date) AS month, "
            "SUM(billed_value) AS billed_value "
            "FROM fact_contract_billing "
            "GROUP BY month "
            "ORDER BY month "
            "LIMIT 12"
        )

    sql_engine.generate_sql = fake_generate_sql
    try:
        result = _run(sql_engine.run_pipeline("billing chậm theo tháng kiem_thu_v2", db_path))
        months = [row.get("month") for row in result["rows"] if row.get("month")]
        assert len(months) > 1
        assert len(set(months)) > 1
    finally:
        sql_engine.generate_sql = original_generate_sql
