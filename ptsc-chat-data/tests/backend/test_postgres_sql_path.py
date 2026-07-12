"""Postgres SQL-path lane — opt-in, runs against a REAL Postgres.

The default backend suite pins ``DATA_CONNECTOR=sqlite`` (conftest), so
Postgres-only SQL errors are structurally invisible — that is exactly how the
``round(double precision, integer) does not exist`` briefing bug shipped. This
lane drives a real Postgres so that class of bug is caught locally.

``provision_tenant`` maps template ``REAL`` columns to ``DOUBLE PRECISION``, so
``SUM(col)`` is double precision and any two-arg ``ROUND(col, n)`` raises unless
the first arg is cast ``::numeric`` (done centrally in
``PostgreSQLConnector._adapt_sql`` via ``sql_dialect.postgres_round_to_numeric``).

Run it:

    docker compose up -d postgres
    DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai \\
        .venv/bin/python -m pytest tests/backend -m postgres -q

Auto-skips when no DATABASE_URL is set or Postgres is unreachable, so machines
without Docker still get a green default suite.
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

pytestmark = pytest.mark.postgres

_RENDER_PAYLOAD = {
    "start_date": "2026-05-01",
    "end_date": "2026-05-08",
    "comparison_start": "2026-04-24",
    "comparison_end": "2026-05-01",
    "anchor_date": "2026-05-08",
}


def _database_url() -> str:
    return (
        os.environ.get("TEST_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or "postgresql://ptsc:ptsc@localhost:5432/ptsc_ai"
    ).strip()


@pytest.fixture(scope="module")
def pg_url() -> str:
    url = _database_url()
    if not url.startswith("postgres"):
        pytest.skip("no Postgres DATABASE_URL for the postgres lane")
    try:
        import psycopg

        with psycopg.connect(url, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"Postgres not reachable ({exc}); `docker compose up -d postgres`")
    return url


@pytest.fixture(scope="module")
def pg_mode(pg_url):
    """Point settings at Postgres for the duration of the module."""
    from config import settings

    original = (settings.DATA_CONNECTOR, settings.DATABASE_URL)
    settings.DATA_CONNECTOR = "postgres"
    settings.DATABASE_URL = pg_url
    try:
        yield pg_url
    finally:
        settings.DATA_CONNECTOR, settings.DATABASE_URL = original


# Templates whose default briefing metrics carry the float-ROUND risk.
_TEMPLATES = (
    "heavy_industry",
    "commerce_logistics",
    "real_estate_services",
    "mechanical_manufacturing",
)


@pytest.fixture(scope="module")
def tenants(pg_mode):
    """Provision one throwaway tenant schema per template; drop them after."""
    from tenant_provisioner import provision_tenant, drop_tenant

    created: dict[str, str] = {}
    for template in _TEMPLATES:
        org_id = f"pgtest_{template[:6]}_{uuid.uuid4().hex[:8]}"
        provision_tenant(org_id, industry=template, database_url=pg_mode)
        created[template] = org_id
    try:
        yield created
    finally:
        for org_id in created.values():
            try:
                drop_tenant(org_id, database_url=pg_mode)
            except Exception:
                pass


def _exec(url: str, schema: str, sql: str):
    """Adapt SQL the same way the live Postgres connector does, then run it."""
    import psycopg
    from data_connector import PostgreSQLConnector

    adapted = PostgreSQLConnector._adapt_sql(sql)
    with psycopg.connect(url, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema}", public')
            cur.execute(adapted)
            return cur.fetchall()


def _default_metric_cases() -> list[tuple[str, str]]:
    from briefing_defaults import DEFAULT_METRIC_NAMES

    cases: list[tuple[str, str]] = []
    for template in _TEMPLATES:
        for metric in DEFAULT_METRIC_NAMES.get(template, []):
            cases.append((template, metric))
    return cases


@pytest.mark.parametrize("template,metric", _default_metric_cases())
def test_default_briefing_metric_runs_on_postgres(pg_mode, tenants, template, metric):
    """Every default briefing metric must execute on Postgres without a
    function-resolution / dialect error (empty tables are enough — ROUND's bad
    signature fails at plan time). Regression for revenue_net/aov/revpar."""
    import briefing_engine
    from briefing_defaults import METRIC_SPECS, render_sql

    schema = f"org_{tenants[template]}"
    sql = render_sql(METRIC_SPECS[metric].value_sql, _RENDER_PAYLOAD)
    rows = _exec(pg_mode, schema, sql)
    assert len(rows) == 1  # single aggregate row
    contributing_sql = briefing_engine._render_contributing_count_sql(metric, _RENDER_PAYLOAD)
    if contributing_sql:
        contributing_rows = _exec(pg_mode, schema, contributing_sql)
        assert len(contributing_rows) == 1


def test_round_over_double_precision_needs_adapt(pg_mode, tenants):
    """Document + guard the root cause: a raw two-arg ROUND over a DOUBLE
    PRECISION column raises on Postgres, and the connector's adapt step fixes it."""
    import psycopg
    from data_connector import PostgreSQLConnector

    schema = f"org_{tenants['commerce_logistics']}"
    raw = "SELECT ROUND(SUM(s.revenue), 0) AS v FROM fact_sales s"

    # Raw form fails (proves the lane can catch the regression class).
    with psycopg.connect(pg_mode, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema}", public')
            with pytest.raises(psycopg.errors.UndefinedFunction):
                cur.execute(raw)

    # Through the connector's adapt step it succeeds.
    assert "::numeric" in PostgreSQLConnector._adapt_sql(raw)
    rows = _exec(pg_mode, schema, raw)
    assert len(rows) == 1


