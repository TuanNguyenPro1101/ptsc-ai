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
    from briefing_defaults import METRIC_SPECS, render_sql

    schema = f"org_{tenants[template]}"
    sql = render_sql(METRIC_SPECS[metric].value_sql, _RENDER_PAYLOAD)
    rows = _exec(pg_mode, schema, sql)
    assert len(rows) == 1  # single aggregate row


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
