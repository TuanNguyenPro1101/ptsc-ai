"""Tests for sprint/partial-import-capability.

Gate requirements:
1. Partial commit: file with only fact_sales fully mapped → imports fact_sales; skips
   dim_* with missing required columns; second import of dim_product does NOT wipe fact_sales.
2. Column-level guardrail: table has rows but required column all-NULL → treated as
   'chưa đủ dữ liệu', _maybe_empty_table_insight returns guidance.
3. Answerable-not-lying: metric whose table has rows but required column NULL → locked,
   not answerable in data-coverage (get_column_coverage_map).
4. Downstream: _has_workspace_data and build_org_readiness unaffected by partial import
   when primary fact table is present.
"""

from __future__ import annotations

import sqlite3
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import asyncio

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


# ─── helpers ────────────────────────────────────────────────────────────────


def _make_source(sha: str = "abc123", file_name: str = "test.xlsx", path: str = "/tmp/test.xlsx"):
    from agents.excel_schema_import import SourceFile
    return SourceFile(file_name=file_name, path=Path(path), file_size_bytes=100, sha256=sha)


def _make_plan(sha: str = "abc123", sheets: list[dict] | None = None) -> dict:
    return {
        "files": [{"file_name": "test.xlsx", "file_sha256": sha, "sheets": sheets or []}],
    }


def _make_sheet_plan(target_table: str, column_mappings: list[dict]) -> dict:
    return {
        "source_sheet": "Sheet1",
        "target_table": target_table,
        "header_row_index": 0,
        "column_mappings": column_mappings,
    }


# ─── Task A: _canonical_tables_from_plan classification ─────────────────────


def test_canonical_tables_committable_when_all_required_mapped():
    """Table with all required columns mapped → in committable_tables."""
    import agents.excel_schema_import as agent
    from agents.excel_schema_import import _canonical_tables_from_plan
    from import_specs import build_import_table_specs

    template = "mechanical_manufacturing"
    specs = {s.table_name: s for s in build_import_table_specs(template)}
    spec = specs.get("fact_production_run")
    if spec is None:
        pytest.skip("fact_production_run not in mechanical_manufacturing specs")

    required_cols = [c.column_name for c in spec.columns if c.required]
    if not required_cols:
        pytest.skip("no required columns on fact_production_run")

    column_mappings = [
        {"source_column": f"col_{i}", "target_column": col}
        for i, col in enumerate(required_cols)
    ]
    sheet_plan = _make_sheet_plan("fact_production_run", column_mappings)
    plan = _make_plan(sheets=[sheet_plan])
    source = _make_source()

    # Mock 1 valid row: use type-appropriate values so M1 numeric guard doesn't fire.
    # "col_i" is the source column name; after mapping it becomes required_cols[i].
    required_col_specs = {c.column_name: c for c in spec.columns if c.required}
    valid_row = {
        f"col_{i}": (1.0 if required_col_specs.get(col, None) and required_col_specs[col].data_type in {"float", "int", "number", "integer"} else f"val_{i}")
        for i, col in enumerate(required_cols)
    }
    with patch.object(agent, "_rows_from_sheet", return_value=[valid_row]):
        tables, block_issues, committable, skipped = _canonical_tables_from_plan(plan, [source], template)
    assert "fact_production_run" in committable, f"Expected committable, skipped={skipped}"


def test_canonical_tables_skipped_when_required_missing():
    """Table missing a required column → in skipped_tables, NOT in committable_tables."""
    from agents.excel_schema_import import _canonical_tables_from_plan
    from import_specs import build_import_table_specs

    template = "mechanical_manufacturing"
    specs = {s.table_name: s for s in build_import_table_specs(template)}
    spec = specs.get("fact_production_run")
    if spec is None:
        pytest.skip("fact_production_run not in mechanical_manufacturing specs")

    required_cols = [c.column_name for c in spec.columns if c.required]
    if len(required_cols) < 2:
        pytest.skip("need ≥2 required columns to test partial mapping")

    # Map only the first required column, intentionally skipping the rest
    column_mappings = [{"source_column": "col_0", "target_column": required_cols[0]}]
    sheet_plan = _make_sheet_plan("fact_production_run", column_mappings)
    plan = _make_plan(sheets=[sheet_plan])
    source = _make_source()

    tables, block_issues, committable, skipped = _canonical_tables_from_plan(plan, [source], template)

    assert "fact_production_run" not in committable, "Table with missing required columns must not be committable"
    assert any(s.get("table") == "fact_production_run" for s in skipped)
    assert any(s.get("reason") == "missing_required_columns" for s in skipped)