def test_mechanical_oee_combo_builder_runs_on_postgres(pg_mode, tenants):
    """Deterministic builder regression: the mechanical OEE+defect+downtime
    builder filters TEXT date columns against month_offset() (a DATE on
    Postgres). Without date_cast() the WHERE raises ``text >= date`` on
    Postgres while passing on SQLite — exactly the class the default suite
    cannot see. Empty tables are enough: the bug is at plan-resolution time."""
    from schemas import QueryPlan
    from planner_sql_nonheavy import _mechanical_production_ranking

    plan = QueryPlan(
        intent="generic",
        query_mode="ranking",
        strategy="deterministic",
        kpis=["oee", "defect_rate", "downtime_hours_by_reason"],
        dimensions=["machine_name"],
        limit=10,
    )
    sql = _mechanical_production_ranking(plan, None, 10)
    assert sql, "OEE combo builder must produce SQL for the trigger plan"
    assert "::date" in sql, "date columns must be date_cast for Postgres"

    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)  # must not raise UndefinedFunction
    assert isinstance(rows, list)


def test_mechanical_dimensionless_revenue_builds_total_and_runs_on_postgres(pg_mode, tenants):
    """F1 (dev brief 2026-07-11): a dimensionless revenue question ("Doanh thu
    tháng này") must build a single-row TOTAL query (no GROUP BY / product_name),
    filtered to the current month, and must execute cleanly on Postgres — the
    month filter casts a TEXT date column, the exact class that passes on SQLite
    and raises on Postgres without date_cast()."""
    from planner import heuristic_plan
    from planner_sql import build_deterministic_sql
    from request_context import RequestContext, request_context_scope

    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = heuristic_plan("Doanh thu tháng này")
        sql = build_deterministic_sql(plan, None)

    assert plan.dimensions == []
    assert "total_aggregate" in plan.rationale
    assert "explicit_month=" in plan.rationale
    assert sql, "dimensionless revenue builder must produce SQL"
    lowered = sql.lower()
    assert " group by " not in lowered
    assert "product_name" not in lowered
    assert "::date" in sql, "date columns must be date_cast for Postgres"

    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)  # must not raise UndefinedFunction / type-mismatch
    assert isinstance(rows, list)
    assert len(rows) == 1  # single aggregate row, never a per-product breakdown


def test_mechanical_otd_explicit_month_filter_runs_on_postgres(pg_mode, tenants):
    """F3 (dev brief 2026-07-11): _mechanical_otd previously applied no date
    filter at all; it now filters on so.promised_date via _explicit_month_filter
    for an explicit-month question. Must execute cleanly on Postgres — the new
    filter casts a TEXT date column, the exact SQLite-valid/Postgres-invalid
    class this lane exists to catch."""
    from planner import heuristic_plan
    from planner_sql import build_deterministic_sql
    from request_context import RequestContext, request_context_scope

    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = heuristic_plan("Tỷ lệ giao hàng đúng hạn tháng 5/2026")
        sql = build_deterministic_sql(plan, None)

    assert sql, "OTD builder must produce SQL for an explicit-month question"
    assert "explicit_month=2026-05" in plan.rationale
    assert "::date" in sql, "date columns must be date_cast for Postgres"

    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)  # must not raise UndefinedFunction / type-mismatch
    assert isinstance(rows, list)
    assert len(rows) == 1  # dimensionless OTD is a single aggregate row


