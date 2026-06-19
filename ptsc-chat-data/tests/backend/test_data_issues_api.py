from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main  # noqa: E402
from agents.data_quality import run_and_create_artifact  # noqa: E402
from artifact_store import create_artifact  # noqa: E402
from org_store import update_org_dataset_state  # noqa: E402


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


def _set_org_plan(db_path: str, org_id: str, plan: str) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("UPDATE orgs SET plan = ?, updated_at = datetime('now') WHERE org_id = ?", (plan, org_id))
        conn.commit()
    finally:
        conn.close()


def _seed_workspace_db(path: Path) -> str:
    conn = sqlite3.connect(path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS orgs (
                org_id TEXT PRIMARY KEY,
                org_name TEXT NOT NULL,
                industry TEXT NOT NULL DEFAULT 'heavy_industry'
            );
            INSERT OR IGNORE INTO orgs (org_id, org_name, industry) VALUES ('issues-org', 'Issues Org', 'heavy_industry');

            CREATE TABLE IF NOT EXISTS dim_project (
                project_id TEXT PRIMARY KEY,
                project_name TEXT NOT NULL
            );
            INSERT INTO dim_project VALUES ('P001', 'Project Alpha');

            CREATE TABLE IF NOT EXISTS dim_customer (
                customer_id TEXT PRIMARY KEY,
                customer_name TEXT NOT NULL
            );
            INSERT INTO dim_customer VALUES ('C001', 'Customer One');

            CREATE TABLE IF NOT EXISTS fact_project_finance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT,
                date TEXT,
                revenue REAL,
                cost REAL,
                profit REAL
            );
            INSERT INTO fact_project_finance (project_id, date, revenue, cost, profit)
            VALUES ('P001', '2026-05-01', 1000, 600, 400);
            INSERT INTO fact_project_finance (project_id, date, revenue, cost, profit)
            VALUES ('P_BAD', '2026-05-02', -500, 100, -600);
            """
        )
        conn.commit()
    finally:
        conn.close()
    return str(path)


def test_get_data_issues_merges_artifact_and_readiness(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR

    main.DB_PATH = str(tmp_path / "data-issues.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"

    try:
        with TestClient(main.app) as client:
            _create_org(client, org_id="issues-org", industry="heavy_industry")
            _set_org_plan(main.DB_PATH, "issues-org", "growth")

            create_artifact(
                type="data_health",
                tenant_id="issues-org",
                created_by="agent:dq",
                title="Data Health Report — heavy_industry",
                content_json={
                    "checked_at": "2026-06-19T10:00:00Z",
                    "data_issues": [
                        {
                            "id": "issue_artifact_1",
                            "title": "Doanh thu âm ở batch gần nhất.",
                            "severity": "high",
                            "scope": {"table": "fact_project_finance", "field": "revenue", "period": None, "entity": None},
                            "impacted": {"count": 1, "pct": 50.0},
                            "sample_values": [],
                            "affected_kpis": ["revenue"],
                            "business_impact": None,
                            "likely_cause": "Map nhầm cột tiền.",
                            "remediation_steps": ["Sửa file nguồn."],
                            "actions": [{"type": "recheck"}],
                            "owner": None,
                            "status": "open",
                            "source_batch_id": "batch-1",
                            "created_at": "2026-06-19T10:00:00Z",
                            "resolved_at": None,
                            "evidence": [],
                        }
                    ],
                    "resolved_issues": [],
                },
                generated_by_capability="orca.data.quality",
                model="deterministic",
                prompt_version="deterministic-v2",
            )

            res = client.get(
                "/api/orgs/current/data-issues",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "issues-org", "X-PTSC-Role": "Admin"},
            )

        assert res.status_code == 200
        payload = res.json()
        issue_ids = {item["id"] for item in payload["issues"]}
        assert "issue_artifact_1" in issue_ids
        assert any(item["id"].startswith("issue_") for item in payload["issues"])
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector


def test_recheck_marks_fixed_issue_resolved(tmp_path, monkeypatch) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR

    main.DB_PATH = str(tmp_path / "data-issues-recheck.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"

    try:
        with TestClient(main.app) as client:
            _create_org(client, org_id="issues-org", industry="heavy_industry")
            _set_org_plan(main.DB_PATH, "issues-org", "growth")

            workspace_db = _seed_workspace_db(tmp_path / "issues-workspace.db")
            update_org_dataset_state(
                org_id="issues-org",
                active_import_batch_id="batch-1",
                active_sqlite_db_path=workspace_db,
                active_import_source_path="/tmp/issues.xlsx",
                active_imported_at="2026-06-19T10:00:00Z",
            )
            monkeypatch.setattr("agents.data_quality.get_latest_committed_batch", lambda *_args, **_kwargs: {"batch_id": "batch-1", "row_counts": {"fact_project_finance": 2}})
            first = run_and_create_artifact(db_path=workspace_db, tenant_id="issues-org", template_slug="heavy_industry")
            issue_id = first["content"]["data_issues"][0]["id"]

            conn = sqlite3.connect(workspace_db)
            try:
                conn.execute("DELETE FROM fact_project_finance WHERE revenue < 0")
                conn.commit()
            finally:
                conn.close()

            res = client.post(
                "/api/orgs/current/data-issues/recheck",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "issues-org", "X-PTSC-Role": "Admin"},
                json={"issue_id": issue_id},
            )

        assert res.status_code == 200, res.text
        payload = res.json()
        assert payload["issues"] == []
        assert payload["resolved_issues"]
        assert payload["resolved_issues"][0]["id"] == issue_id
        assert payload["resolved_issues"][0]["status"] == "resolved"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector
