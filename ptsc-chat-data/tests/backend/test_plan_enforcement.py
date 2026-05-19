import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
import usage_metrics
from operational_store import OperationalStore


def _tiny_catalog():
    return [
        {
            "slug": "starter",
            "name": "ORCA Starter",
            "monthly_query_limit": 1,
            "seat_limit": 1,
            "rag_doc_limit": 5,
            "prices": [],
        }
    ]


def test_seat_limit_blocks_extra_member_invite(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_pricing_catalog = usage_metrics.pricing_catalog

    main.DB_PATH = str(tmp_path / "seat_limit.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    usage_metrics.pricing_catalog = _tiny_catalog

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@example.com",
                    "email": "owner@example.com",
                    "org_name": "Seat Bound",
                    "org_id": "seat-bound",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            invite_res = client.post(
                "/api/orgs/current/members/invite",
                headers={
                    "X-App-Key": "local-secret",
                    "X-PTSC-Org-Id": "seat-bound",
                    "X-PTSC-Role": "Admin",
                    "X-PTSC-User": "owner@example.com",
                },
                json={"email": "new@example.com", "role": "viewer"},
            )
            assert invite_res.status_code == 403
            payload = invite_res.json()["detail"]
            assert payload["code"] == "seat_limit_reached"
            assert payload["dimension"] == "seats"
            assert payload["limit"] == 1
            assert payload["current"] == 1
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        usage_metrics.pricing_catalog = original_pricing_catalog


def test_query_limit_blocks_additional_queries_before_pipeline(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE
    original_pricing_catalog = usage_metrics.pricing_catalog

    main.DB_PATH = str(tmp_path / "query_limit.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"
    usage_metrics.pricing_catalog = _tiny_catalog

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@example.com",
                    "email": "owner@example.com",
                    "org_name": "Query Bound",
                    "org_id": "query-bound",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            ops = OperationalStore(main.DB_PATH)
            ops.ensure_tables()
            ops.append_audit_log(
                {
                    "tenant_id": "query-bound",
                    "query_id": "q_used_1",
                    "user_id": "owner@example.com",
                    "user_role": "admin",
                    "session_id": "sess_1",
                    "question": "used query",
                    "sql": "SELECT 1",
                    "tables_used": ["dim_project"],
                    "row_count": 1,
                    "duration_ms": 20,
                    "connector": "sqlite",
                    "status": "success",
                }
            )

            query_res = client.post(
                "/api/query",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "query-bound"},
                json={"question": "Top 5 dự án", "session_id": "sess_limit"},
            )
            assert query_res.status_code == 403
            payload = query_res.json()["detail"]
            assert payload["code"] == "query_limit_reached"
            assert payload["dimension"] == "queries"
            assert payload["limit"] == 1
            assert payload["current"] == 1
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
        usage_metrics.pricing_catalog = original_pricing_catalog