def test_heavy_duration_vs_plan_builder_runs_on_postgres(pg_mode, tenants):
    from planner_sql import build_deterministic_sql
    from request_context import RequestContext, request_context_scope
    from schemas import QueryPlan

    plan = QueryPlan(
        intent="customer",
        query_mode="ranking",
        strategy="deterministic",
        kpis=["duration_vs_plan"],
        ranking_metric="duration_vs_plan",
        dimensions=["customer_name"],
        limit=5,
    )
    with request_context_scope(RequestContext(org_id="heavy_industry")):
        sql = build_deterministic_sql(plan, None)
    assert sql, "heavy duration_vs_plan builder must produce SQL"
    assert "julianday" not in sql.lower()

    schema = f"org_{tenants['heavy_industry']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_heavy_business_unit_comparison_builder_runs_on_postgres(pg_mode, tenants):
    from planner_sql import build_business_unit_comparison_sql
    from request_context import RequestContext, request_context_scope
    from schemas import QueryPlan

    plan = QueryPlan(
        intent="business_unit",
        query_mode="comparison",
        strategy="deterministic",
        kpis=["margin"],
        dimensions=["operation_zone"],
        limit=3,
    )
    with request_context_scope(RequestContext(org_id="heavy_industry")):
        sql = build_business_unit_comparison_sql(plan, None, 3)
    assert sql, "heavy BU comparison builder must produce SQL"

    schema = f"org_{tenants['heavy_industry']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_heavy_q6_causal_builder_runs_on_postgres(pg_mode, tenants):
    from planner_sql import build_q6_causal_month_compare_sql
    from request_context import RequestContext, request_context_scope

    with request_context_scope(RequestContext(org_id="heavy_industry")):
        sql = build_q6_causal_month_compare_sql()
    assert sql, "heavy q6 builder must produce SQL"

    schema = f"org_{tenants['heavy_industry']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_heavy_q8_board_report_builder_runs_on_postgres(pg_mode, tenants):
    from planner_sql import build_q8_board_report_sql
    from request_context import RequestContext, request_context_scope

    with request_context_scope(RequestContext(org_id="heavy_industry")):
        sql = build_q8_board_report_sql()
    assert sql, "heavy q8 builder must produce SQL"

    schema = f"org_{tenants['heavy_industry']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_day_grain_strftime_runs_on_postgres(pg_mode, tenants):
    """Regression for the live 'Xu hướng ... theo ngày' 400: a day-grain
    strftime('%Y-%m-%d', run_date) from the LLM SQL path raised
    'function strftime(unknown, text) does not exist' on Postgres because
    _adapt_sql only rewrote %Y-%m/%Y/%m. Raw form must fail; adapted must run."""
    import psycopg
    from data_connector import PostgreSQLConnector

    schema = f"org_{tenants['mechanical_manufacturing']}"
    raw = (
        "SELECT strftime('%Y-%m-%d', run_date) AS d, SUM(actual_qty) AS qty "
        "FROM fact_production_run GROUP BY d ORDER BY d"
    )

    # Raw form fails on Postgres (proves the lane catches the regression class).
    with psycopg.connect(pg_mode, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema}", public')
            with pytest.raises(psycopg.errors.UndefinedFunction):
                cur.execute(raw)

    # Through the connector's adapt step it executes (empty tables are enough).
    assert "strftime" not in PostgreSQLConnector._adapt_sql(raw).lower()
    rows = _exec(pg_mode, schema, raw)  # must not raise
    assert isinstance(rows, list)


def test_nested_case_strftime_runs_on_postgres(pg_mode, tenants):
    """Regression for month-over-month CASE SQL where strftime's 2nd argument is
    a nested expression rather than a bare column."""
    import psycopg
    from data_connector import PostgreSQLConnector

    schema = f"org_{tenants['mechanical_manufacturing']}"
    raw = (
        "SELECT SUM(CASE "
        "WHEN strftime('%Y-%m', COALESCE(order_date, promised_date)) = strftime('%Y-%m', 'now') "
        "THEN revenue ELSE 0 END) AS current_revenue "
        "FROM fact_sales_order"
    )

    with psycopg.connect(pg_mode, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema}", public')
            with pytest.raises(psycopg.errors.UndefinedFunction):
                cur.execute(raw)

    adapted = PostgreSQLConnector._adapt_sql(raw)
    assert "strftime" not in adapted.lower()
    assert "to_char((COALESCE(order_date, promised_date))::date, 'YYYY-MM')" in adapted
    rows = _exec(pg_mode, schema, raw)
    assert len(rows) == 1


def test_sqlite_start_of_month_modifiers_run_on_postgres(pg_mode, tenants):
    """Regression for live date('now','start of month', '-1 month') crashes.

    Raw SQLite date modifiers must fail on Postgres; the connector's adapted SQL
    must run and must not leak the SQLite modifier form.
    """
    import psycopg
    from data_connector import PostgreSQLConnector

    schema = f"org_{tenants['mechanical_manufacturing']}"
    raw = (
        "SELECT date('now', 'start of month') AS this_month, "
        "date('now', 'start of month', '-1 month') AS prev_month, "
        "date('now', 'start of month', '+1 months') AS next_month"
    )

    with psycopg.connect(pg_mode, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema}", public')
            with pytest.raises(psycopg.errors.UndefinedFunction):
                cur.execute(raw)

    adapted = PostgreSQLConnector._adapt_sql(raw)
    assert "start of month" not in adapted.lower()
    assert "date('now'" not in adapted.lower()
    rows = _exec(pg_mode, schema, raw)
    assert rows and len(rows[0]) == 3
    this_month, prev_month, next_month = rows[0]
    assert prev_month < this_month < next_month


def test_text_date_column_compared_to_relative_date_runs_on_postgres(pg_mode, tenants):
    """Regression for the live "OEE theo ngày" crash 'operator does not exist:
    text >= date'. The LLM SQL path compares a TEXT date column (run_date) to a
    converted relative-date expr; the connector must cast the LHS so both sides
    are dates. Raw form fails; adapted runs."""
    import psycopg
    from data_connector import PostgreSQLConnector

    schema = f"org_{tenants['mechanical_manufacturing']}"
    raw = (
        "SELECT COUNT(*) AS n FROM fact_production_run r "
        "WHERE r.run_date >= date('now', 'start of month', '-1 month')"
    )

    # Raw SQLite date() does not exist on Postgres (proves the lane catches it).
    with psycopg.connect(pg_mode, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema}", public')
            with pytest.raises(psycopg.errors.UndefinedFunction):
                cur.execute(raw)

    adapted = PostgreSQLConnector._adapt_sql(raw)
    assert "(r.run_date)::date >=" in adapted  # LHS cast applied
    rows = _exec(pg_mode, schema, raw)  # must not raise 'text >= date'
    assert rows and isinstance(rows[0][0], int)


