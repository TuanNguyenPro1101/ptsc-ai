import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main


def test_org_memory_is_live_round_trip_and_legacy_semantic_write_is_gone(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_auth_mode = main.settings.AUTH_MODE
    original_connector = main.settings.DATA_CONNECTOR

    main.DB_PATH = str(tmp_path / "semantic_retirement.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.AUTH_MODE = "header"
    main.settings.DATA_CONNECTOR = "sqlite"

    headers = {
        "X-App-Key": "local-secret",
        "X-PTSC-Org-Id": "alpha-mech",
        "X-PTSC-Role": "Admin",
        "X-App-User": "owner@alpha.example",
    }

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@alpha.example",
                    "email": "owner@alpha.example",
                    "org_name": "Alpha Mechanical",
                    "org_id": "alpha-mech",
                    "industry": "mechanical_manufacturing",
                    "role": "admin",
                    "plan": "active",
                },
            )
            assert create_res.status_code == 200

            create_memory = client.post(
                "/api/org-memory",
                headers=headers,
                json={
                    "category": "glossary",
                    "key": "tồn đọng",
                    "value": "backlog_value nội bộ",
                    "aliases": ["backlog"],
                },
            )
            assert create_memory.status_code == 200, create_memory.text
            entry_id = create_memory.json()["id"]

            approve_memory = client.post(
                f"/api/org-memory/{entry_id}/approve",
                headers=headers,
            )
            assert approve_memory.status_code == 200, approve_memory.text

            approved = client.get(
                "/api/org-memory/approved?category=glossary",
                headers=headers,
            )
            assert approved.status_code == 200, approved.text
            assert any(item["key"] == "tồn đọng" for item in approved.json()["entries"])

            retired = client.put(
                "/api/orgs/current/semantic",
                headers=headers,
                json={"template": "mechanical_manufacturing", "override_yaml": "metrics: {}"},
            )
            assert retired.status_code == 410, retired.text
            assert "org-memory" in retired.text
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.DATA_CONNECTOR = original_connector