def test_canonical_tables_file_checksum_missing_goes_to_block_issues():
    """File checksum not in sources → block_issues, table appears in skipped."""
    from agents.excel_schema_import import _canonical_tables_from_plan

    plan = _make_plan(sha="WRONG_HASH", sheets=[_make_sheet_plan("fact_production_run", [])])
    source = _make_source(sha="CORRECT_HASH")

    tables, block_issues, committable, skipped = _canonical_tables_from_plan(
        plan, [source], "mechanical_manufacturing"
    )
    assert any(i.get("code") == "file_checksum_missing" for i in block_issues)
    assert "fact_production_run" not in committable


def test_can_commit_true_when_one_table_committable():
    """build_preview_payload: can_commit=True even when some tables are skipped."""
    import agents.excel_schema_import as agent
    from agents.excel_schema_import import _canonical_tables_from_plan
    from import_specs import build_import_table_specs

    template = "mechanical_manufacturing"
    specs = {s.table_name: s for s in build_import_table_specs(template)}

    # Map all required columns for fact_production_run
    spec = specs.get("fact_production_run")
    if spec is None:
        pytest.skip()
    required_cols = [c.column_name for c in spec.columns if c.required]
    if not required_cols:
        pytest.skip()
    col_maps_ok = [{"source_column": f"c{i}", "target_column": col} for i, col in enumerate(required_cols)]

    # Also include dim_machine with NO required columns mapped → skipped
    sheets = [
        _make_sheet_plan("fact_production_run", col_maps_ok),
        _make_sheet_plan("dim_machine", []),  # no mappings → skipped
    ]
    plan = _make_plan(sheets=sheets)
    source = _make_source()

    required_col_specs = {c.column_name: c for c in spec.columns if c.required}
    valid_row = {
        f"c{i}": (1.0 if required_col_specs.get(col, None) and required_col_specs[col].data_type in {"float", "int", "number", "integer"} else f"val_{i}")
        for i, col in enumerate(required_cols)
    }
    with patch.object(agent, "_rows_from_sheet", return_value=[valid_row]):
        _, _, committable, skipped = _canonical_tables_from_plan(plan, [source], template)
    assert "fact_production_run" in committable
    assert len(skipped) >= 1
    assert len(committable) >= 1


# ─── Task A: import_excel selective replace ──────────────────────────────────


