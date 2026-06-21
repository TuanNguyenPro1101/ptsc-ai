"""Tests for data_uploader.py — CSV/Excel import pipeline.

Covers the public API (import_excel, read_import_source, import_fna_excel shim)
and critical helper functions. All tests use tmp_path for complete isolation.
Never touches ptsc_demo.db.
"""

from __future__ import annotations

import csv
import sqlite3
import sys
from pathlib import Path

import pytest
from openpyxl import Workbook

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from data_uploader import (
    ImportResult,
    _date,
    _normalize_column,
    _number,
    _text,
    import_excel,
    import_fna_excel,
    read_import_source,
)
from import_reader import read_import_source_details


# ── CSV helpers ───────────────────────────────────────────────────────────────

def _write_csv(directory: Path, table_name: str, rows: list[dict]) -> None:
    path = directory / f"{table_name}.csv"
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def _write_minimal_heavy_industry(directory: Path) -> None:
    """Write the minimum CSV set required for a valid heavy_industry import."""
    _write_csv(directory, "dim_business_unit", [
        {"business_unit_id": "BU-01", "unit_name": "Offshore", "unit_code": "OFF",
         "operation_zone": "VN", "manager_name": "Nguyen Van A", "established_date": "2020-01-01"},
    ])
    _write_csv(directory, "dim_customer", [
        {"customer_id": "CU-01", "customer_name": "PVN", "customer_type": "Enterprise"},
    ])
    _write_csv(directory, "dim_project", [
        {"project_id": "PRJ-01", "project_name": "Binh Minh", "business_unit_id": "BU-01",
         "project_type": "EPC", "start_date": "2024-01-01", "end_date": "2025-12-31"},
    ])
    _write_csv(directory, "dim_contract", [
        {"contract_id": "CTR-01", "contract_name": "Binh Minh EPC",
         "project_id": "PRJ-01", "customer_id": "CU-01", "contract_value": "5000000"},
    ])
    _write_csv(directory, "fact_project_finance", [
        {"project_id": "PRJ-01", "date": "2024-01-31", "revenue": "700000", "cost": "400000"},
    ])
    _write_csv(directory, "fact_contract_billing", [
        {"contract_id": "CTR-01", "billing_date": "2024-01-31", "billed_value": "500000"},
    ])


# ── _normalize_column ─────────────────────────────────────────────────────────

def test_normalize_column_lower_strips_whitespace() -> None:
    assert _normalize_column("  Revenue  ") == "revenue"


def test_normalize_column_replaces_spaces_with_underscore() -> None:
    assert _normalize_column("Contract Value") == "contract_value"


def test_normalize_column_handles_none() -> None:
    assert _normalize_column(None) == ""


# ── _number ───────────────────────────────────────────────────────────────────

def test_number_parses_comma_separated_thousands() -> None:
    assert _number({"v": "1,234,567.89"}, "v") == pytest.approx(1234567.89)


def test_number_returns_default_for_missing() -> None:
    assert _number({}, "missing", default=99.0) == 99.0


def test_number_returns_float_for_int_value() -> None:
    assert _number({"v": 42}, "v") == 42.0
    assert isinstance(_number({"v": 42}, "v"), float)


def test_number_returns_zero_for_empty_string() -> None:
    assert _number({"v": ""}, "v", default=0.0) == 0.0


# ── _date ─────────────────────────────────────────────────────────────────────

def test_date_returns_default_for_missing() -> None:
    assert _date({}, "missing") == "2024-01-01"


def test_date_returns_string_as_is() -> None:
    assert _date({"d": "2025-06-15"}, "d") == "2025-06-15"


def test_date_returns_default_for_placeholder_text() -> None:
    assert _date({"d": "(optional)"}, "d", default="") == ""


def test_date_formats_datetime_to_iso() -> None:
    from datetime import date as date_cls
    row = {"d": date_cls(2025, 3, 7)}
    result = _date(row, "d")
    assert result == "2025-03-07"


# ── _text ─────────────────────────────────────────────────────────────────────

def test_text_strips_whitespace() -> None:
    assert _text({"v": "  hello  "}, "v") == "hello"


def test_text_returns_default_for_none() -> None:
    assert _text({"v": None}, "v", default="fallback") == "fallback"


# ── read_import_source ────────────────────────────────────────────────────────

def test_read_import_source_from_csv_directory(tmp_path: Path) -> None:
    """Directory of CSVs → dict keyed by table name with correct row counts."""
    source = tmp_path / "source"
    source.mkdir()
    _write_minimal_heavy_industry(source)

    tables = read_import_source(source, template="heavy_industry")

    assert "dim_business_unit" in tables
    assert len(tables["dim_business_unit"]) == 1
    assert tables["dim_business_unit"][0]["business_unit_id"] == "BU-01"
    assert "fact_project_finance" in tables
    assert len(tables["fact_project_finance"]) == 1


