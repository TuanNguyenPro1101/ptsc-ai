import sqlite3
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main  # noqa: E402
from cache import cache  # noqa: E402
from org_store import update_org_dataset_state  # noqa: E402
from readiness import build_org_readiness, build_readiness_data_issues  # noqa: E402


def _create_org(client: TestClient, *, org_id: str, industry: str = "heavy_industry") -> None:
    response = client.post(
        "/api/auth/post-signup",
        headers={"X-App-Key": "local-secret"},
        json={
            "user_id": f"owner-{org_id}@example.com",
            "email": f"owner-{org_id}@example.com",
            "org_name": f"Org {org_id}",
            "org_id": org_id,
            "industry": industry,
            "role": "admin",
            "plan": "trial",
        },
    )
    assert response.status_code == 200


def _set_org_industry(db_path: str, org_id: str, industry: str) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("UPDATE orgs SET industry = ?, updated_at = datetime('now') WHERE org_id = ?", (industry, org_id))
        conn.commit()
    finally:
        conn.close()


def _set_org_plan(db_path: str, org_id: str, plan: str) -> None:
    # The workspace-data readiness path only applies to non-trial (activated)
    # orgs — trial orgs always read the shared demo and are always ready.
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("UPDATE orgs SET plan = ?, updated_at = datetime('now') WHERE org_id = ?", (plan, org_id))
        conn.commit()
    finally:
        conn.close()


def _make_workspace_db(path: Path, table_name: str, *, insert_row: bool) -> str:
    conn = sqlite3.connect(path)
    try:
        conn.execute(f"CREATE TABLE {table_name} (id TEXT PRIMARY KEY)")
        if insert_row:
            conn.execute(f"INSERT INTO {table_name}(id) VALUES ('row-1')")
        conn.commit()
    finally:
        conn.close()
    return str(path)


def test_readiness_without_template_reports_template_and_data_missing(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR

    main.DB_PATH = str(tmp_path / "readiness-no-template.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"

    try:
        cache.clear()
        with TestClient(main.app) as client:
            _create_org(client, org_id="alpha")
            _set_org_industry(main.DB_PATH, "alpha", "")

            res = client.get(
                "/api/orgs/current/readiness",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "alpha"},
            )

        assert res.status_code == 200
        payload = res.json()
        assert payload["is_ready"] is False
        assert payload["template_applied"] is False
        assert payload["has_data"] is False
        assert payload["missing_steps"] == ["template", "data"]
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector


def test_readiness_with_template_but_empty_fact_table_reports_data_missing(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR

    main.DB_PATH = str(tmp_path / "readiness-empty.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"

    try:
        cache.clear()
        with TestClient(main.app) as client:
            _create_org(client, org_id="beta", industry="heavy_industry")
            _set_org_plan(main.DB_PATH, "beta", "growth")  # activated org → workspace-data path applies
            workspace_db = _make_workspace_db(
                tmp_path / "beta-workspace.db",
                "fact_project_finance",
                insert_row=False,
            )
            update_org_dataset_state(
                org_id="beta",
                active_import_batch_id="batch-beta",
                active_sqlite_db_path=workspace_db,
                active_import_source_path="/tmp/beta.xlsx",
                active_imported_at="2026-05-19T10:00:00Z",
            )

            res = client.get(
                "/api/orgs/current/readiness",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "beta"},
            )

        assert res.status_code == 200
        payload = res.json()
        assert payload["is_ready"] is False
        assert payload["template_applied"] is True
        assert payload["has_data"] is False
        assert payload["missing_steps"] == ["data"]
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector


def test_readiness_with_template_and_fact_row_reports_ready(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR

    main.DB_PATH = str(tmp_path / "readiness-ready.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"

    try:
        cache.clear()
        with TestClient(main.app) as client:
            _create_org(client, org_id="gamma", industry="mechanical_manufacturing")
            _set_org_plan(main.DB_PATH, "gamma", "growth")  # activated org → workspace-data path applies
            workspace_db = _make_workspace_db(
                tmp_path / "gamma-workspace.db",
                "fact_production_run",
                insert_row=True,
            )
            update_org_dataset_state(
                org_id="gamma",
                active_import_batch_id="batch-gamma",
                active_sqlite_db_path=workspace_db,
                active_import_source_path="/tmp/gamma.xlsx",
                active_imported_at="2026-05-19T10:00:00Z",
            )

            res = client.get(
                "/api/orgs/current/readiness",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "gamma"},
            )

        assert res.status_code == 200
        payload = res.json()
        assert payload["is_ready"] is True
        assert payload["template_applied"] is True
        assert payload["has_data"] is True
        assert payload["missing_steps"] == []
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector


def test_readiness_trial_org_is_ready_via_shared_demo(monkeypatch) -> None:
    # Trial orgs query the shared read-only demo dataset, so readiness must
    # report ready even though they have no per-tenant workspace data — even
    # under the Postgres platform where their per-tenant schema doesn't exist.
    monkeypatch.setattr(main.settings, "PUBLIC_DEMO_MODE", False)
    monkeypatch.setattr(main.settings, "DATA_CONNECTOR", "postgres")
    payload = build_org_readiness(
        {
            "org_id": "org_trial_ready",
            "industry": "heavy_industry",
            "plan": "trial",
            "active_sqlite_db_path": "",
            "updated_at": "2026-05-20T16:00:00Z",
        }
    )
    assert payload["is_ready"] is True
    assert payload["template_applied"] is True
    assert payload["has_data"] is True
    assert payload["missing_steps"] == []


def test_readiness_public_demo_short_circuits_to_ready(tmp_path) -> None:
    original_public_demo = main.settings.PUBLIC_DEMO_MODE
    original_api_key = main.settings.OPENAI_API_KEY
    try:
        cache.clear()
        main.settings.PUBLIC_DEMO_MODE = True
        main.settings.OPENAI_API_KEY = "sk-test-key"
        with TestClient(main.app) as client:
            res = client.get("/api/orgs/current/readiness")
        assert res.status_code == 200
        payload = res.json()
        assert payload["is_ready"] is True
        assert payload["missing_steps"] == []
    finally:
        main.settings.PUBLIC_DEMO_MODE = original_public_demo
        main.settings.OPENAI_API_KEY = original_api_key


def test_build_readiness_data_issues_maps_missing_data(monkeypatch) -> None:
    monkeypatch.setattr(main.settings, "PUBLIC_DEMO_MODE", False)
    monkeypatch.setattr(main.settings, "DATA_CONNECTOR", "sqlite")
    issues = build_readiness_data_issues(
        {
            "org_id": "omega",
            "industry": "mechanical_manufacturing",
            "plan": "growth",
            "active_sqlite_db_path": "",
            "updated_at": "2026-06-19T10:00:00Z",
        }
    )

    assert issues
    assert any(item["severity"] == "critical" for item in issues)
    assert any(item["status"] == "open" for item in issues)
