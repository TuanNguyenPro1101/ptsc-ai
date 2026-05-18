import datetime as dt
import sqlite3
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from jobs import pilot_expiration


def _update_org(db_path: str, org_id: str, **fields) -> None:
    conn = sqlite3.connect(db_path)
    try:
        assignments = ", ".join(f"{key} = ?" for key in fields)
        params = list(fields.values()) + [org_id]
        conn.execute(f"UPDATE orgs SET {assignments} WHERE org_id = ?", tuple(params))
        conn.commit()
    finally:
        conn.close()


def _audit_count(db_path: str, tenant_id: str, action: str) -> int:
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM audit_log WHERE tenant_id = ? AND action = ?",
            (tenant_id, action),
        ).fetchone()
        return int((row or [0])[0] or 0)
    finally:
        conn.close()


def _org_plan(db_path: str, org_id: str) -> str:
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute("SELECT plan FROM orgs WHERE org_id = ?", (org_id,)).fetchone()
        return str((row or [""])[0] or "")
    finally:
        conn.close()


def _base_now() -> dt.datetime:
    return dt.datetime(2026, 5, 18, 9, 0, tzinfo=dt.timezone.utc)


def _create_pilot_org(client: TestClient, org_id: str) -> None:
    res = client.post(
        "/api/auth/post-signup",
        headers={"X-App-Key": "local-secret"},
        json={
            "user_id": f"{org_id}@example.com",
            "email": f"{org_id}@example.com",
            "org_name": f"Pilot {org_id}",
            "org_id": org_id,
            "industry": "heavy_industry",
            "role": "admin",
            "plan": "pilot",
        },
    )
    assert res.status_code == 200


def test_backdate_minus_8_days_transitions_to_pilot_ended(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE

    main.DB_PATH = str(tmp_path / "pilot_ended.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    try:
        with TestClient(main.app) as client:
            _create_pilot_org(client, "pilot-ended-org")
            _update_org(
                main.DB_PATH,
                "pilot-ended-org",
                pilot_expires_at="2026-05-10T09:00:00Z",
            )

            results = pilot_expiration.run_daily(dry_run=False, now=_base_now())
            assert any(item.get("action") == "pilot_ended" for item in results)
            assert _org_plan(main.DB_PATH, "pilot-ended-org") == "pilot_ended"
            assert _audit_count(main.DB_PATH, "pilot-ended-org", "billing.pilot_ended") == 1
            assert _audit_count(main.DB_PATH, "pilot-ended-org", "email.pilot_ended") == 1
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store


def test_backdate_minus_3_days_sends_warning_but_keeps_pilot_plan(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE

    main.DB_PATH = str(tmp_path / "pilot-warning.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    try:
        with TestClient(main.app) as client:
            _create_pilot_org(client, "pilot-warning-org")
            _update_org(
                main.DB_PATH,
                "pilot-warning-org",
                pilot_expires_at="2026-05-15T09:00:00Z",
            )

            results = pilot_expiration.run_daily(dry_run=False, now=_base_now())
            assert any(item.get("action") == "warning_sent" for item in results)
            assert _org_plan(main.DB_PATH, "pilot-warning-org") == "pilot"
            assert _audit_count(main.DB_PATH, "pilot-warning-org", "billing.pilot_ending") == 1
            assert _audit_count(main.DB_PATH, "pilot-warning-org", "email.pilot_ending") == 1
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store


def test_warning_email_is_idempotent_on_rerun(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE

    main.DB_PATH = str(tmp_path / "pilot-warning-idempotent.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    try:
        with TestClient(main.app) as client:
            _create_pilot_org(client, "pilot-warning-idempotent")
            _update_org(
                main.DB_PATH,
                "pilot-warning-idempotent",
                pilot_expires_at="2026-05-15T09:00:00Z",
            )

            first = pilot_expiration.run_daily(dry_run=False, now=_base_now())
            second = pilot_expiration.run_daily(dry_run=False, now=_base_now())

            assert any(item.get("action") == "warning_sent" for item in first)
            assert any(item.get("reason") == "already_warned" for item in second)
            assert _audit_count(main.DB_PATH, "pilot-warning-idempotent", "billing.pilot_ending") == 1
            assert _audit_count(main.DB_PATH, "pilot-warning-idempotent", "email.pilot_ending") == 1
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store


def test_future_pilot_expiry_is_ignored(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE

    main.DB_PATH = str(tmp_path / "pilot-future.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    try:
        with TestClient(main.app) as client:
            _create_pilot_org(client, "pilot-future-org")
            _update_org(
                main.DB_PATH,
                "pilot-future-org",
                pilot_expires_at="2026-05-25T09:00:00Z",
            )

            results = pilot_expiration.run_daily(dry_run=False, now=_base_now())
            assert any(item.get("reason") == "not_due" for item in results)
            assert _org_plan(main.DB_PATH, "pilot-future-org") == "pilot"
            assert _audit_count(main.DB_PATH, "pilot-future-org", "billing.pilot_ending") == 0
            assert _audit_count(main.DB_PATH, "pilot-future-org", "billing.pilot_ended") == 0
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store


def test_pilot_ended_org_blocks_query_but_allows_auth_status_and_current_org(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE

    main.DB_PATH = str(tmp_path / "pilot-read-only.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    try:
        with TestClient(main.app) as client:
            _create_pilot_org(client, "pilot-read-only-org")
            _update_org(
                main.DB_PATH,
                "pilot-read-only-org",
                pilot_expires_at="2026-05-10T09:00:00Z",
            )
            pilot_expiration.run_daily(dry_run=False, now=_base_now())

            auth_res = client.get(
                "/api/auth/status",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "pilot-read-only-org"},
            )
            assert auth_res.status_code == 200

            org_res = client.get(
                "/api/orgs/current",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "pilot-read-only-org"},
            )
            assert org_res.status_code == 200
            assert org_res.json()["plan"] == "pilot_ended"

            query_res = client.post(
                "/api/query",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "pilot-read-only-org"},
                json={"question": "Top 5 dự án", "session_id": "sess_pilot_ended"},
            )
            assert query_res.status_code == 402
            assert query_res.json()["detail"] == "Pilot đã kết thúc — Nâng cấp để tiếp tục truy vấn."
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store


def test_dry_run_does_not_transition_plan_or_write_pilot_audits(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE

    main.DB_PATH = str(tmp_path / "pilot-dry-run.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    try:
        with TestClient(main.app) as client:
            _create_pilot_org(client, "pilot-dry-run-org")
            _update_org(
                main.DB_PATH,
                "pilot-dry-run-org",
                pilot_expires_at="2026-05-10T09:00:00Z",
            )

            results = pilot_expiration.run_daily(dry_run=True, now=_base_now())
            assert any(item.get("action") == "pilot_ended" for item in results)
            assert _org_plan(main.DB_PATH, "pilot-dry-run-org") == "pilot"
            assert _audit_count(main.DB_PATH, "pilot-dry-run-org", "billing.pilot_ended") == 0
            assert _audit_count(main.DB_PATH, "pilot-dry-run-org", "email.pilot_ended") == 0
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
