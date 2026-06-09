"""Postgres-only import safety regressions.

These tests guard behavior SQLite cannot expose, especially FK cascades in the
tenant schema. They auto-skip when a local Postgres lane is not available.
"""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest
from openpyxl import Workbook

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

pytestmark = pytest.mark.postgres


def _database_url() -> str:
    return (
        os.environ.get("TEST_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or "postgresql://ptsc:ptsc@localhost:5432/ptsc_ai"
    ).strip()


@pytest.fixture()
def pg_url() -> str:
    url = _database_url()
    if not url.startswith("postgres"):
        pytest.skip("no Postgres DATABASE_URL for the postgres lane")
    try:
        import psycopg

        with psycopg.connect(url, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"Postgres not reachable ({exc}); `docker compose up -d postgres`")
    return url


def _write_workbook(path: Path, sheets: dict[str, list[list[object]]]) -> None:
    workbook = Workbook()
    workbook.remove(workbook.active)
    for sheet_name, rows in sheets.items():
        sheet = workbook.create_sheet(title=sheet_name)
        for row in rows:
            sheet.append(row)
    workbook.save(path)


def _count_rows(database_url: str, org_id: str, table_name: str) -> int:
    import psycopg

    schema = f"org_{org_id}"
    with psycopg.connect(database_url, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema}"')
            cur.execute(f"SELECT COUNT(*) FROM {table_name}")
            row = cur.fetchone()
            return int(row[0] if row else 0)


def test_postgres_partial_dim_reimport_does_not_cascade_delete_mechanical_facts(pg_url: str, tmp_path: Path) -> None:
    """A dim-only reimport must fail loudly, not CASCADE-delete dependent facts."""
    from data_uploader import import_excel_to_postgres
    from postgres_pool import close_all_pools
    from tenant_provisioner import drop_tenant

    org_id = f"pg_import_{uuid.uuid4().hex[:8]}"
    full_path = tmp_path / "mechanical_full.xlsx"
    dim_product_path = tmp_path / "dim_product_only.xlsx"
    _write_workbook(
        full_path,
        {
            "dim_machine": [
                ["machine_code", "machine_name", "machine_type", "production_line", "capacity_per_hour"],
                ["MC-CNC-01", "Haas ST-20", "cnc_lathe", "LINE-A", 42],
            ],
            "dim_product": [
                ["sku", "product_name", "category", "unit_cost", "unit_price"],
                ["SKU-GEAR-02", "Gear housing", "finished_good", 128000, 198000],
            ],
            "dim_customer": [
                ["customer_code", "customer_name", "industry", "channel"],
                ["CUS-001", "Samsung Supplier Center", "electronics", "oem"],
            ],
            "fact_production_run": [
                ["run_id", "machine_code", "sku", "run_date", "shift", "planned_qty", "actual_qty", "defect_qty"],
                ["RUN-001", "MC-CNC-01", "SKU-GEAR-02", "2026-05-01", "day", 100, 92, 2],
            ],
            "fact_sales_order": [
                ["order_id", "sku", "customer_code", "order_date", "qty", "unit_price", "revenue", "cogs", "status"],
                ["SO-001", "SKU-GEAR-02", "CUS-001", "2026-05-03", 10, 198000, 1980000, 1280000, "shipped"],
            ],
        },
    )
    _write_workbook(
        dim_product_path,
        {
            "dim_product": [
                ["sku", "product_name", "category", "unit_cost", "unit_price"],
                ["SKU-GEAR-02", "Gear housing updated", "finished_good", 130000, 199000],
            ],
        },
    )

    try:
        import_excel_to_postgres(
            full_path,
            database_url=pg_url,
            org_id=org_id,
            template="mechanical_manufacturing",
            replace=True,
        )
        before_sales = _count_rows(pg_url, org_id, "fact_sales_order")
        before_runs = _count_rows(pg_url, org_id, "fact_production_run")
        assert before_sales == 1
        assert before_runs == 1

        with pytest.raises(Exception):
            import_excel_to_postgres(
                dim_product_path,
                database_url=pg_url,
                org_id=org_id,
                template="mechanical_manufacturing",
                replace=True,
                tables_to_replace={"dim_product"},
            )
        close_all_pools()

        assert _count_rows(pg_url, org_id, "fact_sales_order") == before_sales
        assert _count_rows(pg_url, org_id, "fact_production_run") == before_runs
    finally:
        close_all_pools()
        try:
            drop_tenant(org_id, database_url=pg_url)
        except Exception:
            pass
