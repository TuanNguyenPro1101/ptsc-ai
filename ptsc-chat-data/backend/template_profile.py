from __future__ import annotations

import functools
import re
from dataclasses import dataclass

from metric_registry import load_template_metric_records
from planner_intent import LEGACY_KPI_TEMPLATE_MAP, TEMPLATE_KPI_KEYWORDS
from semantic import load_template_schema_ddl


@dataclass(frozen=True)
class TemplateProfile:
    template: str
    dimensions: tuple[str, ...]
    metric_to_table: dict[str, tuple[str, str, str]]
    fact_tables: tuple[str, ...]
    kpi_keywords: tuple[tuple[str, str], ...]
    default_grain: str


_CREATE_TABLE_RE = re.compile(
    r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\((.*?)\);",
    flags=re.IGNORECASE | re.DOTALL,
)

_DIMENSIONS: dict[str, tuple[str, ...]] = {
    "heavy_industry": (
        "business_unit",
        "customer",
        "service_type",
        "employee",
        "vendor",
        "asset",
        "project",
        "contract",
        "work_package",
        "period",
    ),
    "commerce_logistics": (
        "product",
        "warehouse",
        "customer",
        "route",
        "driver",
        "channel",
        "period",
    ),
    "real_estate_services": (
        "property",
        "unit",
        "customer",
        "agent",
        "service_line",
        "channel",
        "period",
    ),
    "mechanical_manufacturing": (
        "machine",
        "product",
        "customer",
        "channel",
        "shift",
        "period",
    ),
}

_DEFAULT_GRAIN = {
    "heavy_industry": "month",
    "commerce_logistics": "day",
    "real_estate_services": "month",
    "mechanical_manufacturing": "day",
}

_CANONICAL_METRICS: dict[str, dict[str, tuple[str, str, str]]] = {
    "heavy_industry": {
        "revenue": ("fact_project_finance", "revenue", "date"),
        "cost": ("fact_project_finance", "cost", "date"),
        "project_progress": ("fact_project_finance", "actual_progress", "date"),
        "billing_gap": ("fact_contract_billing", "billed_value", "billing_date"),
        "contract_progress": ("fact_contract_billing", "billed_value", "billing_date"),
        "earned_value": ("fact_work_progress", "earned_value", "period_month"),
        "spi": ("fact_work_progress", "earned_value", "period_month"),
        "procurement_value": ("fact_purchase_order", "po_value", "po_date"),
        "total_man_days": ("fact_manpower", "man_days", "period_month"),
        "asset_utilization_rate": ("fact_asset_utilization", "utilization_hours", "period_month"),
        "asset_downtime_hours": ("fact_asset_utilization", "downtime_hours", "period_month"),
    },
    "commerce_logistics": {
        "revenue_net": ("fact_sales", "revenue", "order_date"),
        "revenue_by_channel": ("fact_sales", "revenue", "order_date"),
        "gross_margin_pct": ("fact_sales", "revenue", "order_date"),
        "gross_profit": ("fact_sales", "revenue", "order_date"),
        "inventory_turnover": ("fact_inventory", "qty_available", "snapshot_date"),
        "dio": ("fact_inventory", "qty_on_hand", "snapshot_date"),
        "stockout_rate": ("fact_inventory", "qty_available", "snapshot_date"),
        "aov": ("fact_sales", "revenue", "order_date"),
        "delivery_cost_total": ("fact_shipment", "delivery_cost", "ship_date"),
        "cost_per_delivery": ("fact_shipment", "delivery_cost", "ship_date"),
        "on_time_delivery_rate": ("fact_delivery", "is_on_time", "delivered_at"),
        "return_rate": ("fact_sales", "is_returned", "order_date"),
    },
    "real_estate_services": {
        "recognized_revenue_pct_completion": ("fact_sales", "recognized_revenue", "contract_date"),
        "bookings": ("fact_booking", "booking_amount", "booking_date"),
        "occupancy_rate": ("fact_occupancy", "occupied_rooms", "date"),
        "revpar": ("fact_occupancy", "room_revenue", "date"),
        "adr": ("fact_occupancy", "adr", "date"),
        "commission_amount": ("fact_commission", "commission_amount", "payout_date"),
        "cogs_pct_fnb": ("fact_revenue", "cogs", "period_date"),
        "same_store_sales_growth": ("fact_revenue", "amount", "period_date"),
        "arpu_hotel": ("fact_occupancy", "room_revenue", "date"),
        "asp": ("fact_sales", "sale_price", "contract_date"),
    },
    "mechanical_manufacturing": {
        "sales_revenue": ("fact_sales_order", "revenue", "order_date"),
        "gross_margin_by_sku": ("fact_sales_order", "revenue", "order_date"),
        "sales_by_channel": ("fact_sales_order", "revenue", "order_date"),
        "otd_pct": ("fact_sales_order", "revenue", "order_date"),
        "late_order_rate": ("fact_sales_order", "revenue", "order_date"),
        "order_lead_time_days": ("fact_sales_order", "revenue", "order_date"),
        "production_yield": ("fact_production_run", "actual_qty", "run_date"),
        "oee": ("fact_production_run", "actual_qty", "run_date"),
        "defect_rate": ("fact_production_run", "defect_qty", "run_date"),
        "defect_by_reason": ("fact_production_run", "defect_qty", "run_date"),
        "production_lead_time_days": ("fact_production_run", "run_time_minutes", "run_date"),
        "mtbf_hours": ("fact_downtime", "duration_minutes", "incident_date"),
        "mttr_hours": ("fact_downtime", "duration_minutes", "incident_date"),
        "downtime_hours_by_reason": ("fact_downtime", "duration_minutes", "incident_date"),
        "inventory_on_hand_days": ("fact_inventory_on_hand", "qty_on_hand", "snapshot_date"),
        "wip_value": ("fact_inventory_on_hand", "qty_wip", "snapshot_date"),
        "ar_days_outstanding": ("fact_ar_aging", "outstanding_amount", "snapshot_date"),
    },
}

