"""Mechanical Manufacturing import data contract.

Defines required columns per table and validation rules for Excel/CSV imports.
Standards: ISO 8601 (dates), GS1 (SKU ≤ 14 chars), RFC 4180 (CSV).
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ColumnSpec:
    name: str
    dtype: str          # str | int | float | date
    required: bool = True
    description: str = ""
    min_val: float | None = None
    max_val: float | None = None


@dataclass
class TableContract:
    table_name: str
    required: bool = True
    columns: list[ColumnSpec] = field(default_factory=list)
    description: str = ""

    @property
    def name(self) -> str:
        return self.table_name

    @property
    def required_fields(self) -> list[str]:
        return [c.name for c in self.columns if c.required]


MECHANICAL_MANUFACTURING_IMPORT_CONTRACT: tuple[TableContract, ...] = (
    TableContract(
        table_name="dim_machine",
        required=False,  # partial import: table presence optional; data-coverage guards query-time
        description="Machine/equipment master",
        columns=[
            ColumnSpec("machine_code", "str", True, "Unique machine identifier"),
            ColumnSpec("machine_name", "str", True, "Machine display name"),
            ColumnSpec("machine_type", "str", False, "CNC_lathe / CNC_mill / press / assembly / other"),
            ColumnSpec("production_line", "str", True, "Production line identifier (LINE-A, etc.)"),
            ColumnSpec("capacity_per_hour", "float", False, "Rated output units per hour", min_val=0),
            ColumnSpec("maintenance_cycle_days", "int", False, "Planned PM interval (days)", min_val=1),
            ColumnSpec("commissioned_date", "date", False, "ISO 8601 date machine was commissioned"),
        ],
    ),
    TableContract(
        table_name="dim_product",
        required=False,
        description="Product/SKU master for manufactured goods",
        columns=[
            ColumnSpec("sku", "str", True, "GS1 SKU/GTIN code, max 14 chars"),
            ColumnSpec("product_name", "str", True, "Product display name"),
            ColumnSpec("category", "str", True, "finished_good / sub_assembly / raw_material"),
            ColumnSpec("unit_cost", "float", True, "Standard cost per unit", min_val=0),
            ColumnSpec("unit_price", "float", True, "Selling price per unit", min_val=0),
            ColumnSpec("unit_of_measure", "str", False, "Unit (piece, kg, set, etc.)"),
            ColumnSpec("standard_cycle_min", "float", False, "Standard machining time (min/unit)", min_val=0),
        ],
    ),
    TableContract(
        table_name="dim_bom",
        required=False,
        description="Bill of Materials — parent-component relationships",
        columns=[
            ColumnSpec("sku", "str", True, "Parent product SKU"),
            ColumnSpec("component_sku", "str", True, "Component product SKU"),
            ColumnSpec("qty_per_unit", "float", True, "Quantity of component per parent unit", min_val=0),
            ColumnSpec("unit_cost", "float", False, "Component unit cost", min_val=0),
        ],
    ),
    TableContract(
        table_name="dim_customer",
        required=False,
        description="B2B customer master",
        columns=[
            ColumnSpec("customer_code", "str", True, "Unique customer identifier"),
            ColumnSpec("customer_name", "str", True, "Customer display name"),
            ColumnSpec("industry", "str", False, "automotive / electronics / construction / other"),
            ColumnSpec("channel", "str", False, "direct / distributor / oem / export"),
            ColumnSpec("region", "str", False, "Geographic region"),
            ColumnSpec("credit_limit", "float", False, "Credit limit (VND)", min_val=0),
        ],
    ),
    TableContract(
        table_name="fact_production_run",
        required=False,
        description="Daily production run records per machine per product",
        columns=[
            ColumnSpec("run_id", "str", True, "Unique run identifier"),
            ColumnSpec("machine_code", "str", True, "FK to dim_machine.machine_code"),
            ColumnSpec("sku", "str", True, "FK to dim_product.sku"),
            ColumnSpec("run_date", "date", True, "ISO 8601 run date"),
            ColumnSpec("shift", "str", True, "day / night / overtime"),
            ColumnSpec("planned_qty", "float", True, "Planned output quantity", min_val=0),
            ColumnSpec("actual_qty", "float", True, "Actual good output quantity", min_val=0),
            ColumnSpec("defect_qty", "float", True, "Defective/scrap quantity", min_val=0),
            ColumnSpec("defect_reason", "str", False, "Free-text defect reason from shop floor (e.g. mon dao, loi be mat, sai phoi)"),
            ColumnSpec("downtime_minutes", "float", False, "Total unplanned downtime (min)", min_val=0),
            ColumnSpec("setup_minutes", "float", False, "Changeover/setup time (min)", min_val=0),
            ColumnSpec("run_time_minutes", "float", False, "Net production time (min)", min_val=0),
        ],
    ),
    TableContract(
        table_name="fact_downtime",
        required=False,
        description="Machine downtime events",
        columns=[
            ColumnSpec("downtime_id", "str", True, "Unique downtime event identifier"),
            ColumnSpec("machine_code", "str", True, "FK to dim_machine.machine_code"),
            ColumnSpec("incident_date", "date", True, "ISO 8601 date of downtime incident"),
            ColumnSpec("duration_minutes", "float", True, "Total downtime duration (min)", min_val=0),
            ColumnSpec("reason_code", "str", False, "mechanical / electrical / tooling / material / changeover / planned_pm"),  # optional: defaults to 'unknown' when absent
            ColumnSpec("reason_desc", "str", False, "Free-text description"),
            ColumnSpec("shift", "str", False, "day / night / overtime"),
        ],
    ),
    TableContract(
        table_name="fact_inventory_on_hand",
        required=False,
        description="Daily inventory snapshot per product",
        columns=[
            ColumnSpec("sku", "str", True, "FK to dim_product.sku"),
            ColumnSpec("snapshot_date", "date", True, "ISO 8601 snapshot date"),
            ColumnSpec("qty_on_hand", "float", True, "Finished goods on hand", min_val=0),
            ColumnSpec("qty_wip", "float", False, "Work-in-progress quantity", min_val=0),
            ColumnSpec("qty_reserved", "float", False, "Reserved for open orders", min_val=0),
            ColumnSpec("unit_cost", "float", False, "Cost per unit at snapshot", min_val=0),
        ],
    ),
    TableContract(
        table_name="fact_sales_order",
        required=False,
        description="Sales order lines",
        columns=[
            ColumnSpec("order_id", "str", True, "Order identifier"),
            ColumnSpec("sku", "str", True, "FK to dim_product.sku"),
            ColumnSpec("customer_code", "str", True, "FK to dim_customer.customer_code"),
            ColumnSpec("order_date", "date", True, "ISO 8601 order date"),
            ColumnSpec("promised_date", "date", False, "ISO 8601 promised ship date"),
            ColumnSpec("actual_ship_date", "date", False, "ISO 8601 actual ship date"),
            ColumnSpec("qty", "float", True, "Quantity ordered", min_val=0),
            ColumnSpec("unit_price", "float", True, "Unit selling price", min_val=0),
            ColumnSpec("discount_pct", "float", False, "Discount percentage 0-1", min_val=0, max_val=1),
            ColumnSpec("revenue", "float", False, "Net revenue after discount; imported directly or computed from qty * unit_price * (1 - discount_pct)", min_val=0),
            ColumnSpec("cogs", "float", False, "Cost of goods sold; imported directly or computed from qty * unit_cost", min_val=0),
            ColumnSpec("channel", "str", False, "direct / distributor / oem / export"),
            ColumnSpec("status", "str", False, "draft / confirmed / shipped / cancelled"),
        ],
    ),
    TableContract(
        table_name="fact_invoice",
        required=False,
        description="Sales invoices",
        columns=[
            ColumnSpec("invoice_id", "str", True, "Unique invoice identifier"),
            ColumnSpec("order_id", "str", True, "FK to fact_sales_order.order_id"),
            ColumnSpec("customer_code", "str", True, "FK to dim_customer.customer_code"),
            ColumnSpec("invoice_date", "date", True, "ISO 8601 invoice date"),
            ColumnSpec("due_date", "date", False, "ISO 8601 payment due date"),
            ColumnSpec("gross_amount", "float", True, "Pre-VAT amount", min_val=0),
            ColumnSpec("vat_amount", "float", True, "VAT amount", min_val=0),
            ColumnSpec("net_amount", "float", True, "Total including VAT", min_val=0),
            ColumnSpec("paid_amount", "float", False, "Amount received to date", min_val=0),
            ColumnSpec("status", "str", False, "open / partial / paid / overdue / cancelled"),
        ],
    ),
    TableContract(
        table_name="fact_ar_aging",
        required=False,
        description="Accounts receivable aging snapshot",
        columns=[
            ColumnSpec("customer_code", "str", True, "FK to dim_customer.customer_code"),
            ColumnSpec("invoice_id", "str", True, "FK to fact_invoice.invoice_id"),
            ColumnSpec("snapshot_date", "date", True, "ISO 8601 snapshot date"),
            ColumnSpec("days_outstanding", "int", True, "Days since invoice date", min_val=0),
            ColumnSpec("outstanding_amount", "float", True, "Unpaid amount at snapshot", min_val=0),
            ColumnSpec("bucket", "str", True, "current / 1-30 / 31-60 / 61-90 / 90+"),
        ],
    ),
)


# Alias expected by data_uploader._get_contract loader (generic fallback name).
IMPORT_CONTRACT = MECHANICAL_MANUFACTURING_IMPORT_CONTRACT


def validate_mechanical_manufacturing_schema(
    tables: list[str],
    columns_by_table: dict[str, list[str]],
) -> list[str]:
    """Return list of validation error messages (empty = valid)."""
    errors: list[str] = []
    for contract in MECHANICAL_MANUFACTURING_IMPORT_CONTRACT:
        if not contract.required:
            continue
        if contract.table_name not in tables:
            errors.append(f"Missing required table: {contract.table_name}")
            continue
        present = set(columns_by_table.get(contract.table_name, []))
        for col in contract.columns:
            if col.required and col.name not in present:
                errors.append(
                    f"{contract.table_name}.{col.name}: required column missing"
                )
    return errors
