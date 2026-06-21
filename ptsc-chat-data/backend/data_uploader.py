"""Generic Excel/CSV uploader — template-parameterized replacement for fna_excel_importer.py.

Public API:
    import_excel(source_path, db_path, *, template="heavy_industry", replace=True, backup=True)
    read_import_source(source_path, template="heavy_industry")

Backward compatibility shim (used by existing callers of fna_excel_importer):
    import_fna_excel(...) → delegates to import_excel(template="heavy_industry")
"""
from __future__ import annotations

import csv
import json
import shutil
import sqlite3
from dataclasses import dataclass
import re
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

from import_reader import read_import_source_details
from import_specs import EXAMPLE_ROW_SENTINEL
from observability import utcnow, utcnow_iso
from semantic import load_template_schema_ddl

_TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"


def _get_contract(template: str):
    """Load the data contract for the given template name."""
    import importlib.util
    import sys

    contract_path = _TEMPLATES_DIR / template / "data_contract.py"
    if not contract_path.exists():
        # Fallback to FNA contract so existing behaviour is preserved.
        from fna_data_contract import FNA_EXCEL_IMPORT_CONTRACT
        return FNA_EXCEL_IMPORT_CONTRACT

    spec = importlib.util.spec_from_file_location(f"template_{template}_contract", contract_path)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules[f"template_{template}_contract"] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]

    # Try the canonical attribute name first, then generic fallback.
    for attr in ("HEAVY_INDUSTRY_IMPORT_CONTRACT", "IMPORT_CONTRACT", "FNA_EXCEL_IMPORT_CONTRACT"):
        if hasattr(module, attr):
            return getattr(module, attr)

    from fna_data_contract import FNA_EXCEL_IMPORT_CONTRACT
    return FNA_EXCEL_IMPORT_CONTRACT


def _get_validator(template: str):
    import importlib.util
    import sys

    contract_path = _TEMPLATES_DIR / template / "data_contract.py"
    if contract_path.exists():
        spec = importlib.util.spec_from_file_location(f"template_{template}_validator", contract_path)
        module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
        sys.modules[f"template_{template}_validator"] = module
        spec.loader.exec_module(module)  # type: ignore[union-attr]
        fn_name = f"validate_{template}_schema"
        if hasattr(module, fn_name):
            return getattr(module, fn_name)
    from fna_data_contract import validate_fna_excel_schema
    return validate_fna_excel_schema


@dataclass(frozen=True)
class ImportResult:
    db_path: str
    source_path: str
    batch_id: str
    tables: dict[str, int]
    warnings: list[str]
    template: str = "heavy_industry"
    dropped_rows: list[dict] = None  # type: ignore[assignment]
    dropped_total: int = 0

    def __post_init__(self):
        # Allow mutable default; dataclass frozen so use object.__setattr__
        if self.dropped_rows is None:
            object.__setattr__(self, "dropped_rows", [])


class ImportDependencyConflict(RuntimeError):
    """A partial Postgres replace would orphan rows in a non-imported table."""

    code = "import_fk_dependency_conflict"

    def __init__(self, *, parent_table: str, child_table: str, constraint_name: str) -> None:
        self.parent_table = parent_table
        self.child_table = child_table
        self.constraint_name = constraint_name
        super().__init__(
            f"Cannot replace {parent_table}: {child_table} still references it "
            f"through {constraint_name} and is not included in the import."
        )

    def detail(self, *, template_slug: str) -> dict[str, str]:
        return {
            "code": self.code,
            "message": (
                f"Không thể thay thế `{self.parent_table}` vì `{self.child_table}` đang "
                f"tham chiếu dữ liệu và không có trong file import. Hãy import kèm "
                f"`{self.child_table}`, hoặc xoá dữ liệu liên quan trước."
            ),
            "template_slug": template_slug,
            "parent_table": self.parent_table,
            "child_table": self.child_table,
            "constraint_name": self.constraint_name,
        }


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


def _read_xlsx(path: Path, supported_tables: tuple[str, ...]) -> dict[str, list[dict[str, Any]]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise RuntimeError("Excel import requires openpyxl. Install backend requirements first.") from exc

    workbook = load_workbook(path, read_only=True, data_only=True)
    tables: dict[str, list[dict[str, Any]]] = {}
    try:
        for sheet_name in workbook.sheetnames:
            table_name = _normalize_column(sheet_name)
            if table_name not in supported_tables:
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


def read_import_source(
    source_path: str | Path,
    template: str = "heavy_industry",
) -> dict[str, list[dict[str, Any]]]:
    return read_import_source_details(source_path, template=template).tables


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


_NUMERIC_PLACEHOLDERS = {
    "(optional)", "(tùy chọn)", "(tuy chon)",
    "(required)", "(bắt buộc)", "(bat buoc)",
    "(example)", "(ví dụ)", "(vi du)",
    "n/a", "na", "tbd", "tba", "--", "-", "?",
    "__vd__001", "__vd__002",
}

_MECHANICAL_REASON_CODE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("planned_pm", ("bao tri", "bao duong", "planned pm", "preventive", "pm", "dinh ky")),
    ("changeover", ("doi khuon", "setup", "set up", "changeover", "canh chinh", "offset")),
    ("electrical", ("mat dien", "dien", "cb", "cam bien", "sensor", "bien tan")),
    ("tooling", ("mon dao", "gay dao", "dao", "tool", "insert", "jig", "fixture")),
    ("material", ("ket phoi", "phoi", "thieu vat tu", "vat tu", "nguyen lieu", "loi lieu")),
    ("mechanical", ("hong co", "ket co", "gay truc", "gay", "co khi", "bearing", "bac dan", "vong bi")),
)

_MECHANICAL_DEFECT_REASON_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("tooling", ("mon dao", "gay dao", "dao", "tool", "insert", "jig", "fixture")),
    ("material", ("phoi", "vat lieu", "nguyen lieu", "thieu lieu", "rong xop", "lech mau")),
    ("machine_setup", ("doi khuon", "setup", "set up", "offset", "chuong trinh", "canh chinh")),
    ("operator", ("thao tac", "lap sai", "gan sai", "van hanh", "operator")),
    ("dimension", ("kich thuoc", "dung sai", "tolerance", "meo", "ovality", "oval")),
    ("surface_finish", ("be mat", "xuoc", "ba via", "surface", "rough", "tray xuoc")),
    ("measurement", ("do luong", "calip", "caliper", "gauge", "inspection", "qc")),
    ("machine", ("rung", "vibration", "ket", "sai hanh trinh", "sensor")),
)


def _normalize_classifier_text(value: Any) -> str:
    text = str(value or "").strip().lower()
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("đ", "d")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _classify_keyword_reason(raw_text: Any, keyword_map: tuple[tuple[str, tuple[str, ...]], ...]) -> str:
    normalized = _normalize_classifier_text(raw_text)
    if not normalized:
        return ""
    for canonical, keywords in keyword_map:
        if any(keyword in normalized for keyword in keywords):
            return canonical
    return ""