# ---------------------------------------------------------------------------
# W1 — New mechanical builders Postgres lane
# ---------------------------------------------------------------------------

def _mech_plan(**kwargs):
    from schemas import QueryPlan
    defaults = dict(intent="generic", query_mode="ranking", strategy="deterministic", kpis=[], dimensions=[], limit=10)
    defaults.update(kwargs)
    return QueryPlan(**defaults)


def test_mechanical_lead_time_by_product_runs_on_postgres(pg_mode, tenants):
    """B1: production_lead_time_days by product — date-safe on Postgres."""
    from planner_sql_nonheavy import _mechanical_lead_time

    plan = _mech_plan(kpis=["production_lead_time_days"], dimensions=["product_name"])
    sql = _mechanical_lead_time(plan, None, 10)
    assert sql, "lead time by product must produce SQL"
    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_mechanical_lead_time_aggregate_runs_on_postgres(pg_mode, tenants):
    """B1: production_lead_time_days aggregate (no dimension)."""
    from planner_sql_nonheavy import _mechanical_lead_time

    plan = _mech_plan(kpis=["production_lead_time_days"], dimensions=[])
    sql = _mechanical_lead_time(plan, None, 10)
    assert sql
    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_mechanical_lead_time_by_customer_avoids_order_line_fanout_and_runs_on_postgres(pg_mode, tenants):
    """B1: customer lead-time pre-aggregates product lead time before sales joins."""
    from planner_sql_nonheavy import _mechanical_lead_time

    plan = _mech_plan(kpis=["production_lead_time_days"], dimensions=["customer_name"])
    sql = _mechanical_lead_time(plan, None, 10)
    assert sql
    assert "customer_products AS" in sql
    assert "SELECT DISTINCT so.customer_id, so.product_id" in sql
    assert "JOIN fact_sales_order so ON so.product_id = pr.product_id" not in sql
    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_mechanical_sku_margin_runs_on_postgres(pg_mode, tenants):
    """B5b: gross margin by SKU. ROUND(double precision, 1) must be auto-cast to
    numeric by _adapt_sql (the prod path) — otherwise Postgres raises
    `function round(double precision, integer) does not exist`. Backs prod QA #8
    (the fusion SQL side must compute margin reliably on Postgres)."""
    from planner_sql_nonheavy import _mechanical_sku_margin

    plan = _mech_plan(kpis=["gross_margin_by_sku"], dimensions=["product_name"])
    sql = _mechanical_sku_margin(plan, None, 10)
    assert sql and "gross_margin_pct" in sql
    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_mechanical_customer_drill_runs_on_postgres(pg_mode, tenants):
    """B8 drill: a base WHERE (so.status...) plus a follow-up filter must combine
    with AND into one top-level WHERE so the drill SQL is valid Postgres. The old
    blind double-WHERE was invalid SQL → fallback → heavy columns (prod QA #6/#7)."""
    from planner_sql_nonheavy import _mechanical_drill_by_customer

    plan = _mech_plan(kpis=["sales_revenue"], dimensions=["customer_name"])
    cc = {"focus_dimension": "customer_name", "focus_values": ["ACME"], "drill": True}
    sql = _mechanical_drill_by_customer(plan, cc, 10)
    assert sql and sql.count(" WHERE ") == 1
    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_mechanical_channel_mom_runs_on_postgres(pg_mode, tenants):
    """B2: MoM channel comparison — date_cast on TEXT order_date must not raise."""
    from planner_sql_nonheavy import _mechanical_channel_mom

    plan = _mech_plan(kpis=["sales_by_channel"], dimensions=["channel"], query_mode="comparison", time_grain="month")
    sql = _mechanical_channel_mom(plan, None, 10)
    assert sql, "MoM channel builder must produce SQL for comparison plan"
    assert "::date" in sql or "date(" in sql, "must use date_cast for Postgres safety"
    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_mechanical_production_line_runs_on_postgres(pg_mode, tenants):
    """B3: production line output vs plan."""
    from planner_sql_nonheavy import _mechanical_production_line

    plan = _mech_plan(kpis=["production_yield"], dimensions=["production_line"])
    sql = _mechanical_production_line(plan, None, 10)
    assert sql
    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_mechanical_machine_product_revenue_builder_runs_on_postgres(pg_mode, tenants):
    """P0-2: machine/product revenue uses pre-aggregation, not sales×production fan-out."""
    from planner_sql_nonheavy import _mechanical_production_ranking

    plan = _mech_plan(kpis=["sales_revenue"], dimensions=["machine_name"], query_mode="risk")
    sql = _mechanical_production_ranking(plan, None, 10)
    assert sql
    assert "sales_by_product" in sql
    assert "production_by_machine_product" in sql
    assert "JOIN fact_sales_order so ON so.product_id = pr.product_id" not in sql
    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_mechanical_shift_breakdown_runs_on_postgres(pg_mode, tenants):
    """B4: shift breakdown — production metrics."""
    from planner_sql_nonheavy import _mechanical_shift_breakdown

    plan = _mech_plan(kpis=["production_yield"], dimensions=["shift"])
    sql = _mechanical_shift_breakdown(plan, None, 10)
    assert sql
    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_mechanical_customer_margin_runs_on_postgres(pg_mode, tenants):
    """B5: customer revenue + gross margin composite."""
    from planner_sql_nonheavy import _mechanical_customer_margin

    plan = _mech_plan(kpis=["gross_margin_by_sku"], dimensions=["customer_name"])
    sql = _mechanical_customer_margin(plan, None, 10)
    assert sql
    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_mechanical_trend_6m_sales_runs_on_postgres(pg_mode, tenants):
    """B6: 6-month sales trend — month_bucket + date_cast on TEXT order_date."""
    from planner_sql_nonheavy import _mechanical_trend_6m

    plan = _mech_plan(kpis=["sales_revenue"], dimensions=[], query_mode="trend", time_grain="month")
    sql = _mechanical_trend_6m(plan, None, 12)
    assert sql, "trend builder must produce SQL for trend plan"
    assert "::date" in sql or "date(" in sql, "must use date_cast for Postgres safety"
    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_mechanical_trend_6m_oee_runs_on_postgres(pg_mode, tenants):
    """B6: 6-month OEE trend."""
    from planner_sql_nonheavy import _mechanical_trend_6m

    plan = _mech_plan(kpis=["oee"], dimensions=[], query_mode="trend", time_grain="month")
    sql = _mechanical_trend_6m(plan, None, 12)
    assert sql
    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_mechanical_trend_day_grain_production_runs_on_postgres(pg_mode, tenants):
    """Batch 1: day-grain production VOLUME trend ("Sản lượng theo ngày"). The new
    day_bucket() must emit to_char(...,'YYYY-MM-DD') (not strftime) and the
    2-month window date_trunc/interval must execute on real Postgres; primary
    metric is actual_qty, not the OEE ratio."""
    from planner_sql_nonheavy import _mechanical_trend_6m

    plan = _mech_plan(kpis=["production_yield"], dimensions=[], query_mode="trend", time_grain="day")
    sql = _mechanical_trend_6m(plan, None, 12)
    assert sql
    assert "YYYY-MM-DD" in sql  # day bucket on Postgres
    assert "strftime" not in sql
    assert "SUM(pr.actual_qty) AS actual_qty" in sql  # volume, not OEE
    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_mechanical_otd_by_customer_runs_on_postgres(pg_mode, tenants):
    """P0: OTD by customer must execute on Postgres with date-safe comparisons."""
    from planner_sql_nonheavy import _mechanical_otd

    plan = _mech_plan(kpis=["otd_pct"], dimensions=["customer_name"])
    sql = _mechanical_otd(plan, None, 10)
    assert sql, "OTD builder must produce SQL for customer breakdown"
    assert "::date" in sql or "date(" in sql, "must cast date columns safely"
    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_mechanical_otd_aggregate_runs_on_postgres(pg_mode, tenants):
    """P0: aggregate OTD / late-order / lead-time query should be Postgres-safe."""
    from planner_sql_nonheavy import _mechanical_otd

    plan = _mech_plan(kpis=["order_lead_time_days"], dimensions=[])
    sql = _mechanical_otd(plan, None, 10)
    assert sql
    assert "::date" in sql or "date(" in sql
    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_mechanical_otd_acceptance_value_is_40_pct_on_postgres(pg_mode, tenants):
    """Prod SQL-07 source truth: two of five shipped orders are on time."""
    import psycopg
    from data_connector import PostgreSQLConnector
    from planner_sql_nonheavy import _mechanical_otd

    schema = f"org_{tenants['mechanical_manufacturing']}"
    plan = _mech_plan(kpis=["otd_pct"], dimensions=[])
    sql = _mechanical_otd(plan, None, 10)
    assert sql

    with psycopg.connect(pg_mode, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema}", public')
            cur.execute(
                """
                INSERT INTO dim_product (sku, product_name, category, unit_cost, unit_price)
                VALUES ('SKU-OTD', 'OTD fixture', 'finished_good', 1, 2)
                RETURNING product_id
                """
            )
            product_id = cur.fetchone()[0]
            cur.execute(
                """
                INSERT INTO dim_customer (customer_code, customer_name)
                VALUES ('CUS-OTD', 'OTD customer')
                RETURNING customer_id
                """
            )
            customer_id = cur.fetchone()[0]
            rows = [
                ("SO-OTD-1", "2026-05-05", "2026-05-05"),
                ("SO-OTD-2", "2026-05-06", "2026-05-05"),
                ("SO-OTD-3", "2026-05-07", "2026-05-07"),
                ("SO-OTD-4", "2026-05-09", "2026-05-08"),
                ("SO-OTD-5", "2026-05-11", "2026-05-10"),
            ]
            cur.executemany(
                """
                INSERT INTO fact_sales_order (
                    order_id, product_id, customer_id, order_date,
                    promised_date, actual_ship_date, status
                ) VALUES (%s, %s, %s, '2026-05-01', %s, %s, 'shipped')
                """,
                [(order_id, product_id, customer_id, promised, actual) for order_id, actual, promised in rows],
            )
            cur.execute(PostgreSQLConnector._adapt_sql(sql))
            result = cur.fetchone()
            assert result[0] == 5
            assert result[1] == 2
            assert float(result[2]) == pytest.approx(40.0)
        conn.rollback()