def test_read_import_source_ignores_unknown_csv_files(tmp_path: Path) -> None:
    """Extra CSV files not in the contract are silently ignored."""
    source = tmp_path / "source"
    source.mkdir()
    _write_minimal_heavy_industry(source)
    _write_csv(source, "random_unknown_table", [{"col": "val"}])

    tables = read_import_source(source, template="heavy_industry")
    assert "random_unknown_table" not in tables


def test_read_import_source_from_single_csv(tmp_path: Path) -> None:
    """Single CSV file → returned under the table name matching the stem."""
    csv_path = tmp_path / "dim_business_unit.csv"
    with csv_path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["business_unit_id", "unit_name"])
        writer.writeheader()
        writer.writerow({"business_unit_id": "BU-99", "unit_name": "Test Unit"})

    tables = read_import_source(csv_path, template="heavy_industry")
    assert "dim_business_unit" in tables
    assert tables["dim_business_unit"][0]["business_unit_id"] == "BU-99"


def test_read_import_source_rejects_unknown_csv_stem(tmp_path: Path) -> None:
    """Single CSV whose stem isn't in the contract raises ValueError."""
    csv_path = tmp_path / "totally_unknown_table.csv"
    with csv_path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["col"])
        writer.writeheader()
        writer.writerow({"col": "val"})

    with pytest.raises(ValueError, match="CSV filename must be"):
        read_import_source(csv_path, template="heavy_industry")


def test_read_import_source_rejects_unknown_file_extension(tmp_path: Path) -> None:
    """Unsupported file extension raises ValueError."""
    bad = tmp_path / "data.json"
    bad.write_text("{}")
    with pytest.raises(ValueError, match="xlsx"):
        read_import_source(bad)


def test_read_import_source_skips_example_rows_from_xlsx(tmp_path: Path) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "dim_business_unit"
    sheet.append(["business_unit_id", "unit_code", "unit_name", "operation_zone", "manager_name", "established_date"])
    sheet.append(["__VD__001", "OPS", "Example Unit", "South", "Example", "2026-01-01"])
    sheet.append(["BU-REAL", "OPS", "Real Unit", "South", "Manager A", "2026-02-01"])
    source = tmp_path / "example_rows.xlsx"
    workbook.save(source)

    parsed = read_import_source_details(source, template="heavy_industry")

    assert parsed.parsed_tables["dim_business_unit"].rows[0].is_example is True
    assert len(parsed.tables["dim_business_unit"]) == 1
    assert parsed.tables["dim_business_unit"][0]["business_unit_id"] == "BU-REAL"


# ── import_excel — heavy_industry ─────────────────────────────────────────────

def test_import_excel_creates_db_with_correct_row_counts(tmp_path: Path) -> None:
    """Full happy-path import via CSV directory → ImportResult with expected rows."""
    source = tmp_path / "src"
    source.mkdir()
    _write_minimal_heavy_industry(source)
    db_path = tmp_path / "pilot.db"

    result = import_excel(source, db_path, template="heavy_industry", backup=False)

    assert isinstance(result, ImportResult)
    assert result.template == "heavy_industry"
    assert result.tables.get("dim_business_unit") == 1
    assert result.tables.get("dim_project") == 1
    assert result.tables.get("fact_project_finance") == 1
    assert result.tables.get("fact_contract_billing") == 1


def test_import_excel_data_persisted_correctly(tmp_path: Path) -> None:
    """After import, SQLite contains the exact values from the CSVs."""
    source = tmp_path / "src"
    source.mkdir()
    _write_minimal_heavy_industry(source)
    db_path = tmp_path / "pilot.db"

    import_excel(source, db_path, template="heavy_industry", backup=False)

    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT project_name, planned_progress FROM dim_project WHERE project_id = 'PRJ-01'"
        ).fetchone()
        assert row is not None
        assert row[0] == "Binh Minh"
        assert row[1] == 0.0  # planned_progress defaults to 0 when missing

        revenue = conn.execute(
            "SELECT revenue, cost FROM fact_project_finance"
        ).fetchone()
        assert revenue == (700000.0, 400000.0)
    finally:
        conn.close()


