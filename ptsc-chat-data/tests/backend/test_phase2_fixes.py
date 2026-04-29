import asyncio
import json
import os
import sys
from pathlib import Path

import aiosqlite
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import sql_engine
from cache import cache
from conversation_context import SessionContextStore
from mdm import mdm_resolver
from mock_data import init_db
from schemas import QueryPlan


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
    cache.clear()

    result = _run(sql_engine.run_pipeline("billing chậm theo tháng kiem_thu_v2", db_path))
    periods = [row.get("period") or row.get("month") for row in result["rows"] if row.get("period") or row.get("month")]
    assert len(periods) > 1
    assert len(set(periods)) > 1
    assert result.get("sql_generation_attempts", 0) == 0


def test_sql_pipeline_forces_saving_mode_even_for_hard_plan(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))
    cache.clear()

    original_generate_sql = sql_engine.generate_sql
    original_build_query_plan = sql_engine.build_query_plan

    forced_modes: list[str] = []

    async def fake_build_query_plan(_question: str, _primary_intent: str | None, _context):
        return QueryPlan(
            intent="project",
            query_mode="comparison",
            strategy="llm",
            complexity="hard",
            dimensions=["project_name"],
            kpis=["revenue"],
            time_grain="none",
            limit=5,
            hard_reasoning=True,
            rationale="test",
        )

    async def fake_generate_sql(_system_prompt: str, user_prompt: str) -> str:
        payload = json.loads(user_prompt)
        forced_modes.append(str(payload.get("force_mode", "")))
        if len(forced_modes) == 1:
            # First SQL intentionally violates project intent to trigger correction round.
            return "SELECT customer_name FROM dim_customer LIMIT 5"
        return (
            "SELECT p.project_name, SUM(f.revenue) AS revenue "
            "FROM fact_project_finance f "
            "JOIN dim_project p ON p.project_id = f.project_id "
            "GROUP BY p.project_name ORDER BY revenue DESC LIMIT 5"
        )

    sql_engine.build_query_plan = fake_build_query_plan
    sql_engine.generate_sql = fake_generate_sql

    try:
        result = _run(sql_engine.run_pipeline("so sánh dự án theo doanh thu", db_path))
        assert result["rows"] is not None
        assert forced_modes == ["saving", "saving"]
    finally:
        sql_engine.generate_sql = original_generate_sql
        sql_engine.build_query_plan = original_build_query_plan


def test_sql_pipeline_retries_when_result_misses_required_detail_columns(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))
    cache.clear()

    original_generate_sql = sql_engine.generate_sql
    original_build_query_plan = sql_engine.build_query_plan

    captured_payloads: list[dict] = []

    async def fake_build_query_plan(_question: str, _primary_intent: str | None, _context):
        return QueryPlan(
            intent="project",
            query_mode="breakdown",
            strategy="llm",
            complexity="medium",
            detail_level="detail",
            dimensions=["project_name"],
            kpis=["project_value"],
            ranking_metric="project_value",
            coverage_profile=["project_name", "project_value", "profit"],
            limit=5,
            hard_reasoning=False,
            rationale="test",
        )

    async def fake_generate_sql(_system_prompt: str, user_prompt: str) -> str:
        payload = json.loads(user_prompt)
        captured_payloads.append(payload)
        if len(captured_payloads) == 1:
            # Missing required columns and wrong limit to trigger correction.
            return (
                "SELECT p.project_name, SUM(f.revenue) AS revenue "
                "FROM fact_project_finance f "
                "JOIN dim_project p ON p.project_id = f.project_id "
                "GROUP BY p.project_name LIMIT 20"
            )
        return (
            "SELECT p.project_name AS project_name, "
            "ROUND(SUM(ct.contract_value), 2) AS project_value, "
            "ROUND(SUM(f.revenue - f.cost), 2) AS profit "
            "FROM dim_project p "
            "JOIN dim_contract ct ON ct.project_id = p.project_id "
            "JOIN fact_project_finance f ON f.project_id = p.project_id "
            "GROUP BY p.project_name ORDER BY project_value DESC LIMIT 5"
        )

    fake_generate_sql.__module__ = "llm"

    sql_engine.build_query_plan = fake_build_query_plan
    sql_engine.generate_sql = fake_generate_sql
    try:
        result = _run(sql_engine.run_pipeline("chi tiết 5 dự án có giá trị cao nhất", db_path))
        assert len(result["rows"]) <= 5
        assert "project_name" in result["columns"]
        assert "project_value" in result["columns"]
        assert "profit" in result["columns"]
        assert len(captured_payloads) >= 2
        assert "violation" in captured_payloads[1]
        assert captured_payloads[1].get("required_limit") == 5
        assert "required_tables" in captured_payloads[1]
        assert "dim_contract" in captured_payloads[1].get("required_tables", [])
        assert "required_columns" in captured_payloads[1]
    finally:
        sql_engine.generate_sql = original_generate_sql
        sql_engine.build_query_plan = original_build_query_plan


