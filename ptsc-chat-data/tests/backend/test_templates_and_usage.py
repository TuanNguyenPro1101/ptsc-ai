import sys
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from operational_store import OperationalStore
from org_store import get_org, update_org_dataset_state


def test_template_catalog_and_usage_summary_are_org_scoped(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE

    main.DB_PATH = str(tmp_path / "template_usage.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    try:
        with TestClient(main.app) as client:
            catalog_res = client.get("/api/templates/catalog")
            assert catalog_res.status_code == 200
            catalog = catalog_res.json()["templates"]
            slugs = [item["slug"] for item in catalog]
            assert "heavy_industry" in slugs
            assert "commerce_logistics" in slugs
            assert "real_estate_services" in slugs

            create_alpha = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@alpha.com",
                    "email": "owner@alpha.com",
                    "org_name": "Alpha Logistics",
                    "org_id": "alpha-logistics",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_alpha.status_code == 200

            create_beta = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@beta.com",
                    "email": "owner@beta.com",
                    "org_name": "Beta Realty",
                    "org_id": "beta-realty",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_beta.status_code == 200

            apply_res = client.post(
                "/api/orgs/current/template",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "alpha-logistics", "X-PTSC-Role": "Admin"},
                json={"template_slug": "commerce_logistics", "bootstrap_sample_corpus": False},
            )
            assert apply_res.status_code == 200
            apply_payload = apply_res.json()
            assert apply_payload["org"]["industry"] == "commerce_logistics"
            assert apply_payload["template"]["slug"] == "commerce_logistics"
            assert apply_payload["bootstrap_applied"] is False

            add_member_one = client.post(
                "/api/orgs/current/members",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "alpha-logistics", "X-PTSC-Role": "Admin"},
                json={"user_id": "analyst@alpha.com", "user_email": "analyst@alpha.com", "role": "analyst"},
            )
            assert add_member_one.status_code == 200

            add_member_two = client.post(
                "/api/orgs/current/members",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "alpha-logistics", "X-PTSC-Role": "Admin"},
                json={"user_id": "viewer@alpha.com", "user_email": "viewer@alpha.com", "role": "viewer"},
            )
            assert add_member_two.status_code == 200

            ops = OperationalStore(main.DB_PATH)
            ops.ensure_tables()
            ops.append_audit_log(
                {
                    "tenant_id": "alpha-logistics",
                    "query_id": "q_alpha_1",
                    "user_id": "owner@alpha.com",
                    "user_role": "admin",
                    "session_id": "sess_alpha",
                    "question": "Doanh thu theo kênh",
                    "sql": "SELECT 1",
                    "tables_used": ["fact_sales"],
                    "row_count": 1,
                    "duration_ms": 120,
                    "connector": "sqlite",
                    "status": "success",
                    "cache_layer": "",
                }
            )
            ops.append_audit_log(
                {
                    "tenant_id": "alpha-logistics",
                    "query_id": "q_alpha_2",
                    "user_id": "owner@alpha.com",
                    "user_role": "admin",
                    "session_id": "sess_alpha",
                    "question": "Top SKU",
                    "sql": "SELECT 2",
                    "tables_used": ["fact_sales"],
                    "row_count": 3,
                    "duration_ms": 80,
                    "connector": "sqlite",
                    "status": "success",
                    "cache_layer": "semantic_sql",
                }
            )
            ops.append_audit_log(
                {
                    "tenant_id": "beta-realty",
                    "query_id": "q_beta_1",
                    "user_id": "owner@beta.com",
                    "user_role": "admin",
                    "session_id": "sess_beta",
                    "question": "Units sold",
                    "sql": "SELECT 3",
                    "tables_used": ["fact_sales"],
                    "row_count": 4,
                    "duration_ms": 95,
                    "connector": "sqlite",
                    "status": "success",
                    "cache_layer": "semantic_sql",
                }
            )

            usage_res = client.get(
                "/api/orgs/current/usage",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "alpha-logistics"},
            )
            assert usage_res.status_code == 200
            usage = usage_res.json()
            assert usage["org_id"] == "alpha-logistics"
            assert usage["usage"]["queries_this_month"] == 2
            assert usage["usage"]["cache_hits_this_month"] == 1
            assert usage["usage"]["seats_used"] == 3
            assert usage["utilization"]["seats_ratio"] == 1.0
            assert "seats" in usage["near_limit_dimensions"]
            assert usage["upgrade_recommended"] is True
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store