def test_postgres_connector_relative_date_modifiers_run_on_postgres(pg_mode, tenants):
    """A/P1: date(...,'-N days') + start-of-year must adapt to valid Postgres."""
    import psycopg
    from data_connector import PostgreSQLConnector

    schema = f"org_{tenants['mechanical_manufacturing']}"
    with psycopg.connect(pg_mode, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema}", public')
            cur.execute(
                """
                INSERT INTO dim_machine (machine_code, machine_name, production_line)
                VALUES ('MC-DATE-MOD', 'Date modifier fixture', 'LINE-A')
                RETURNING machine_id
                """
            )
            machine_id = cur.fetchone()[0]
            cur.execute(
                """
                INSERT INTO fact_production_run (
                    run_id, run_date, machine_id, shift, planned_qty, actual_qty,
                    defect_qty, downtime_minutes, setup_minutes, run_time_minutes
                ) VALUES (%s, '2026-05-20', %s, 'A', 12, 10, 1, 5, 3, 60)
                """
                ,
                ("RUN-DATE-MOD", machine_id),
            )
            cur.execute(PostgreSQLConnector._adapt_sql("SELECT date('now', '-30 days')"))
            assert cur.fetchone() is not None
            cur.execute(PostgreSQLConnector._adapt_sql("SELECT date('now', 'start of year')"))
            assert cur.fetchone() is not None
            cur.execute(
                PostgreSQLConnector._adapt_sql(
                    "SELECT date(run_date, '-7 days') FROM fact_production_run WHERE run_id = 'RUN-DATE-MOD'"
                )
            )
            assert cur.fetchone()[0] is not None
            cur.execute(
                PostgreSQLConnector._adapt_sql(
                    "SELECT date(MAX(run_date), '-7 days') FROM fact_production_run WHERE machine_id = %s"
                ),
                (machine_id,),
            )
            assert cur.fetchone()[0] is not None
        conn.rollback()