def test_customer_detail_query_is_served_by_deterministic_profile(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))
    cache.clear()

    original_generate_sql = sql_engine.generate_sql

    async def should_not_call_generate_sql(_system_prompt: str, _user_prompt: str) -> str:
        raise AssertionError("generate_sql should not be called for deterministic customer detail query")

    should_not_call_generate_sql.__module__ = "llm"

    sql_engine.generate_sql = should_not_call_generate_sql
    try:
        result = _run(sql_engine.run_pipeline("chi tiết về các khách hàng lớn nhất", db_path))
        lower_cols = {str(col).lower() for col in result["columns"]}
        assert "customer_name" in lower_cols
        assert "revenue" in lower_cols
        assert "profit" in lower_cols
        assert "margin" in lower_cols
        assert result.get("sql_generation_attempts", 0) == 0
    finally:
        sql_engine.generate_sql = original_generate_sql


def test_business_unit_detail_multi_kpi_query_uses_finance_join_path(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))
    cache.clear()

    original_generate_sql = sql_engine.generate_sql

    async def should_not_call_generate_sql(_system_prompt: str, _user_prompt: str) -> str:
        raise AssertionError("generate_sql should not be called for deterministic business_unit detail KPI query")

    should_not_call_generate_sql.__module__ = "llm"
    sql_engine.generate_sql = should_not_call_generate_sql
    try:
        result = _run(
            sql_engine.run_pipeline(
                "So sánh chi tiết doanh thu, chi phí và lợi nhuận của tất cả đơn vị kinh doanh",
                db_path,
            )
        )
    finally:
        sql_engine.generate_sql = original_generate_sql

    lower_sql = str(result.get("sql", "")).lower()
    lower_cols = {str(col).lower() for col in result.get("columns", [])}

    assert {"unit_name", "revenue", "cost", "profit"}.issubset(lower_cols)
    assert "fact_project_finance" in lower_sql
    assert "dim_project" in lower_sql
    assert "dim_business_unit" in lower_sql
    assert "from dim_business_unit e" not in lower_sql
    assert result.get("sql_generation_attempts", 0) == 0


@pytest.mark.parametrize(
    "question,focus_dimension,expected_alias",
    [
        ("chi tiết 3 dự án có giá trị cao nhất", "project_name", "p.project_name IN"),
        ("chi tiết các khách hàng lớn nhất", "customer_name", "cu.customer_name IN"),
        ("chi tiết các hợp đồng có công nợ cao nhất", "contract_name", "ct.contract_name IN"),
    ],
)
def test_followup_context_maps_dimension_to_table_alias(
    tmp_path: Path,
    question: str,
    focus_dimension: str,
    expected_alias: str,
) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))
    cache.clear()

    original_generate_sql = sql_engine.generate_sql

    async def should_not_call_generate_sql(_system_prompt: str, _user_prompt: str) -> str:
        raise AssertionError("generate_sql should not be called for deterministic follow-up alias coverage")

    should_not_call_generate_sql.__module__ = "llm"

    sql_engine.generate_sql = should_not_call_generate_sql
    try:
        result = _run(
            sql_engine.run_pipeline(
                question,
                db_path,
                conversation_context={
                    "focus_dimension": focus_dimension,
                    "focus_values": ["Demo Scope"],
                },
            )
        )
        assert expected_alias.lower() in result["sql"].lower()
        assert result.get("sql_generation_attempts", 0) == 0
    finally:
        sql_engine.generate_sql = original_generate_sql