_EXPLICIT_ALIASES: dict[str, dict[str, str]] = {
    "heavy_industry": {
        "doanh_thu": "revenue",
        "project_value": "revenue",
    },
    "commerce_logistics": {
        "revenue": "revenue_net",
        "doanh_thu": "revenue_net",
        "sales": "revenue_net",
        "margin": "gross_margin_pct",
        "profit": "gross_profit",
        "cost": "cost_per_delivery",
    },
    "real_estate_services": {
        "revenue": "recognized_revenue_pct_completion",
        "doanh_thu": "recognized_revenue_pct_completion",
        "booking_amount": "bookings",
        "margin": "cogs_pct_fnb",
    },
    "mechanical_manufacturing": {
        "revenue": "sales_revenue",
        "doanh_thu": "sales_revenue",
        "sales_by_customer": "sales_revenue",
        "profit": "gross_margin_by_sku",
        "margin": "gross_margin_by_sku",
        "cost": "gross_margin_by_sku",
        "production": "production_yield",
        "san_luong": "production_yield",
        "inventory": "inventory_on_hand_days",
    },
}


def _normalize_metric_name(metric: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(metric or "").strip().lower()).strip("_")


def _schema_table_columns(template: str) -> dict[str, set[str]]:
    ddl = load_template_schema_ddl(template)
    tables: dict[str, set[str]] = {}
    for table_name, body in _CREATE_TABLE_RE.findall(ddl):
        columns: set[str] = set()
        for raw_line in body.splitlines():
            line = raw_line.strip().rstrip(",")
            if not line:
                continue
            lowered = line.lower()
            if lowered.startswith(("primary key", "foreign key", "constraint", "unique", "check", "--")):
                continue
            match = re.match(r"([a-zA-Z_][a-zA-Z0-9_]*)\s+", line)
            if match:
                columns.add(match.group(1))
        tables[table_name] = columns
    return tables


def _metric_record_index(template: str) -> dict[str, dict[str, object]]:
    return {
        str(record.get("name") or "").strip(): record
        for record in load_template_metric_records(template)
        if str(record.get("name") or "").strip()
    }


def _validated_metric_specs(template: str) -> dict[str, tuple[str, str, str]]:
    tables = _schema_table_columns(template)
    records = _metric_record_index(template)
    validated: dict[str, tuple[str, str, str]] = {}

    for metric_name, spec in _CANONICAL_METRICS[template].items():
        table_name, value_col, date_col = spec
        table_columns = tables.get(table_name)
        if not table_columns:
            raise ValueError(f"Unsupported template profile table: {template}.{table_name}")
        missing_columns = [column for column in (value_col, date_col) if column not in table_columns]
        if missing_columns:
            raise ValueError(
                f"Unsupported template profile columns: {template}.{table_name} missing {missing_columns}"
            )
        record = records.get(metric_name)
        source_tables = {str(item).strip() for item in (record or {}).get("source_tables", []) if str(item).strip()}
        if source_tables and table_name not in source_tables:
            raise ValueError(
                f"Metric {metric_name} maps to {table_name}, outside metrics.yml source_tables={sorted(source_tables)}"
            )
        validated[metric_name] = spec
    return validated


@functools.lru_cache(maxsize=8)
def profile_for(template: str) -> TemplateProfile:
    resolved_template = str(template or "").strip()
    if resolved_template not in _CANONICAL_METRICS:
        raise ValueError(f"Unsupported template profile: {resolved_template or '<empty>'}")

    canonical_specs = _validated_metric_specs(resolved_template)
    metric_to_table: dict[str, tuple[str, str, str]] = {
        _normalize_metric_name(name): spec for name, spec in canonical_specs.items()
    }

    for legacy_name, canonical_name in LEGACY_KPI_TEMPLATE_MAP.get(resolved_template, {}).items():
        spec = canonical_specs.get(canonical_name)
        if spec:
            metric_to_table[_normalize_metric_name(legacy_name)] = spec

    for alias_name, canonical_name in _EXPLICIT_ALIASES.get(resolved_template, {}).items():
        spec = canonical_specs.get(canonical_name)
        if spec:
            metric_to_table[_normalize_metric_name(alias_name)] = spec

    for metric_name, record in _metric_record_index(resolved_template).items():
        spec = canonical_specs.get(metric_name)
        if not spec:
            continue
        for alias in (record.get("aliases") or []):
            normalized_alias = _normalize_metric_name(str(alias or ""))
            if normalized_alias:
                metric_to_table.setdefault(normalized_alias, spec)

    fact_tables = tuple(
        table_name
        for table_name in _schema_table_columns(resolved_template)
        if table_name.startswith("fact_")
    )
    kpi_keywords = tuple(
        (metric_name, pattern.pattern)
        for metric_name, pattern in TEMPLATE_KPI_KEYWORDS.get(resolved_template, [])
    )
    return TemplateProfile(
        template=resolved_template,
        dimensions=_DIMENSIONS[resolved_template],
        metric_to_table=metric_to_table,
        fact_tables=fact_tables,
        kpi_keywords=kpi_keywords,
        default_grain=_DEFAULT_GRAIN[resolved_template],
    )