def test_postgres_window_alias_filter_error_surfaces_cte_hint(pg_mode, tenants):
    import asyncio
    from request_context import RequestContext, request_context_scope
    from sql_engine import _execute_sql_query

    org_id = tenants["mechanical_manufacturing"]
    sql = (
        "SELECT order_id, ROW_NUMBER() OVER (ORDER BY order_id) AS rn "
        "FROM fact_sales_order WHERE rn <= 1"
    )

    with request_context_scope(RequestContext(org_id=org_id)):
        with pytest.raises(ValueError, match="Không dùng alias của window function trực tiếp trong WHERE"):
            asyncio.run(_execute_sql_query(pg_mode, sql))


def test_mechanical_investigation_uses_tenant_postgres_and_creates_artifact(
    pg_mode,
    tenants,
    monkeypatch,
):
    """Prod CTRL-02: investigation must read mechanical tenant data, not DB_PATH."""
    import psycopg
    from agents.investigation import run_and_create_artifact
    from config import settings

    org_id = tenants["mechanical_manufacturing"]
    schema = f"org_{org_id}"
    monkeypatch.setattr(settings, "ENABLE_RAG", False)

    with psycopg.connect(pg_mode, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema}", public')
            cur.execute(
                """
                INSERT INTO dim_machine (machine_code, machine_name, production_line)
                VALUES ('MC-INV', 'Investigation fixture', 'LINE-A')
                RETURNING machine_id
                """
            )
            machine_id = cur.fetchone()[0]
            cur.executemany(
                """
                INSERT INTO fact_downtime (
                    downtime_id, machine_id, incident_date,
                    duration_minutes, reason_code
                ) VALUES (%s, %s, %s, %s, 'tooling')
                """,
                [
                    ("DT-INV-APR", machine_id, "2026-04-15", 60),
                    ("DT-INV-MAY", machine_id, "2026-05-15", 120),
                ],
            )
        conn.commit()

    artifact = run_and_create_artifact(
        metric="downtime_hours_by_reason",
        period="05/2026",
        tenant_id=org_id,
        template_slug="mechanical_manufacturing",
    )

    assert artifact["type"] == "investigation"
    assert artifact["tenant_id"] == org_id
    assert artifact["content"]["variance"]["current_value"] == pytest.approx(120.0)
    assert artifact["content"]["variance"]["previous_value"] == pytest.approx(60.0)
    assert artifact["content"]["contributors"]


