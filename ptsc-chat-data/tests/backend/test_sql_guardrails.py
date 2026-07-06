import asyncio
import sqlite3
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from schemas import QueryRequest
from schemas import QueryPlan
from sql_engine import (
    _detect_primary_dimension_intent,
    _decision_metadata,
    _execute_sql_query,
    SCHEMA_PARSER,
    _prepare_entities_for_prompt,
    _apply_row_level_filters,
    _inject_where_condition,
    _sql_matches_followup_context,
    _sql_matches_intent,
    _validate_sql_result_against_plan,
    validate_sql_or_raise,
)
from metric_registry import allowed_metric_names, metric_prompt_catalog
from schemas import EntityResolution
from conversation_context import SessionContextStore
from planner import build_deterministic_sql, heuristic_plan
from config import settings
from sql_engine import _apply_compiler_temporal_filter


def test_validate_sql_adds_limit_when_missing() -> None:
    sql = validate_sql_or_raise("SELECT project_name FROM dim_project")
    assert sql.endswith("LIMIT 100")


def test_validate_sql_rejects_multiple_statements() -> None:
    with pytest.raises(ValueError, match="Only one SQL statement is allowed"):
        validate_sql_or_raise("SELECT * FROM dim_project; SELECT * FROM dim_contract")


def test_row_level_filters_inject_business_unit_policy() -> None:
    sql = "SELECT p.project_id, p.business_unit_id FROM dim_project p LIMIT 20"
    filtered, applied = _apply_row_level_filters(
        sql,
        {
            "rbac_enabled": True,
            "policy": {"business_unit": ["BU001", "BU002"]},
        },
    )

    assert "p.business_unit_id IN ('BU001', 'BU002')" in filtered
    assert " WHERE " in filtered
    assert applied[0]["scope_type"] == "business_unit"
    validate_sql_or_raise(filtered)


def test_row_level_filters_deny_all_without_policy() -> None:
    filtered, applied = _apply_row_level_filters(
        "SELECT project_id FROM dim_project LIMIT 20",
        {"rbac_enabled": True, "policy": {}},
    )

    assert "1 = 0" in filtered
    assert applied[0]["deny_all"] is True
    validate_sql_or_raise(filtered)


def test_inject_where_condition_handles_newline_before_limit() -> None:
    sql = "SELECT project_id\nFROM dim_project\nLIMIT 20"

    filtered = _inject_where_condition(sql, "1 = 0")

    assert "WHERE 1 = 0" in filtered
    assert "LIMIT 20 WHERE 1 = 0" not in filtered
    assert filtered.endswith("\nLIMIT 20")
    validate_sql_or_raise(filtered)


def test_metric_registry_exposes_single_catalog() -> None:
    catalog = metric_prompt_catalog()
    assert "revenue" in catalog
    assert "profit" in allowed_metric_names()
    assert catalog["revenue"]["source_table"] == "fact_project_finance"


def test_schema_parser_reads_schema_ddl_columns() -> None:
    assert SCHEMA_PARSER.validate_reference("fact_project_finance", "revenue")
    assert not SCHEMA_PARSER.validate_reference("fact_project_finance", "no_such_column")


def test_duckdb_connector_executes_native_duckdb_file(tmp_path: Path) -> None:
    pytest.importorskip("duckdb")
    import duckdb
    from data_connector import DuckDBConnector

    db_path = str(tmp_path / "pilot.duckdb")
    conn = duckdb.connect(db_path)
    try:
        conn.execute("CREATE TABLE fact_project_finance(project_id TEXT, revenue DOUBLE)")
        conn.execute("INSERT INTO fact_project_finance VALUES ('P1', 100.0)")
    finally:
        conn.close()

    rows, columns = asyncio.run(
        DuckDBConnector(db_path).execute("SELECT project_id, revenue FROM fact_project_finance")
    )
    assert columns == ["project_id", "revenue"]
    assert rows == [{"project_id": "P1", "revenue": 100.0}]


def test_postgres_connector_adapts_sqlite_date_functions() -> None:
    from data_connector import PostgreSQLConnector

    sql = "SELECT strftime('%Y-%m', f.date) AS period, IFNULL(SUM(revenue), 0) AS revenue FROM fact_project_finance f GROUP BY period"
    adapted = PostgreSQLConnector._adapt_sql(sql)

    assert "to_char((f.date)::date, 'YYYY-MM')" in adapted
    assert "COALESCE(SUM(revenue), 0)" in adapted