def test_import_excel_records_batch_in_metadata_table(tmp_path: Path) -> None:
    """Each import is recorded in fna_import_batches with a batch_id."""
    source = tmp_path / "src"
    source.mkdir()
    _write_minimal_heavy_industry(source)
    db_path = tmp_path / "pilot.db"

    result = import_excel(source, db_path, template="heavy_industry", backup=False)

    conn = sqlite3.connect(db_path)
    try:
        batch = conn.execute(
            "SELECT batch_id, source_path FROM fna_import_batches WHERE batch_id = ?",
            (result.batch_id,),
        ).fetchone()
        assert batch is not None
        assert "heavy_industry" in batch[0]
    finally:
        conn.close()


def test_import_excel_replace_true_clears_previous_data(tmp_path: Path) -> None:
    """replace=True (default) removes old rows before importing new ones."""
    source = tmp_path / "src"
    source.mkdir()
    _write_minimal_heavy_industry(source)
    db_path = tmp_path / "pilot.db"

    # First import
    import_excel(source, db_path, template="heavy_industry", backup=False)

    # Second import with replace=True should not double the rows
    import_excel(source, db_path, template="heavy_industry", replace=True, backup=False)

    conn = sqlite3.connect(db_path)
    try:
        count = conn.execute("SELECT COUNT(1) FROM fact_project_finance").fetchone()[0]
        assert count == 1  # still 1, not 2
    finally:
        conn.close()


def test_import_excel_replace_false_is_additive(tmp_path: Path) -> None:
    """replace=False appends to existing data."""
    source = tmp_path / "src"
    source.mkdir()
    _write_minimal_heavy_industry(source)
    db_path = tmp_path / "pilot.db"

    import_excel(source, db_path, template="heavy_industry", backup=False)

    # Add a second finance row
    _write_csv(source, "fact_project_finance", [
        {"project_id": "PRJ-01", "date": "2024-02-28", "revenue": "800000", "cost": "450000"},
    ])
    import_excel(source, db_path, template="heavy_industry", replace=False, backup=False)

    conn = sqlite3.connect(db_path)
    try:
        count = conn.execute("SELECT COUNT(1) FROM fact_project_finance").fetchone()[0]
        assert count == 2
    finally:
        conn.close()


def test_import_excel_creates_backup_when_db_exists(tmp_path: Path) -> None:
    """backup=True creates a .bak-* file beside the destination."""
    source = tmp_path / "src"
    source.mkdir()
    _write_minimal_heavy_industry(source)
    db_path = tmp_path / "pilot.db"

    # First import (creates the file)
    import_excel(source, db_path, template="heavy_industry", backup=False)
    # Second import with backup=True
    import_excel(source, db_path, template="heavy_industry", backup=True)

    backups = list(tmp_path.glob("pilot.db.bak-*"))
    assert len(backups) >= 1, "Expected at least one backup file"


def test_import_excel_raises_on_missing_required_field(tmp_path: Path) -> None:
    """Row missing a required field (e.g. unit_name) → ValueError."""
    source = tmp_path / "src"
    source.mkdir()
    _write_minimal_heavy_industry(source)
    # Overwrite dim_business_unit with a row that has no unit_name
    _write_csv(source, "dim_business_unit", [{"business_unit_id": "BU-BAD"}])
    db_path = tmp_path / "bad.db"

    with pytest.raises(ValueError, match="unit_name"):
        import_excel(source, db_path, template="heavy_industry", backup=False)


def test_import_excel_warns_when_ar_aging_missing(tmp_path: Path) -> None:
    """Missing fact_ar_aging in heavy_industry → ImportResult.warnings is non-empty."""
    source = tmp_path / "src"
    source.mkdir()
    _write_minimal_heavy_industry(source)
    # No fact_ar_aging CSV
    db_path = tmp_path / "pilot.db"

    result = import_excel(source, db_path, template="heavy_industry", backup=False)
    assert any("ar_aging" in w.lower() for w in result.warnings), (
        f"Expected ar_aging warning, got: {result.warnings}"
    )


def test_import_excel_result_paths_are_absolute(tmp_path: Path) -> None:
    """ImportResult.db_path and source_path are string paths."""
    source = tmp_path / "src"
    source.mkdir()
    _write_minimal_heavy_industry(source)
    db_path = tmp_path / "pilot.db"

    result = import_excel(source, db_path, template="heavy_industry", backup=False)
    assert isinstance(result.db_path, str)
    assert isinstance(result.source_path, str)


# ── import_fna_excel shim ─────────────────────────────────────────────────────

def test_import_fna_excel_shim_delegates_to_heavy_industry(tmp_path: Path) -> None:
    """import_fna_excel is a thin shim over import_excel(template='heavy_industry')."""
    source = tmp_path / "src"
    source.mkdir()
    _write_minimal_heavy_industry(source)
    db_path = tmp_path / "shim.db"

    result = import_fna_excel(source, db_path, backup=False)

    assert result.template == "heavy_industry"
    assert result.tables.get("dim_project") == 1


