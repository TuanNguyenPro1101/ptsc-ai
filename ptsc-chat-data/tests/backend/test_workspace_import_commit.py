import sqlite3
import sys
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from workspace_dataset import resolve_workspace_db_path


def _commerce_workbook_bytes() -> bytes:
    workbook = Workbook()
    default = workbook.active
    workbook.remove(default)

    sheets = {
        "dim_product": [
            ["sku", "product_name", "category", "brand", "unit_cost", "unit_price", "unit_of_measure"],
            ["SKU-001", "Safety Helmet", "PPE", "ORCA", 10, 15, "piece"],
        ],
        "dim_customer": [
            ["customer_code", "customer_name", "segment", "channel", "region"],
            ["CUS-001", "Alpha Retail", "B2B", "offline", "HCMC"],
        ],
        "dim_warehouse": [
            ["warehouse_code", "warehouse_name", "location", "region", "capacity_sqm"],
            ["WH-01", "Main Warehouse", "Thu Duc", "South", 1000],
        ],
        "fact_sales": [
            ["order_id", "sku", "customer_code", "order_date", "qty", "unit_price", "discount_pct", "channel"],
            ["ORD-001", "SKU-001", "CUS-001", "2026-05-01", 5, 15, 0, "offline"],
        ],
        "fact_inventory": [
            ["sku", "warehouse_code", "snapshot_date", "qty_on_hand", "qty_reserved", "reorder_point"],
            ["SKU-001", "WH-01", "2026-05-01", 100, 5, 20],
        ],
        "fact_shipment": [
            ["shipment_id", "order_id", "ship_date", "promised_date", "actual_date", "status", "delivery_cost", "route_code", "driver_code"],
            ["SHP-001", "ORD-001", "2026-05-01", "2026-05-02", "2026-05-02", "delivered", 2.5, "R-01", "DRV-01"],
        ],
    }

    for sheet_name, rows in sheets.items():
        sheet = workbook.create_sheet(title=sheet_name)
        for row in rows:
            sheet.append(row)

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_workspace_import_commit_creates_isolated_sqlite_mart(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_dataset_dir = main.settings.TENANT_DATASET_DIR

    main.DB_PATH = str(tmp_path / "workspace_import_commit.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.TENANT_DATASET_DIR = str(tmp_path / "tenant_datasets")

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@commerce.com",
                    "email": "owner@commerce.com",
                    "org_name": "Commerce Org",
                    "org_id": "commerce-org",
                    "industry": "commerce_logistics",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            import_res = client.post(
                "/api/orgs/current/data/import",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "commerce-org", "X-PTSC-Role": "Admin"},
                files={"file": ("commerce.xlsx", _commerce_workbook_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            assert import_res.status_code == 200
            payload = import_res.json()
            assert payload["activated"] is True
            assert payload["template_slug"] == "commerce_logistics"
            assert payload["imported_tables"]["fact_sales"] == 1
            assert payload["org"]["active_import_batch_id"]
            dataset_path = payload["org"]["active_sqlite_db_path"]
            assert dataset_path
            assert Path(dataset_path).exists()

            resolved = resolve_workspace_db_path(main.DB_PATH, "commerce-org")
            assert resolved == dataset_path

            conn = sqlite3.connect(dataset_path)
            try:
                sales_count = conn.execute("SELECT COUNT(*) FROM fact_sales").fetchone()[0]
                delivery_count = conn.execute("SELECT COUNT(*) FROM fact_delivery").fetchone()[0]
                assert sales_count == 1
                assert delivery_count == 1
            finally:
                conn.close()
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.TENANT_DATASET_DIR = original_dataset_dir
