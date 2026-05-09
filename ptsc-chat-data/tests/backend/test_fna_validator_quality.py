"""Data-quality checks for the F&A source validator (P1/C1).

Builds a tiny SQLite DB matching the FNA Excel-import schema, injects FK /
value-range / null violations, and verifies the validator surfaces them.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _load_validator_module():
    script_path = ROOT / "scripts" / "validate_fna_source.py"
    spec = importlib.util.spec_from_file_location("_fna_validator_under_test", script_path)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    assert spec and spec.loader
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


validator_module = _load_validator_module()


def _seed_clean_db(db_path: Path) -> None:
    """Build a minimal but contract-compliant FNA Excel-shape DB."""
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE dim_business_unit (
                business_unit_id TEXT PRIMARY KEY,
                unit_name TEXT NOT NULL
            );
            CREATE TABLE dim_customer (
                customer_id TEXT PRIMARY KEY,
                customer_name TEXT NOT NULL
            );
            CREATE TABLE dim_project (
                project_id TEXT PRIMARY KEY,
                project_name TEXT NOT NULL,
                business_unit_id TEXT,
                planned_progress REAL
            );
            CREATE TABLE dim_contract (
                contract_id TEXT PRIMARY KEY,
                contract_name TEXT NOT NULL,
                project_id TEXT,
                customer_id TEXT,
                contract_value REAL
            );
            CREATE TABLE fact_project_finance (
                project_id TEXT,
                date TEXT,
                revenue REAL,
                cost REAL,
                actual_progress REAL
            );
            CREATE TABLE fact_contract_billing (
                contract_id TEXT,
                billing_date TEXT,
                billed_value REAL
            );
            CREATE TABLE fact_ar_aging (
                customer_id TEXT,
                project_id TEXT,
                as_of_date TEXT,
                bucket TEXT,
                amount REAL
            );

            INSERT INTO dim_business_unit VALUES ('BU-1', 'Offshore'), ('BU-2', 'Onshore');
            INSERT INTO dim_customer VALUES ('CU-1', 'PVN'), ('CU-2', 'VSP');
            INSERT INTO dim_project VALUES ('PRJ-1', 'Bình Minh', 'BU-1', 0.8), ('PRJ-2', 'Lan Đỏ', 'BU-2', 0.5);
            INSERT INTO dim_contract VALUES
                ('CT-1', 'HD-PVN-1', 'PRJ-1', 'CU-1', 100.0),
                ('CT-2', 'HD-VSP-1', 'PRJ-2', 'CU-2', 200.0);
            INSERT INTO fact_project_finance VALUES
                ('PRJ-1', '2024-01-01', 50.0, 30.0, 0.6),
                ('PRJ-2', '2024-02-01', 80.0, 40.0, 0.4);
            INSERT INTO fact_contract_billing VALUES
                ('CT-1', '2024-02-01', 25.0),
                ('CT-2', '2024-03-01', 70.0);
            INSERT INTO fact_ar_aging VALUES
                ('CU-1', 'PRJ-1', '2024-06-30', '0-30', 10.0),
                ('CU-2', 'PRJ-2', '2024-06-30', '0-30', 15.0);
            """
        )
        conn.commit()
    finally:
        conn.close()


def _build_connector(db_path: Path):
    """Build a SQLite DataConnector pointing at the test DB."""
    from data_connector import build_data_connector
    return build_data_connector(str(db_path), connector_type="sqlite")


@pytest.fixture()
def clean_db(tmp_path):
    db = tmp_path / "fna_clean.db"
    _seed_clean_db(db)
    return db


def test_clean_db_passes_data_quality_checks(clean_db) -> None:
    connector = _build_connector(clean_db)
    report = asyncio.run(validator_module._data_quality_report(connector))

    assert report["fk_violations"] == []
    assert report["value_range_violations"] == []
    assert report["null_rate_violations"] == []
    assert report["errors"] == []
    # Row counts are reported for every audited table.
    assert set(report["row_counts"]) >= {
        "dim_business_unit", "dim_customer", "dim_project",
        "dim_contract", "fact_project_finance", "fact_contract_billing",
    }


def test_fk_violation_detected_when_orphan_inserted(clean_db) -> None:
    with sqlite3.connect(clean_db) as conn:
        conn.execute(
            "INSERT INTO dim_contract VALUES ('CT-9', 'HD-Orphan', 'PRJ-DOES-NOT-EXIST', 'CU-1', 50.0)"
        )
        conn.commit()
    connector = _build_connector(clean_db)
    report = asyncio.run(validator_module._data_quality_report(connector))

    parents = {entry["parent"] for entry in report["fk_violations"]}
    assert "dim_project.project_id" in parents
    assert any(
        entry["child"] == "dim_contract.project_id" and entry["orphan_rows"] >= 1
        for entry in report["fk_violations"]
    )


def test_value_range_violation_for_negative_revenue(clean_db) -> None:
    with sqlite3.connect(clean_db) as conn:
        conn.execute(
            "INSERT INTO fact_project_finance VALUES ('PRJ-1', '2024-04-01', -25.0, 10.0, 0.5)"
        )
        conn.commit()
    connector = _build_connector(clean_db)
    report = asyncio.run(validator_module._data_quality_report(connector))

    revenue_hits = [
        entry for entry in report["value_range_violations"]
        if entry["table"] == "fact_project_finance" and entry["column"] == "revenue"
    ]
    assert revenue_hits and revenue_hits[0]["out_of_range_rows"] >= 1


def test_null_rate_violation_for_required_column(clean_db) -> None:
    # `fact_project_finance.revenue` has a max_null_rate of 0.05 (5%).
    # Inject 2 NULL revenue rows on top of 2 valid rows -> 50% null rate.
    with sqlite3.connect(clean_db) as conn:
        conn.execute(
            "INSERT INTO fact_project_finance VALUES ('PRJ-1', '2024-05-01', NULL, 12.0, 0.5)"
        )
        conn.execute(
            "INSERT INTO fact_project_finance VALUES ('PRJ-2', '2024-05-01', NULL, 18.0, 0.4)"
        )
        conn.commit()
    connector = _build_connector(clean_db)
    report = asyncio.run(validator_module._data_quality_report(connector))

    revenue_null_hits = [
        entry for entry in report["null_rate_violations"]
        if entry["table"] == "fact_project_finance" and entry["column"] == "revenue"
    ]
    assert revenue_null_hits and revenue_null_hits[0]["null_rate"] > 0.05


def test_row_count_deltas_warns_on_significant_change() -> None:
    prev = {"dim_project": 100, "dim_contract": 50}
    current = {"dim_project": 130, "dim_contract": 50}  # +30% on projects
    deltas, warnings = validator_module._row_count_deltas(prev, current, threshold=0.20)
    delta_tables = {entry["table"] for entry in deltas}
    assert "dim_project" in delta_tables
    assert any("dim_project" in w for w in warnings)
    assert "dim_contract" not in delta_tables  # unchanged


def test_row_count_deltas_skip_first_run_or_zero_baseline() -> None:
    deltas, _ = validator_module._row_count_deltas({}, {"dim_project": 50}, threshold=0.20)
    assert deltas == []
    deltas2, _ = validator_module._row_count_deltas({"dim_project": 0}, {"dim_project": 50}, threshold=0.20)
    assert deltas2 == []  # zero baseline -> skip