def _resolve_mechanical_reason_code(raw_code: Any, raw_desc: Any) -> tuple[str, str]:
    code = _text({"value": raw_code}, "value")
    desc = _text({"value": raw_desc}, "value")
    canonical_code = code.strip().lower()
    allowed = {"mechanical", "electrical", "tooling", "material", "changeover", "planned_pm", "unknown"}
    if canonical_code in allowed:
        return canonical_code, desc
    combined = " ".join(part for part in (code, desc) if part).strip()
    classified = _classify_keyword_reason(combined, _MECHANICAL_REASON_CODE_KEYWORDS)
    preserved_desc = desc or code
    return (classified or "unknown"), preserved_desc


def _resolve_mechanical_defect_reason(raw_reason: Any) -> str | None:
    text = _text({"value": raw_reason}, "value")
    if not text:
        return None
    normalized = text.strip().lower()
    allowed = {
        "tooling",
        "material",
        "machine_setup",
        "operator",
        "dimension",
        "surface_finish",
        "measurement",
        "machine",
        "unknown",
    }
    if normalized in allowed:
        return normalized
    classified = _classify_keyword_reason(text, _MECHANICAL_DEFECT_REASON_KEYWORDS)
    return classified or "unknown"


def _number(row: dict[str, Any], column: str, default: float = 0.0) -> float:
    value = row.get(column)
    if value in {None, ""}:
        return default
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    # Excel templates ship with placeholder rows users are expected to delete.
    # Treat known placeholder strings as missing (return default) rather than
    # crashing the whole import with "could not convert string to float".
    if text.lower() in _NUMERIC_PLACEHOLDERS:
        return default
    if text.upper().startswith(EXAMPLE_ROW_SENTINEL):
        return default
    try:
        return float(text.replace(",", ""))
    except (ValueError, TypeError):
        # M1: non-numeric value in a measurement column. This should have been caught at
        # preview time (excel_schema_import M1 guard) and the table skipped. If we reach
        # here it means the guard was bypassed (e.g. direct commit without preview) — log
        # a warning and return default so the row doesn't crash the entire import batch.
        import logging as _logging
        _logging.getLogger(__name__).warning(
            "_number: non-numeric value '%.30s' in measurement column — using default %.1f. "
            "This may indicate a mapping error that the preview guard should have caught.",
            text, default,
        )
        return default


def _date(row: dict[str, Any], column: str, default: str = "2024-01-01") -> str:
    value = row.get(column)
    if value in {None, ""}:
        return default
    if hasattr(value, "date") and not isinstance(value, str):
        return value.date().isoformat()
    text = str(value).strip()
    if text.lower() in _NUMERIC_PLACEHOLDERS:
        return default
    if text.upper().startswith(EXAMPLE_ROW_SENTINEL):
        return default
    return text


_DELETE_ORDER = (
    "fact_ar_aging",
    "fact_contract_billing",
    "fact_project_finance",
    "dim_contract",
    "dim_project",
    "dim_customer",
    "dim_business_unit",
)

_RUNTIME_IMPORT_TABLES = (
    "dim_business_unit",
    "dim_customer",
    "dim_project",
    "dim_contract",
    "fact_project_finance",
    "fact_contract_billing",
    "fact_ar_aging",
)

_COMMERCE_RUNTIME_IMPORT_TABLES = (
    "dim_product",
    "dim_warehouse",
    "dim_customer",
    "dim_route",
    "dim_driver",
    "fact_inventory",
    "fact_sales",
    "fact_shipment",
    "fact_delivery",
)

_COMMERCE_RUNTIME_DELETE_TABLES = (
    "fact_delivery",
    "fact_shipment",
    "fact_sales",
    "fact_inventory",
    "dim_driver",
    "dim_route",
    "dim_customer",
    "dim_warehouse",
    "dim_product",
)

_REAL_ESTATE_RUNTIME_IMPORT_TABLES = (
    "dim_property",
    "dim_unit",
    "dim_customer",
    "dim_agent",
    "dim_service_line",
    "fact_booking",
    "fact_sales",
    "fact_commission",
    "fact_occupancy",
    "fact_revenue",
)

_REAL_ESTATE_RUNTIME_DELETE_TABLES = (
    "fact_revenue",
    "fact_occupancy",
    "fact_commission",
    "fact_sales",
    "fact_booking",
    "dim_service_line",
    "dim_agent",
    "dim_customer",
    "dim_unit",
    "dim_property",
)

_MECHANICAL_MFG_RUNTIME_IMPORT_TABLES = (
    "dim_machine",
    "dim_product",
    "dim_customer",
    "dim_bom",
    "fact_production_run",
    "fact_downtime",
    "fact_inventory_on_hand",
    "fact_sales_order",
    "fact_invoice",
    "fact_ar_aging",
)

_MECHANICAL_MFG_RUNTIME_DELETE_TABLES = (
    "fact_ar_aging",
    "fact_invoice",
    "fact_sales_order",
    "fact_inventory_on_hand",
    "fact_downtime",
    "fact_production_run",
    "dim_bom",
    "dim_customer",
    "dim_product",
    "dim_machine",
)


def _runtime_import_tables(template: str) -> tuple[str, ...]:
    if template == "commerce_logistics":
        return _COMMERCE_RUNTIME_IMPORT_TABLES
    if template == "real_estate_services":
        return _REAL_ESTATE_RUNTIME_IMPORT_TABLES
    if template == "mechanical_manufacturing":
        return _MECHANICAL_MFG_RUNTIME_IMPORT_TABLES
    return _RUNTIME_IMPORT_TABLES


def _runtime_delete_tables(template: str) -> tuple[str, ...]:
    if template == "commerce_logistics":
        return _COMMERCE_RUNTIME_DELETE_TABLES
    if template == "real_estate_services":
        return _REAL_ESTATE_RUNTIME_DELETE_TABLES
    if template == "mechanical_manufacturing":
        return _MECHANICAL_MFG_RUNTIME_DELETE_TABLES
    return _DELETE_ORDER


def _quote_ident(identifier: str) -> str:
    return '"' + str(identifier).replace('"', '""') + '"'


def _copy_table_sqlite_to_postgres(sqlite_conn: sqlite3.Connection, pg_conn: Any, table_name: str) -> int:
    postgres_columns = pg_conn.execute(
        """
        SELECT column_name, data_type
        FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name = %s
        ORDER BY ordinal_position
        """,
        (table_name,),
    ).fetchall()
    postgres_types = {
        str(row["column_name"]): str(row["data_type"] or "").strip().lower()
        for row in postgres_columns
    }
    cursor = sqlite_conn.execute(f"SELECT * FROM {_quote_ident(table_name)}")
    rows = cursor.fetchall()
    columns = [str(item[0]) for item in (cursor.description or [])]
    if not rows or not columns:
        return 0

    column_sql = ", ".join(_quote_ident(column) for column in columns)
    placeholders = ", ".join(["%s"] * len(columns))
    nullable_type_names = {
        "date",
        "timestamp without time zone",
        "timestamp with time zone",
        "integer",
        "bigint",
        "smallint",
        "double precision",
        "real",
        "numeric",
        "boolean",
    }
    values = []
    for row in rows:
        values.append(
            tuple(
                None
                if row[column] == "" and postgres_types.get(column) in nullable_type_names
                else row[column]
                for column in columns
            )
        )
    with pg_conn.cursor() as cursor:
        cursor.executemany(
            f"INSERT INTO {_quote_ident(table_name)} ({column_sql}) VALUES ({placeholders})",
            values,
        )
    return len(rows)