def test_postgres_connector_adapts_sqlite_now_date_functions() -> None:
    from data_connector import PostgreSQLConnector

    sql = """
    SELECT p.project_name, SUM(f.revenue) AS revenue
    FROM fact_project_finance f
    JOIN dim_project p ON p.project_id = f.project_id
    WHERE strftime('%Y', f.date) = strftime('%Y', 'now')
      AND ((CAST(strftime('%m', f.date) AS INTEGER) - 1) / 3 + 1) = 1
    GROUP BY p.project_name
    """
    adapted = PostgreSQLConnector._adapt_sql(sql)

    assert "strftime" not in adapted.lower()
    assert "to_char((f.date)::date, 'YYYY')" in adapted
    assert "to_char(CURRENT_DATE, 'YYYY')" in adapted


def test_postgres_connector_adapts_sqlite_date_now_function() -> None:
    from data_connector import PostgreSQLConnector

    adapted = PostgreSQLConnector._adapt_sql(
        "SELECT * FROM fact_project_finance WHERE date('now') >= date"
    )

    assert "date('now')" not in adapted.lower()
    assert "CURRENT_DATE" in adapted


@pytest.mark.parametrize(
    "raw,expected",
    [
        (
            "SELECT date('now','start of month') AS month_start",
            "date_trunc('month', CURRENT_DATE)::date",
        ),
        (
            "SELECT date('now', 'start of month', '-1 month') AS prev_month",
            "date_trunc('month', CURRENT_DATE) - interval '1 month'",
        ),
        (
            "SELECT date('now', 'start of month', '+2 months') AS next_month",
            "date_trunc('month', CURRENT_DATE) + interval '2 months'",
        ),
        (
            "SELECT date(run_date, 'start of month', '-3 months') AS shifted",
            "date_trunc('month', (run_date)::date) - interval '3 months'",
        ),
    ],
)
def test_postgres_connector_adapts_sqlite_start_of_month_modifiers(raw: str, expected: str) -> None:
    from data_connector import PostgreSQLConnector

    adapted = PostgreSQLConnector._adapt_sql(raw)

    assert "date('now'" not in adapted.lower()
    assert "start of month" not in adapted.lower()
    assert expected in adapted


def test_postgres_connector_adapts_day_grain_strftime() -> None:
    """Regression: day-grain trend SQL from the LLM path (strftime('%Y-%m-%d',
    col) / strftime('%d', col)) must convert to to_char on Postgres. The adapter
    previously only handled %Y-%m/%Y/%m, so 'Xu hướng ... theo ngày' questions
    leaked raw strftime and 400'd live on prod ('function strftime ... does not
    exist'). The default suite is SQLite-only and could not see it."""
    from data_connector import PostgreSQLConnector

    adapted = PostgreSQLConnector._adapt_sql(
        "SELECT strftime('%Y-%m-%d', run_date) AS d, "
        "strftime('%d', run_date) AS dom, SUM(actual_qty) AS qty "
        "FROM fact_production_run GROUP BY d, dom ORDER BY d"
    )

    assert "strftime" not in adapted.lower()  # no SQLite leak survives
    assert "to_char((run_date)::date, 'YYYY-MM-DD')" in adapted
    assert "to_char((run_date)::date, 'DD')" in adapted


def test_postgres_connector_adapts_day_grain_strftime_now() -> None:
    """The 'now' branch must also cover day grain (longest-format-first)."""
    from data_connector import PostgreSQLConnector

    adapted = PostgreSQLConnector._adapt_sql("SELECT strftime('%Y-%m-%d', 'now') AS today")

    assert "strftime" not in adapted.lower()
    assert "to_char(CURRENT_DATE, 'YYYY-MM-DD')" in adapted


def test_postgres_connector_adapts_nested_strftime_expressions() -> None:
    from data_connector import PostgreSQLConnector

    adapted = PostgreSQLConnector._adapt_sql(
        "SELECT SUM(CASE WHEN period = strftime('%Y-%m', COALESCE(order_date, promised_date)) "
        "THEN revenue ELSE 0 END) AS current_revenue "
        "FROM fact_sales_order"
    )

    assert "strftime" not in adapted.lower()
    assert "to_char((COALESCE(order_date, promised_date))::date, 'YYYY-MM')" in adapted


def test_postgres_connector_rejects_unsupported_strftime_formats() -> None:
    import pytest
    from data_connector import PostgreSQLConnector

    with pytest.raises(ValueError, match="Unsupported SQLite strftime"):
        PostgreSQLConnector._adapt_sql("SELECT strftime('%H:%M', run_date) AS hm FROM fact_production_run")


def test_postgres_connector_casts_text_date_lhs_against_date_rhs() -> None:
    """Regression for the prod OEE-theo-ngày crash 'operator does not exist:
    text >= date'. After date('now',…) converts the RHS to a real DATE, a bare
    TEXT date column on the LHS must be cast to ::date so both sides are dates.
    Must NOT double-cast an already-cast LHS, nor cast numeric/text-literal
    comparisons."""
    from data_connector import PostgreSQLConnector as P

    crash = P._adapt_sql(
        "SELECT * FROM fact_production_run r WHERE r.run_date >= date('now', 'start of month', '-1 month')"
    )
    assert "(r.run_date)::date >=" in crash
    assert "interval '1 month')::date" in crash  # RHS is a real date

    two_arg = P._adapt_sql("WHERE run_date >= date('now','start of month')")
    assert "(run_date)::date >= date_trunc('month', CURRENT_DATE)::date" in two_arg

    # already cast → no double cast
    already = P._adapt_sql("WHERE (r.run_date)::date >= date('now','start of month')")
    assert "((r.run_date)::date)::date" not in already

    # numeric / text-literal comparisons must be left alone
    assert P._adapt_sql("WHERE r.qty >= 100") == "WHERE r.qty >= 100"
    assert P._adapt_sql("WHERE r.run_date >= '2026-05-01'") == "WHERE r.run_date >= '2026-05-01'"


def test_postgres_connector_adapts_relative_date_modifiers() -> None:
    from data_connector import PostgreSQLConnector as P

    minus_days = P._adapt_sql("SELECT date('now', '-30 days') AS d")
    assert "(CURRENT_DATE - interval '30 days')::date" in minus_days

    start_of_year = P._adapt_sql("SELECT date('now', 'start of year') AS d")
    assert "date_trunc('year', CURRENT_DATE)::date" in start_of_year

    column_days = P._adapt_sql("SELECT date(run_date, '-7 days') AS d FROM fact_production_run")
    assert "((run_date)::date - interval '7 days')::date" in column_days

    comparison = P._adapt_sql("WHERE run_date >= date('now', '-7 days')")
    assert "(run_date)::date >=" in comparison
    assert "(CURRENT_DATE - interval '7 days')::date" in comparison


def test_postgres_connector_adapts_balanced_date_modifier_expressions() -> None:
    from data_connector import PostgreSQLConnector as P

    max_days = P._adapt_sql("SELECT date(MAX(run_date), '-7 days') AS d FROM fact_production_run")
    assert "date(MAX(run_date), '-7 days')" not in max_days
    assert "((MAX(run_date))::date - interval '7 days')::date" in max_days

    coalesce_months = P._adapt_sql(
        "SELECT date(COALESCE(actual_ship_date, promised_date), '-1 month') AS d FROM fact_sales_order"
    )
    assert "date(COALESCE(actual_ship_date, promised_date), '-1 month')" not in coalesce_months
    assert "((COALESCE(actual_ship_date, promised_date))::date - interval '1 month')::date" in coalesce_months


def test_postgres_connector_adapts_general_julianday_expressions() -> None:
    """General regression guard: julianday(expr) must adapt even when expr is a
    nested function call (e.g. COALESCE), not only the exact MAX/MIN strings."""
    from data_connector import PostgreSQLConnector

    adapted = PostgreSQLConnector._adapt_sql(
        "SELECT julianday(COALESCE(actual_ship_date, promised_date)) - julianday(order_date) AS lead_days "
        "FROM fact_sales_order"
    )

    assert "julianday" not in adapted.lower()
    assert "(COALESCE(actual_ship_date, promised_date))::date" in adapted
    assert "(order_date)::date" in adapted


def test_decision_metadata_auto_with_explain_for_medium_confidence() -> None:
    plan = QueryPlan(
        intent="project",
        query_mode="ranking",
        strategy="llm",
        complexity="medium",
        dimensions=["project_name"],
        kpis=["revenue"],
        ranking_metric="revenue",
    )
    decision = _decision_metadata(plan, "du an nao doanh thu cao")
    assert decision["mode"] in {"auto", "auto_with_explain"}
    assert decision["confidence"] >= 0.5
    assert "metric '" not in decision["explanation"]
    assert "dimension '" not in decision["explanation"]


