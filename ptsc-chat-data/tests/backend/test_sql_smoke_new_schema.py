import asyncio
import sys
from pathlib import Path

import aiosqlite
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from mock_data import init_db


def _run(coro):
    return asyncio.run(coro)


SMOKE_SQL_CASES = [
    {
        "name": "business_unit_project_rollup",
        "sql": (
            "SELECT bu.unit_name AS business_unit, COUNT(DISTINCT p.project_id) AS project_count "
            "FROM dim_project p "
            "JOIN dim_business_unit bu ON bu.business_unit_id = p.business_unit_id "
            "GROUP BY bu.unit_name "
            "ORDER BY project_count DESC LIMIT 10"
        ),
        "expected_columns": ["business_unit", "project_count"],
    },
    {
        "name": "contract_customer_service_join",
        "sql": (
            "SELECT c.contract_name AS contract_name, cu.customer_name AS customer_name, "
            "s.service_name AS service_name "
            "FROM dim_contract c "
            "JOIN dim_customer cu ON cu.customer_id = c.customer_id "
            "JOIN dim_service_type s ON s.service_type_id = c.service_type_id "
            "ORDER BY c.contract_name LIMIT 10"
        ),
        "expected_columns": ["contract_name", "customer_name", "service_name"],
    },
    {
        "name": "work_package_contract_project_join",
        "sql": (
            "SELECT wp.work_package_name AS work_package_name, c.contract_name AS contract_name, "
            "p.project_name AS project_name "
            "FROM dim_work_package wp "
            "JOIN dim_contract c ON c.contract_id = wp.contract_id "
            "JOIN dim_project p ON p.project_id = wp.project_id "
            "ORDER BY wp.work_package_name LIMIT 10"
        ),
        "expected_columns": ["work_package_name", "contract_name", "project_name"],
    },
    {
        "name": "purchase_order_vendor_contract_join",
        "sql": (
            "SELECT v.vendor_name AS vendor_name, c.contract_name AS contract_name, "
            "ROUND(SUM(po.po_value), 2) AS procurement_value "
            "FROM fact_purchase_order po "
            "JOIN dim_vendor v ON v.vendor_id = po.vendor_id "
            "JOIN dim_contract c ON c.contract_id = po.contract_id "
            "GROUP BY v.vendor_name, c.contract_name "
            "ORDER BY procurement_value DESC LIMIT 10"
        ),
        "expected_columns": ["vendor_name", "contract_name", "procurement_value"],
    },
    {
        "name": "manpower_employee_project_join",
        "sql": (
            "SELECT e.full_name AS employee_name, p.project_name AS project_name, "
            "SUM(mp.man_days) AS total_man_days "
            "FROM fact_manpower mp "
            "JOIN dim_employee e ON e.employee_id = mp.employee_id "
            "JOIN dim_project p ON p.project_id = mp.project_id "
            "GROUP BY e.full_name, p.project_name "
            "ORDER BY total_man_days DESC LIMIT 10"
        ),
        "expected_columns": ["employee_name", "project_name", "total_man_days"],
    },
    {
        "name": "asset_utilization_by_project",
        "sql": (
            "SELECT a.asset_name AS asset_name, p.project_name AS project_name, "
            "ROUND(SUM(au.utilization_hours) / NULLIF(SUM(au.utilization_hours + au.downtime_hours), 0), 4) "
            "AS asset_utilization_rate "
            "FROM fact_asset_utilization au "
            "JOIN dim_asset a ON a.asset_id = au.asset_id "
            "JOIN dim_project p ON p.project_id = au.project_id "
            "GROUP BY a.asset_name, p.project_name "
            "ORDER BY asset_utilization_rate DESC LIMIT 10"
        ),
        "expected_columns": ["asset_name", "project_name", "asset_utilization_rate"],
    },
    {
        "name": "earned_value_by_project",
        "sql": (
            "SELECT p.project_name AS project_name, ROUND(SUM(wp.earned_value), 2) AS earned_value "
            "FROM fact_work_progress wp "
            "JOIN dim_work_package w ON w.work_package_id = wp.work_package_id "
            "JOIN dim_project p ON p.project_id = w.project_id "
            "GROUP BY p.project_name "
            "ORDER BY earned_value DESC LIMIT 10"
        ),
        "expected_columns": ["project_name", "earned_value"],
    },
    {
        "name": "spi_by_contract",
        "sql": (
            "SELECT c.contract_name AS contract_name, "
            "ROUND(SUM(wp.earned_value) / NULLIF(SUM(wp.planned_value_to_date), 0), 4) AS spi "
            "FROM fact_work_progress wp "
            "JOIN dim_work_package w ON w.work_package_id = wp.work_package_id "
            "JOIN dim_contract c ON c.contract_id = w.contract_id "
            "GROUP BY c.contract_name "
            "ORDER BY spi DESC LIMIT 10"
        ),
        "expected_columns": ["contract_name", "spi"],
    },
    {
        "name": "procurement_value_by_vendor",
        "sql": (
            "SELECT v.vendor_name AS vendor_name, ROUND(SUM(po.po_value), 2) AS procurement_value "
            "FROM fact_purchase_order po "
            "JOIN dim_vendor v ON v.vendor_id = po.vendor_id "
            "GROUP BY v.vendor_name "
            "ORDER BY procurement_value DESC LIMIT 10"
        ),
        "expected_columns": ["vendor_name", "procurement_value"],
    },
    {
        "name": "total_man_days_by_project",
        "sql": (
            "SELECT p.project_name AS project_name, SUM(mp.man_days) AS total_man_days "
            "FROM fact_manpower mp "
            "JOIN dim_project p ON p.project_id = mp.project_id "
            "GROUP BY p.project_name "
            "ORDER BY total_man_days DESC LIMIT 10"
        ),
        "expected_columns": ["project_name", "total_man_days"],
    },
]


@pytest.mark.parametrize("case", SMOKE_SQL_CASES, ids=[c["name"] for c in SMOKE_SQL_CASES])
def test_sql_smoke_queries_cover_new_schema(case: dict, tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))

    async def execute_and_fetch(path: str, sql: str):
        async with aiosqlite.connect(path) as db:
            async with db.execute(sql) as cursor:
                rows = await cursor.fetchall()
                columns = [col[0] for col in (cursor.description or [])]
                return rows, columns

    rows, columns = _run(execute_and_fetch(db_path, case["sql"]))
    expected_columns = case["expected_columns"]

    assert rows, f"{case['name']} returned no rows"
    for col in expected_columns:
        assert col in columns, f"{case['name']} missing column: {col}"
