"""F1 (dev brief 2026-07-11) — "Doanh thu tháng này" (dimensionless revenue) must
build a single TOTAL, never a per-SKU product ranking, and must apply a real
current-month date filter so the existing #7 current-period-empty→latest-period
fallback (sql_engine._is_current_period_question) can fire an honest notice
instead of silently aggregating all-time data under a "this month" question.

Root cause (CTO-verified): heuristic_plan("Doanh thu tháng này") and
heuristic_plan("Top 5 SKU theo doanh thu") produced byte-identical SQL (looked
like a stale cache, was actually deterministic mis-routing) because
_is_mechanical_total_revenue_question required the literal word "tổng" and
"tháng này" was never resolved to a date filter.

Reproduced via the real runtime pipeline (sql_engine.run_pipeline), not just
heuristic_plan, per the brief's verification standard.
"""
from __future__ import annotations

import asyncio
import sqlite3
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import sql_engine  # noqa: E402
from planner import build_deterministic_sql, heuristic_plan  # noqa: E402
from request_context import RequestContext, request_context_scope  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


def _seed_mechanical_db(path: Path) -> None:
    schema = Path(__file__).resolve().parents[2] / "templates" / "mechanical_manufacturing" / "schema.sql"
    conn = sqlite3.connect(path)
    try:
        conn.executescript(schema.read_text())
        conn.execute(
            "INSERT INTO dim_product (sku, product_name, category, unit_cost, unit_price) VALUES "
            "('SKU-1', 'Gear Housing', 'finished_good', 60, 100), "
            "('SKU-2', 'Valve Body', 'finished_good', 40, 80)"
        )
        conn.execute(
            "INSERT INTO dim_customer (customer_code, customer_name, channel) VALUES "
            "('C1', 'ACME', 'oem')"
        )
        product_ids = dict(conn.execute("SELECT sku, product_id FROM dim_product").fetchall())
        customer_id = conn.execute("SELECT customer_id FROM dim_customer WHERE customer_code='C1'").fetchone()[0]
        # All orders dated in a PAST month (May 2026) — never the current calendar
        # month in any real run of this suite — so a "tháng này" filter finds 0 rows.
        conn.executemany(
            "INSERT INTO fact_sales_order (order_id, product_id, customer_id, order_date, qty, unit_price, revenue, cogs, channel, status) "
            "VALUES (?, ?, ?, '2026-05-15', 10, 100, 1000, 600, 'oem', 'confirmed')",
            [
                ("SO-1", product_ids["SKU-1"], customer_id),
                ("SO-2", product_ids["SKU-2"], customer_id),
            ],
        )
        conn.commit()
    finally:
        conn.close()


def test_dimensionless_revenue_plan_is_total_not_product_ranking():
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        total_plan = heuristic_plan("Doanh thu tháng này")
        ranking_plan = heuristic_plan("Top 5 SKU theo doanh thu")
        total_sql = build_deterministic_sql(total_plan, None)
        ranking_sql = build_deterministic_sql(ranking_plan, None)

    assert total_plan.dimensions == []
    assert ranking_plan.dimensions == ["product_name"]
    assert total_sql is not None and ranking_sql is not None
    assert total_sql != ranking_sql
    assert "group by" not in total_sql.lower()
    assert "product_name" not in total_sql.lower()
    assert "group by" in ranking_sql.lower()


def test_current_month_empty_falls_back_to_latest_period_with_honest_notice(tmp_path):
    from cache import cache as _qcache
    _qcache.clear()  # avoid cross-test disk-cache contamination (see test_current_period_fallback.py)

    db_path = tmp_path / "mech.db"
    _seed_mechanical_db(db_path)

    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        result = _run(sql_engine.run_pipeline("Doanh thu tháng này", str(db_path)))

    # #7 fallback fired: no data in the (real) current month, so the pipeline
    # retried with the period phrase stripped and surfaced the honest notice —
    # never a silent "0 rows" panel, and never all-time data with no explanation.
    assert result.get("data_period_notice") == sql_engine._CURRENT_PERIOD_NOTICE
    assert result.get("rows"), "fallback must return the latest available data, not an empty panel"
    sql = str(result.get("sql") or "")
    assert "group by" not in sql.lower()
    assert "product_name" not in sql.lower()
    row = result["rows"][0]
    assert float(row.get("sales_revenue") or 0) == 2000.0