def test_structured_memory_multi_turn_lineage_q1_q2_q3(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))
    cache.clear()

    store = SessionContextStore(max_values=3)

    q1 = "chi tiết thông tin 3 dự án có lợi nhuận cao nhất"
    q1_result = _run(sql_engine.run_pipeline(q1, db_path))
    assert q1_result["rows"]
    store.record_turn(
        session_id="session_q123",
        question=q1_result["question"],
        sql=q1_result["sql"],
        columns=q1_result["columns"],
        rows=q1_result["rows"],
    )

    q2 = "các dự án này là của các khách hàng nào"
    q2_context = store.get_followup_context("session_q123", q2)
    assert q2_context is not None
    q2_resolved = q2_context.get("resolved_reference") or {}
    assert q2_resolved.get("source_entity_type") == "project"
    assert q2_resolved.get("target_entity_type") == "customer"
    assert q2_resolved.get("operation") == "relationship_lookup"

    q2_result = _run(sql_engine.run_pipeline(q2, db_path, conversation_context=q2_context))
    assert "dim_customer" in q2_result["sql"].lower()
    assert "project_name" in q2_result["sql"].lower()
    assert "customer_name" in q2_result["sql"].lower()
    assert "where" in q2_result["sql"].lower()
    store.record_turn(
        session_id="session_q123",
        question=q2_result["question"],
        sql=q2_result["sql"],
        columns=q2_result["columns"],
        rows=q2_result["rows"],
        resolved_reference=q2_resolved,
    )

    q3 = "chi tiết thông tin các khách hàng này"
    q3_context = store.get_followup_context("session_q123", q3)
    assert q3_context is not None
    q3_resolved = q3_context.get("resolved_reference") or {}
    assert q3_resolved.get("source_entity_type") == "customer"
    assert q3_resolved.get("source_entity_set_id") == "turn_2.customer"

    q3_result = _run(sql_engine.run_pipeline(q3, db_path, conversation_context=q3_context))
    assert "from dim_customer" in q3_result["sql"].lower()
    assert "customer_name" in q3_result["sql"].lower()
    assert "where" in q3_result["sql"].lower()


@pytest.mark.parametrize(
    "refine_question,expected_limit",
    [
        ("lấy top 10 thôi", 10),
        ("lấy top8 thôi", 8),
        ("top 8 thôi", 8),
        ("top 8 khách hàng thôi", 8),
        ("limit 7", 7),
        ("giảm còn 12", 12),
    ],
)
def test_refinement_followup_keeps_previous_customer_detail_semantics(
    tmp_path: Path,
    refine_question: str,
    expected_limit: int,
) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))
    cache.clear()

    store = SessionContextStore(max_values=20)

    q1 = "chi tiết về các khách hàng lớn nhất"
    q1_result = _run(sql_engine.run_pipeline(q1, db_path))
    assert q1_result["rows"]
    lower_cols_q1 = {str(col).lower() for col in q1_result["columns"]}
    assert "customer_name" in lower_cols_q1
    assert "project_count" in lower_cols_q1
    assert "contract_count" in lower_cols_q1

    store.record_turn(
        session_id="session_refine_customer",
        question=q1_result["question"],
        sql=q1_result["sql"],
        columns=q1_result["columns"],
        rows=q1_result["rows"],
        planner=q1_result.get("planner") or {},
    )

    q2_context = store.get_followup_context("session_refine_customer", refine_question)
    assert q2_context is not None
    assert q2_context.get("previous_planner")

    q2_result = _run(sql_engine.run_pipeline(refine_question, db_path, conversation_context=q2_context))
    lower_sql_q2 = q2_result["sql"].lower()
    lower_cols_q2 = {str(col).lower() for col in q2_result["columns"]}

    assert "from dim_customer" in lower_sql_q2
    assert f"limit {expected_limit}" in lower_sql_q2
    assert "customer_name" in lower_cols_q2
    assert "project_count" in lower_cols_q2
    assert "contract_count" in lower_cols_q2


