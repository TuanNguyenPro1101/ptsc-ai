"""F6 (dev brief 2026-07-11) — a manual column mapping onto fact_ar_aging.days_outstanding
must not silently resolve to 0 for every row.

Two-part fix:
  1. days_outstanding / outstanding_amount are now required_override columns
     (templates/mechanical_manufacturing/import_meta.yml), so leaving the source column
     unmapped blocks the table at preview/commit instead of defaulting silently.
  2. A required numeric column that IS mapped but resolves to 0 on every row (>=3 rows)
     is treated as a suspicious/failed mapping and blocks the table too (M6 guard in
     _canonical_tables_from_plan, agents/excel_schema_import.py).

Positive case: a correctly mapped days_outstanding commits with the real values, end to
end through the SQLite ingest (data_uploader.import_excel) — the number-integrity contract
requires proving the valid path still emits real numbers, not just that the bad path abstains.
"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
from pathlib import Path

from openpyxl import Workbook

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agents.excel_schema_import import (
    _build_plan_payload,
    _load_sources,
    _profile_sheet,
    materialize_canonical_dir,
)
from data_uploader import import_excel
from import_specs import build_import_table_specs

_AR_HEADERS = ["Ma khach hang", "So hoa don", "Ngay chot so", "days_past_due", "So tien con no", "Nhom tuoi no"]


def _ar_rows(days_values: list[int]) -> list[list]:
    rows = [_AR_HEADERS]
    for i, days in enumerate(days_values, start=1):
        rows.append([f"CUST-01", f"INV-{i:03d}", "2026-05-31", days, 27618000 + i, "31-60"])
    return rows


def _write_workbook(path: Path, ar_rows: list[list], include_customers: bool = False) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "AR Aging"
    for row in ar_rows:
        sheet.append(row)
    if include_customers:
        cust = workbook.create_sheet("Customers")
        cust.append(["Ma khach hang", "Ten khach hang"])
        cust.append(["CUST-01", "Cong ty A"])
    workbook.save(path)


def _build_ar_plan(ar_rows: list[list], *, map_days_outstanding: bool) -> tuple[dict, list]:
    specs = build_import_table_specs("mechanical_manufacturing")
    sheet_profile = _profile_sheet(
        rows=ar_rows, source_sheet="AR Aging", template="mechanical_manufacturing", template_specs=specs,
    )
    plan = _build_plan_payload(
        template="mechanical_manufacturing", description="", org_id="org-test", profiles=[
            {"file_name": "f.xlsx", "file_sha256": "abc", "file_size_bytes": 1, "sheets": [sheet_profile]}
        ],
    )
    plan["files"][0]["sheets"][0]["target_table"] = "fact_ar_aging"
    if map_days_outstanding:
        for cm in plan["files"][0]["sheets"][0]["column_mappings"]:
            if cm["source_column"] == "days past due":
                cm["target_column"] = "days_outstanding"
                cm["decision_status"] = "confirmed"
    return plan, specs


def test_unmapped_days_outstanding_blocks_fact_ar_aging_commit(tmp_path) -> None:
    ar_rows = _ar_rows([45, 12, 90])
    plan, _ = _build_ar_plan(ar_rows, map_days_outstanding=False)

    workbook_path = tmp_path / "ar.xlsx"
    _write_workbook(workbook_path, ar_rows)
    sources = _load_sources([{"path": str(workbook_path), "file_name": "ar.xlsx"}])
    plan["files"][0]["file_sha256"] = sources[0].sha256

    canonical_dir, block_issues, committable, skipped = materialize_canonical_dir(
        plan, sources, "mechanical_manufacturing", tmp_path / "canonical", allow_partial=True,
    )

    assert "fact_ar_aging" not in committable
    assert any(s["table"] == "fact_ar_aging" and s["reason"] == "missing_required_columns" for s in skipped)
    assert not (canonical_dir / "fact_ar_aging.csv").exists() or "fact_ar_aging" not in committable


def test_mapped_but_all_zero_days_outstanding_blocks_commit(tmp_path) -> None:
    ar_rows = _ar_rows([0, 0, 0])
    plan, _ = _build_ar_plan(ar_rows, map_days_outstanding=True)

    workbook_path = tmp_path / "ar.xlsx"
    _write_workbook(workbook_path, ar_rows)
    sources = _load_sources([{"path": str(workbook_path), "file_name": "ar.xlsx"}])
    plan["files"][0]["file_sha256"] = sources[0].sha256

    canonical_dir, block_issues, committable, skipped = materialize_canonical_dir(
        plan, sources, "mechanical_manufacturing", tmp_path / "canonical", allow_partial=True,
    )

    assert "fact_ar_aging" not in committable
    skip_entry = next((s for s in skipped if s["table"] == "fact_ar_aging"), None)
    assert skip_entry is not None
    assert skip_entry["reason"] == "required_numeric_column_all_zero"
    assert "days_outstanding" in skip_entry["missing_columns"]
    assert any(
        issue["code"] == "required_numeric_column_all_zero" and issue["severity"] == "block"
        for issue in block_issues
    )


def test_correctly_mapped_days_outstanding_commits_real_values_end_to_end(tmp_path) -> None:
    ar_rows = _ar_rows([45, 12, 90])
    plan, _ = _build_ar_plan(ar_rows, map_days_outstanding=True)

    workbook_path = tmp_path / "ar.xlsx"
    _write_workbook(workbook_path, ar_rows, include_customers=True)
    # Re-profile with the customers sheet included and re-map target tables.
    specs = build_import_table_specs("mechanical_manufacturing")
    sources = _load_sources([{"path": str(workbook_path), "file_name": "ar.xlsx"}])
    ar_profile = _profile_sheet(rows=ar_rows, source_sheet="AR Aging", template="mechanical_manufacturing", template_specs=specs)
    cust_rows = [["Ma khach hang", "Ten khach hang"], ["CUST-01", "Cong ty A"]]
    cust_profile = _profile_sheet(rows=cust_rows, source_sheet="Customers", template="mechanical_manufacturing", template_specs=specs)
    plan = _build_plan_payload(
        template="mechanical_manufacturing", description="", org_id="org-test", profiles=[
            {"file_name": "f.xlsx", "file_sha256": sources[0].sha256, "file_size_bytes": 1, "sheets": [ar_profile, cust_profile]}
        ],
    )
    for sheet_plan in plan["files"][0]["sheets"]:
        if sheet_plan["source_sheet"] == "AR Aging":
            sheet_plan["target_table"] = "fact_ar_aging"
            for cm in sheet_plan["column_mappings"]:
                if cm["source_column"] == "days past due":
                    cm["target_column"] = "days_outstanding"
                    cm["decision_status"] = "confirmed"
        elif sheet_plan["source_sheet"] == "Customers":
            sheet_plan["target_table"] = "dim_customer"

    canonical_dir, block_issues, committable, skipped = materialize_canonical_dir(
        plan, sources, "mechanical_manufacturing", tmp_path / "canonical", allow_partial=True,
    )
    assert "fact_ar_aging" in committable
    assert "dim_customer" in committable
    assert skipped == []

    db_path = tmp_path / "test.db"
    result = import_excel(
        canonical_dir, db_path, template="mechanical_manufacturing", replace=True, backup=False,
        tables_to_replace=committable,
    )
    assert result.tables.get("fact_ar_aging") == 3

    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute("SELECT days_outstanding FROM fact_ar_aging ORDER BY invoice_id").fetchall()
    finally:
        conn.close()
    assert sorted(r[0] for r in rows) == [12, 45, 90]
