from __future__ import annotations

import csv
import json
import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fna_data_contract import FNA_EXCEL_IMPORT_CONTRACT, validate_fna_excel_schema
from observability import utcnow, utcnow_iso
from semantic import SCHEMA_DDL


SUPPORTED_IMPORT_TABLES = tuple(table.name for table in FNA_EXCEL_IMPORT_CONTRACT)
RUNTIME_IMPORT_TABLES = (
    "dim_business_unit",
    "dim_customer",
    "dim_project",
    "dim_contract",
    "fact_project_finance",
    "fact_contract_billing",
    "fact_ar_aging",
)
DELETE_ORDER = (
    "fact_ar_aging",
    "fact_contract_billing",
    "fact_project_finance",
    "dim_contract",
    "dim_project",
    "dim_customer",
    "dim_business_unit",
)


@dataclass(frozen=True)
class ImportResult:
    db_path: str
    source_path: str
    batch_id: str
    tables: dict[str, int]
    warnings: list[str]


def _normalize_column(value: Any) -> str:
    return str(value or "").strip().lower().replace(" ", "_")


def _normalize_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        _normalize_column(key): value
        for key, value in row.items()
        if _normalize_column(key)
    }


def _read_csv(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return [_normalize_row(row) for row in csv.DictReader(handle)]


def _read_xlsx(path: Path) -> dict[str, list[dict[str, Any]]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise RuntimeError("Excel import requires openpyxl. Install backend requirements first.") from exc

    workbook = load_workbook(path, read_only=True, data_only=True)
    tables: dict[str, list[dict[str, Any]]] = {}
    try:
        for sheet_name in workbook.sheetnames:
            table_name = _normalize_column(sheet_name)
            if table_name not in SUPPORTED_IMPORT_TABLES:
                continue
            sheet = workbook[sheet_name]
            rows = sheet.iter_rows(values_only=True)
            headers = [_normalize_column(cell) for cell in next(rows, [])]
            if not any(headers):
                tables[table_name] = []
                continue
            records: list[dict[str, Any]] = []
            for values in rows:
                raw = {
                    headers[index]: value
                    for index, value in enumerate(values)
                    if index < len(headers) and headers[index]
                }
                if any(value not in {None, ""} for value in raw.values()):
                    records.append(_normalize_row(raw))
            tables[table_name] = records
    finally:
        workbook.close()
    return tables


def read_import_source(source_path: str | Path) -> dict[str, list[dict[str, Any]]]:
    path = Path(source_path)
    if path.is_dir():
        tables: dict[str, list[dict[str, Any]]] = {}
        for table_name in SUPPORTED_IMPORT_TABLES:
            csv_path = path / f"{table_name}.csv"
            if csv_path.exists():
                tables[table_name] = _read_csv(csv_path)
        return tables

    suffix = path.suffix.lower()
    if suffix == ".csv":
        table_name = _normalize_column(path.stem)
        if table_name not in SUPPORTED_IMPORT_TABLES:
            raise ValueError(f"CSV filename must be one of: {', '.join(SUPPORTED_IMPORT_TABLES)}")
        return {table_name: _read_csv(path)}
    if suffix in {".xlsx", ".xlsm"}:
        return _read_xlsx(path)
    raise ValueError("Import source must be a .xlsx/.xlsm file, a table .csv file, or a directory of table CSV files.")


def _source_schema(tables: dict[str, list[dict[str, Any]]]) -> dict[str, list[str]]:
    schema: dict[str, list[str]] = {}
    for table_name, rows in tables.items():
        columns: set[str] = set()
        for row in rows:
            columns.update(row.keys())
        schema[table_name] = sorted(columns)
    return schema


def _require(row: dict[str, Any], column: str, table_name: str) -> Any:
    value = row.get(column)
    if value in {None, ""}:
        raise ValueError(f"Missing required value {table_name}.{column}")
    return value


def _text(row: dict[str, Any], column: str, default: str = "") -> str:
    value = row.get(column)
    if value in {None, ""}:
        return default
    return str(value).strip()


def _number(row: dict[str, Any], column: str, default: float = 0.0) -> float:
    value = row.get(column)
    if value in {None, ""}:
        return default
    if isinstance(value, (int, float)):
        return float(value)
    return float(str(value).replace(",", "").strip())


def _date(row: dict[str, Any], column: str, default: str = "2024-01-01") -> str:
    value = row.get(column)
    if value in {None, ""}:
        return default
    if hasattr(value, "date") and not isinstance(value, str):
        return value.date().isoformat()
    return str(value).strip()


def _ensure_import_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_DDL)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fact_ar_aging (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id TEXT,
            project_id TEXT,
            as_of_date DATE NOT NULL,
            bucket TEXT NOT NULL,
            amount REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fna_import_batches (
            batch_id TEXT PRIMARY KEY,
            source_path TEXT NOT NULL,
            tables_loaded TEXT NOT NULL,
            warnings TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL
        )
        """
    )


def _clear_runtime_tables(conn: sqlite3.Connection) -> None:
    for table_name in DELETE_ORDER:
        conn.execute(f"DELETE FROM {table_name}")


def _insert_rows(conn: sqlite3.Connection, table_name: str, rows: list[dict[str, Any]]) -> int:
    if table_name == "dim_business_unit":
        for row in rows:
            conn.execute(
                """
                INSERT OR REPLACE INTO dim_business_unit (
                    business_unit_id, unit_code, unit_name, operation_zone, manager_name, established_date
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    str(_require(row, "business_unit_id", table_name)),
                    _text(row, "unit_code", str(_require(row, "business_unit_id", table_name))),
                    str(_require(row, "unit_name", table_name)),
                    _text(row, "operation_zone", "Unknown"),
                    _text(row, "manager_name"),
                    _date(row, "established_date", "2024-01-01"),
                ),
            )
        return len(rows)

    if table_name == "dim_customer":
        for row in rows:
            conn.execute(
                """
                INSERT OR REPLACE INTO dim_customer (
                    customer_id, customer_name, customer_type, industry_segment, country, risk_tier
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    str(_require(row, "customer_id", table_name)),
                    str(_require(row, "customer_name", table_name)),
                    _text(row, "customer_type", "Unknown"),
                    _text(row, "industry_segment"),
                    _text(row, "country"),
                    _text(row, "risk_tier"),
                ),
            )
        return len(rows)

    if table_name == "dim_project":
        for row in rows:
            conn.execute(
                """
                INSERT OR REPLACE INTO dim_project (
                    project_id, project_name, business_unit_id, project_type, start_date, end_date, planned_progress
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(_require(row, "project_id", table_name)),
                    str(_require(row, "project_name", table_name)),
                    str(_require(row, "business_unit_id", table_name)),
                    _text(row, "project_type"),
                    _date(row, "start_date", "2024-01-01"),
                    _date(row, "end_date", ""),
                    _number(row, "planned_progress", 0.0),
                ),
            )
        return len(rows)

    if table_name == "dim_contract":
        for row in rows:
            conn.execute(
                """
                INSERT OR REPLACE INTO dim_contract (
                    contract_id, contract_name, project_id, customer_id, contract_type,
                    contract_value, signed_date, status, contract_currency
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(_require(row, "contract_id", table_name)),
                    str(_require(row, "contract_name", table_name)),
                    str(_require(row, "project_id", table_name)),
                    str(_require(row, "customer_id", table_name)),
                    _text(row, "contract_type"),
                    _number(row, "contract_value", 0.0),
                    _date(row, "signed_date", "2024-01-01"),
                    _text(row, "status", "Active"),
                    _text(row, "contract_currency", "VND"),
                ),
            )
        return len(rows)

    if table_name == "fact_project_finance":
        for row in rows:
            conn.execute(
                """
                INSERT INTO fact_project_finance (project_id, date, revenue, cost, actual_progress)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    str(_require(row, "project_id", table_name)),
                    _date(row, "date"),
                    _number(row, "revenue", 0.0),
                    _number(row, "cost", 0.0),
                    _number(row, "actual_progress", 0.0),
                ),
            )
        return len(rows)

    if table_name == "fact_contract_billing":
        for row in rows:
            conn.execute(
                """
                INSERT INTO fact_contract_billing (
                    contract_id, billing_date, billed_value, invoice_number, billing_currency, exchange_rate_on_date
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    str(_require(row, "contract_id", table_name)),
                    _date(row, "billing_date"),
                    _number(row, "billed_value", 0.0),
                    _text(row, "invoice_number"),
                    _text(row, "billing_currency", "VND"),
                    _number(row, "exchange_rate_on_date", 1.0),
                ),
            )
        return len(rows)

    if table_name == "fact_ar_aging":
        for row in rows:
            conn.execute(
                """
                INSERT INTO fact_ar_aging (customer_id, project_id, as_of_date, bucket, amount)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    str(_require(row, "customer_id", table_name)),
                    str(_require(row, "project_id", table_name)),
                    _date(row, "as_of_date"),
                    str(_require(row, "bucket", table_name)),
                    _number(row, "amount", 0.0),
                ),
            )
        return len(rows)

    return 0