def test_import_excel_selective_replace_preserves_other_tables(tmp_path):
    """Partial import: importing fact_production_run should NOT wipe dim_machine data."""
    from data_uploader import _clear_runtime_tables

    db = tmp_path / "test.db"
    conn = sqlite3.connect(str(db))

    # Minimal schema for mechanical_manufacturing tables
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS dim_machine (machine_code TEXT PRIMARY KEY, machine_name TEXT);
        CREATE TABLE IF NOT EXISTS fact_production_run (run_date TEXT, machine_code TEXT, actual_qty REAL);
        CREATE TABLE IF NOT EXISTS dim_product (sku TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS dim_customer (customer_code TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS dim_bom (sku TEXT, machine_code TEXT, PRIMARY KEY(sku, machine_code));
        CREATE TABLE IF NOT EXISTS fact_downtime (incident_date TEXT, machine_code TEXT, duration_minutes REAL);
        CREATE TABLE IF NOT EXISTS fact_inventory_on_hand (snapshot_date TEXT, sku TEXT, qty_on_hand REAL);
        CREATE TABLE IF NOT EXISTS fact_sales_order (order_date TEXT, order_id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS fact_invoice (invoice_id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS fact_ar_aging (snapshot_date TEXT, customer_code TEXT);
    """)
    conn.execute("INSERT INTO dim_machine VALUES ('M1', 'Máy tiện 1')")
    conn.execute("INSERT INTO fact_production_run VALUES ('2024-01-01', 'M1', 100.0)")
    conn.commit()

    # Selective replace: only clear fact_production_run
    _clear_runtime_tables(conn, "mechanical_manufacturing", only_tables={"fact_production_run"})
    conn.commit()

    # dim_machine data must be preserved
    row = conn.execute("SELECT * FROM dim_machine").fetchone()
    assert row is not None, "dim_machine data was wiped — selective replace violated"

    # fact_production_run was cleared
    row = conn.execute("SELECT * FROM fact_production_run").fetchone()
    assert row is None, "fact_production_run should have been cleared"

    conn.close()


def test_second_partial_import_does_not_wipe_first_import(tmp_path):
    """Import 1 (fact_production_run) then import 2 (dim_machine) → fact_production_run preserved."""
    from data_uploader import _clear_runtime_tables

    db = tmp_path / "test.db"
    conn = sqlite3.connect(str(db))
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS dim_machine (machine_code TEXT PRIMARY KEY, machine_name TEXT);
        CREATE TABLE IF NOT EXISTS fact_production_run (run_date TEXT, machine_code TEXT, actual_qty REAL);
        CREATE TABLE IF NOT EXISTS dim_product (sku TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS dim_customer (customer_code TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS dim_bom (sku TEXT, machine_code TEXT, PRIMARY KEY(sku, machine_code));
        CREATE TABLE IF NOT EXISTS fact_downtime (incident_date TEXT, machine_code TEXT, duration_minutes REAL);
        CREATE TABLE IF NOT EXISTS fact_inventory_on_hand (snapshot_date TEXT, sku TEXT, qty_on_hand REAL);
        CREATE TABLE IF NOT EXISTS fact_sales_order (order_date TEXT, order_id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS fact_invoice (invoice_id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS fact_ar_aging (snapshot_date TEXT, customer_code TEXT);
    """)

    # Import 1: fact_production_run
    conn.execute("INSERT INTO fact_production_run VALUES ('2024-01-01', 'M1', 100.0)")
    conn.commit()

    # Import 2: only dim_machine (selective)
    _clear_runtime_tables(conn, "mechanical_manufacturing", only_tables={"dim_machine"})
    conn.execute("INSERT INTO dim_machine VALUES ('M1', 'Máy tiện 1')")
    conn.commit()

    # fact_production_run from import 1 must still be there
    row = conn.execute("SELECT * FROM fact_production_run").fetchone()
    assert row is not None, "fact_production_run was wiped by import 2 — violates partial import spec"

    conn.close()


# ─── Task B: Column-level coverage (get_column_coverage_map) ────────────────


def test_get_column_coverage_map_detects_all_null_required_column(tmp_path):
    """Table with rows but required column all-NULL → column has_data=False."""
    from readiness import get_column_coverage_map
    from import_specs import build_import_table_specs

    template = "mechanical_manufacturing"
    specs = {s.table_name: s for s in build_import_table_specs(template)}
    spec = specs.get("fact_production_run")
    if spec is None:
        pytest.skip()
    required_cols = [c.column_name for c in spec.columns if c.required]
    if not required_cols:
        pytest.skip("no required columns")

    db = tmp_path / "test.db"
    conn = sqlite3.connect(str(db))
    # Create table with one required column always NULL
    col_defs = ", ".join(f"{c.column_name} TEXT" for c in spec.columns)
    conn.execute(f"CREATE TABLE IF NOT EXISTS fact_production_run ({col_defs})")
    # Insert row where all required columns are NULL
    conn.execute("INSERT INTO fact_production_run DEFAULT VALUES")
    conn.commit()
    conn.close()

    with patch("readiness.settings") as mock_settings:
        mock_settings.DATA_CONNECTOR = "sqlite"
        coverage = get_column_coverage_map(
            org_id="test",
            template_slug=template,
            active_sqlite_db_path=str(db),
        )

    table_cov = coverage.get("fact_production_run", {})
    # All required columns should be False (all NULL)
    for col in required_cols:
        assert col in table_cov, f"Required column {col} missing from coverage"
        assert table_cov[col] is False, f"Column {col} should be False (all NULL) but got True"


def test_get_column_coverage_map_returns_true_when_has_data(tmp_path):
    """Table with non-null required column values → column has_data=True."""
    from readiness import get_column_coverage_map
    from import_specs import build_import_table_specs

    template = "mechanical_manufacturing"
    specs = {s.table_name: s for s in build_import_table_specs(template)}
    spec = specs.get("dim_machine")
    if spec is None:
        pytest.skip()
    required_cols = [c.column_name for c in spec.columns if c.required]
    if not required_cols:
        pytest.skip()

    db = tmp_path / "test.db"
    conn = sqlite3.connect(str(db))
    col_defs = ", ".join(f"{c.column_name} TEXT" for c in spec.columns)
    conn.execute(f"CREATE TABLE IF NOT EXISTS dim_machine ({col_defs})")
    # Insert a row with non-null values for required columns
    vals = {c: f"val_{c}" for c in required_cols}
    cols_str = ", ".join(vals.keys())
    placeholders = ", ".join(["?" for _ in vals])
    conn.execute(f"INSERT INTO dim_machine ({cols_str}) VALUES ({placeholders})", list(vals.values()))
    conn.commit()
    conn.close()

    with patch("readiness.settings") as mock_settings:
        mock_settings.DATA_CONNECTOR = "sqlite"
        coverage = get_column_coverage_map(
            org_id="test",
            template_slug=template,
            active_sqlite_db_path=str(db),
        )

    table_cov = coverage.get("dim_machine", {})
    for col in required_cols:
        assert table_cov.get(col) is True, f"Column {col} should be True but got {table_cov.get(col)}"


# ─── Task B: Column-level guardrail (_maybe_empty_table_insight) ─────────────


def test_guardrail_triggers_for_all_null_required_column(tmp_path):
    """Table has rows but required column all-NULL → insight returned (not None)."""
    import routers._query_pipeline as qp

    db = tmp_path / "guardrail_test.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE fact_production_run (machine_code TEXT, actual_qty REAL, run_date TEXT)")
    conn.execute("INSERT INTO fact_production_run (actual_qty, run_date) VALUES (100, '2024-01-01')")
    conn.commit()
    conn.close()

    access_context = {"org_id": "test_org", "role": "admin"}
    org = {"industry": "mechanical_manufacturing"}

    with patch.object(qp, "_required_columns_for_table", return_value=["machine_code"]):
        with patch("routers._query_pipeline.settings") as mock_settings:
            mock_settings.DATA_CONNECTOR = "sqlite"
            result = asyncio.run(qp._maybe_empty_table_insight(
                tables_used=["fact_production_run"],
                db_path=str(db),
                access_context=access_context,
                org=org,
            ))

    assert result is not None, "Guardrail should trigger for all-NULL required column"
    assert result.summary, "Guardrail insight must have summary text"


def test_guardrail_returns_none_for_valid_data(tmp_path):
    """Table has rows AND required columns are non-null → guardrail does NOT trigger."""
    import routers._query_pipeline as qp

    db = tmp_path / "valid_test.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE fact_production_run (machine_code TEXT, actual_qty REAL)")
    conn.execute("INSERT INTO fact_production_run VALUES ('M1', 100.0)")
    conn.commit()
    conn.close()

    access_context = {"org_id": "test_org", "role": "admin"}
    org = {"industry": "mechanical_manufacturing"}

    with patch.object(qp, "_required_columns_for_table", return_value=["machine_code"]):
        with patch("routers._query_pipeline.settings") as mock_settings:
            mock_settings.DATA_CONNECTOR = "sqlite"
            result = asyncio.run(qp._maybe_empty_table_insight(
                tables_used=["fact_production_run"],
                db_path=str(db),
                access_context=access_context,
                org=org,
            ))

    assert result is None, "Guardrail should not trigger when data is valid"


def test_guardrail_skipped_for_trial_role():
    """Trial role → guardrail returns None immediately (keeps trial experience unchanged)."""
    import routers._query_pipeline as qp

    access_context = {"org_id": "trial_org", "role": "trial"}
    result = asyncio.run(qp._maybe_empty_table_insight(
        tables_used=["fact_sales"],
        db_path="/dev/null",
        access_context=access_context,
        org={"industry": "commerce_logistics"},
    ))
    assert result is None


# ─── Task C: Answerable-not-lying (column-level data-coverage) ───────────────


def test_effectively_populated_false_when_required_col_all_null(tmp_path):
    """get_column_coverage_map: table with rows but all-null required column → effectively not populated."""
    from readiness import get_column_coverage_map, get_populated_tables_map
    from import_specs import build_import_table_specs

    template = "mechanical_manufacturing"
    specs = {s.table_name: s for s in build_import_table_specs(template)}
    spec = specs.get("fact_production_run")
    if spec is None:
        pytest.skip()
    required_cols = [c.column_name for c in spec.columns if c.required]
    if not required_cols:
        pytest.skip()

    db = tmp_path / "test.db"
    conn = sqlite3.connect(str(db))
    col_defs = ", ".join(f"{c.column_name} TEXT" for c in spec.columns)
    conn.execute(f"CREATE TABLE fact_production_run ({col_defs})")
    # Row exists but required columns are NULL
    conn.execute("INSERT INTO fact_production_run DEFAULT VALUES")
    conn.commit()
    conn.close()

    with patch("readiness.settings") as mock_settings:
        mock_settings.DATA_CONNECTOR = "sqlite"
        populated = get_populated_tables_map(
            org_id="test", template_slug=template, active_sqlite_db_path=str(db)
        )
        col_coverage = get_column_coverage_map(
            org_id="test", template_slug=template, active_sqlite_db_path=str(db)
        )

    # Table has rows → table-level says populated
    assert populated.get("fact_production_run") is True, "Table should have rows"

    # Column-level coverage says required column has no non-null data
    table_col_cov = col_coverage.get("fact_production_run", {})
    assert any(not v for v in table_col_cov.values()), "At least one required column should be all-NULL"

    # The effective check: not all required columns have data → NOT effectively populated
    effectively_populated = all(table_col_cov.values()) if table_col_cov else populated.get("fact_production_run", False)
    assert not effectively_populated, "Table with all-NULL required columns must NOT be effectively populated"


# ─── Downstream: readiness not broken by partial import ──────────────────────


def test_readiness_reports_has_data_when_primary_fact_present(tmp_path):
    """_has_workspace_data checks only primary fact tables → True even if dim tables missing."""
    from readiness import _has_workspace_data

    db = tmp_path / "partial.db"
    conn = sqlite3.connect(str(db))
    # Create only the primary fact table (as would happen in partial import)
    conn.execute("CREATE TABLE fact_production_run (run_date TEXT, actual_qty REAL)")
    conn.execute("INSERT INTO fact_production_run VALUES ('2024-01-01', 100.0)")
    conn.commit()
    conn.close()

    with patch("readiness.settings") as mock_settings:
        mock_settings.DATA_CONNECTOR = "sqlite"
        result = _has_workspace_data(
            org_id="test",
            template_slug="mechanical_manufacturing",
            active_sqlite_db_path=str(db),
        )

    assert result is True, "_has_workspace_data should return True when primary fact table has data"


def test_build_org_readiness_is_ready_with_partial_import():
    """build_org_readiness returns is_ready=True when primary fact table present (partial import)."""
    from readiness import build_org_readiness

    org = {
        "org_id": "test_org",
        "industry": "mechanical_manufacturing",
        "plan": "growth",
        "active_sqlite_db_path": "/some/path.db",
        "active_imported_at": "2024-01-01T00:00:00Z",
        "updated_at": "2024-01-01T00:00:00Z",
    }

    with patch("readiness._has_workspace_data", return_value=True):
        with patch("readiness.settings") as mock_settings:
            mock_settings.PUBLIC_DEMO_MODE = False
            mock_settings.DATA_CONNECTOR = "sqlite"
            result = build_org_readiness(org)

    assert result["is_ready"] is True, "build_org_readiness should be ready when primary fact table exists"
    assert result["has_data"] is True


# ─── Downstream: briefing engine graceful with missing tables ────────────────


def test_briefing_returns_none_value_when_table_empty():
    """build_metric_snapshot: returns value=None (not crash) when table has no data."""
    import briefing_engine as be

    async def _run():
        async def _fake_fetchone(db_path, sql, access_context):
            return None

        with patch.object(be, "_fetch_data_as_of", new=_fake_fetchone):
            with patch.object(be, "resolve_workspace_db_path", return_value="/dev/null"):
                spec = list(be.METRIC_SPECS.values())[0]
                return await be.build_metric_snapshot(
                    metric_name=spec.name,
                    org={"org_id": "test", "industry": "heavy_industry"},
                    access_context={"org_id": "test", "role": "admin"},
                )

    result = asyncio.run(_run())
    assert result.value is None, "briefing should return None value when table is empty (not crash)"


# ─── Cache version bumped ─────────────────────────────────────────────────────


def test_cache_key_version_bumped():
    """CACHE_KEY_VERSION must stay bumped past the pre-partial-import baseline (sql-v50).
    Asserts the numeric version only climbs, so routine cache bumps don't break this."""
    import re
    from cache import CACHE_KEY_VERSION
    # The old version was "sql-v50-premium-web-search-agent"
    assert CACHE_KEY_VERSION != "sql-v50-premium-web-search-agent", "CACHE_KEY_VERSION must be bumped"
    match = re.search(r"sql-v(\d+)", CACHE_KEY_VERSION)
    assert match and int(match.group(1)) >= 51, f"expected sql-v51 or later; got {CACHE_KEY_VERSION!r}"
