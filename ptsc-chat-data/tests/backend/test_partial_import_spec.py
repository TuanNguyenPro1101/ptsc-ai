"""Tests for partial-data-import-spec.md (Workstreams A, B, D).

Acceptance criteria from spec §7:
  A — core_table_empty → block; optional-empty → warn + can_commit=true (when no other blocks).
  B — fk_missing is warn; predicted_dropped_rows count; commit dropped_rows + dropped_total;
       high_drop_ratio warn when >20% rows would be dropped.
  D.1 nhánh 2 — query-time per-sheet message: covered separately in sql_engine tests.
"""
from __future__ import annotations

import sys
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from import_preview import preview_import_source


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_workbook(sheets: dict[str, list[list]]) -> bytes:
    """Create an .xlsx workbook from {sheet_name: [[header...], [row...], ...]}."""
    wb = Workbook()
    wb.remove(wb.active)  # remove default sheet
    for name, rows in sheets.items():
        ws = wb.create_sheet(title=name)
        for row in rows:
            ws.append(row)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _preview(sheets: dict[str, list[list]], tmp_path: Path) -> dict:
    src = tmp_path / "test.xlsx"
    src.write_bytes(_build_workbook(sheets))
    return preview_import_source(
        source_path=src,
        template="heavy_industry",
        file_name="test.xlsx",
        file_size_bytes=src.stat().st_size,
        plan="active",
    )


# ---------------------------------------------------------------------------
# Workstream A — tier classification
# ---------------------------------------------------------------------------

def test_core_table_empty_produces_block(tmp_path: Path) -> None:
    """AC-A.1: An empty core table must produce code='core_table_empty' with severity='block'."""
    # Provide only dim_business_unit (also core). dim_project + fact_project_finance are absent → block.
    payload = _preview(
        {
            "dim_business_unit": [
                ["business_unit_id", "unit_code", "unit_name", "operation_zone"],
                ["BU-001", "OPS", "Operations", "South"],
            ],
        },
        tmp_path,
    )

    core_empty_issues = [i for i in payload["errors"] if i["code"] == "core_table_empty"]
    # dim_project and fact_project_finance are core and absent → 2 block issues
    assert len(core_empty_issues) == 2
    assert all(i["severity"] == "block" for i in core_empty_issues)
    assert payload["summary"]["can_commit"] is False


def test_optional_table_empty_produces_warn(tmp_path: Path) -> None:
    """AC-A.2: An empty optional table must produce code='sheet_empty' with severity='warn'."""
    # Provide all 3 core tables with minimal valid data; leave optional tables absent.
    payload = _preview(
        {
            "dim_business_unit": [
                ["business_unit_id", "unit_code", "unit_name", "operation_zone"],
                ["BU-001", "OPS", "Ops South", "South"],
            ],
            "dim_project": [
                ["project_id", "project_name", "business_unit_id", "start_date", "planned_progress"],
                ["P-001", "Test Project", "BU-001", "2026-01-01", 0.0],
            ],
            "fact_project_finance": [
                ["project_id", "date", "revenue", "cost", "actual_progress"],
                ["P-001", "2026-01-31", 1000000, 800000, 0.35],
            ],
        },
        tmp_path,
    )

    optional_empty_issues = [i for i in payload["errors"] if i["code"] == "sheet_empty"]
    # dim_customer, dim_contract, fact_contract_billing, fact_ar_aging are optional → 4 warns
    assert len(optional_empty_issues) == 4
    assert all(i["severity"] == "warn" for i in optional_empty_issues)
    # No blocks — workspace is ready to commit.
    assert payload["summary"]["block_count"] == 0
    assert payload["summary"]["can_commit"] is True


# ---------------------------------------------------------------------------
# Workstream B — soft-FK drop
# ---------------------------------------------------------------------------