def test_validate_sql_rejects_non_select() -> None:
    with pytest.raises(ValueError, match="Only SELECT queries are allowed"):
        validate_sql_or_raise("DELETE FROM dim_project")


def test_validate_sql_rejects_disallowed_table() -> None:
    with pytest.raises(ValueError, match="Disallowed table access"):
        validate_sql_or_raise("SELECT * FROM sqlite_master")


def test_validate_sql_rejects_hallucinated_total_revenue_column() -> None:
    with pytest.raises(ValueError, match="Unknown selected column|Unknown column reference"):
        validate_sql_or_raise("SELECT total_revenue FROM fact_project_finance")


def test_validate_sql_rejects_legacy_project_business_unit_column() -> None:
    with pytest.raises(ValueError, match="Unknown column reference"):
        validate_sql_or_raise("SELECT p.business_unit FROM dim_project p")


def test_validate_sql_rejects_unknown_qualified_column() -> None:
    with pytest.raises(ValueError, match="Unknown column reference"):
        validate_sql_or_raise("SELECT p.no_such_col FROM dim_project p")


def test_validate_sql_rejects_cte_alias_colliding_with_physical_table() -> None:
    sql = (
        "WITH fact_sales_order AS ("
        "SELECT customer_id, SUM(revenue) AS rev "
        "FROM fact_sales_order "
        "GROUP BY customer_id"
        ") "
        "SELECT f.customer_id, f.rev "
        "FROM fact_sales_order f "
        "ORDER BY f.rev DESC"
    )
    with pytest.raises(ValueError, match="CTE alias collides with physical table name"):
        validate_sql_or_raise(sql)


def test_validate_sql_accepts_non_colliding_cte_alias() -> None:
    sql = (
        "WITH ranked_sales AS ("
        "SELECT customer_id, SUM(revenue) AS rev "
        "FROM fact_sales_order "
        "GROUP BY customer_id"
        ") "
        "SELECT r.customer_id, r.rev "
        "FROM ranked_sales r "
        "ORDER BY r.rev DESC"
    )
    assert validate_sql_or_raise(sql).lower().startswith("with ranked_sales as")


def test_execute_sql_query_normalizes_postgres_window_alias_filter_hint(monkeypatch) -> None:
    class _FakeConnector:
        async def execute(self, _sql: str):
            raise RuntimeError('column "rn" does not exist')

    monkeypatch.setattr("sql_engine.build_data_connector", lambda *args, **kwargs: _FakeConnector())

    with pytest.raises(ValueError, match="Không dùng alias của window function trực tiếp trong WHERE"):
        asyncio.run(
            _execute_sql_query(
                "/tmp/fake.db",
                "SELECT order_id, ROW_NUMBER() OVER (ORDER BY order_id) AS rn "
                "FROM fact_sales_order WHERE rn <= 1",
            )
        )


def test_validate_sql_still_rejects_unknown_column_on_real_table() -> None:
    with pytest.raises(ValueError, match="Unknown column reference"):
        validate_sql_or_raise("SELECT f.not_a_col FROM fact_project_finance f")


def test_validate_sql_accepts_business_unit_multi_kpi_compiler_sql() -> None:
    sql = (
        "SELECT bu.unit_name AS unit_name, SUM(fp.revenue) AS revenue, SUM(fp.cost) AS cost, "
        "SUM(fp.revenue) - SUM(fp.cost) AS profit "
        "FROM fact_project_finance fp "
        "JOIN dim_project p ON p.project_id = fp.project_id "
        "JOIN dim_business_unit bu ON bu.business_unit_id = p.business_unit_id "
        "GROUP BY bu.unit_name ORDER BY revenue DESC LIMIT 20"
    )
    assert validate_sql_or_raise(sql).lower().startswith("select")


def test_query_request_rejects_invalid_session_id() -> None:
    with pytest.raises(ValidationError):
        QueryRequest(question="Doanh thu", session_id="bad session id")


def test_query_request_accepts_valid_payload() -> None:
    req = QueryRequest(question="Doanh thu theo tháng", session_id="session_123")
    assert req.session_id == "session_123"


def test_query_request_accepts_web_search_mode() -> None:
    req = QueryRequest(question="So sánh với nguồn web", session_id="session_124", web_search_mode="off")
    assert req.web_search_mode == "off"