def _reset_postgres_sequences(pg_conn: Any, table_name: str) -> None:
    schema_row = pg_conn.execute("SELECT current_schema() AS schema_name").fetchone()
    schema_name = str((schema_row or {}).get("schema_name") or "").strip()
    qualified_table = f"{schema_name}.{table_name}" if schema_name else table_name
    serial_columns = pg_conn.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name = %s
          AND column_default LIKE 'nextval(%%'
        ORDER BY ordinal_position
        """,
        (table_name,),
    ).fetchall()
    for row in serial_columns:
        column_name = str(row["column_name"])
        pg_conn.execute(
            f"""
            SELECT setval(
                pg_get_serial_sequence(%s, %s),
                COALESCE((SELECT MAX({_quote_ident(column_name)}) FROM {_quote_ident(table_name)}), 1),
                EXISTS (SELECT 1 FROM {_quote_ident(table_name)})
            )
            """,
            (qualified_table, column_name),
        )


def _clear_postgres_runtime_tables(
    pg_conn: Any,
    template: str,
    *,
    only_tables: set[str] | None = None,
) -> None:
    """Delete runtime tables in FK-safe order without CASCADE data loss."""
    for table_name in _runtime_delete_tables(template):
        if only_tables is not None and table_name not in only_tables:
            continue
        pg_conn.execute(f"DELETE FROM {_quote_ident(table_name)}")


def _reject_postgres_fk_dependency_conflicts(
    pg_conn: Any,
    *,
    tables_to_replace: set[str],
) -> None:
    """Reject a partial replace that would orphan a non-imported FK child.

    FK metadata is read from the active tenant schema so the guard covers every
    provisioned template without duplicating its schema contract in Python.
    """
    fk_rows = pg_conn.execute(
        """
        SELECT
            con.conname AS constraint_name,
            parent.relname AS parent_table,
            child.relname AS child_table,
            parent_col.attname AS parent_column,
            child_col.attname AS child_column,
            child_key.ordinality AS column_position
        FROM pg_constraint con
        JOIN pg_class child ON child.oid = con.conrelid
        JOIN pg_namespace child_ns ON child_ns.oid = child.relnamespace
        JOIN pg_class parent ON parent.oid = con.confrelid
        JOIN pg_namespace parent_ns ON parent_ns.oid = parent.relnamespace
        JOIN LATERAL unnest(con.conkey) WITH ORDINALITY
            AS child_key(attnum, ordinality) ON TRUE
        JOIN LATERAL unnest(con.confkey) WITH ORDINALITY
            AS parent_key(attnum, ordinality)
            ON parent_key.ordinality = child_key.ordinality
        JOIN pg_attribute child_col
            ON child_col.attrelid = child.oid AND child_col.attnum = child_key.attnum
        JOIN pg_attribute parent_col
            ON parent_col.attrelid = parent.oid AND parent_col.attnum = parent_key.attnum
        WHERE con.contype = 'f'
          AND child_ns.nspname = current_schema()
          AND parent_ns.nspname = current_schema()
        ORDER BY con.conname, child_key.ordinality
        """
    ).fetchall()

    constraints: dict[tuple[str, str, str], list[tuple[str, str]]] = {}
    for row in fk_rows:
        parent_table = str(row["parent_table"])
        child_table = str(row["child_table"])
        if parent_table not in tables_to_replace or child_table in tables_to_replace:
            continue
        key = (str(row["constraint_name"]), parent_table, child_table)
        constraints.setdefault(key, []).append(
            (str(row["parent_column"]), str(row["child_column"]))
        )

    for (constraint_name, parent_table, child_table), columns in constraints.items():
        join_sql = " AND ".join(
            f"child.{_quote_ident(child_column)} = parent.{_quote_ident(parent_column)}"
            for parent_column, child_column in columns
        )
        row = pg_conn.execute(
            f"""
            SELECT EXISTS (
                SELECT 1
                FROM {_quote_ident(child_table)} AS child
                JOIN {_quote_ident(parent_table)} AS parent ON {join_sql}
                LIMIT 1
            ) AS has_references
            """
        ).fetchone()
        if row and bool(row["has_references"]):
            raise ImportDependencyConflict(
                parent_table=parent_table,
                child_table=child_table,
                constraint_name=constraint_name,
            )


def import_excel_to_postgres(
    source_path: str | Path,
    *,
    database_url: str,
    org_id: str,
    template: str = "heavy_industry",
    replace: bool = True,
    tables_to_replace: set[str] | None = None,
) -> ImportResult:
    """Import to Postgres via SQLite staging.

    tables_to_replace: when provided (partial import), only TRUNCATEs and copies those
    tables — existing data in other tables is preserved.
    """
    from postgres_pool import acquire
    from tenant_provisioner import apply_postgres_tenant_patches, provision_tenant

    all_runtime_tables = _runtime_import_tables(template)
    provision_tenant(org_id, industry=template, database_url=database_url)
    apply_postgres_tenant_patches(database_url)

    with tempfile.TemporaryDirectory(prefix="orca-import-stage-") as temp_dir:
        staging_db = Path(temp_dir) / "staging-import.db"
        staged = import_excel(
            source_path,
            staging_db,
            template=template,
            replace=True,
            backup=False,
            tables_to_replace=tables_to_replace,
        )
        sqlite_conn = sqlite3.connect(staging_db)
        sqlite_conn.row_factory = sqlite3.Row
        loaded: dict[str, int] = {}
        tables_to_copy = (
            [t for t in all_runtime_tables if t in tables_to_replace]
            if tables_to_replace is not None
            else list(all_runtime_tables)
        )
        try:
            with acquire(database_url, org_id=org_id, include_public=False) as pg_conn:
                if replace and tables_to_copy:
                    _reject_postgres_fk_dependency_conflicts(
                        pg_conn,
                        tables_to_replace=set(tables_to_copy),
                    )
                    _clear_postgres_runtime_tables(pg_conn, template, only_tables=set(tables_to_copy))

                for table_name in tables_to_copy:
                    count = _copy_table_sqlite_to_postgres(sqlite_conn, pg_conn, table_name)
                    if count:
                        loaded[table_name] = count
                    _reset_postgres_sequences(pg_conn, table_name)
                pg_conn.commit()
        except Exception:
            raise
        finally:
            sqlite_conn.close()

    return ImportResult(
        db_path=f'postgresql://tenant-schema/org_{org_id}',
        source_path=staged.source_path,
        batch_id=staged.batch_id,
        tables=loaded,
        warnings=staged.warnings,
        template=staged.template,
        dropped_rows=staged.dropped_rows,
        dropped_total=staged.dropped_total,
    )


def _ensure_import_tables(conn: sqlite3.Connection, template: str) -> None:
    conn.executescript(load_template_schema_ddl(template))
    if template == "heavy_industry":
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


def _clear_runtime_tables(
    conn: sqlite3.Connection,
    template: str,
    *,
    only_tables: set[str] | None = None,
) -> None:
    """Delete runtime import tables. When only_tables is provided, delete only those tables
    (in the correct FK-safe order for the template) — used for partial import."""
    if template == "commerce_logistics":
        order = _COMMERCE_RUNTIME_DELETE_TABLES
    elif template == "real_estate_services":
        order = _REAL_ESTATE_RUNTIME_DELETE_TABLES
    elif template == "mechanical_manufacturing":
        order = _MECHANICAL_MFG_RUNTIME_DELETE_TABLES
    else:
        order = _DELETE_ORDER
    for table_name in order:
        if only_tables is not None and table_name not in only_tables:
            continue
        conn.execute(f"DELETE FROM {table_name}")


def _insert_rows(conn: sqlite3.Connection, table_name: str, rows: list[dict[str, Any]]) -> int:
    if table_name == "dim_business_unit":
        for row in rows:
            conn.execute(
                """
                INSERT OR REPLACE INTO dim_business_unit (
                    business_unit_id, unit_code, unit_name, operation_zone, manager_name, established_date
                ) VALUES (?, ?, ?, ?, ?, ?)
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
                ) VALUES (?, ?, ?, ?, ?, ?)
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
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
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
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                ) VALUES (?, ?, ?, ?, ?, ?)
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