def test_fk_missing_is_warn_not_block(tmp_path: Path) -> None:
    """AC-B.1: fk_missing must have severity='warn' so it does not block commit."""
    payload = _preview(
        {
            "dim_business_unit": [
                ["business_unit_id", "unit_code", "unit_name", "operation_zone"],
                ["BU-001", "OPS", "Ops South", "South"],
            ],
            "dim_project": [
                ["project_id", "project_name", "business_unit_id", "start_date", "planned_progress"],
                ["P-001", "Real Project", "BU-001", "2026-01-01", 0.0],
            ],
            "fact_project_finance": [
                ["project_id", "date", "revenue", "cost", "actual_progress"],
                # P-999 does not exist in dim_project → fk_missing warn
                ["P-999", "2026-01-31", 500000, 400000, 0.20],
            ],
        },
        tmp_path,
    )

    fk_issues = [i for i in payload["errors"] if i["code"] == "fk_missing"]
    assert fk_issues, "Expected at least one fk_missing issue"
    assert all(i["severity"] == "warn" for i in fk_issues), "fk_missing must be warn, not block"


def test_predicted_dropped_rows_count(tmp_path: Path) -> None:
    """AC-B.2: predicted_dropped_rows must report the exact count of orphan fact rows per sheet."""
    payload = _preview(
        {
            "dim_business_unit": [
                ["business_unit_id", "unit_code", "unit_name", "operation_zone"],
                ["BU-001", "OPS", "Ops South", "South"],
            ],
            "dim_project": [
                ["project_id", "project_name", "business_unit_id", "start_date", "planned_progress"],
                ["P-001", "Project A", "BU-001", "2026-01-01", 0.0],
                ["P-002", "Project B", "BU-001", "2026-02-01", 0.0],
            ],
            "fact_project_finance": [
                ["project_id", "date", "revenue", "cost", "actual_progress"],
                ["P-001", "2026-01-31", 1000000, 800000, 0.40],   # valid
                ["P-002", "2026-01-31", 500000, 400000, 0.20],    # valid
                ["P-999", "2026-01-31", 200000, 180000, 0.10],    # orphan → 1 drop
            ],
        },
        tmp_path,
    )

    dropped = payload.get("predicted_dropped_rows", {})
    assert dropped.get("fact_project_finance") == 1, f"Expected 1 predicted drop, got: {dropped}"


def test_high_drop_ratio_warn_when_over_20_percent(tmp_path: Path) -> None:
    """AC-B.4: high_drop_ratio warn is emitted when >20% of fact rows are orphans."""
    # dim_project has 1 valid key (P-001). fact_project_finance has 1 valid + 4 orphans → 80% drop.
    payload = _preview(
        {
            "dim_business_unit": [
                ["business_unit_id", "unit_code", "unit_name", "operation_zone"],
                ["BU-001", "OPS", "Ops South", "South"],
            ],
            "dim_project": [
                ["project_id", "project_name", "business_unit_id", "start_date", "planned_progress"],
                ["P-001", "Only Real Project", "BU-001", "2026-01-01", 0.0],
            ],
            "fact_project_finance": [
                ["project_id", "date", "revenue", "cost", "actual_progress"],
                ["P-001", "2026-01-31", 1000000, 800000, 0.40],   # valid
                ["P-999", "2026-01-31", 200000, 180000, 0.10],    # orphan
                ["P-998", "2026-01-31", 200000, 180000, 0.10],    # orphan
                ["P-997", "2026-01-31", 200000, 180000, 0.10],    # orphan
                ["P-996", "2026-01-31", 200000, 180000, 0.10],    # orphan
                # 4/5 = 80% orphan → exceeds 20% threshold
            ],
        },
        tmp_path,
    )

    high_drop_issues = [i for i in payload["errors"] if i["code"] == "high_drop_ratio"]
    assert high_drop_issues, "Expected high_drop_ratio warn to be emitted"
    assert high_drop_issues[0]["severity"] == "warn"

    dropped = payload.get("predicted_dropped_rows", {})
    assert dropped.get("fact_project_finance") == 4


