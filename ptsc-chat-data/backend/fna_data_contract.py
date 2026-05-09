from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable


@dataclass(frozen=True)
class TableContract:
    name: str
    grain: str
    required_fields: tuple[str, ...]
    purpose: str


FNA_MINIMUM_MART_CONTRACT: tuple[TableContract, ...] = (
    TableContract(
        name="fact_project_finance",
        grain="project-period",
        required_fields=("project_id", "date", "revenue", "cost", "profit"),
        purpose="Revenue/cost/profit/margin",
    ),
    TableContract(
        name="fact_contract_billing",
        grain="contract-billing-period",
        required_fields=("contract_id", "billing_date", "billed_value", "contract_value"),
        purpose="Billing progress/gap",
    ),
    TableContract(
        name="fact_ar_aging",
        grain="customer/project-period",
        required_fields=("customer_id", "project_id", "as_of_date", "bucket", "amount"),
        purpose="AR aging",
    ),
    TableContract(
        name="dim_project",
        grain="project",
        required_fields=("project_id", "project_name", "business_unit_id"),
        purpose="Project drill-down and RBAC",
    ),
    TableContract(
        name="dim_contract",
        grain="contract",
        required_fields=("contract_id", "contract_name", "project_id", "customer_id"),
        purpose="Contract drill-down",
    ),
    TableContract(
        name="dim_customer",
        grain="customer",
        required_fields=("customer_id", "customer_name"),
        purpose="Customer analysis",
    ),
    TableContract(
        name="dim_business_unit",
        grain="business unit",
        required_fields=("business_unit_id", "unit_name"),
        purpose="BU analysis and RBAC",
    ),
)

FNA_EXCEL_IMPORT_CONTRACT: tuple[TableContract, ...] = (
    TableContract(
        name="dim_business_unit",
        grain="business unit",
        required_fields=("business_unit_id", "unit_name"),
        purpose="BU dimension from Excel import",
    ),
    TableContract(
        name="dim_customer",
        grain="customer",
        required_fields=("customer_id", "customer_name"),
        purpose="Customer dimension from Excel import",
    ),
    TableContract(
        name="dim_project",
        grain="project",
        required_fields=("project_id", "project_name", "business_unit_id"),
        purpose="Project dimension from Excel import",
    ),
    TableContract(
        name="dim_contract",
        grain="contract",
        required_fields=("contract_id", "contract_name", "project_id", "customer_id", "contract_value"),
        purpose="Contract dimension from Excel import",
    ),
    TableContract(
        name="fact_project_finance",
        grain="project-period",
        required_fields=("project_id", "date", "revenue", "cost"),
        purpose="Revenue/cost/profit/margin from Excel import",
    ),
    TableContract(
        name="fact_contract_billing",
        grain="contract-billing-period",
        required_fields=("contract_id", "billing_date", "billed_value"),
        purpose="Billing progress/gap from Excel import",
    ),
    TableContract(
        name="fact_ar_aging",
        grain="customer/project-period",
        required_fields=("customer_id", "project_id", "as_of_date", "bucket", "amount"),
        purpose="AR aging from Excel import",
    ),
)


def contract_as_dict(contract: tuple[TableContract, ...] = FNA_MINIMUM_MART_CONTRACT) -> dict[str, dict[str, Any]]:
    return {
        table.name: {
            "grain": table.grain,
            "required_fields": list(table.required_fields),
            "purpose": table.purpose,
        }
        for table in contract
    }


def validate_fna_schema(
    schema: dict[str, list[str] | tuple[str, ...]],
    contract: tuple[TableContract, ...] = FNA_MINIMUM_MART_CONTRACT,
) -> list[str]:
    normalized = {
        str(table).strip().lower(): {str(column).strip().lower() for column in columns}
        for table, columns in (schema or {}).items()
    }
    errors: list[str] = []

    for table in contract:
        table_name = table.name.lower()
        if table_name not in normalized:
            errors.append(f"Missing table: {table.name}")
            continue

        missing_columns = [
            column
            for column in table.required_fields
            if column.lower() not in normalized[table_name]
        ]
        if missing_columns:
            errors.append(f"Missing columns in {table.name}: {', '.join(missing_columns)}")

    return errors


def validate_fna_excel_schema(schema: dict[str, list[str] | tuple[str, ...]]) -> list[str]:
    return validate_fna_schema(schema, contract=FNA_EXCEL_IMPORT_CONTRACT)


# ---------------------------------------------------------------------------
# Data quality rules used by `scripts/validate_fna_source.py`.
# Rules express expected business invariants beyond schema (FK integrity, value
# ranges, null thresholds) so a freshly-imported F&A workbook can be checked
# without writing SQL each time.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FKRule:
    """child.column must reference parent.column."""
    child_table: str
    child_column: str
    parent_table: str
    parent_column: str


FNA_FK_RULES: tuple[FKRule, ...] = (
    FKRule("dim_project", "business_unit_id", "dim_business_unit", "business_unit_id"),
    FKRule("dim_contract", "project_id", "dim_project", "project_id"),
    FKRule("dim_contract", "customer_id", "dim_customer", "customer_id"),
    FKRule("fact_project_finance", "project_id", "dim_project", "project_id"),
    FKRule("fact_contract_billing", "contract_id", "dim_contract", "contract_id"),
    FKRule("fact_ar_aging", "customer_id", "dim_customer", "customer_id"),
    FKRule("fact_ar_aging", "project_id", "dim_project", "project_id"),
)


@dataclass(frozen=True)
class ValueRangeRule:
    table: str
    column: str
    min_value: float | None = None
    max_value: float | None = None
    severity: str = "error"  # "error" or "warn"


FNA_VALUE_RANGE_RULES: tuple[ValueRangeRule, ...] = (
    # Financial values are non-negative.
    ValueRangeRule("dim_contract", "contract_value", min_value=0.0),
    ValueRangeRule("fact_project_finance", "revenue", min_value=0.0),
    ValueRangeRule("fact_project_finance", "cost", min_value=0.0),
    ValueRangeRule("fact_contract_billing", "billed_value", min_value=0.0),
    ValueRangeRule("fact_ar_aging", "amount", min_value=0.0),
    # Progress fields, when present, must live in [0, 1] (decimal share)
    # OR [0, 100] (percent). Pilot may use either; pick the looser bound and
    # warn if outside [0, 100].
    ValueRangeRule("dim_project", "planned_progress", min_value=0.0, max_value=100.0, severity="warn"),
    ValueRangeRule("fact_project_finance", "actual_progress", min_value=0.0, max_value=100.0, severity="warn"),
)


@dataclass(frozen=True)
class NullRateRule:
    table: str
    column: str
    max_null_rate: float  # 0.0 .. 1.0


FNA_NULL_RATE_RULES: tuple[NullRateRule, ...] = (
    NullRateRule("dim_project", "project_name", max_null_rate=0.0),
    NullRateRule("dim_contract", "contract_name", max_null_rate=0.0),
    NullRateRule("dim_customer", "customer_name", max_null_rate=0.0),
    NullRateRule("fact_project_finance", "revenue", max_null_rate=0.05),
    NullRateRule("fact_project_finance", "cost", max_null_rate=0.05),
    NullRateRule("fact_contract_billing", "billed_value", max_null_rate=0.05),
)
