import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main


def test_current_org_profile_can_be_updated_and_marked_complete(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR

    main.DB_PATH = str(tmp_path / "org_profile.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"

    try:
        with TestClient(main.app) as client:
            admin_headers = {
                "X-App-Key": "local-secret",
                "X-App-Org-Id": "setup-org",
                "X-App-User": "owner@example.com",
                "X-App-Role": "admin",
            }
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@example.com",
                    "email": "owner@example.com",
                    "org_name": "Setup Org",
                    "org_id": "setup-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            update_res = client.patch(
                "/api/orgs/current",
                headers=admin_headers,
                json={
                    "org_name": "Setup Org Updated",
                    "company_size": "50-200",
                    "country": "Vietnam",
                    "phone": "+84 901 234 567",
                    "onboarding_completed": True,
                },
            )
            assert update_res.status_code == 200
            payload = update_res.json()
            assert payload["org_name"] == "Setup Org Updated"
            assert payload["company_size"] == "50-200"
            assert payload["country"] == "Vietnam"
            assert payload["phone"] == "+84 901 234 567"
            assert payload["onboarding_completed_at"]
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