def _aggregate_dropped_items(raw: list[dict]) -> list[dict]:
    """Consolidate per-row dropped records into (sheet, fk_column, target_table) →
    count, plus up to 8 distinct offending values (``sample_values``) so the wizard
    can name the unresolved codes instead of only showing an opaque count."""
    totals: dict[tuple, int] = {}
    samples: dict[tuple, list[str]] = {}
    for item in raw:
        key = (item["sheet"], item["fk_column"], item["target_table"])
        totals[key] = totals.get(key, 0) + item["count"]
        val = str(item.get("value") or "").strip()
        if val:
            bucket = samples.setdefault(key, [])
            if val not in bucket and len(bucket) < 8:
                bucket.append(val)
    return [
        {"sheet": s, "fk_column": fc, "target_table": tt, "count": n,
         "sample_values": samples.get((s, fc, tt), [])}
        for (s, fc, tt), n in sorted(totals.items())
    ]


def _soft_fk_filter(
    rows: list[dict[str, Any]],
    fk_column: str,
    valid_pks: set[str],
) -> tuple[list[dict[str, Any]], int]:
    """Return (kept_rows, dropped_count). Rows whose fk_column value is not in valid_pks are dropped."""
    kept: list[dict[str, Any]] = []
    dropped = 0
    for row in rows:
        val = str(row.get(fk_column) or "").strip()
        if val and val not in valid_pks:
            dropped += 1
        else:
            kept.append(row)
    return kept, dropped


def _lookup_map(conn: sqlite3.Connection, table_name: str, key_column: str, id_column: str) -> dict[str, Any]:
    rows = conn.execute(f"SELECT {id_column}, {key_column} FROM {table_name}").fetchall()
    out: dict[str, Any] = {}
    for row in rows:
        key = str(row[1] or "").strip()
        if key:
            out[key] = row[0]
    return out


