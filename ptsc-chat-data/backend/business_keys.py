from __future__ import annotations

import functools
import re
from dataclasses import dataclass

from semantic import load_template_schema_ddl


@dataclass(frozen=True)
class BusinessKeySpec:
    columns: tuple[str, ...]
    db_enforced: bool = True


_CREATE_TABLE_RE = re.compile(
    r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\((.*?)\);",
    flags=re.IGNORECASE | re.DOTALL,
)
_UNIQUE_GROUP_RE = re.compile(r"\bUNIQUE\s*\(([^)]+)\)", flags=re.IGNORECASE)

_REGISTRY: dict[str, dict[str, BusinessKeySpec]] = {
    "mechanical_manufacturing": {
        "dim_machine": BusinessKeySpec(("machine_code",)),
        "dim_product": BusinessKeySpec(("sku",)),
        "dim_customer": BusinessKeySpec(("customer_code",)),
        "fact_production_run": BusinessKeySpec(("run_id",)),
        "fact_downtime": BusinessKeySpec(("downtime_id",)),
        "fact_inventory_on_hand": BusinessKeySpec(("product_id", "snapshot_date")),
        "fact_sales_order": BusinessKeySpec(("order_id", "product_id"), db_enforced=False),
        "fact_invoice": BusinessKeySpec(("invoice_id",)),
        "fact_ar_aging": BusinessKeySpec(("invoice_id", "snapshot_date")),
    },
}


def _normalize_columns(columns: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    return tuple(str(column or "").strip() for column in columns if str(column or "").strip())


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


def _schema_unique_constraints(template: str) -> dict[str, set[tuple[str, ...]]]:
    ddl = load_template_schema_ddl(template)
    out: dict[str, set[tuple[str, ...]]] = {}
    for table_name, body in _CREATE_TABLE_RE.findall(ddl):
        constraints: set[tuple[str, ...]] = set()
        for raw_line in body.splitlines():
            line = raw_line.strip().rstrip(",")
            if not line:
                continue
            lowered = line.lower()
            if lowered.startswith("--"):
                continue
            if not lowered.startswith(("primary key", "foreign key", "constraint", "unique")):
                column_match = re.match(r"([a-zA-Z_][a-zA-Z0-9_]*)\s+.+", line)
                if column_match and " unique" in f" {lowered} ":
                    constraints.add((column_match.group(1),))
                if column_match and " primary key" in f" {lowered} ":
                    constraints.add((column_match.group(1),))
            for match in _UNIQUE_GROUP_RE.finditer(line):
                columns = tuple(
                    part.strip().strip('"')
                    for part in match.group(1).split(",")
                    if part.strip()
                )
                if columns:
                    constraints.add(columns)
            if lowered.startswith("primary key"):
                pk_columns = tuple(
                    part.strip().strip('"')
                    for part in line.partition("(")[2].rstrip(")").split(",")
                    if part.strip()
                )
                if pk_columns:
                    constraints.add(pk_columns)
        out[table_name] = constraints
    return out


def _matches_unique_constraint(
    required_columns: tuple[str, ...],
    available_constraints: set[tuple[str, ...]],
) -> bool:
    required_set = set(required_columns)
    return any(len(item) == len(required_columns) and set(item) == required_set for item in available_constraints)


@functools.lru_cache(maxsize=8)
def business_key_registry(template: str) -> dict[str, BusinessKeySpec]:
    resolved_template = str(template or "").strip()
    registry = _REGISTRY.get(resolved_template)
    if registry is None:
        raise ValueError(f"Unsupported business key registry: {resolved_template or '<empty>'}")

    schema_columns = _schema_table_columns(resolved_template)
    unique_constraints = _schema_unique_constraints(resolved_template)

    validated: dict[str, BusinessKeySpec] = {}
    for table_name, spec in registry.items():
        table_columns = schema_columns.get(table_name)
        if not table_columns:
            raise ValueError(f"Unsupported business key table: {resolved_template}.{table_name}")
        missing = [column for column in spec.columns if column not in table_columns]
        if missing:
            raise ValueError(f"Unsupported business key columns: {resolved_template}.{table_name} missing {missing}")
        if spec.db_enforced and not _matches_unique_constraint(spec.columns, unique_constraints.get(table_name, set())):
            raise ValueError(
                f"Business key must be DB-enforced in schema.sql: {resolved_template}.{table_name}{spec.columns}"
            )
        validated[table_name] = BusinessKeySpec(columns=_normalize_columns(spec.columns), db_enforced=bool(spec.db_enforced))
    return validated


def append_fact_key_registry(template: str) -> dict[str, BusinessKeySpec]:
    return {
        table_name: spec
        for table_name, spec in business_key_registry(template).items()
        if table_name.startswith("fact_")
    }