def test_execute_sql_query_maps_schema_operational_error_to_value_error(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "DATA_CONNECTOR", "sqlite")
    db_path = tmp_path / "guardrails_schema_error.db"
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("CREATE TABLE dim_project (project_id TEXT)")
        conn.commit()
    finally:
        conn.close()

    with pytest.raises(ValueError, match="SQL không tương thích schema hiện tại"):
        asyncio.run(_execute_sql_query(str(db_path), "SELECT project_manager_id FROM dim_project"))


def test_execute_sql_query_interrupts_when_timeout_exceeded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_CONNECTOR", "sqlite")
    original_timeout = settings.SQL_TIMEOUT_SECONDS
    original_steps = settings.SQL_PROGRESS_HANDLER_STEPS
    monkeypatch.setattr(settings, "SQL_TIMEOUT_SECONDS", 0.001)
    monkeypatch.setattr(settings, "SQL_PROGRESS_HANDLER_STEPS", 10)

    heavy_sql = (
        "WITH RECURSIVE cnt(x) AS ("
        "SELECT 1 UNION ALL SELECT x + 1 FROM cnt WHERE x < 100000000"
        ") SELECT sum(x) FROM cnt"
    )

    try:
        with pytest.raises(TimeoutError, match="SQL execution exceeded timeout"):
            asyncio.run(_execute_sql_query(":memory:", heavy_sql))
    finally:
        monkeypatch.setattr(settings, "SQL_TIMEOUT_SECONDS", original_timeout)
        monkeypatch.setattr(settings, "SQL_PROGRESS_HANDLER_STEPS", original_steps)


def test_compiler_temporal_filter_applies_for_quarter_hint() -> None:
    plan = QueryPlan(
        intent="vendor",
        query_mode="ranking",
        strategy="deterministic",
        complexity="low",
        detail_level="summary",
        dimensions=["vendor_name"],
        kpis=[],
        ranking_metric="procurement_value",
        requested_fields=["vendor_name", "procurement_value"],
        coverage_profile=["vendor_name", "procurement_value"],
        time_grain="quarter",
        limit=5,
        hard_reasoning=False,
        rationale="test",
    )

    sql = build_deterministic_sql(plan, conversation_context=None)
    assert sql is not None

    filtered = _apply_compiler_temporal_filter("vendor nào có giá trị PO lớn nhất quý 1 2024", plan, sql)
    lower_sql = filtered.lower()
    assert "where" in lower_sql
    assert "strftime('%Y', po.po_date) = '2024'" in filtered
    assert "/ 3 + 1) = 1" in filtered


def test_relative_temporal_filter_falls_back_to_latest_data_year() -> None:
    plan = heuristic_plan(
        "Top 5 dự án có lợi nhuận cao nhất quý 1 năm nay, kèm biên lợi nhuận và so sánh với kế hoạch",
        primary_intent="project",
    )
    sql = build_deterministic_sql(plan, conversation_context=None)
    assert sql is not None

    filtered = _apply_compiler_temporal_filter(
        "Top 5 dự án có lợi nhuận cao nhất quý 1 năm nay, kèm biên lợi nhuận và so sánh với kế hoạch",
        plan,
        sql,
    )

    assert "NOT EXISTS (SELECT 1 FROM fact_project_finance" in filtered
    assert "MAX(strftime('%Y', date))" in filtered
    assert "/ 3 + 1) = 1" in filtered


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


def test_sql_matches_followup_context_requires_source_and_anchor_scope() -> None:
    context = {
        "resolved_reference": {
            "source_scope": {
                "key_field": "customer_id",
                "scope_ids": ["C001", "C002"],
            },
            "anchor_scope": {
                "key_field": "project_id",
                "scope_ids": ["P001", "P002", "P003"],
            },
        }
    }
    sql_ok = (
        "SELECT cu.customer_name, SUM(ct.contract_value) AS billing_gap "
        "FROM dim_contract ct JOIN dim_customer cu ON cu.customer_id = ct.customer_id "
        "WHERE cu.customer_id IN ('C001', 'C002') AND ct.project_id IN ('P001', 'P002', 'P003') "
        "GROUP BY cu.customer_name"
    )
    sql_bad = (
        "SELECT cu.customer_name, SUM(ct.contract_value) AS billing_gap "
        "FROM dim_contract ct JOIN dim_customer cu ON cu.customer_id = ct.customer_id "
        "WHERE cu.customer_id IN ('C001', 'C002') "
        "GROUP BY cu.customer_name"
    )

    assert _sql_matches_followup_context(sql_ok, context) is True
    assert _sql_matches_followup_context(sql_bad, context) is False