def _slug_code(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", str(value or "").strip().upper()).strip("_")
    return cleaned[:40] or "GEN"


def _import_commerce_tables(
    conn: sqlite3.Connection, tables: dict[str, list[dict[str, Any]]]
) -> tuple[dict[str, int], list[dict]]:
    loaded: dict[str, int] = {}
    dropped_items: list[dict] = []

    for row in tables.get("dim_product", []):
        conn.execute(
            """
            INSERT OR REPLACE INTO dim_product (
                sku, product_name, category, brand, unit_cost, unit_price, unit_of_measure, is_active, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, date('now'))
            """,
            (
                str(_require(row, "sku", "dim_product")),
                str(_require(row, "product_name", "dim_product")),
                str(_require(row, "category", "dim_product")),
                _text(row, "brand"),
                _number(row, "unit_cost", 0.0),
                _number(row, "unit_price", 0.0),
                _text(row, "unit_of_measure", "unit"),
            ),
        )
    if tables.get("dim_product"):
        loaded["dim_product"] = len(tables["dim_product"])

    for row in tables.get("dim_warehouse", []):
        conn.execute(
            """
            INSERT OR REPLACE INTO dim_warehouse (
                warehouse_code, warehouse_name, location, region, capacity_sqm, is_active
            ) VALUES (?, ?, ?, ?, ?, 1)
            """,
            (
                str(_require(row, "warehouse_code", "dim_warehouse")),
                str(_require(row, "warehouse_name", "dim_warehouse")),
                _text(row, "location"),
                _text(row, "region"),
                _number(row, "capacity_sqm", 0.0),
            ),
        )
    if tables.get("dim_warehouse"):
        loaded["dim_warehouse"] = len(tables["dim_warehouse"])

    for row in tables.get("dim_customer", []):
        conn.execute(
            """
            INSERT OR REPLACE INTO dim_customer (
                customer_code, customer_name, segment, channel, region, registered_at
            ) VALUES (?, ?, ?, ?, ?, date('now'))
            """,
            (
                str(_require(row, "customer_code", "dim_customer")),
                str(_require(row, "customer_name", "dim_customer")),
                _text(row, "segment"),
                _text(row, "channel"),
                _text(row, "region"),
            ),
        )
    if tables.get("dim_customer"):
        loaded["dim_customer"] = len(tables["dim_customer"])

    route_codes = {str(row.get("route_code") or "").strip() for row in tables.get("fact_shipment", []) if str(row.get("route_code") or "").strip()}
    for code in sorted(route_codes):
        conn.execute(
            """
            INSERT OR IGNORE INTO dim_route (route_code, route_name)
            VALUES (?, ?)
            """,
            (code, code),
        )
    if route_codes:
        loaded["dim_route"] = len(route_codes)

    driver_codes = {str(row.get("driver_code") or "").strip() for row in tables.get("fact_shipment", []) if str(row.get("driver_code") or "").strip()}
    for code in sorted(driver_codes):
        conn.execute(
            """
            INSERT OR IGNORE INTO dim_driver (driver_code, driver_name, is_active)
            VALUES (?, ?, 1)
            """,
            (code, code),
        )
    if driver_codes:
        loaded["dim_driver"] = len(driver_codes)

    product_ids = _lookup_map(conn, "dim_product", "sku", "product_id")
    warehouse_ids = _lookup_map(conn, "dim_warehouse", "warehouse_code", "warehouse_id")
    customer_ids = _lookup_map(conn, "dim_customer", "customer_code", "customer_id")
    route_ids = _lookup_map(conn, "dim_route", "route_code", "route_id")
    driver_ids = _lookup_map(conn, "dim_driver", "driver_code", "driver_id")
    product_costs = {
        str(row[1]): float(row[2] or 0.0)
        for row in conn.execute("SELECT product_id, sku, unit_cost FROM dim_product").fetchall()
    }

    for row in tables.get("fact_inventory", []):
        sku = str(_require(row, "sku", "fact_inventory"))
        warehouse_code = str(_require(row, "warehouse_code", "fact_inventory"))
        product_id = product_ids.get(sku)
        warehouse_id = warehouse_ids.get(warehouse_code)
        if product_id is None:
            dropped_items.append({"sheet": "fact_inventory", "fk_column": "sku", "target_table": "dim_product", "count": 1})
            continue
        if warehouse_id is None:
            dropped_items.append({"sheet": "fact_inventory", "fk_column": "warehouse_code", "target_table": "dim_warehouse", "count": 1})
            continue
        qty_on_hand = _number(row, "qty_on_hand", 0.0)
        qty_reserved = _number(row, "qty_reserved", 0.0)
        conn.execute(
            """
            INSERT INTO fact_inventory (
                product_id, warehouse_id, snapshot_date, qty_on_hand, qty_reserved, qty_available, reorder_point
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                product_id,
                warehouse_id,
                _date(row, "snapshot_date"),
                qty_on_hand,
                qty_reserved,
                max(qty_on_hand - qty_reserved, 0.0),
                _number(row, "reorder_point", 0.0),
            ),
        )
    if tables.get("fact_inventory"):
        loaded["fact_inventory"] = len(tables["fact_inventory"])

    for row in tables.get("fact_sales", []):
        # Partial import: sku/customer_code are optional — FK may be null when master tables
        # not yet imported. Revenue/cogs are used directly if provided; otherwise computed.
        sku = _text(row, "sku")
        customer_code = _text(row, "customer_code")
        product_id = product_ids.get(sku) if sku else None
        customer_id = customer_ids.get(customer_code) if customer_code else None
        qty = _number(row, "qty", 0.0)
        unit_price = _number(row, "unit_price", 0.0)
        discount_pct = _number(row, "discount_pct", 0.0)
        # Prefer directly-imported revenue/cogs (from messy files like "Thành tiền", "Giá vốn");
        # fall back to computing from unit_price × qty and unit_cost × qty.
        revenue_raw = _number(row, "revenue", None)
        cogs_raw = _number(row, "cogs", None)
        revenue = revenue_raw if revenue_raw is not None else qty * unit_price * (1 - discount_pct)
        cogs = cogs_raw if cogs_raw is not None else qty * float(product_costs.get(sku or "", 0.0))
        conn.execute(
            """
            INSERT INTO fact_sales (
                order_id, product_id, customer_id, order_date, qty, unit_price, discount_pct, revenue, cogs, channel, is_returned
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                str(_require(row, "order_id", "fact_sales")),
                product_id,
                customer_id,
                _date(row, "order_date"),
                qty,
                unit_price,
                discount_pct,
                revenue,
                cogs,
                _text(row, "channel"),
            ),
        )
    if tables.get("fact_sales"):
        loaded["fact_sales"] = len(tables["fact_sales"])

    shipment_rows = tables.get("fact_shipment", [])
    for row in shipment_rows:
        route_code = _text(row, "route_code")
        driver_code = _text(row, "driver_code")
        conn.execute(
            """
            INSERT INTO fact_shipment (
                shipment_id, order_id, route_id, driver_id, warehouse_id, ship_date, promised_date, actual_date, status, delivery_cost
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(_require(row, "shipment_id", "fact_shipment")),
                str(_require(row, "order_id", "fact_shipment")),
                route_ids.get(route_code),
                driver_ids.get(driver_code),
                None,
                _date(row, "ship_date"),
                _date(row, "promised_date"),
                _date(row, "actual_date", "") or None,
                str(_require(row, "status", "fact_shipment")),
                _number(row, "delivery_cost", 0.0),
            ),
        )
    if shipment_rows:
        loaded["fact_shipment"] = len(shipment_rows)

    delivery_count = 0
    for row in shipment_rows:
        shipment_id = str(_require(row, "shipment_id", "fact_shipment"))
        status = _text(row, "status").lower()
        actual_date = _date(row, "actual_date", "")
        promised_date = _date(row, "promised_date")
        if status != "delivered" and not actual_date:
            continue
        delivered_at = actual_date or promised_date
        is_on_time = int(bool(delivered_at and promised_date and delivered_at <= promised_date))
        conn.execute(
            """
            INSERT INTO fact_delivery (
                delivery_id, shipment_id, delivered_at, is_on_time, customer_rating, failure_reason
            ) VALUES (?, ?, ?, ?, NULL, NULL)
            """,
            (f"DEL-{shipment_id}", shipment_id, delivered_at, is_on_time),
        )
        delivery_count += 1
    if delivery_count:
        loaded["fact_delivery"] = delivery_count

    return loaded, dropped_items


def _import_real_estate_tables(
    conn: sqlite3.Connection, tables: dict[str, list[dict[str, Any]]]
) -> tuple[dict[str, int], list[dict]]:
    loaded: dict[str, int] = {}
    dropped_items: list[dict] = []

    for row in tables.get("dim_property", []):
        conn.execute(
            """
            INSERT OR REPLACE INTO dim_property (
                property_code, property_name, property_type, location, city, area_sqm, total_units, launch_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(_require(row, "property_code", "dim_property")),
                str(_require(row, "property_name", "dim_property")),
                str(_require(row, "property_type", "dim_property")),
                _text(row, "location"),
                _text(row, "city"),
                _number(row, "area_sqm", 0.0),
                int(_number(row, "total_units", 0.0)) if row.get("total_units") not in {None, ""} else None,
                _date(row, "launch_date", ""),
            ),
        )
    if tables.get("dim_property"):
        loaded["dim_property"] = len(tables["dim_property"])

    property_ids = _lookup_map(conn, "dim_property", "property_code", "property_id")

    for row in tables.get("dim_unit", []):
        property_code = str(_require(row, "property_code", "dim_unit"))
        property_id = property_ids.get(property_code)
        if property_id is None:
            raise ValueError(f"Missing property for unit import: property_code={property_code}")
        conn.execute(
            """
            INSERT OR REPLACE INTO dim_unit (
                unit_code, property_id, floor, unit_type, area_sqm, list_price, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(_require(row, "unit_code", "dim_unit")),
                property_id,
                int(_number(row, "floor", 0.0)) if row.get("floor") not in {None, ""} else None,
                _text(row, "unit_type"),
                _number(row, "area_sqm", 0.0),
                _number(row, "list_price", 0.0),
                _text(row, "status", "available"),
            ),
        )
    if tables.get("dim_unit"):
        loaded["dim_unit"] = len(tables["dim_unit"])

    for row in tables.get("dim_customer", []):
        conn.execute(
            """
            INSERT OR REPLACE INTO dim_customer (
                customer_code, customer_name, segment, source
            ) VALUES (?, ?, ?, ?)
            """,
            (
                str(_require(row, "customer_code", "dim_customer")),
                str(_require(row, "customer_name", "dim_customer")),
                _text(row, "segment"),
                _text(row, "source"),
            ),
        )
    if tables.get("dim_customer"):
        loaded["dim_customer"] = len(tables["dim_customer"])

    agent_rows = tables.get("dim_agent", [])
    for row in agent_rows:
        conn.execute(
            """
            INSERT OR REPLACE INTO dim_agent (
                agent_code, agent_name, team, commission_tier, is_active
            ) VALUES (?, ?, ?, ?, 1)
            """,
            (
                str(_require(row, "agent_code", "dim_agent")),
                str(_require(row, "agent_name", "dim_agent")),
                _text(row, "team"),
                _text(row, "commission_tier"),
            ),
        )
    derived_agent_codes = {str(row.get("agent_code") or "").strip() for row in tables.get("fact_sales", []) if str(row.get("agent_code") or "").strip()}
    for code in sorted(derived_agent_codes):
        conn.execute(
            "INSERT OR IGNORE INTO dim_agent (agent_code, agent_name, is_active) VALUES (?, ?, 1)",
            (code, code),
        )
    if agent_rows or derived_agent_codes:
        loaded["dim_agent"] = len(agent_rows) or len(derived_agent_codes)

    revenue_types = {str(row.get("revenue_type") or "").strip() for row in tables.get("fact_revenue", []) if str(row.get("revenue_type") or "").strip()}
    for revenue_type in sorted(revenue_types):
        code = _slug_code(revenue_type)
        conn.execute(
            """
            INSERT OR IGNORE INTO dim_service_line (
                service_code, service_name, service_type, is_active
            ) VALUES (?, ?, ?, 1)
            """,
            (code, revenue_type.title(), revenue_type),
        )
    if revenue_types:
        loaded["dim_service_line"] = len(revenue_types)

    unit_ids = _lookup_map(conn, "dim_unit", "unit_code", "unit_id")
    customer_ids = _lookup_map(conn, "dim_customer", "customer_code", "customer_id")
    agent_ids = _lookup_map(conn, "dim_agent", "agent_code", "agent_id")
    service_ids = _lookup_map(conn, "dim_service_line", "service_code", "service_id")

    sales_rows = tables.get("fact_sales", [])
    for row in sales_rows:
        unit_code = str(_require(row, "unit_code", "fact_sales"))
        customer_code = str(_require(row, "customer_code", "fact_sales"))
        unit_id = unit_ids.get(unit_code)
        customer_id = customer_ids.get(customer_code)
        if unit_id is None:
            dropped_items.append({"sheet": "fact_sales", "fk_column": "unit_code", "target_table": "dim_unit", "count": 1})
            continue
        if customer_id is None:
            dropped_items.append({"sheet": "fact_sales", "fk_column": "customer_code", "target_table": "dim_customer", "count": 1})
            continue
        sale_price = _number(row, "sale_price", 0.0)
        completion_pct = _number(row, "completion_pct", 0.0)
        recognized = sale_price * completion_pct if completion_pct else sale_price
        conn.execute(
            """
            INSERT INTO fact_sales (
                sale_id, unit_id, customer_id, agent_id, booking_id, contract_date, sale_price, list_price, payment_schedule, recognized_revenue, completion_pct
            ) VALUES (?, ?, ?, ?, NULL, ?, ?, ?, NULL, ?, ?)
            """,
            (
                str(_require(row, "sale_id", "fact_sales")),
                unit_id,
                customer_id,
                agent_ids.get(_text(row, "agent_code")),
                _date(row, "contract_date"),
                sale_price,
                _number(row, "list_price", sale_price),
                recognized,
                completion_pct,
            ),
        )
    if sales_rows:
        loaded["fact_sales"] = len(sales_rows)

    occupancy_rows = tables.get("fact_occupancy", [])
    for row in occupancy_rows:
        property_code = str(_require(row, "property_code", "fact_occupancy"))
        property_id = property_ids.get(property_code)
        if property_id is None:
            dropped_items.append({"sheet": "fact_occupancy", "fk_column": "property_code", "target_table": "dim_property", "count": 1})
            continue
        conn.execute(
            """
            INSERT INTO fact_occupancy (
                property_id, date, available_rooms, occupied_rooms, adr, room_revenue, channel
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                property_id,
                _date(row, "date"),
                int(_number(row, "available_rooms", 0.0)),
                int(_number(row, "occupied_rooms", 0.0)),
                _number(row, "adr", 0.0),
                _number(row, "room_revenue", 0.0),
                _text(row, "channel"),
            ),
        )
    if occupancy_rows:
        loaded["fact_occupancy"] = len(occupancy_rows)

    for row in tables.get("fact_revenue", []):
        property_code = str(_require(row, "property_code", "fact_revenue"))
        property_id = property_ids.get(property_code)
        if property_id is None:
            dropped_items.append({"sheet": "fact_revenue", "fk_column": "property_code", "target_table": "dim_property", "count": 1})
            continue
        revenue_type = str(_require(row, "revenue_type", "fact_revenue"))
        service_code = _slug_code(revenue_type)
        conn.execute(
            """
            INSERT INTO fact_revenue (
                service_id, property_id, customer_id, period_date, amount, revenue_type, cogs, is_same_store
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                service_ids.get(service_code),
                property_id,
                customer_ids.get(_text(row, "customer_code")),
                _date(row, "period_date"),
                _number(row, "amount", 0.0),
                revenue_type,
                _number(row, "cogs", 0.0),
                int(_number(row, "is_same_store", 1.0)),
            ),
        )
    if tables.get("fact_revenue"):
        loaded["fact_revenue"] = len(tables["fact_revenue"])

    return loaded, dropped_items


def _import_mechanical_mfg_tables(
    conn: sqlite3.Connection, tables: dict[str, list[dict[str, Any]]]
) -> tuple[dict[str, int], list[dict]]:
    """Import mechanical_manufacturing data: dims by business code, facts via lookup_map."""
    loaded: dict[str, int] = {}
    dropped_items: list[dict] = []

    for row in tables.get("dim_machine", []):
        conn.execute(
            """
            INSERT OR REPLACE INTO dim_machine (
                machine_code, machine_name, machine_type, production_line,
                capacity_per_hour, maintenance_cycle_days, commissioned_date, is_active
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (
                str(_require(row, "machine_code", "dim_machine")),
                str(_require(row, "machine_name", "dim_machine")),
                _text(row, "machine_type"),
                str(_require(row, "production_line", "dim_machine")),
                _number(row, "capacity_per_hour", 0.0),
                int(_number(row, "maintenance_cycle_days", 0.0)) or None,
                _date(row, "commissioned_date", "") or None,
            ),
        )
    if tables.get("dim_machine"):
        loaded["dim_machine"] = len(tables["dim_machine"])

    for row in tables.get("dim_product", []):
        conn.execute(
            """
            INSERT OR REPLACE INTO dim_product (
                sku, product_name, category, unit_cost, unit_price,
                unit_of_measure, standard_cycle_min, is_active, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, date('now'))
            """,
            (
                str(_require(row, "sku", "dim_product"))[:14],
                str(_require(row, "product_name", "dim_product")),
                str(_require(row, "category", "dim_product")),
                _number(row, "unit_cost", 0.0),
                _number(row, "unit_price", 0.0),
                _text(row, "unit_of_measure", "piece"),
                _number(row, "standard_cycle_min", 0.0) or None,
            ),
        )
    if tables.get("dim_product"):
        loaded["dim_product"] = len(tables["dim_product"])

    for row in tables.get("dim_customer", []):
        conn.execute(
            """
            INSERT OR REPLACE INTO dim_customer (
                customer_code, customer_name, industry, channel, region, credit_limit, registered_at
            ) VALUES (?, ?, ?, ?, ?, ?, date('now'))
            """,
            (
                str(_require(row, "customer_code", "dim_customer")),
                str(_require(row, "customer_name", "dim_customer")),
                _text(row, "industry"),
                _text(row, "channel"),
                _text(row, "region"),
                _number(row, "credit_limit", 0.0) or None,
            ),
        )
    if tables.get("dim_customer"):
        loaded["dim_customer"] = len(tables["dim_customer"])

    # Lookup id maps after dims are inserted
    machine_ids = _lookup_map(conn, "dim_machine", "machine_code", "machine_id")
    product_ids = _lookup_map(conn, "dim_product", "sku", "product_id")
    customer_ids = _lookup_map(conn, "dim_customer", "customer_code", "customer_id")
    product_costs = {
        str(row[1]): float(row[2] or 0.0)
        for row in conn.execute("SELECT product_id, sku, unit_cost FROM dim_product").fetchall()
    }

    for row in tables.get("dim_bom", []):
        conn.execute(
            """
            INSERT OR REPLACE INTO dim_bom (sku, component_sku, qty_per_unit, unit_cost)
            VALUES (?, ?, ?, ?)
            """,
            (
                str(_require(row, "sku", "dim_bom"))[:14],
                str(_require(row, "component_sku", "dim_bom"))[:14],
                _number(row, "qty_per_unit", 1.0),
                _number(row, "unit_cost", 0.0),
            ),
        )
    if tables.get("dim_bom"):
        loaded["dim_bom"] = len(tables["dim_bom"])

    for row in tables.get("fact_production_run", []):
        machine_id = machine_ids.get(_text(row, "machine_code"))
        product_id = product_ids.get(_text(row, "sku"))
        if machine_id is None:
            # machine_code is a hard required FK — no dim_machine row = drop
            dropped_items.append({"sheet": "fact_production_run", "fk_column": "machine_code", "target_table": "dim_machine", "value": _text(row, "machine_code"), "count": 1})
            continue
        # product_id is optional FK: partial import without dim_product inserts NULL
        # (fact_production_run.product_id is nullable per schema.sql)
        conn.execute(
            """
            INSERT INTO fact_production_run (
                run_id, machine_id, product_id, run_date, shift,
                planned_qty, actual_qty, defect_qty, defect_reason, downtime_minutes, setup_minutes, run_time_minutes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(_require(row, "run_id", "fact_production_run")),
                machine_id,
                product_id,
                _date(row, "run_date"),
                _text(row, "shift", "day"),
                _number(row, "planned_qty", 0.0),
                _number(row, "actual_qty", 0.0),
                _number(row, "defect_qty", 0.0),
                _text(row, "defect_reason") or None,
                _number(row, "downtime_minutes", 0.0),
                _number(row, "setup_minutes", 0.0),
                _number(row, "run_time_minutes", 0.0),
            ),
        )
    if tables.get("fact_production_run"):
        loaded["fact_production_run"] = len(tables["fact_production_run"])

    for row in tables.get("fact_downtime", []):
        machine_id = machine_ids.get(_text(row, "machine_code"))
        if machine_id is None:
            dropped_items.append({"sheet": "fact_downtime", "fk_column": "machine_code", "target_table": "dim_machine", "value": _text(row, "machine_code"), "count": 1})
            continue
        reason_code, reason_desc = _resolve_mechanical_reason_code(row.get("reason_code"), row.get("reason_desc"))
        conn.execute(
            """
            INSERT INTO fact_downtime (
                downtime_id, machine_id, incident_date, duration_minutes, reason_code, reason_desc, shift
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(_require(row, "downtime_id", "fact_downtime")),
                machine_id,
                _date(row, "incident_date"),
                _number(row, "duration_minutes", 0.0),
                reason_code,
                reason_desc,
                _text(row, "shift"),
            ),
        )
    if tables.get("fact_downtime"):
        loaded["fact_downtime"] = len(tables["fact_downtime"])

    for row in tables.get("fact_inventory_on_hand", []):
        product_id = product_ids.get(_text(row, "sku"))
        if product_id is None:
            dropped_items.append({"sheet": "fact_inventory_on_hand", "fk_column": "sku", "target_table": "dim_product", "value": _text(row, "sku"), "count": 1})
            continue
        conn.execute(
            """
            INSERT OR REPLACE INTO fact_inventory_on_hand (
                product_id, snapshot_date, qty_on_hand, qty_wip, qty_reserved, unit_cost
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                product_id,
                _date(row, "snapshot_date"),
                _number(row, "qty_on_hand", 0.0),
                _number(row, "qty_wip", 0.0),
                _number(row, "qty_reserved", 0.0),
                _number(row, "unit_cost", 0.0),
            ),
        )
    if tables.get("fact_inventory_on_hand"):
        loaded["fact_inventory_on_hand"] = len(tables["fact_inventory_on_hand"])

    for row in tables.get("fact_sales_order", []):
        sku = _text(row, "sku")
        product_id = product_ids.get(sku)
        customer_id = customer_ids.get(_text(row, "customer_code"))
        if product_id is None:
            dropped_items.append({"sheet": "fact_sales_order", "fk_column": "sku", "target_table": "dim_product", "value": sku, "count": 1})
            continue
        if customer_id is None:
            dropped_items.append({"sheet": "fact_sales_order", "fk_column": "customer_code", "target_table": "dim_customer", "value": _text(row, "customer_code"), "count": 1})
            continue
        qty = _number(row, "qty", 0.0)
        unit_price = _number(row, "unit_price", 0.0)
        discount_pct = _number(row, "discount_pct", 0.0)
        revenue_raw = _number(row, "revenue", None)
        cogs_raw = _number(row, "cogs", None)
        revenue = revenue_raw if revenue_raw is not None else qty * unit_price * (1 - discount_pct)
        cogs = cogs_raw if cogs_raw is not None else qty * float(product_costs.get(sku or "", 0.0))
        conn.execute(
            """
            INSERT INTO fact_sales_order (
                order_id, product_id, customer_id, order_date, promised_date, actual_ship_date,
                qty, unit_price, discount_pct, revenue, cogs, channel, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(_require(row, "order_id", "fact_sales_order")),
                product_id,
                customer_id,
                _date(row, "order_date"),
                _date(row, "promised_date", "") or None,
                _date(row, "actual_ship_date", "") or None,
                qty,
                unit_price,
                discount_pct,
                revenue,
                cogs,
                _text(row, "channel"),
                _text(row, "status", "confirmed"),
            ),
        )
    if tables.get("fact_sales_order"):
        loaded["fact_sales_order"] = len(tables["fact_sales_order"])

    for row in tables.get("fact_invoice", []):
        customer_id = customer_ids.get(_text(row, "customer_code"))
        if customer_id is None:
            dropped_items.append({"sheet": "fact_invoice", "fk_column": "customer_code", "target_table": "dim_customer", "value": _text(row, "customer_code"), "count": 1})
            continue
        conn.execute(
            """
            INSERT OR REPLACE INTO fact_invoice (
                invoice_id, order_id, customer_id, invoice_date, due_date,
                gross_amount, vat_amount, net_amount, paid_amount, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(_require(row, "invoice_id", "fact_invoice")),
                str(_require(row, "order_id", "fact_invoice")),
                customer_id,
                _date(row, "invoice_date"),
                _date(row, "due_date", "") or None,
                _number(row, "gross_amount", 0.0),
                _number(row, "vat_amount", 0.0),
                _number(row, "net_amount", 0.0),
                _number(row, "paid_amount", 0.0),
                _text(row, "status", "open"),
            ),
        )
    if tables.get("fact_invoice"):
        loaded["fact_invoice"] = len(tables["fact_invoice"])

    for row in tables.get("fact_ar_aging", []):
        customer_id = customer_ids.get(_text(row, "customer_code"))
        if customer_id is None:
            dropped_items.append({"sheet": "fact_ar_aging", "fk_column": "customer_code", "target_table": "dim_customer", "value": _text(row, "customer_code"), "count": 1})
            continue
        conn.execute(
            """
            INSERT OR REPLACE INTO fact_ar_aging (
                customer_id, invoice_id, snapshot_date, days_outstanding, outstanding_amount, bucket
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                customer_id,
                str(_require(row, "invoice_id", "fact_ar_aging")),
                _date(row, "snapshot_date"),
                int(_number(row, "days_outstanding", 0.0)),
                _number(row, "outstanding_amount", 0.0),
                str(_require(row, "bucket", "fact_ar_aging")),
            ),
        )
    if tables.get("fact_ar_aging"):
        loaded["fact_ar_aging"] = len(tables["fact_ar_aging"])

    return loaded, dropped_items


def import_excel(
    source_path: str | Path,
    db_path: str | Path,
    *,
    template: str = "heavy_industry",
    replace: bool = True,
    backup: bool = True,
    tables_to_replace: set[str] | None = None,
) -> ImportResult:
    """Import Excel/CSV data into SQLite.

    tables_to_replace: when provided (partial import), only clears and replaces those
    specific tables — existing data in other tables is preserved.
    """
    """Import Excel/CSV data into SQLite using the named template's data contract."""
    source = Path(source_path)
    destination = Path(db_path)
    read_result = read_import_source_details(source, template=template)
    tables = read_result.tables
    schema = {
        table_name: list(parsed.headers)
        for table_name, parsed in read_result.parsed_tables.items()
    }

    # Validate using template contract
    try:
        validator = _get_validator(template)
        if template == "heavy_industry":
            errors = validator(schema)
        else:
            errors = validator(list(schema.keys()), schema)
    except TypeError:
        errors = []
    except Exception:
        errors = []

    if errors:
        raise ValueError(f"Invalid {template} import schema: " + "; ".join(errors))

    destination.parent.mkdir(parents=True, exist_ok=True)
    if backup and destination.exists():
        backup_path = destination.with_suffix(
            destination.suffix + f".bak-{utcnow().strftime('%Y%m%d%H%M%S')}"
        )
        shutil.copy2(destination, backup_path)

    batch_id = utcnow().strftime(f"{template}-%Y%m%d%H%M%S")
    loaded: dict[str, int] = {}
    warnings: list[str] = []
    raw_dropped: list[dict] = []
    conn = sqlite3.connect(destination)
    try:
        _ensure_import_tables(conn, template)
        if replace:
            _clear_runtime_tables(conn, template, only_tables=tables_to_replace)

        if template == "commerce_logistics":
            loaded, raw_dropped = _import_commerce_tables(conn, tables)
        elif template == "real_estate_services":
            loaded, raw_dropped = _import_real_estate_tables(conn, tables)
        elif template == "mechanical_manufacturing":
            loaded, raw_dropped = _import_mechanical_mfg_tables(conn, tables)
        else:
            # heavy_industry: build PK sets for FK filtering before inserting facts
            project_pks = {str(r.get("project_id") or "").strip() for r in tables.get("dim_project", []) if r.get("project_id")}
            contract_pks = {str(r.get("contract_id") or "").strip() for r in tables.get("dim_contract", []) if r.get("contract_id")}
            customer_pks = {str(r.get("customer_id") or "").strip() for r in tables.get("dim_customer", []) if r.get("customer_id")}
            _fk_specs: list[tuple[str, str, str, set]] = [
                ("fact_project_finance", "project_id", "dim_project", project_pks),
                ("fact_contract_billing", "contract_id", "dim_contract", contract_pks),
                ("fact_ar_aging", "customer_id", "dim_customer", customer_pks),
                ("fact_ar_aging", "project_id", "dim_project", project_pks),
            ]
            for sheet, fk_col, target, pk_set in _fk_specs:
                if not tables.get(sheet):
                    continue
                kept, n_dropped = _soft_fk_filter(tables[sheet], fk_col, pk_set)
                if n_dropped:
                    raw_dropped.append({"sheet": sheet, "fk_column": fk_col, "target_table": target, "count": n_dropped})
                tables[sheet] = kept
            for table_name in _RUNTIME_IMPORT_TABLES:
                count = _insert_rows(conn, table_name, tables.get(table_name, []))
                if count:
                    loaded[table_name] = count

        if template == "heavy_industry" and not tables.get("fact_ar_aging"):
            warnings.append("fact_ar_aging imported as empty table.")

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

    aggregated = _aggregate_dropped_items(raw_dropped)
    return ImportResult(
        db_path=str(destination),
        source_path=str(source),
        batch_id=batch_id,
        tables=loaded,
        warnings=warnings,
        template=template,
        dropped_rows=aggregated,
        dropped_total=sum(item["count"] for item in aggregated),
    )


# ---------------------------------------------------------------------------
# Backward-compatibility shim — keeps existing callers of fna_excel_importer
# working without modification.
# ---------------------------------------------------------------------------

def import_fna_excel(
    source_path: str | Path,
    db_path: str | Path,
    *,
    replace: bool = True,
    backup: bool = True,
) -> ImportResult:
    return import_excel(source_path, db_path, template="heavy_industry", replace=replace, backup=backup)
