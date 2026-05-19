import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main


def test_import_preview_accepts_template_csv_and_reports_shape(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR

    main.DB_PATH = str(tmp_path / "import_preview.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@example.com",
                    "email": "owner@example.com",
                    "org_name": "Import Preview Org",
                    "org_id": "import-preview-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            csv_bytes = (
                "business_unit_id,unit_code,unit_name,operation_zone,manager_name,established_date\n"
                "BU-001,OPS,Operations South,South,Nguyen Van A,2024-01-01\n"
            ).encode("utf-8")

            preview_res = client.post(
                "/api/orgs/current/data/import-preview",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "import-preview-org", "X-PTSC-Role": "Admin"},
                files={"file": ("dim_business_unit.csv", csv_bytes, "text/csv")},
            )
            assert preview_res.status_code == 200
            payload = preview_res.json()
            assert payload["template_slug"] == "heavy_industry"
            assert payload["supported"] is True
            assert payload["table_summaries"][0]["table_name"] == "dim_business_unit"
            assert payload["table_summaries"][0]["row_count"] == 1
            assert "unit_name" in payload["table_summaries"][0]["columns"]
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