def test_validate_sql_result_requires_metric_in_payload_columns() -> None:
    plan = QueryPlan(
        intent="contract",
        query_mode="risk",
        strategy="deterministic",
        complexity="low",
        dimensions=["contract_name"],
        kpis=["contract_progress"],
        ranking_metric="contract_progress",
    )
    sql = (
        "SELECT c.contract_name, c.contract_value - IFNULL(SUM(b.billed_value), 0) AS billing_gap "
        "FROM dim_contract c LEFT JOIN fact_contract_billing b ON c.contract_id = b.contract_id "
        "GROUP BY c.contract_id ORDER BY billing_gap DESC LIMIT 20"
    )

    violations = _validate_sql_result_against_plan(
        sql,
        columns=["contract_name", "billing_gap"],
        plan=plan,
        conversation_context=None,
    )

    assert any("Thiếu metric trong payload" in item for item in violations)


def test_sql_matches_followup_context_rejects_partial_value_match_for_small_scope() -> None:
    context = {
        "resolved_reference": {
            "source_scope": {
                "key_field": "customer_id",
                "scope_ids": ["C001", "C002", "C003"],
            }
        }
    }
    sql_partial = (
        "SELECT cu.customer_name "
        "FROM dim_customer cu "
        "WHERE cu.customer_id IN ('C001')"
    )
    sql_full = (
        "SELECT cu.customer_name "
        "FROM dim_customer cu "
        "WHERE cu.customer_id IN ('C001', 'C002', 'C003')"
    )

    assert _sql_matches_followup_context(sql_partial, context) is False
    assert _sql_matches_followup_context(sql_full, context) is True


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


def test_session_context_store_tracks_root_anchor_and_current_focus() -> None:
    store = SessionContextStore(max_values=3)
    store.record_turn(
        session_id="session_scope_layers",
        question="top 3 dự án có giá trị cao nhất",
        sql="SELECT project_id, project_name FROM dim_project LIMIT 3",
        columns=["project_id", "project_name"],
        rows=[
            {"project_id": "P001", "project_name": "Project A"},
            {"project_id": "P002", "project_name": "Project B"},
            {"project_id": "P003", "project_name": "Project C"},
        ],
    )

    ctx_q2 = store.get_followup_context("session_scope_layers", "các dự án này liên quan khách hàng nào")
    assert ctx_q2 is not None
    resolved_q2 = ctx_q2.get("resolved_reference") or {}
    assert (resolved_q2.get("source_scope") or {}).get("entity_type") == "project"
    assert (resolved_q2.get("anchor_scope") or {}).get("entity_type") == "project"

    store.record_turn(
        session_id="session_scope_layers",
        question="các dự án này liên quan khách hàng nào",
        sql="SELECT p.project_name, cu.customer_name FROM dim_project p JOIN dim_contract ct ON ct.project_id = p.project_id JOIN dim_customer cu ON cu.customer_id = ct.customer_id",
        columns=["project_name", "customer_name", "customer_id"],
        rows=[
            {"project_name": "Project A", "customer_name": "Customer X", "customer_id": "C001"},
            {"project_name": "Project B", "customer_name": "Customer Y", "customer_id": "C002"},
        ],
        resolved_reference=resolved_q2,
    )

    ctx_q3 = store.get_followup_context("session_scope_layers", "các khách hàng này có tổng công nợ bao nhiêu")
    assert ctx_q3 is not None
    resolved_q3 = ctx_q3.get("resolved_reference") or {}
    assert (resolved_q3.get("source_scope") or {}).get("entity_type") == "customer"
    assert (resolved_q3.get("anchor_scope") or {}).get("entity_type") == "project"


def test_session_context_store_root_anchor_prefers_planner_intent_for_mixed_entities() -> None:
    store = SessionContextStore(max_values=3)
    store.record_turn(
        session_id="session_anchor_planner",
        question="câu đầu nhiều entity",
        sql="SELECT project_name, customer_name, contract_name FROM dim_project",
        columns=["project_name", "customer_name", "contract_name", "customer_id"],
        rows=[
            {
                "project_name": "Project A",
                "customer_name": "Customer A",
                "contract_name": "Contract A",
                "customer_id": "C001",
            },
            {
                "project_name": "Project B",
                "customer_name": "Customer B",
                "contract_name": "Contract B",
                "customer_id": "C002",
            },
        ],
        planner={"intent": "customer", "dimensions": ["customer_name"]},
    )

    context = store.get_followup_context("session_anchor_planner", "các khách hàng này có công nợ bao nhiêu")
    assert context is not None
    resolved = context.get("resolved_reference") or {}
    assert (resolved.get("anchor_scope") or {}).get("entity_type") == "customer"


