from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from request_context import RequestContext, request_context_scope
from sql_engine import detect_heavy_leak
from template_profile import profile_for


def _seed_mechanical_db(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS orgs (
                org_id TEXT PRIMARY KEY,
                org_name TEXT NOT NULL,
                industry TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            INSERT INTO orgs (org_id, org_name, industry)
            VALUES ('mech_org', 'Mechanical Org', 'mechanical_manufacturing');

            CREATE TABLE IF NOT EXISTS fact_sales_order (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT NOT NULL,
                product_id INTEGER,
                customer_id INTEGER,
                order_date TEXT NOT NULL,
                revenue REAL NOT NULL DEFAULT 0,
                channel TEXT
            );

            INSERT INTO fact_sales_order (order_id, product_id, customer_id, order_date, revenue, channel)
            VALUES ('SO-001', 1, 101, '2026-05-05', 1000000, 'direct');
            INSERT INTO fact_sales_order (order_id, product_id, customer_id, order_date, revenue, channel)
            VALUES ('SO-002', 1, 102, '2026-05-12', 1500000, 'export');
            INSERT INTO fact_sales_order (order_id, product_id, customer_id, order_date, revenue, channel)
            VALUES ('SO-003', 2, 101, '2026-04-10', 900000, 'direct');
            """
        )
        conn.commit()
    finally:
        conn.close()


def test_profile_for_unknown_template_raises() -> None:
    with pytest.raises(ValueError, match="Unsupported template profile"):
        profile_for("unknown_template")


def test_profile_for_mechanical_uses_locked_metric_resolution() -> None:
    profile = profile_for("mechanical_manufacturing")

    assert profile.default_grain == "day"
    assert "fact_sales_order" in profile.fact_tables
    assert profile.metric_to_table["sales_revenue"] == ("fact_sales_order", "revenue", "order_date")
    assert profile.metric_to_table["revenue"] == ("fact_sales_order", "revenue", "order_date")
    assert profile.metric_to_table["inventory_on_hand_days"] == (
        "fact_inventory_on_hand",
        "qty_on_hand",
        "snapshot_date",
    )
    assert any(metric_name == "sales_revenue" for metric_name, _ in profile.kpi_keywords)


def test_run_investigation_mechanical_stays_off_heavy_tables(tmp_path) -> None:
    from agents.investigation import run_investigation

    db_path = tmp_path / "mechanical_investigation.db"
    _seed_mechanical_db(db_path)

    with request_context_scope(RequestContext(org_id="mech_org")):
        results = run_investigation(
            metric="sales_revenue",
            period="05/2026",
            db_path=str(db_path),
            tenant_id="mech_org",
        )

    assert "error" not in results
    leaked = detect_heavy_leak(results["variance"]["sql"], results["template"])
    assert leaked == []
    assert results["template"] == "mechanical_manufacturing"
    assert results["variance"]["current_value"] > 0
