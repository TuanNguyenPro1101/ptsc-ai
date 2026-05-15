"""Real Estate & Services import data contract — T3.2.

Covers core tables common to all 4 sub-segments. Sub-segment specific tables
(fact_occupancy for hospitality, etc.) are optional.
Standards: IFRS 15 (revenue recognition), STR (hotel metrics).
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ColumnSpec:
    name: str
    dtype: str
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


REAL_ESTATE_SERVICES_IMPORT_CONTRACT: tuple[TableContract, ...] = (
    TableContract(
        table_name="dim_property",
        description="Property / project master (residential, hotel, F&B outlet, service office)",
        columns=[
            ColumnSpec("property_code", "str", True, "Unique property/outlet code"),
            ColumnSpec("property_name", "str", True, "Property display name"),
            ColumnSpec("property_type", "str", True, "residential / commercial / hotel / fnb / service"),
            ColumnSpec("location", "str", False, "Address"),
            ColumnSpec("city", "str", False, "City"),
            ColumnSpec("area_sqm", "float", False, "Total area in sqm", min_val=0),
            ColumnSpec("total_units", "int", False, "Number of units/rooms", min_val=0),
            ColumnSpec("launch_date", "date", False, "Launch / opening date YYYY-MM-DD"),
        ],
    ),
    TableContract(
        table_name="dim_unit",
        description="Individual unit/room within a property (RE dev + hospitality)",
        required=False,
        columns=[
            ColumnSpec("unit_code", "str", True, "Unique unit code"),
            ColumnSpec("property_code", "str", True, "Parent property code"),
            ColumnSpec("floor", "int", False, "Floor number"),
            ColumnSpec("unit_type", "str", False, "studio / 1br / 2br / suite / shophouse"),
            ColumnSpec("area_sqm", "float", False, "Unit area in sqm", min_val=0),
            ColumnSpec("list_price", "float", True, "Listed sale/rental price", min_val=0),
            ColumnSpec("status", "str", False, "available / booked / sold / reserved"),
        ],
    ),
    TableContract(
        table_name="dim_customer",
        description="Buyer / guest / client master",
        columns=[
            ColumnSpec("customer_code", "str", True, "Unique customer identifier"),
            ColumnSpec("customer_name", "str", True, "Customer display name"),
            ColumnSpec("segment", "str", False, "vip / retail / corporate / institutional"),
            ColumnSpec("source", "str", False, "referral / digital / agent / walk-in"),
        ],
    ),
    TableContract(
        table_name="dim_agent",
        description="Sales agents / brokers",
        required=False,
        columns=[
            ColumnSpec("agent_code", "str", True, "Unique agent code"),
            ColumnSpec("agent_name", "str", True, "Agent display name"),
            ColumnSpec("team", "str", False, "Sales team name"),
            ColumnSpec("commission_tier", "str", False, "bronze / silver / gold / platinum"),
        ],
    ),
    TableContract(
        table_name="fact_sales",
        description="RE sales contracts — one row per unit sold",
        columns=[
            ColumnSpec("sale_id", "str", True, "Unique sale/contract ID"),
            ColumnSpec("unit_code", "str", True, "Unit code FK"),
            ColumnSpec("customer_code", "str", True, "Customer code FK"),
            ColumnSpec("contract_date", "date", True, "Contract signing date YYYY-MM-DD"),
            ColumnSpec("sale_price", "float", True, "Actual sale price", min_val=0),
            ColumnSpec("list_price", "float", False, "List price for comparison", min_val=0),
            ColumnSpec("agent_code", "str", False, "Agent code FK"),
            ColumnSpec("completion_pct", "float", False, "Construction completion % for IFRS 15", min_val=0, max_val=1),
        ],
    ),
    TableContract(
        table_name="fact_occupancy",
        description="Daily hotel occupancy stats (hospitality sub-segment)",
        required=False,
        columns=[
            ColumnSpec("property_code", "str", True, "Property code FK"),
            ColumnSpec("date", "date", True, "Date YYYY-MM-DD"),
            ColumnSpec("available_rooms", "int", True, "Rooms available", min_val=0),
            ColumnSpec("occupied_rooms", "int", True, "Rooms occupied", min_val=0),
            ColumnSpec("adr", "float", True, "Average Daily Rate", min_val=0),
            ColumnSpec("room_revenue", "float", True, "Total room revenue", min_val=0),
            ColumnSpec("channel", "str", False, "Booking channel"),
        ],
    ),
    TableContract(
        table_name="fact_revenue",
        description="Service / F&B / rental revenue (multi-segment)",
        required=False,
        columns=[
            ColumnSpec("property_code", "str", True, "Property/outlet code FK"),
            ColumnSpec("customer_code", "str", False, "Customer code FK"),
            ColumnSpec("period_date", "date", True, "Revenue date YYYY-MM-DD"),
            ColumnSpec("amount", "float", True, "Revenue amount", min_val=0),
            ColumnSpec("revenue_type", "str", False, "service / rental / management_fee"),
            ColumnSpec("cogs", "float", False, "Cost of goods/services", min_val=0),
            ColumnSpec("is_same_store", "int", False, "1 if store open ≥12 months (SSS Growth calc)"),
        ],
    ),
)

# Alias expected by generate_excel_template.py loader
IMPORT_CONTRACT = REAL_ESTATE_SERVICES_IMPORT_CONTRACT


def validate_real_estate_services_schema(
    tables: list[str],
    columns_by_table: dict[str, list[str]],
) -> list[str]:
    errors: list[str] = []
    for contract in REAL_ESTATE_SERVICES_IMPORT_CONTRACT:
        if not contract.required:
            continue
        if contract.table_name not in tables:
            errors.append(f"Missing required table: {contract.table_name}")
            continue
        present = set(columns_by_table.get(contract.table_name, []))
        for col in contract.columns:
            if col.required and col.name not in present:
                errors.append(f"{contract.table_name}.{col.name}: required column missing")
    return errors
