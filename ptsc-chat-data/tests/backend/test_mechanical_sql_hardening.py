from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from planner import heuristic_plan
from planner_sql import build_deterministic_sql
from planner_sql_nonheavy import _mechanical_lead_time, _mechanical_production_ranking
from request_context import RequestContext, request_context_scope
from schemas import QueryPlan


def _mechanical_context():
    org_id = "mechanical-sql-hardening"
    return patch(
        "org_store.get_org",
        return_value={"org_id": org_id, "industry": "mechanical_manufacturing", "plan": "growth"},
    ), request_context_scope(RequestContext(org_id=org_id))


def _sqlite_mechanical_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    schema = Path(__file__).resolve().parents[2] / "templates" / "mechanical_manufacturing" / "schema.sql"
    conn.executescript(schema.read_text())
    return conn


def test_mechanical_actual_vs_plan_routes_to_production_not_oee() -> None:
    org_patch, ctx = _mechanical_context()
    with org_patch, ctx:
        plan = heuristic_plan("Sản lượng thực tế so với kế hoạch theo máy trong tháng 5/2026")
        assert plan.kpis[0] == "production_yield"
        assert "oee" not in plan.kpis
        assert plan.dimensions == ["machine_name"]

        sql = build_deterministic_sql(plan, None)

    assert sql
    assert "SUM(pr.planned_qty) AS planned_qty" in sql
    assert "SUM(pr.actual_qty) AS actual_qty" in sql
    assert "attainment_pct" in sql
    assert " as oee" not in sql.lower()


def test_machine_product_revenue_builder_allocates_without_sales_production_fanout() -> None:
    plan = QueryPlan(
        intent="generic",
        query_mode="risk",
        strategy="deterministic",
        kpis=["sales_revenue"],
        dimensions=["machine_name"],
        limit=20,
    )
    sql = _mechanical_production_ranking(plan, None, 20)
    assert sql
    assert "sales_by_product" in sql
    assert "production_by_machine_product" in sql
    assert "JOIN fact_sales_order so ON so.product_id = pr.product_id" not in sql

    conn = _sqlite_mechanical_conn()
    conn.execute(
        "INSERT INTO dim_machine (machine_code, machine_name, production_line, capacity_per_hour) VALUES "
        "('M1', 'CNC 1', 'LINE-A', 50), ('M2', 'CNC 2', 'LINE-A', 50)"
    )
    conn.execute(
        "INSERT INTO dim_product (sku, product_name, category, unit_cost, unit_price) VALUES "
        "('SKU-1', 'Gear housing', 'finished_good', 60, 100)"
    )
    conn.execute(
        "INSERT INTO dim_customer (customer_code, customer_name, channel) VALUES "
        "('C1', 'ACME', 'oem')"
    )
    product_id = conn.execute("SELECT product_id FROM dim_product WHERE sku = 'SKU-1'").fetchone()["product_id"]
    customer_id = conn.execute("SELECT customer_id FROM dim_customer WHERE customer_code = 'C1'").fetchone()["customer_id"]
    machine_rows = conn.execute("SELECT machine_id, machine_code FROM dim_machine").fetchall()
    machine_ids = {row["machine_code"]: row["machine_id"] for row in machine_rows}
    conn.execute(
        "INSERT INTO fact_production_run "
        "(run_id, machine_id, product_id, run_date, shift, planned_qty, actual_qty, defect_qty, run_time_minutes) "
        "VALUES ('R1', ?, ?, '2026-05-01', 'day', 40, 30, 0, 120)",
        (machine_ids["M1"], product_id),
    )
    conn.execute(
        "INSERT INTO fact_production_run "
        "(run_id, machine_id, product_id, run_date, shift, planned_qty, actual_qty, defect_qty, run_time_minutes) "
        "VALUES ('R2', ?, ?, '2026-05-01', 'day', 80, 70, 0, 240)",
        (machine_ids["M2"], product_id),
    )
    conn.execute(
        "INSERT INTO fact_sales_order "
        "(order_id, product_id, customer_id, order_date, qty, unit_price, revenue, cogs, status) "
        "VALUES ('SO1', ?, ?, '2026-05-02', 10, 100, 1000, 600, 'confirmed')",
        (product_id, customer_id),
    )

    rows = [dict(row) for row in conn.execute(sql).fetchall()]
    assert {row["machine_name"] for row in rows} == {"CNC 1", "CNC 2"}
    assert sum(row["sales_revenue"] for row in rows) == 1000
    assert sorted(row["sales_revenue"] for row in rows) == [300, 700]


