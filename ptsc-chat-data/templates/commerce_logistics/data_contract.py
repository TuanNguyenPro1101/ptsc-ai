"""Commerce & Logistics import data contract — T2.2.

Defines required columns per table and validation rules for Excel/CSV imports.
Standards: RFC 4180 (CSV), ISO 8601 (dates), GS1 (SKU ≤ 14 chars).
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

    # Compatibility shim for generate_excel_template.py which expects .name + .required_fields
    @property
    def name(self) -> str:
        return self.table_name

    @property
    def required_fields(self) -> list[str]:
        return [c.name for c in self.columns if c.required]


COMMERCE_LOGISTICS_IMPORT_CONTRACT: tuple[TableContract, ...] = (
    TableContract(
        table_name="dim_product",
        required=False,  # partial import: table presence optional; data-coverage guards query-time
        description="Product/SKU master catalog",
        columns=[
            ColumnSpec("sku", "str", True, "GS1 SKU/GTIN code, max 14 chars"),
            ColumnSpec("product_name", "str", True, "Product display name"),
            ColumnSpec("category", "str", True, "Product category"),
            ColumnSpec("brand", "str", False, "Brand name"),
            ColumnSpec("unit_cost", "float", True, "Cost per unit (VND or USD)", min_val=0),
            ColumnSpec("unit_price", "float", True, "Selling price per unit", min_val=0),
            ColumnSpec("unit_of_measure", "str", False, "Unit (kg, box, piece, etc.)"),
        ],
    ),
    TableContract(
        table_name="dim_customer",
        required=False,
        description="Customer master with segment and channel",
        columns=[
            ColumnSpec("customer_code", "str", True, "Unique customer identifier"),
            ColumnSpec("customer_name", "str", True, "Customer display name"),
            ColumnSpec("segment", "str", False, "B2C / B2B / wholesale / marketplace"),
            ColumnSpec("channel", "str", False, "online / offline / marketplace"),
            ColumnSpec("region", "str", False, "Geographic region"),
        ],
    ),
    TableContract(
        table_name="dim_warehouse",
        required=False,
        description="Warehouse / fulfillment center locations",
        columns=[
            ColumnSpec("warehouse_code", "str", True, "Unique warehouse code"),
            ColumnSpec("warehouse_name", "str", True, "Warehouse name"),
            ColumnSpec("location", "str", False, "Address or city"),
            ColumnSpec("region", "str", False, "Geographic region"),
            ColumnSpec("capacity_sqm", "float", False, "Storage capacity (sqm)", min_val=0),
        ],
    ),
    TableContract(
        table_name="fact_sales",
        description="Sales transactions — order line level",
        columns=[
            ColumnSpec("order_id", "str", True, "Order identifier"),
            ColumnSpec("order_date", "date", True, "Order date ISO 8601 YYYY-MM-DD"),
            ColumnSpec("qty", "float", True, "Quantity ordered", min_val=0),
            # FK dims are optional: partial import works without customer/product master
            ColumnSpec("sku", "str", False, "Product SKU (FK to dim_product — optional for partial import)"),
            ColumnSpec("customer_code", "str", False, "Customer code (FK to dim_customer — optional for partial import)"),
            # Pricing: provide either unit_price OR revenue; both are optional so messy
            # 'Thành tiền' files can commit without a per-unit price column.
            ColumnSpec("unit_price", "float", False, "Selling price per unit", min_val=0),
            ColumnSpec("revenue", "float", False, "Total line revenue (qty×unit_price×(1−discount))", min_val=0),
            ColumnSpec("cogs", "float", False, "Cost of goods sold for the line", min_val=0),
            ColumnSpec("discount_pct", "float", False, "Discount percent 0–1", min_val=0, max_val=1),
            ColumnSpec("channel", "str", False, "Sales channel"),
        ],
    ),
    TableContract(
        table_name="fact_inventory",
        required=False,
        description="Daily/weekly inventory snapshots per SKU per warehouse",
        columns=[
            ColumnSpec("sku", "str", True, "Product SKU"),
            ColumnSpec("warehouse_code", "str", True, "Warehouse code"),
            ColumnSpec("snapshot_date", "date", True, "Snapshot date YYYY-MM-DD"),
            ColumnSpec("qty_on_hand", "float", True, "Quantity on hand", min_val=0),
            ColumnSpec("qty_reserved", "float", False, "Reserved quantity", min_val=0),
            ColumnSpec("reorder_point", "float", False, "Reorder trigger quantity", min_val=0),
        ],
    ),
    TableContract(
        table_name="fact_shipment",
        required=False,
        description="Shipment records per order",
        columns=[
            ColumnSpec("shipment_id", "str", True, "Unique shipment identifier"),
            ColumnSpec("order_id", "str", True, "Order reference"),
            ColumnSpec("ship_date", "date", True, "Shipment dispatch date YYYY-MM-DD"),
            ColumnSpec("promised_date", "date", True, "Promised delivery date YYYY-MM-DD"),
            ColumnSpec("actual_date", "date", False, "Actual delivery date"),
            ColumnSpec("status", "str", True, "pending / in_transit / delivered / failed"),
            ColumnSpec("delivery_cost", "float", False, "Delivery cost", min_val=0),
            ColumnSpec("route_code", "str", False, "Route code FK"),
            ColumnSpec("driver_code", "str", False, "Driver code FK"),
        ],
    ),
)


# Alias expected by generate_excel_template.py loader
IMPORT_CONTRACT = COMMERCE_LOGISTICS_IMPORT_CONTRACT


def validate_commerce_logistics_schema(
    tables: list[str],
    columns_by_table: dict[str, list[str]],
) -> list[str]:
    """Return list of validation error messages (empty = valid)."""
    errors: list[str] = []
    for contract in COMMERCE_LOGISTICS_IMPORT_CONTRACT:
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
    # GS1 SKU length validated at data level during import
    return errors
