"""F2 (dev brief 2026-07-11) — "Khách hàng nào nợ nhiều nhất" (who owes most) must
route to AR outstanding AMOUNT, ranked by amount, never sales revenue and never
silently re-ordered to days by a spurious plan-validation "correction".

Two-part fix:
  1. planner_intent.py TEMPLATE_KPI_KEYWORDS["mechanical_manufacturing"]: the AR
     regex required "công nợ"/"phải thu" — bare "nợ" (owes) fell through to the
     default sales_revenue KPI. Broadened to match "nợ" as a standalone word,
     which also covers "nợ nhiều nhất", "còn nợ", "dư nợ".
  2. sql_engine._validate_sql_result_against_plan: the ORDER BY check compared
     the literal metric name ("ar_days_outstanding") against the SQL's ORDER BY
     clause, which the amount-ordered AR builder's "ORDER BY outstanding_amount"
     never contains — a spurious violation that triggered an LLM "correction"
     which could re-order the answer by days instead of amount. Now accepts any
     of the metric's registered alias columns (_metric_alias_candidates).
"""
from __future__ import annotations

import asyncio
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from planner import build_deterministic_sql, heuristic_plan  # noqa: E402
from request_context import RequestContext, request_context_scope  # noqa: E402
from sql_engine import _validate_sql_result_against_plan  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize("question", [
    "Khách hàng nào nợ nhiều nhất",
    "Khách hàng nào còn nợ",
    "Khách hàng nào dư nợ nhiều nhất",
])
def test_bare_no_phrasing_routes_to_ar_not_revenue(question):
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = heuristic_plan(question)
    assert plan.kpis[:1] == ["ar_days_outstanding"], (question, plan.kpis)
    assert "revenue" not in plan.kpis


def test_ar_owes_most_sql_orders_by_amount_not_days():
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = heuristic_plan("Khách hàng nào nợ nhiều nhất")
        sql = build_deterministic_sql(plan, None)
    assert sql is not None
    lowered = sql.lower()
    assert "order by outstanding_amount desc" in lowered
    assert "order by" in lowered and "days_outstanding desc" not in lowered


def test_ar_owes_most_amount_order_does_not_trip_plan_validation():
    """The exact spurious-correction bug: without the alias fix, this ALWAYS
    raised 'ORDER BY phải ưu tiên metric ar_days_outstanding' even though the
    SQL is correct — forcing a needless LLM regeneration."""
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = heuristic_plan("Khách hàng nào nợ nhiều nhất")
        sql = build_deterministic_sql(plan, None)
    columns = ["customer_name", "outstanding_amount", "max_days_outstanding", "bucket"]
    violations = _validate_sql_result_against_plan(sql, columns, plan, None)
    assert violations == []


def _seed_ar_db(db_path: Path) -> None:
    schema = Path(__file__).resolve().parents[2] / "templates" / "mechanical_manufacturing" / "schema.sql"
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(schema.read_text())
        conn.execute(
            "INSERT INTO dim_customer (customer_code, customer_name, channel) VALUES "
            "('C1', 'Samsung', 'oem'), ('C2', 'LG', 'oem')"
        )
        c1, c2 = [row[0] for row in conn.execute("SELECT customer_id FROM dim_customer ORDER BY customer_id")]
        conn.execute(
            "INSERT INTO dim_product (sku, product_name, category, unit_cost, unit_price) VALUES "
            "('SKU-1', 'Gear', 'finished_good', 60, 100)"
        )
        for cust, invoice, order in ((c1, "INV-1", "SO-1"), (c2, "INV-2", "SO-2")):
            conn.execute(
                "INSERT INTO fact_invoice (invoice_id, order_id, customer_id, invoice_date, due_date, "
                "gross_amount, vat_amount, net_amount, paid_amount, status) VALUES "
                "(?, ?, ?, '2026-05-01', '2026-06-01', 0, 0, 0, 0, 'open')",
                (invoice, order, cust),
            )
        # Samsung: BIG amount, FEW days. LG: small amount, MANY days.
        # A days-ordered (wrong) answer would rank LG first; amount-ordered ranks Samsung first.
        conn.execute(
            "INSERT INTO fact_ar_aging (customer_id, invoice_id, snapshot_date, days_outstanding, outstanding_amount, bucket) "
            "VALUES (?, 'INV-1', '2026-05-31', 10, 172500000, '1-30')", (c1,),
        )
        conn.execute(
            "INSERT INTO fact_ar_aging (customer_id, invoice_id, snapshot_date, days_outstanding, outstanding_amount, bucket) "
            "VALUES (?, 'INV-2', '2026-05-31', 95, 5000000, '90+')", (c2,),
        )
        conn.commit()
    finally:
        conn.close()


def test_ar_owes_most_end_to_end_ranks_by_amount_with_zero_corrections(tmp_path, monkeypatch):
    from config import settings
    monkeypatch.setattr(settings, "DATA_CONNECTOR", "sqlite")
    from cache import cache as _qcache
    _qcache.clear()

    import sql_engine
    db_path = tmp_path / "mech.db"
    _seed_ar_db(db_path)

    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        result = _run(sql_engine.run_pipeline("Khách hàng nào nợ nhiều nhất", str(db_path)))

    assert result.get("correction_attempts", 0) == 0
    assert result.get("plan_violations") in (None, [])
    rows = result.get("rows") or []
    assert len(rows) == 2
    # Samsung (172.5tr, only 10 days) must rank first — amount, not days.
    assert rows[0]["customer_name"] == "Samsung"
    assert float(rows[0]["outstanding_amount"]) == 172500000.0
    assert rows[1]["customer_name"] == "LG"