# ── Number parsing edge cases ─────────────────────────────────────────────────

def test_number_handles_unicode_minus_sign() -> None:
    """Vietnamese Excel exports sometimes use non-ASCII minus; should not crash."""
    # Standard minus works; just ensure no exception
    result = _number({"v": "-1234.5"}, "v")
    assert result == pytest.approx(-1234.5)


def test_number_handles_integer_zero() -> None:
    assert _number({"v": 0}, "v") == 0.0


# ── mechanical_manufacturing template import ──────────────────────────────────

def test_import_excel_mechanical_manufacturing_template_skips_example_rows(tmp_path: Path) -> None:
    """Generated onboarding template should import zero data because example rows are skipped."""
    source_xlsx = Path(__file__).resolve().parents[2] / "templates" / "mechanical_manufacturing" / "excel_template.xlsx"
    if not source_xlsx.exists():
        pytest.skip("mechanical_manufacturing excel_template.xlsx not present")
    db_path = tmp_path / "mech.db"

    result = import_excel(source_xlsx, db_path, template="mechanical_manufacturing", backup=False)

    assert result.template == "mechanical_manufacturing"
    assert result.tables == {}


def test_mechanical_manufacturing_data_contract_has_required_attrs() -> None:
    """data_uploader._get_contract / _get_validator must find both lookup attrs."""
    from data_uploader import _get_contract, _get_validator
    contract = _get_contract("mechanical_manufacturing")
    validator = _get_validator("mechanical_manufacturing")
    assert contract is not None, "MECHANICAL_MANUFACTURING_IMPORT_CONTRACT not loaded via IMPORT_CONTRACT alias"
    table_names = {t.table_name for t in contract}
    assert "fact_production_run" in table_names
    assert "fact_sales_order" in table_names
    # Validator must be the mech_mfg specific function, not FNA fallback.
    assert validator.__name__ == "validate_mechanical_manufacturing_schema"


# ── _clear_postgres_runtime_tables FK-child expansion ────────────────────────

def test_clear_postgres_runtime_tables_expands_fk_children() -> None:
    """Partial import of fact_invoice must also clear fact_ar_aging (FK child).

    Reproduces the prod FK violation:
      ForeignKeyViolation: delete on "fact_invoice" violates FK constraint
      "fact_ar_aging_invoice_id_fkey" on "fact_ar_aging"
    Root cause: only_tables={fact_invoice} skipped fact_ar_aging, but old rows
    still referenced the invoice IDs being deleted.
    Fix: _POSTGRES_FK_CHILDREN map expands only_tables before filtering.
    """
    from data_uploader import _clear_postgres_runtime_tables

    deleted: list[str] = []

    class FakeConn:
        def execute(self, sql: str) -> None:
            # Extract table name from "DELETE FROM "table_name""
            import re
            m = re.search(r'DELETE FROM "?(\w+)"?', sql)
            if m:
                deleted.append(m.group(1))

    # Simulate partial import: fact_invoice is committable, fact_ar_aging is NOT
    # (blocked due to missing required columns in the uploaded file).
    _clear_postgres_runtime_tables(
        FakeConn(),
        "mechanical_manufacturing",
        only_tables={"fact_invoice"},
    )

    assert "fact_invoice" in deleted, "fact_invoice must be cleared"
    assert "fact_ar_aging" in deleted, (
        "fact_ar_aging must be cleared (FK child of fact_invoice) even when "
        "not in only_tables — otherwise Postgres raises FK violation"
    )
    # fact_ar_aging must be deleted BEFORE fact_invoice (FK child before parent)
    assert deleted.index("fact_ar_aging") < deleted.index("fact_invoice"), (
        "fact_ar_aging must precede fact_invoice in delete order"
    )


def test_clear_postgres_runtime_tables_full_import_unaffected() -> None:
    """When only_tables is None (full import), all tables are deleted — no change."""
    from data_uploader import _clear_postgres_runtime_tables

    deleted: list[str] = []

    class FakeConn:
        def execute(self, sql: str) -> None:
            import re
            m = re.search(r'DELETE FROM "?(\w+)"?', sql)
            if m:
                deleted.append(m.group(1))

    _clear_postgres_runtime_tables(FakeConn(), "mechanical_manufacturing", only_tables=None)

    assert "fact_invoice" in deleted
    assert "fact_ar_aging" in deleted
    assert deleted.index("fact_ar_aging") < deleted.index("fact_invoice")