def test_session_context_store_resolves_explicit_noun_to_nearest_entity_type() -> None:
    store = SessionContextStore(max_values=3)
    store.record_turn(
        session_id="session_explicit_noun",
        question="top dự án",
        sql="SELECT project_id, project_name FROM dim_project LIMIT 2",
        columns=["project_id", "project_name"],
        rows=[
            {"project_id": "P001", "project_name": "Project A"},
            {"project_id": "P002", "project_name": "Project B"},
        ],
    )
    store.record_turn(
        session_id="session_explicit_noun",
        question="khách hàng liên quan",
        sql="SELECT customer_id, customer_name FROM dim_customer LIMIT 2",
        columns=["customer_id", "customer_name"],
        rows=[
            {"customer_id": "C001", "customer_name": "Customer A"},
            {"customer_id": "C002", "customer_name": "Customer B"},
        ],
    )

    ctx_project = store.get_followup_context("session_explicit_noun", "các dự án này có vấn đề gì")
    assert ctx_project is not None
    assert (ctx_project.get("resolved_reference") or {}).get("source_entity_type") == "project"

    ctx_customer = store.get_followup_context("session_explicit_noun", "các khách hàng này có công nợ bao nhiêu")
    assert ctx_customer is not None
    assert (ctx_customer.get("resolved_reference") or {}).get("source_entity_type") == "customer"


def test_multiturn_cohort_filters_keep_anchor_when_applicable() -> None:
    store = SessionContextStore(max_values=5)
    store.record_turn(
        session_id="session_cohort",
        question="top 3 dự án quan trọng nhất",
        sql="SELECT project_id, project_name FROM dim_project LIMIT 3",
        columns=["project_id", "project_name"],
        rows=[
            {"project_id": "P001", "project_name": "Project A"},
            {"project_id": "P002", "project_name": "Project B"},
            {"project_id": "P003", "project_name": "Project C"},
        ],
    )

    q2_ctx = store.get_followup_context("session_cohort", "dự án nào trong số này đang trễ")
    assert q2_ctx is not None
    q2_plan = heuristic_plan("dự án nào trong số này đang trễ", primary_intent="project")
    q2_plan.strategy = "deterministic"
    q2_sql = build_deterministic_sql(q2_plan, conversation_context=q2_ctx)
    assert q2_sql is not None
    assert "p.project_id in ('p001', 'p002', 'p003')" in q2_sql.lower()

    store.record_turn(
        session_id="session_cohort",
        question="dự án nào trong số này đang trễ",
        sql=q2_sql,
        columns=["project_id", "project_name"],
        rows=[
            {"project_id": "P001", "project_name": "Project A"},
            {"project_id": "P003", "project_name": "Project C"},
        ],
        resolved_reference=(q2_ctx.get("resolved_reference") or None),
    )

    q3_ctx = store.get_followup_context("session_cohort", "các dự án này liên quan khách hàng nào")
    assert q3_ctx is not None
    q3_plan = heuristic_plan("các dự án này liên quan khách hàng nào", primary_intent="customer")
    q3_sql = build_deterministic_sql(q3_plan, conversation_context=q3_ctx)
    assert q3_sql is not None
    assert "p.project_name as project_name" in q3_sql.lower()
    assert "cu.customer_name as customer_name" in q3_sql.lower()
    assert "p.project_id in ('p001', 'p003')" in q3_sql.lower()

    store.record_turn(
        session_id="session_cohort",
        question="các dự án này liên quan khách hàng nào",
        sql=q3_sql,
        columns=["project_name", "customer_id", "customer_name"],
        rows=[
            {"project_name": "Project A", "customer_id": "C001", "customer_name": "Customer X"},
            {"project_name": "Project C", "customer_id": "C002", "customer_name": "Customer Y"},
        ],
        resolved_reference=(q3_ctx.get("resolved_reference") or None),
    )

    q4_ctx = store.get_followup_context("session_cohort", "các khách hàng này có tổng công nợ bao nhiêu")
    assert q4_ctx is not None
    q4_plan = heuristic_plan("các khách hàng này có tổng công nợ bao nhiêu", primary_intent="customer")
    q4_plan.strategy = "deterministic"
    q4_sql = build_deterministic_sql(q4_plan, conversation_context=q4_ctx)
    assert q4_sql is not None
    assert "cu.customer_id in ('c001', 'c002')" in q4_sql.lower()
    assert "ct.project_id in ('p001', 'p002', 'p003')" in q4_sql.lower()


