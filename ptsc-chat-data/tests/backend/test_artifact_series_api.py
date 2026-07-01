import sqlite3
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main


def _admin_headers() -> dict[str, str]:
    return {
        "X-App-Key": "local-secret",
        "X-PTSC-Org-Id": "alpha-mech",
        "X-PTSC-Role": "Admin",
        "X-App-Role": "Admin",
        "X-App-User": "owner@alpha.example",
    }


def _member_headers() -> dict[str, str]:
    return {
        "X-App-Key": "local-secret",
        "X-PTSC-Org-Id": "alpha-mech",
        "X-PTSC-Role": "Finance Viewer",
        "X-App-Role": "Finance Viewer",
        "X-App-User": "member@alpha.example",
    }


def _seed_org_dataset(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS fact_sales_order (
            order_id TEXT PRIMARY KEY,
            order_date TEXT NOT NULL,
            status TEXT NOT NULL,
            revenue REAL NOT NULL
        );
        DELETE FROM fact_sales_order;
        INSERT INTO fact_sales_order (order_id, order_date, status, revenue)
        VALUES ('SO-1', date('now'), 'confirmed', 1500),
               ('SO-2', date('now', '-7 day'), 'confirmed', 1000);
        """
    )
    conn.execute(
        """
        UPDATE orgs
        SET active_sqlite_db_path = ?, active_import_batch_id = 'batch-123'
        WHERE org_id = 'alpha-mech'
        """,
        (db_path,),
    )
    conn.commit()
    conn.close()


def test_artifact_series_requires_admin_and_preview_never_persists(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_app_key = main.settings.APP_API_KEY
    original_auth_mode = main.settings.AUTH_MODE
    original_connector = main.settings.DATA_CONNECTOR
    original_series_flag = main.settings.ARTIFACT_SERIES_ENABLED
    original_cron_secret = main.settings.INTERNAL_CRON_SECRET

    main.DB_PATH = str(tmp_path / "artifact_series_api.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.APP_API_KEY = "local-secret"
    main.settings.AUTH_MODE = "header"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.ARTIFACT_SERIES_ENABLED = False

    try:
        with TestClient(main.app) as client:
            signup = client.post(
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
            assert signup.status_code == 200, signup.text
            _seed_org_dataset(main.DB_PATH)

            denied = client.post(
                "/api/artifacts/series",
                headers=_member_headers(),
                json={"kind": "board_pack", "title": "Monthly board"},
            )
            assert denied.status_code == 403

            create_res = client.post(
                "/api/artifacts/series",
                headers=_admin_headers(),
                json={
                    "kind": "board_pack",
                    "title": "Monthly board",
                    "frequency": "monthly",
                    "enabled": True,
                    "config": {"metric_names": ["sales_revenue"]},
                },
            )
            assert create_res.status_code == 200, create_res.text
            series_id = create_res.json()["id"]

            preview_res = client.post(
                f"/api/artifacts/series/{series_id}/preview",
                headers=_admin_headers(),
                json={"period_key": "2026-07"},
            )
            assert preview_res.status_code == 200, preview_res.text
            assert preview_res.json()["preview"] is True
            assert preview_res.json()["artifact"]["id"] == ""

            artifacts = client.get("/api/artifacts", headers=_admin_headers())
            assert artifacts.status_code == 200
            assert artifacts.json()["count"] == 0

            detail = client.get(f"/api/artifacts/series/{series_id}", headers=_admin_headers())
            assert detail.status_code == 200
            assert detail.json()["runs"] == []

            cron = client.post(
                "/api/internal/cron/run-artifact-series",
                headers={"X-Cron-Secret": ""},
            )
            assert cron.status_code == 403

            main.settings.INTERNAL_CRON_SECRET = "cron-secret"
            cron = client.post(
                "/api/internal/cron/run-artifact-series",
                headers={"X-Cron-Secret": "cron-secret"},
            )
            assert cron.status_code == 200, cron.text
            assert cron.json()["status"] == "disabled"
            assert cron.json()["processed"] == 0
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.APP_API_KEY = original_app_key
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.ARTIFACT_SERIES_ENABLED = original_series_flag
        main.settings.INTERNAL_CRON_SECRET = original_cron_secret