def test_customer_lead_time_uses_distinct_customer_products_not_order_line_fanout() -> None:
    plan = QueryPlan(
        intent="generic",
        query_mode="ranking",
        strategy="deterministic",
        kpis=["production_lead_time_days"],
        dimensions=["customer_name"],
        limit=20,
    )
    sql = _mechanical_lead_time(plan, None, 20)
    assert sql
    assert "customer_products AS" in sql
    assert "SELECT DISTINCT so.customer_id, so.product_id" in sql
    assert "JOIN fact_sales_order so ON so.product_id = pr.product_id" not in sql

    conn = _sqlite_mechanical_conn()
    conn.execute(
        "INSERT INTO dim_machine (machine_code, machine_name, production_line, capacity_per_hour) VALUES "
        "('M1', 'CNC 1', 'LINE-A', 50)"
    )
    conn.execute(
        "INSERT INTO dim_product (sku, product_name, category, unit_cost, unit_price) VALUES "
        "('SKU-1', 'Gear housing', 'finished_good', 60, 100)"
    )
    conn.execute("INSERT INTO dim_customer (customer_code, customer_name, channel) VALUES ('C1', 'ACME', 'oem')")
    machine_id = conn.execute("SELECT machine_id FROM dim_machine WHERE machine_code = 'M1'").fetchone()["machine_id"]
    product_id = conn.execute("SELECT product_id FROM dim_product WHERE sku = 'SKU-1'").fetchone()["product_id"]
    customer_id = conn.execute("SELECT customer_id FROM dim_customer WHERE customer_code = 'C1'").fetchone()["customer_id"]
    conn.execute(
        "INSERT INTO fact_production_run "
        "(run_id, machine_id, product_id, run_date, shift, planned_qty, actual_qty, defect_qty, setup_minutes, run_time_minutes) "
        "VALUES ('R1', ?, ?, '2026-05-01', 'day', 10, 10, 0, 60, 420)",
        (machine_id, product_id),
    )
    conn.execute(
        "INSERT INTO fact_production_run "
        "(run_id, machine_id, product_id, run_date, shift, planned_qty, actual_qty, defect_qty, setup_minutes, run_time_minutes) "
        "VALUES ('R2', ?, ?, '2026-05-02', 'day', 10, 10, 0, 60, 900)",
        (machine_id, product_id),
    )
    for order_id in ("SO1", "SO2"):
        conn.execute(
            "INSERT INTO fact_sales_order "
            "(order_id, product_id, customer_id, order_date, qty, unit_price, revenue, cogs, status) "
            "VALUES (?, ?, ?, '2026-05-03', 10, 100, 1000, 600, 'confirmed')",
            (order_id, product_id, customer_id),
        )

    row = conn.execute(sql).fetchone()
    assert row["customer_name"] == "ACME"
    assert row["run_count"] == 2


# --- Batch 1: mechanical production day-grain + metric routing (prod E2E A-L) ---


def test_detect_time_grain_recognizes_day() -> None:
    """"... theo ngày" → day grain, and day wins over an enclosing month window;
    a bare "ngay" (≈ immediately) must NOT trip the day grain."""
    from planner_intent import detect_time_grain

    assert detect_time_grain("Sản lượng theo ngày") == "day"
    assert detect_time_grain("OEE theo ngày trong tháng gần nhất") == "day"
    assert detect_time_grain("Doanh thu tháng 5") == "month"
    assert detect_time_grain("Xu hướng theo tháng") == "month"
    assert detect_time_grain("xu ly ngay lap tuc") == "none"


def test_san_luong_theo_ngay_is_day_grain_production_volume() -> None:
    """Prod E2E D2 (HEAVY): "Sản lượng theo ngày" false-abstained / collapsed to
    month. It must route to a DAY-grain production-VOLUME trend (actual_qty),
    never the OEE ratio, and execute returning day-distinct rows."""
    org_patch, ctx = _mechanical_context()
    with org_patch, ctx:
        plan = heuristic_plan("Sản lượng theo ngày")
        assert plan.query_mode == "trend"
        assert plan.time_grain == "day"
        assert plan.kpis[0] == "production_yield"
        sql = build_deterministic_sql(plan, None)

    assert "strftime('%Y-%m-%d'" in sql  # day bucket, not %Y-%m
    # production volume leads (not the OEE formula)
    first_metric = sql.split("AS period,", 1)[1].lstrip()
    assert first_metric.startswith("SUM(pr.actual_qty)")
    assert "AS oee" not in sql

    conn = _sqlite_mechanical_conn()
    for i in range(3):
        conn.execute(
            "INSERT INTO fact_production_run "
            "(run_id, machine_id, run_date, planned_qty, actual_qty, defect_qty, run_time_minutes) "
            f"VALUES ('R{i}', 1, date('now', '-{i} day'), 100, {90 + i}, {i}, 400)"
        )
    conn.commit()
    rows = conn.execute(sql).fetchall()
    conn.close()
    periods = {r["period"] for r in rows}
    assert len(periods) == 3  # 3 distinct DAY buckets, not collapsed to one month


def test_khoi_luong_san_xuat_maps_to_production_not_revenue() -> None:
    """Prod E2E D2: "Khối lượng sản xuất theo máy" mis-mapped to revenue."""
    org_patch, ctx = _mechanical_context()
    with org_patch, ctx:
        plan = heuristic_plan("Khối lượng sản xuất theo máy")
    assert plan.kpis[0] == "production_yield"
    assert "revenue" not in plan.kpis


def test_trend_theo_thang_stays_month_grain() -> None:
    """Regression: month-grain trends must NOT become day grain."""
    org_patch, ctx = _mechanical_context()
    with org_patch, ctx:
        plan = heuristic_plan("Xu hướng sản lượng theo tháng")
        assert plan.time_grain == "month"
        sql = build_deterministic_sql(plan, None)
    assert "strftime('%Y-%m'," in sql
    assert "%Y-%m-%d" not in sql


def test_actual_vs_plan_with_explicit_month_keeps_machine_grain() -> None:
    """Prod E2E F5 (HEAVY): "... thực tế so với kế hoạch theo máy trong tháng 5"
    is a comparison; the explicit month must be a FILTER (grain=none) so the
    plan-validation loop does not demand a period column and re-bucket the
    machine breakdown into period grain."""
    org_patch, ctx = _mechanical_context()
    with org_patch, ctx:
        plan = heuristic_plan("Sản lượng thực tế so với kế hoạch theo máy trong tháng 5/2026")
    assert plan.query_mode == "comparison"
    assert plan.dimensions == ["machine_name"]
    assert plan.time_grain == "none"  # month is a filter, not the grain