def test_mechanical_investigation_abstains_on_empty_current_window_in_postgres(
    pg_mode,
    tenants,
    monkeypatch,
):
    """F2: no current-window rows on Postgres must abstain instead of fabricating 0%."""
    import psycopg
    from agents.investigation import run_and_create_artifact
    from config import settings

    org_id = tenants["mechanical_manufacturing"]
    schema = f"org_{org_id}"
    monkeypatch.setattr(settings, "ENABLE_RAG", False)

    with psycopg.connect(pg_mode, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema}", public')
            cur.execute(
                """
                INSERT INTO dim_product (sku, product_name, category, unit_cost, unit_price)
                VALUES ('SKU-INV-NODATA', 'No-data fixture', 'finished_good', 1, 2)
                RETURNING product_id
                """
            )
            product_id = cur.fetchone()[0]
            cur.execute(
                """
                INSERT INTO dim_customer (customer_code, customer_name)
                VALUES ('CUS-INV-NODATA', 'Investigation no-data customer')
                RETURNING customer_id
                """
            )
            customer_id = cur.fetchone()[0]
            cur.execute(
                """
                INSERT INTO fact_sales_order (
                    order_id, product_id, customer_id, order_date,
                    qty, unit_price, revenue, status
                ) VALUES (%s, %s, %s, '2026-04-15', 10, 50, 500, 'shipped')
                """,
                ("SO-INV-PRIOR", product_id, customer_id),
            )
        conn.commit()

    result = run_and_create_artifact(
        metric="sales_revenue",
        period="05/2026",
        tenant_id=org_id,
        template_slug="mechanical_manufacturing",
    )

    assert result["error"] == "no_data"
    assert "chưa có dữ liệu" in result["message"].lower()


def test_data_quality_empty_tenant_reports_insufficient_data_on_postgres(pg_mode, tenants):
    from agents.data_quality import run_data_quality_checks

    results = run_data_quality_checks(
        tenant_id=tenants["real_estate_services"],
        template_slug="real_estate_services",
    )

    assert results["checks_run"] == 0
    assert results["issues_found"] == 0
    assert results["readiness_status"] == "insufficient_data"
    assert "chưa đủ dữ liệu" in str(results["summary"]).lower()


def test_mechanical_mtbf_mttr_runs_on_postgres(pg_mode, tenants):
    """P1b: reliability builder must run on a real Postgres tenant."""
    from planner_sql_nonheavy import _mechanical_mtbf_mttr

    plan = _mech_plan(kpis=["mtbf_hours"], dimensions=["machine_name"])
    sql = _mechanical_mtbf_mttr(plan, None, 10)
    assert sql, "MTBF/MTTR builder must produce SQL"
    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


def test_mechanical_defect_pareto_runs_on_postgres(pg_mode, tenants):
    """P1a: defect Pareto builder must execute on Postgres."""
    from planner_sql_nonheavy import _mechanical_defect_pareto

    plan = _mech_plan(kpis=["defect_by_reason"], dimensions=[])
    sql = _mechanical_defect_pareto(plan, None, 10)
    assert sql, "defect Pareto builder must produce SQL"
    schema = f"org_{tenants['mechanical_manufacturing']}"
    rows = _exec(pg_mode, schema, sql)
    assert isinstance(rows, list)


# ─── Partial-import guardrail: Postgres savepoint isolation (CTO regression) ───
# extract_tables() captures ANY token after FROM/JOIN — including CTE references —
# into tables_used. On Postgres a failed probe (e.g. SELECT 1 FROM <cte_name>)
# aborts the whole transaction; every later probe in the same acquire() block then
# fails with InFailedSqlTransaction and is swallowed, silently disabling the
# column-level guardrail on prod. SQLite has no such semantics, so the SQLite-only
# unit tests stay green while prod is broken. These two tests pin the savepoint fix.


def test_guardrail_survives_bogus_cte_name_before_real_empty_table(pg_mode, tenants):
    """A bogus (CTE-style) name preceding a real EMPTY table must NOT poison the
    real table's probe — the guardrail must still fire 'cần bổ sung dữ liệu'."""
    import asyncio
    import routers._query_pipeline as qp

    org_id = tenants["mechanical_manufacturing"]
    result = asyncio.run(
        qp._maybe_empty_table_insight(
            tables_used=["aaa_bogus_cte_ref", "fact_production_run"],  # bogus FIRST
            db_path="",
            access_context={"org_id": org_id, "role": "admin"},
            org={"industry": "mechanical_manufacturing", "org_id": org_id},
        )
    )
    assert result is not None, (
        "Guardrail must still fire for the real empty table even though a bogus "
        "CTE name preceded it — savepoint must isolate the failed probe."
    )
    assert "Setup" in str(result.summary)


def test_column_coverage_map_survives_bogus_probe(pg_mode, tenants):
    """get_column_coverage_map must report real tables correctly even if an earlier
    probe raises (savepoint isolation) — not collapse every column to False."""
    from readiness import get_column_coverage_map

    org_id = tenants["mechanical_manufacturing"]
    coverage = get_column_coverage_map(
        org_id=org_id,
        template_slug="mechanical_manufacturing",
        active_sqlite_db_path="",
    )
    # A provisioned-but-empty tenant: every required column exists physically but has
    # no rows → all False. The point is the map is fully populated (no abort cascade
    # truncating it) and did not raise.
    assert isinstance(coverage, dict) and coverage, "coverage map must be populated"
    assert "fact_production_run" in coverage
    assert all(v is False for v in coverage["fact_production_run"].values())


