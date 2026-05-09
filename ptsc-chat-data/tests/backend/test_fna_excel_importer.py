import csv
import sqlite3
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fna_excel_importer import import_fna_excel


def _write_csv(directory: Path, table_name: str, rows: list[dict[str, object]]) -> None:
    path = directory / f"{table_name}.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def _write_minimum_source(directory: Path) -> None:
    _write_csv(directory, "dim_business_unit", [{"business_unit_id": "BU-01", "unit_name": "Offshore"}])
    _write_csv(directory, "dim_customer", [{"customer_id": "CUS-01", "customer_name": "PVN"}])
    _write_csv(
        directory,
        "dim_project",
        [{"project_id": "PRJ-01", "project_name": "Binh Minh", "business_unit_id": "BU-01"}],
    )
    _write_csv(
        directory,
        "dim_contract",
        [
            {
                "contract_id": "CTR-01",
                "contract_name": "Binh Minh EPC",
                "project_id": "PRJ-01",
                "customer_id": "CUS-01",
                "contract_value": 1000,
            }
        ],
    )
    _write_csv(
        directory,
        "fact_project_finance",
        [{"project_id": "PRJ-01", "date": "2024-01-31", "revenue": 700, "cost": 400}],
    )
    _write_csv(
        directory,
        "fact_contract_billing",
        [{"contract_id": "CTR-01", "billing_date": "2024-01-31", "billed_value": 500}],
    )
    _write_csv(
        directory,
        "fact_ar_aging",
        [{"customer_id": "CUS-01", "project_id": "PRJ-01", "as_of_date": "2024-01-31", "bucket": "0-30", "amount": 100}],
    )


def test_import_fna_csv_directory_builds_runtime_db(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    _write_minimum_source(source_dir)
    db_path = tmp_path / "pilot.db"

    result = import_fna_excel(source_dir, db_path, backup=False)

    assert result.tables["fact_project_finance"] == 1
    conn = sqlite3.connect(db_path)
    try:
        project = conn.execute("SELECT project_name, planned_progress FROM dim_project").fetchone()
        assert project == ("Binh Minh", 0.0)

        finance = conn.execute("SELECT revenue, cost, actual_progress FROM fact_project_finance").fetchone()
        assert finance == (700.0, 400.0, 0.0)

        aging = conn.execute("SELECT bucket, amount FROM fact_ar_aging").fetchone()
        assert aging == ("0-30", 100.0)
    finally:
        conn.close()


def test_import_fna_csv_directory_rejects_missing_required_sheet(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    _write_minimum_source(source_dir)
    (source_dir / "dim_contract.csv").unlink()

    with pytest.raises(ValueError, match="Missing table: dim_contract"):
        import_fna_excel(source_dir, tmp_path / "pilot.db", backup=False)