def test_template_switch_fresh_resets_dataset_pointers_in_sqlite(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE

    main.DB_PATH = str(tmp_path / "template_fresh_reset.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@fresh.com",
                    "email": "owner@fresh.com",
                    "org_name": "Fresh Reset Org",
                    "org_id": "fresh-reset-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            update_org_dataset_state(
                org_id="fresh-reset-org",
                active_import_batch_id="batch_001",
                active_sqlite_db_path="/tmp/fresh-reset-org.db",
                active_import_source_path="/tmp/upload.xlsx",
                active_imported_at="2026-05-16T00:00:00Z",
            )
            seeded = get_org("fresh-reset-org")
            assert seeded is not None
            assert seeded["active_import_batch_id"] == "batch_001"

            apply_res = client.post(
                "/api/orgs/current/template",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "fresh-reset-org", "X-PTSC-Role": "Admin"},
                json={
                    "template_slug": "commerce_logistics",
                    "bootstrap_sample_corpus": False,
                    "mode": "fresh",
                },
            )
            assert apply_res.status_code == 200
            payload = apply_res.json()
            assert payload["org"]["industry"] == "commerce_logistics"
            assert any("Mode=fresh" in note for note in payload["notes"])

            updated = get_org("fresh-reset-org")
            assert updated is not None
            assert updated["active_import_batch_id"] is None
            assert updated["active_sqlite_db_path"] is None
            assert updated["active_import_source_path"] is None
            assert updated["active_imported_at"] is None
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store


def test_paid_usage_resets_at_activation_time(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE

    main.DB_PATH = str(tmp_path / "usage_resets_on_activation.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@paid.com",
                    "email": "owner@paid.com",
                    "org_name": "Paid Org",
                    "org_id": "paid-org",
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
                    "tenant_id": "paid-org",
                    "query_id": "q_trial_1",
                    "user_id": "owner@paid.com",
                    "user_role": "trial",
                    "session_id": "sess_trial",
                    "question": "trial question",
                    "sql": "SELECT 1",
                    "tables_used": ["fact_project_finance"],
                    "row_count": 1,
                    "duration_ms": 50,
                    "connector": "sqlite",
                    "status": "success",
                    "estimated_cost_usd": 12.5,
                    "created_at": "2026-05-10T08:00:00Z",
                }
            )

            conn = sqlite3.connect(main.DB_PATH)
            try:
                conn.execute(
                    """
                    UPDATE orgs
                    SET plan = ?, tier = ?, activated_at = ?, updated_at = ?
                    WHERE org_id = ?
                    """,
                    (
                        "active",
                        "growth",
                        "2026-05-20T09:00:00Z",
                        "2026-05-20T09:00:00Z",
                        "paid-org",
                    ),
                )
                conn.commit()
            finally:
                conn.close()

            usage_res = client.get(
                "/api/orgs/current/usage",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "paid-org", "X-PTSC-Role": "Admin"},
            )
            assert usage_res.status_code == 200
            usage = usage_res.json()
            assert usage["usage"]["queries_this_month"] == 0
            assert usage["usage"]["cache_hits_this_month"] == 0
            assert usage["usage"]["estimated_cost_saved_usd"] == 0.0
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store


def test_data_coverage_endpoint_returns_questions(tmp_path) -> None:
    """D.2: /api/orgs/current/data-coverage must return a populated questions list.

    Regression guard: starter_questions.json is an object {"questions": [...]},
    so iterating the raw doc crashed the endpoint (500). The fix reads .questions.
    """
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE

    main.DB_PATH = str(tmp_path / "data_coverage.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@coverage.com",
                    "email": "owner@coverage.com",
                    "org_name": "Coverage Org",
                    "org_id": "coverage-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            res = client.get(
                "/api/orgs/current/data-coverage",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "coverage-org", "X-PTSC-Role": "Admin"},
            )
            assert res.status_code == 200, res.text
            body = res.json()
            assert isinstance(body.get("tables"), dict)
            questions = body.get("questions")
            assert isinstance(questions, list) and questions, "expected non-empty questions list"
            for q in questions:
                assert q["id"]
                assert q["status"] in {"answerable", "locked"}
                assert isinstance(q["needs_tables"], list)
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