def test_planner_keeps_all_requested_finance_kpis_for_business_unit() -> None:
    plan = heuristic_plan("So sánh chi tiết doanh thu, chi phí và lợi nhuận của tất cả đơn vị kinh doanh")
    assert plan.intent == "business_unit"
    assert set(plan.kpis) >= {"revenue", "cost", "profit"}


def test_planner_business_unit_without_explicit_kpi_keeps_kpis_empty() -> None:
    plan = heuristic_plan("liệt kê đơn vị kinh doanh")
    assert plan.intent == "business_unit"
    assert plan.kpis == []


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
    assert any(candidate.get("preview") for candidate in ambiguity.get("candidates") or [])


def test_session_context_store_resolves_structured_clarification_scope() -> None:
    store = SessionContextStore()
    session_id = "session_structured_clarify"
    store.record_turn(
        session_id=session_id,
        question="top dự án",
        sql="SELECT project_id, project_name FROM dim_project LIMIT 2",
        columns=["project_id", "project_name"],
        rows=[
            {"project_id": "P001", "project_name": "Project A"},
            {"project_id": "P002", "project_name": "Project B"},
        ],
        planner={"intent": "project", "dimensions": ["project_name"]},
    )
    store.record_turn(
        session_id=session_id,
        question="top khách hàng",
        sql="SELECT customer_id, customer_name FROM dim_customer LIMIT 2",
        columns=["customer_id", "customer_name"],
        rows=[
            {"customer_id": "C001", "customer_name": "Customer X"},
            {"customer_id": "C002", "customer_name": "Customer Y"},
        ],
        planner={"intent": "customer", "dimensions": ["customer_name"]},
    )

    ambiguous = store.get_followup_context(session_id, "các cái này đang tốt hơn theo doanh thu?")
    candidates = ((ambiguous or {}).get("ambiguity") or {}).get("candidates") or []
    project_candidate = next(candidate for candidate in candidates if candidate.get("entity_type") == "project")

    context = store.resolve_clarification_context(
        session_id,
        "doanh thu năm nay thế nào?",
        project_candidate["entity_set_id"],
    )

    assert context is not None
    assert context["ambiguity"]["requires_clarification"] is False
    assert context["focus_dimension"] == "project_id"
    assert context["focus_values"] == ["P001", "P002"]
    assert context["preview_focus_values"] == ["P001", "P002"]
    assert context["resolved_reference"]["source_entity_set_id"] == project_candidate["entity_set_id"]
    assert context["resolved_reference"]["source_entity_type"] == "project"


def test_session_context_store_clarifies_when_confidence_gap_is_too_small() -> None:
    store = SessionContextStore(
        clarify_confidence_threshold=0.7,
        clarify_confidence_gap_threshold=0.12,
    )
    store.record_turn(
        session_id="session_gap_clarify",
        question="top dự án",
        sql="SELECT project_name FROM dim_project LIMIT 2",
        columns=["project_name"],
        rows=[{"project_name": "Project A"}, {"project_name": "Project B"}],
    )
    store.record_turn(
        session_id="session_gap_clarify",
        question="top khách hàng",
        sql="SELECT customer_name FROM dim_customer LIMIT 2",
        columns=["customer_name"],
        rows=[{"customer_name": "Customer X"}, {"customer_name": "Customer Y"}],
    )

    context = store.get_followup_context("session_gap_clarify", "so sánh các cái này theo doanh thu")
    assert context is not None
    ambiguity = context.get("ambiguity") or {}
    assert ambiguity.get("is_ambiguous") is True
    assert ambiguity.get("requires_clarification") is True


def test_session_context_store_policy_autopicks_above_threshold() -> None:
    store = SessionContextStore(
        clarify_confidence_threshold=0.75,
        clarify_confidence_gap_threshold=0.01,
    )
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


def test_session_context_store_resets_scope_before_followup_context_build() -> None:
    store = SessionContextStore()
    store.record_turn(
        session_id="session_reset_now",
        question="top dự án",
        sql="SELECT project_name FROM dim_project LIMIT 2",
        columns=["project_name"],
        rows=[{"project_name": "Project A"}, {"project_name": "Project B"}],
    )

    context = store.get_followup_context(
        "session_reset_now",
        "bỏ qua nhóm trên, xem toàn bộ khách hàng hiện tại",
    )
    assert context is None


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
