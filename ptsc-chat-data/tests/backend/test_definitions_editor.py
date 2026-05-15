import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main


def test_org_definitions_follow_template_and_persist_overrides(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.PTSC_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_override_dir = main.settings.TENANT_OVERRIDE_DIR

    main.DB_PATH = str(tmp_path / "definitions.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.PTSC_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.TENANT_OVERRIDE_DIR = str(tmp_path / "tenant_overrides")

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-PTSC-Key": "local-secret"},
                json={
                    "user_id": "owner@alpha.com",
                    "email": "owner@alpha.com",
                    "org_name": "Alpha Logistics",
                    "org_id": "alpha-logistics",
                    "industry": "commerce_logistics",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            definitions_res = client.get(
                "/api/orgs/current/definitions",
                headers={"X-PTSC-Key": "local-secret", "X-PTSC-Org-Id": "alpha-logistics"},
            )
            assert definitions_res.status_code == 200
            definitions = definitions_res.json()
            assert definitions["template_slug"] == "commerce_logistics"
            assert any(item["name"] == "revenue_by_channel" for item in definitions["metrics"])
            assert any(item["table_name"] == "fact_sales" and item["column_name"] == "channel" for item in definitions["columns"])

            update_res = client.patch(
                "/api/orgs/current/definitions",
                headers={"X-PTSC-Key": "local-secret", "X-PTSC-Org-Id": "alpha-logistics"},
                json={
                    "metrics": [
                        {
                            "name": "revenue_by_channel",
                            "label": "Doanh thu theo kenh ban hang",
                            "description": "Override theo cach goi noi bo",
                            "owner": "Revenue Ops",
                            "tags": ["revenue", "channel"],
                            "aliases": ["doanh thu", "kenh ban"],
                        }
                    ],
                    "columns": [
                        {
                            "table_name": "fact_sales",
                            "column_name": "channel",
                            "label": "Kenh ban hang",
                            "description": "Kenh doanh thu chinh",
                        }
                    ],
                },
            )
            assert update_res.status_code == 200
            updated = update_res.json()
            assert updated["metric_override_count"] == 1
            assert updated["column_override_count"] == 1
            metric = next(item for item in updated["metrics"] if item["name"] == "revenue_by_channel")
            column = next(item for item in updated["columns"] if item["table_name"] == "fact_sales" and item["column_name"] == "channel")
            assert metric["overridden"] is True
            assert metric["label"] == "Doanh thu theo kenh ban hang"
            assert column["overridden"] is True
            assert column["description"] == "Kenh doanh thu chinh"

            override_path = Path(main.settings.TENANT_OVERRIDE_DIR) / "alpha-logistics.yml"
            assert override_path.exists()
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.PTSC_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.TENANT_OVERRIDE_DIR = original_override_dir