def import_fna_excel(
    source_path: str | Path,
    db_path: str | Path,
    *,
    replace: bool = True,
    backup: bool = True,
) -> ImportResult:
    source = Path(source_path)
    destination = Path(db_path)
    tables = read_import_source(source)
    schema_errors = validate_fna_excel_schema(_source_schema(tables))
    if schema_errors:
        raise ValueError("Invalid F&A Excel import schema: " + "; ".join(schema_errors))

    destination.parent.mkdir(parents=True, exist_ok=True)
    if backup and destination.exists():
        backup_path = destination.with_suffix(destination.suffix + f".bak-{utcnow().strftime('%Y%m%d%H%M%S')}")
        shutil.copy2(destination, backup_path)

    batch_id = utcnow().strftime("fna-%Y%m%d%H%M%S")
    loaded: dict[str, int] = {}
    warnings: list[str] = []
    conn = sqlite3.connect(destination)
    try:
        _ensure_import_tables(conn)
        if replace:
            _clear_runtime_tables(conn)

        for table_name in RUNTIME_IMPORT_TABLES:
            count = _insert_rows(conn, table_name, tables.get(table_name, []))
            if count:
                loaded[table_name] = count

        if not tables.get("fact_ar_aging"):
            warnings.append("fact_ar_aging imported as empty table; AR aging questions should stay out of pilot scope.")

        conn.execute(
            """
            INSERT OR REPLACE INTO fna_import_batches (batch_id, source_path, tables_loaded, warnings, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                batch_id,
                str(source),
                json.dumps(loaded, ensure_ascii=False, sort_keys=True),
                json.dumps(warnings, ensure_ascii=False),
                utcnow_iso(),
            ),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return ImportResult(
        db_path=str(destination),
        source_path=str(source),
        batch_id=batch_id,
        tables=loaded,
        warnings=warnings,
    )
