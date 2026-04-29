import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from metadata_registry import QUERY_COMPILER


VALID_COMBINATIONS = [
    ("revenue", "project_name", "fact_project_finance", ["dim_project"]),
    ("revenue", "customer_name", "fact_project_finance", ["dim_project", "dim_contract", "dim_customer"]),
    ("revenue", "contract_name", "fact_project_finance", ["dim_project", "dim_contract"]),
    ("revenue", "unit_name", "fact_project_finance", ["dim_project", "dim_business_unit"]),
    ("cost", "project_name", "fact_project_finance", ["dim_project"]),
    ("cost", "customer_name", "fact_project_finance", ["dim_project", "dim_contract", "dim_customer"]),
    ("cost", "contract_name", "fact_project_finance", ["dim_project", "dim_contract"]),
    ("cost", "unit_name", "fact_project_finance", ["dim_project", "dim_business_unit"]),
    ("profit", "project_name", "fact_project_finance", ["dim_project"]),
    ("profit", "customer_name", "fact_project_finance", ["dim_project", "dim_contract", "dim_customer"]),
    ("profit", "contract_name", "fact_project_finance", ["dim_project", "dim_contract"]),
    ("profit", "unit_name", "fact_project_finance", ["dim_project", "dim_business_unit"]),
    ("billed_value", "contract_name", "fact_contract_billing", ["dim_contract"]),
    ("billed_value", "project_name", "fact_contract_billing", ["dim_contract", "dim_project"]),
    ("billed_value", "customer_name", "fact_contract_billing", ["dim_contract", "dim_customer"]),
    ("billed_value", "service_name", "fact_contract_billing", ["dim_contract", "dim_service_type"]),
    ("revenue", "project_name", "fact_project_finance", ["dim_project"]),
    ("billing_gap", "project_name", "fact_contract_billing", ["dim_contract", "dim_project"]),
    ("billing_gap", "contract_name", "fact_contract_billing", ["dim_contract"]),
    ("billing_gap", "customer_name", "fact_contract_billing", ["dim_contract", "dim_customer"]),
    ("billing_gap", "service_name", "fact_contract_billing", ["dim_contract", "dim_service_type"]),
    ("contract_progress", "contract_name", "fact_contract_billing", ["dim_contract"]),
    ("contract_progress", "project_name", "fact_contract_billing", ["dim_contract", "dim_project"]),
    ("contract_progress", "customer_name", "fact_contract_billing", ["dim_contract", "dim_customer"]),
    ("contract_progress", "service_name", "fact_contract_billing", ["dim_contract", "dim_service_type"]),
    ("procurement_value", "vendor_name", "fact_purchase_order", ["dim_vendor"]),
    ("procurement_value", "contract_name", "fact_purchase_order", ["dim_contract"]),
    ("procurement_value", "project_name", "fact_purchase_order", ["dim_contract", "dim_project"]),
    ("procurement_value", "customer_name", "fact_purchase_order", ["dim_contract", "dim_customer"]),
    ("earned_value", "work_package_name", "fact_work_progress", ["dim_work_package"]),
    ("earned_value", "contract_name", "fact_work_progress", ["dim_work_package", "dim_contract"]),
    ("earned_value", "project_name", "fact_work_progress", ["dim_work_package", "dim_project"]),
    ("earned_value", "full_name", "fact_work_progress", ["dim_work_package", "dim_employee"]),
    ("spi", "work_package_name", "fact_work_progress", ["dim_work_package"]),
    ("spi", "contract_name", "fact_work_progress", ["dim_work_package", "dim_contract"]),
    ("spi", "project_name", "fact_work_progress", ["dim_work_package", "dim_project"]),
    ("spi", "full_name", "fact_work_progress", ["dim_work_package", "dim_employee"]),
    ("work_progress", "work_package_name", "fact_work_progress", ["dim_work_package"]),
    ("work_progress", "contract_name", "fact_work_progress", ["dim_work_package", "dim_contract"]),
    ("work_progress", "project_name", "fact_work_progress", ["dim_work_package", "dim_project"]),
    ("work_progress", "full_name", "fact_work_progress", ["dim_work_package", "dim_employee"]),
    ("total_man_days", "contract_name", "fact_manpower", ["dim_project", "dim_contract"]),
    ("total_man_days", "customer_name", "fact_manpower", ["dim_project", "dim_contract", "dim_customer"]),
    ("asset_downtime_hours", "asset_name", "fact_asset_utilization", ["dim_asset"]),
    ("asset_downtime_hours", "project_name", "fact_asset_utilization", ["dim_project"]),
    ("asset_downtime_hours", "unit_name", "fact_asset_utilization", ["dim_project", "dim_business_unit"]),
    ("asset_downtime_hours", "customer_name", "fact_asset_utilization", ["dim_project", "dim_contract", "dim_customer"]),
    ("asset_utilization_rate", "asset_name", "fact_asset_utilization", ["dim_asset"]),
    ("asset_utilization_rate", "project_name", "fact_asset_utilization", ["dim_project"]),
    ("asset_utilization_rate", "unit_name", "fact_asset_utilization", ["dim_project", "dim_business_unit"]),
    ("asset_utilization_rate", "customer_name", "fact_asset_utilization", ["dim_project", "dim_contract", "dim_customer"]),
    ("operating_cost", "asset_name", "fact_asset_utilization", ["dim_asset"]),
    ("operating_cost", "project_name", "fact_asset_utilization", ["dim_project"]),
    ("operating_cost", "unit_name", "fact_asset_utilization", ["dim_project", "dim_business_unit"]),
    ("operating_cost", "customer_name", "fact_asset_utilization", ["dim_project", "dim_contract", "dim_customer"]),
    ("total_man_days", "full_name", "fact_manpower", ["dim_employee"]),
    ("total_man_days", "project_name", "fact_manpower", ["dim_project"]),
]

INVALID_COMBINATIONS = [
    ("revenue", "vendor_name"),
    ("revenue", "asset_name"),
    ("spi", "customer_name"),
    ("total_man_days", "asset_name"),
    ("procurement_value", "service_name"),
    ("asset_utilization_rate", "service_name"),
]


@pytest.mark.parametrize(
    "metric,dimension,expected_source,expected_joins",
    VALID_COMBINATIONS,
    ids=[f"{metric}__{dimension}" for metric, dimension, _source, _joins in VALID_COMBINATIONS],
)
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


@pytest.mark.parametrize(
    "metric,dimension",
    INVALID_COMBINATIONS,
    ids=[f"{metric}__{dimension}" for metric, dimension in INVALID_COMBINATIONS],
)
def test_sql_routing_matrix_invalid_combinations(metric: str, dimension: str) -> None:
    sql, debug = QUERY_COMPILER.compile_metric_query(
        metric=metric,
        dimension_field=dimension,
        limit=10,
        conversation_context=None,
    )
    assert sql is None
    assert debug.get("reason") == "unsupported_dimension_for_metric"
