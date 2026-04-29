import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from metadata_registry import QUERY_COMPILER


VALID_COMBINATIONS = [
    ("revenue", "project_name", "fact_project_finance", ["dim_project"]),
    ("billing_gap", "project_name", "fact_contract_billing", ["dim_contract", "dim_project"]),
    ("billing_gap", "service_name", "fact_contract_billing", ["dim_contract", "dim_service_type"]),
    ("contract_progress", "service_name", "fact_contract_billing", ["dim_contract", "dim_service_type"]),
    ("procurement_value", "vendor_name", "fact_purchase_order", ["dim_vendor"]),
    ("procurement_value", "project_name", "fact_purchase_order", ["dim_contract", "dim_project"]),
    ("asset_downtime_hours", "asset_name", "fact_asset_utilization", ["dim_asset"]),
    ("asset_utilization_rate", "asset_name", "fact_asset_utilization", ["dim_asset"]),
    ("spi", "work_package_name", "fact_work_progress", ["dim_work_package"]),
    ("work_progress", "work_package_name", "fact_work_progress", ["dim_work_package"]),
    ("total_man_days", "full_name", "fact_manpower", ["dim_employee"]),
    ("total_man_days", "project_name", "fact_manpower", ["dim_project"]),
]


@pytest.mark.parametrize("metric,dimension,expected_source,expected_joins", VALID_COMBINATIONS)
def test_sql_routing_matrix(metric: str, dimension: str, expected_source: str, expected_joins: list[str]) -> None:
    sql, debug = QUERY_COMPILER.compile_metric_query(
        metric=metric,
        dimension_field=dimension,
        limit=10,
        conversation_context=None,
    )
    assert sql is not None
    lower_sql = sql.lower()
    assert f"from {expected_source}" in lower_sql
    for table in expected_joins:
        assert table in lower_sql
    assert debug.get("metric_source")