def test_temporal_refinement_followup_keeps_previous_employee_semantics(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))
    cache.clear()

    store = SessionContextStore(max_values=20)
    previous_plan = QueryPlan(
        intent="employee",
        query_mode="generic",
        strategy="deterministic",
        complexity="low",
        detail_level="summary",
        dimensions=["full_name"],
        kpis=["total_man_days"],
        ranking_metric="revenue",
        requested_fields=["full_name", "total_man_days", "revenue"],
        coverage_profile=["full_name", "total_man_days", "revenue"],
        time_grain="none",
        limit=20,
        rationale="heuristic-planner",
    )
    store.record_turn(
        session_id="session_refine_employee_time",
        question="thông tin nhân sự",
        sql="SELECT full_name, total_man_days, revenue FROM employee_report LIMIT 20",
        columns=["full_name", "total_man_days", "revenue"],
        rows=[
            {"full_name": "Nhân sự A", "total_man_days": 120.0, "revenue": 5000.0},
            {"full_name": "Nhân sự B", "total_man_days": 100.0, "revenue": 4500.0},
        ],
        planner=previous_plan.model_dump(),
    )

    q2 = "chỉ tính trong năm gần nhất thì sao?"
    q2_context = store.get_followup_context("session_refine_employee_time", q2)
    assert q2_context is not None
    assert q2_context.get("previous_columns") == ["full_name", "total_man_days", "revenue"]

    original_generate_sql = sql_engine.generate_sql

    async def fake_generate_sql(_system_prompt: str, user_prompt: str) -> str:
        payload = json.loads(user_prompt)
        planner = payload.get("planner") or {}
        assert planner.get("intent") == "employee"
        assert planner.get("time_grain") == "year"
        assert payload.get("previous_columns") == ["full_name", "total_man_days", "revenue"]
        return (
            "SELECT e.full_name AS full_name, "
            "strftime('%Y', mp.period_month) AS period, "
            "SUM(mp.man_days) AS total_man_days, "
            "SUM(COALESCE(f.revenue, 0)) AS revenue "
            "FROM fact_manpower mp "
            "JOIN dim_employee e ON e.employee_id = mp.employee_id "
            "LEFT JOIN fact_project_finance f "
            "ON f.project_id = mp.project_id "
            "AND strftime('%Y', f.date) = strftime('%Y', mp.period_month) "
            "WHERE e.full_name IN ('Nhân sự A', 'Nhân sự B') "
            "AND strftime('%Y', mp.period_month) = (SELECT MAX(strftime('%Y', period_month)) FROM fact_manpower) "
            "GROUP BY e.full_name, strftime('%Y', mp.period_month) "
            "ORDER BY revenue DESC LIMIT 20"
        )

    sql_engine.generate_sql = fake_generate_sql
    try:
        q2_result = _run(sql_engine.run_pipeline(q2, db_path, conversation_context=q2_context))
    finally:
        sql_engine.generate_sql = original_generate_sql

    lower_sql_q2 = q2_result["sql"].lower()
    lower_cols_q2 = {str(col).lower() for col in q2_result["columns"]}

    assert "from fact_manpower" in lower_sql_q2
    assert "strftime('%y', mp.period_month) as period" in lower_sql_q2
    assert "max(strftime('%y', period_month))" in lower_sql_q2
    assert {"full_name", "period", "total_man_days", "revenue"}.issubset(lower_cols_q2)


def test_pipeline_detail_asset_stays_on_asset_schema(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))
    cache.clear()

    result = _run(sql_engine.run_pipeline("chi tiet tinh hinh tai san", db_path))
    planner = result.get("planner") or {}
    sql_lower = str(result.get("sql", "")).lower()

    assert planner.get("intent") == "asset"
    assert planner.get("detail_level") == "detail"
    assert "from dim_asset" in sql_lower
    assert "fact_project_finance" not in sql_lower


def test_pipeline_detail_employee_stays_on_employee_schema(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))
    cache.clear()

    result = _run(sql_engine.run_pipeline("chi tiet danh sach nhan su", db_path))
    planner = result.get("planner") or {}
    sql_lower = str(result.get("sql", "")).lower()

    assert planner.get("intent") == "employee"
    assert planner.get("detail_level") == "detail"
    assert "from dim_employee" in sql_lower
    assert "fact_project_finance" not in sql_lower