def test_readiness_postgres_has_data_marks_populated_fact_table(pg_mode, tenants):
    import psycopg
    from readiness import _postgres_has_data

    org_id = tenants["mechanical_manufacturing"]
    assert _postgres_has_data(org_id=org_id, candidate_tables=("fact_production_run",)) is False

    schema = f"org_{org_id}"
    with psycopg.connect(pg_mode, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema}", public')
            cur.execute(
                """
                INSERT INTO dim_machine (machine_code, machine_name, production_line)
                VALUES ('MC-READY-1', 'Readiness fixture', 'LINE-A')
                RETURNING machine_id
                """
            )
            machine_id = cur.fetchone()[0]
            cur.execute(
                """
                INSERT INTO fact_production_run (
                    run_id, run_date, machine_id, shift, planned_qty, actual_qty,
                    defect_qty, downtime_minutes, setup_minutes, run_time_minutes
                ) VALUES (%s, '2026-05-21', %s, 'A', 12, 11, 1, 3, 2, 60)
                """
                ,
                ("RUN-READY-1", machine_id),
            )
        conn.commit()

    assert _postgres_has_data(org_id=org_id, candidate_tables=("fact_production_run",)) is True


def _mech_ctx(org_id: str):
    from unittest.mock import patch
    from request_context import RequestContext, request_context_scope
    return (
        patch("org_store.get_org", return_value={"org_id": org_id, "industry": "mechanical_manufacturing", "plan": "growth"}),
        request_context_scope(RequestContext(org_id=org_id)),
    )


def test_inventory_dio_builder_runs_on_postgres(pg_mode, tenants):
    """#4 regression: the DIO builder used ``ORDER BY CASE WHEN <alias> …`` which
    Postgres rejects (a SELECT alias inside an ORDER BY expression) while SQLite
    allows it → the builder silently fell back to the LLM path on prod. A SQL-
    string assertion passed while the real PG execution failed, so this lane
    executes the built SQL end-to-end."""
    from planner import heuristic_plan
    from planner_sql_nonheavy import build_nonheavy_deterministic_sql

    org_id = tenants["mechanical_manufacturing"]
    schema = f"org_{org_id}"
    org_patch, ctx = _mech_ctx(org_id)
    with org_patch, ctx:
        sql = build_nonheavy_deterministic_sql(heuristic_plan("Số ngày tồn kho của top 10 SKU"), None)
    assert sql and "AS inventory_days" in sql
    assert "NULLS LAST" in sql  # PG-safe null ordering, not the alias-in-CASE form
    rows = _exec(pg_mode, schema, sql)  # must not raise on Postgres
    assert isinstance(rows, list)


def test_nonheavy_deterministic_builders_run_on_postgres(pg_mode, tenants):
    """#4-class guard: every deterministic non-heavy builder's SQL must EXECUTE
    on real Postgres, not just contain the right string. A string-only test lets
    a SQLite-valid / Postgres-invalid builder ship green while it silently falls
    back to the LLM path in prod (exactly how the #4 inventory-DIO bug shipped)."""
    import json
    from pathlib import Path
    from unittest.mock import patch
    from planner import heuristic_plan
    from planner_sql_nonheavy import build_nonheavy_deterministic_sql
    from request_context import RequestContext, request_context_scope

    templates_dir = Path(__file__).resolve().parents[2] / "templates"
    failures: list[str] = []
    checked = 0
    for template in ("commerce_logistics", "real_estate_services", "mechanical_manufacturing"):
        org_id = tenants[template]
        schema = f"org_{org_id}"
        org = {"org_id": org_id, "industry": template, "plan": "growth"}
        questions: list[str] = []
        starter = templates_dir / template / "starter_questions.json"
        if starter.exists():
            for item in json.loads(starter.read_text()).get("questions", []):
                questions.append(item.get("text") or item.get("q") or "")
        golden = templates_dir / template / "eval_golden_set.jsonl"
        if golden.exists():
            for line in golden.read_text().splitlines():
                line = line.strip()
                if line:
                    row = json.loads(line)
                    questions.append(row.get("q") or row.get("question") or "")
        for question in [q for q in questions if q]:
            with patch("org_store.get_org", return_value=org), request_context_scope(RequestContext(org_id=org_id)):
                try:
                    sql = build_nonheavy_deterministic_sql(heuristic_plan(question), None)
                except Exception:
                    sql = None
            if not sql:
                continue  # routes to the LLM path — out of scope for this deterministic guard
            checked += 1
            try:
                _exec(pg_mode, schema, sql)
            except Exception as exc:  # noqa: BLE001
                failures.append(f"[{template}] {question[:55]}: {str(exc).splitlines()[0]}")
    assert checked >= 40, f"expected broad deterministic-builder coverage, only executed {checked}"
    assert not failures, "deterministic builders failed on Postgres:\n" + "\n".join(failures)
