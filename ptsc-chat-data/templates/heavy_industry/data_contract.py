"""Heavy Industry & EPC — data contract for Excel/CSV import validation.

Mirrors fna_data_contract.py structure so generic_uploader can use it directly.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class TableContract:
    name: str
    grain: str
    required_fields: tuple[str, ...]
    purpose: str


HEAVY_INDUSTRY_IMPORT_CONTRACT: tuple[TableContract, ...] = (
    TableContract(
        name="dim_business_unit",
        grain="business unit",
        required_fields=("business_unit_id", "unit_name"),
        purpose="Business unit dimension",
    ),
    TableContract(
        name="dim_customer",
        grain="customer",
        required_fields=("customer_id", "customer_name"),
        purpose="Customer dimension",
    ),
    TableContract(
        name="dim_project",
        grain="project",
        required_fields=("project_id", "project_name", "business_unit_id"),
        purpose="Project dimension",
    ),
    TableContract(
        name="dim_contract",
        grain="contract",
        required_fields=("contract_id", "contract_name", "project_id", "customer_id", "contract_value"),
        purpose="Contract dimension",
    ),
    TableContract(
        name="fact_project_finance",
        grain="project-period",
        required_fields=("project_id", "date", "revenue", "cost"),
        purpose="Revenue/cost/profit by project and period",
    ),
    TableContract(
        name="fact_contract_billing",
        grain="contract-billing-period",
        required_fields=("contract_id", "billing_date", "billed_value", "contract_value"),
        purpose="Billing progress per contract",
    ),
    TableContract(
        name="fact_ar_aging",
        grain="customer/project-period",
        required_fields=("customer_id", "project_id", "as_of_date", "bucket", "amount"),
        purpose="Accounts receivable aging",
    ),
)

SUPPORTED_IMPORT_TABLES: tuple[str, ...] = tuple(t.name for t in HEAVY_INDUSTRY_IMPORT_CONTRACT)


def validate_heavy_industry_schema(
    tables: Iterable[str],
    columns_by_table: dict[str, list[str]],
) -> list[str]:
    """Return list of validation error strings. Empty list = valid."""
    errors: list[str] = []
    available = set(tables)
    for contract in HEAVY_INDUSTRY_IMPORT_CONTRACT:
        if contract.name not in available:
            continue
        cols = {c.strip().lower() for c in (columns_by_table.get(contract.name) or [])}
        for required in contract.required_fields:
            if required not in cols:
                errors.append(
                    f"{contract.name}: required column '{required}' is missing"
                )
    return errors