def test_high_drop_ratio_not_emitted_when_under_threshold(tmp_path: Path) -> None:
    """high_drop_ratio must NOT be emitted when ≤20% of fact rows are orphans."""
    # 1/5 = 20% — exactly at threshold, not over. No warn expected.
    payload = _preview(
        {
            "dim_business_unit": [
                ["business_unit_id", "unit_code", "unit_name", "operation_zone"],
                ["BU-001", "OPS", "Ops South", "South"],
            ],
            "dim_project": [
                ["project_id", "project_name", "business_unit_id", "start_date", "planned_progress"],
                ["P-001", "A", "BU-001", "2026-01-01", 0.0],
                ["P-002", "B", "BU-001", "2026-02-01", 0.0],
                ["P-003", "C", "BU-001", "2026-03-01", 0.0],
                ["P-004", "D", "BU-001", "2026-04-01", 0.0],
            ],
            "fact_project_finance": [
                ["project_id", "date", "revenue", "cost", "actual_progress"],
                ["P-001", "2026-01-31", 1000000, 800000, 0.40],
                ["P-002", "2026-01-31", 500000, 400000, 0.20],
                ["P-003", "2026-01-31", 300000, 200000, 0.30],
                ["P-004", "2026-01-31", 200000, 100000, 0.50],
                ["P-999", "2026-01-31", 100000, 80000, 0.10],   # orphan — 1/5 = 20%, not > 20%
            ],
        },
        tmp_path,
    )

    high_drop_issues = [i for i in payload["errors"] if i["code"] == "high_drop_ratio"]
    assert not high_drop_issues, "high_drop_ratio must not fire at exactly 20%"


# ---------------------------------------------------------------------------
# Workstream B — FK inference scope (CTO review fix)
# ---------------------------------------------------------------------------

def test_fk_inference_excludes_non_imported_targets() -> None:
    """FK validation must only cover references whose target is itself an import sheet.

    heavy_industry has dim_project.project_manager_id -> dim_employee and
    dim_contract.service_type_id -> dim_service_type; neither target is imported,
    so they must NOT appear as foreign_keys (else preview false-flags fk_missing
    and predicted_dropped_rows mismatches the commit, which never drops dim rows).
    """
    from import_specs import build_import_table_specs

    for template in (
        "heavy_industry",
        "commerce_logistics",
        "real_estate_services",
        "mechanical_manufacturing",
    ):
        specs = build_import_table_specs(template)
        import_tables = {s.table_name for s in specs}
        for spec in specs:
            for fk in spec.foreign_keys:
                assert fk.target_table in import_tables, (
                    f"{template}: {spec.table_name}.{fk.column_name} references "
                    f"non-imported table '{fk.target_table}'"
                )

    heavy = {s.table_name: s for s in build_import_table_specs("heavy_industry")}
    dim_project_fk_cols = {fk.column_name for fk in heavy["dim_project"].foreign_keys}
    dim_contract_fk_cols = {fk.column_name for fk in heavy["dim_contract"].foreign_keys}
    assert "project_manager_id" not in dim_project_fk_cols
    assert "service_type_id" not in dim_contract_fk_cols


def test_non_imported_fk_column_not_flagged_in_preview(tmp_path: Path) -> None:
    """A dim row carrying a reference to a non-imported table must not raise fk_missing."""
    payload = _preview(
        {
            "dim_business_unit": [
                ["business_unit_id", "unit_code", "unit_name", "operation_zone"],
                ["BU-001", "OPS", "Ops South", "South"],
            ],
            "dim_project": [
                # project_manager_id -> dim_employee (NOT imported): must be ignored
                ["project_id", "project_name", "business_unit_id", "project_manager_id", "start_date", "planned_progress"],
                ["P-001", "Project A", "BU-001", "PM_GHOST", "2026-01-01", 0.0],
            ],
            "fact_project_finance": [
                ["project_id", "date", "revenue", "cost", "actual_progress"],
                ["P-001", "2026-01-31", 1000000, 800000, 0.40],
            ],
        },
        tmp_path,
    )

    fk_issues = [i for i in payload["errors"] if i["code"] == "fk_missing"]
    assert not fk_issues, f"Non-imported FK target must not flag fk_missing, got: {fk_issues}"
    assert "dim_project" not in payload.get("predicted_dropped_rows", {})
