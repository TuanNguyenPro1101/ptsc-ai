import asyncio
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from artifact_store import create_series, find_series_run_for_period, list_artifacts
from briefing_artifact_engine import run_series_period


def _seed_board_pack_db(db_path: str, *, stale: bool = False, include_empty_ar: bool = False) -> None:
    today = datetime.now(timezone.utc).date()
    current_day = today - timedelta(days=0 if not stale else 6)
    previous_day = current_day - timedelta(days=7)

    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE orgs (
            org_id TEXT PRIMARY KEY,
            org_name TEXT NOT NULL,
            industry TEXT NOT NULL DEFAULT 'mechanical_manufacturing',
            active_import_batch_id TEXT,
            active_sqlite_db_path TEXT
        );
        CREATE TABLE fact_sales_order (
            order_id TEXT PRIMARY KEY,
            order_date TEXT NOT NULL,
            status TEXT NOT NULL,
            revenue REAL NOT NULL
        );
        """
    )
    if include_empty_ar:
        conn.executescript(
            """
            CREATE TABLE fact_ar_aging (
                invoice_id TEXT,
                snapshot_date TEXT,
                outstanding_amount REAL,
                days_outstanding REAL
            );
            """
        )

    conn.execute(
        """
        INSERT INTO orgs (org_id, org_name, industry, active_import_batch_id, active_sqlite_db_path)
        VALUES (?, ?, ?, ?, ?)
        """,
        ("tenant_alpha", "Alpha Mechanical", "mechanical_manufacturing", "batch-123", db_path),
    )
    conn.executemany(
        """
        INSERT INTO fact_sales_order (order_id, order_date, status, revenue)
        VALUES (?, ?, ?, ?)
        """,
        [
            ("SO-CUR-1", current_day.isoformat(), "confirmed", 1200),
            ("SO-CUR-2", current_day.isoformat(), "confirmed", 800),
            ("SO-PREV-1", previous_day.isoformat(), "confirmed", 1000),
            ("SO-DRAFT", current_day.isoformat(), "draft", 9999),
        ],
    )
    conn.commit()
    conn.close()


@contextmanager
def _patch_settings(db_path: str):
    with patch("artifact_store.settings") as artifact_settings, patch(
        "briefing_engine.settings"
    ) as briefing_settings, patch("briefing_artifact_engine.settings") as engine_settings:
        artifact_settings.DB_PATH = db_path
        artifact_settings.DATA_CONNECTOR = "sqlite"
        artifact_settings.DATABASE_URL = ""
        briefing_settings.DB_PATH = db_path
        briefing_settings.DATA_CONNECTOR = "sqlite"
        briefing_settings.DATABASE_URL = ""
        engine_settings.DB_PATH = db_path
        engine_settings.DATA_CONNECTOR = "sqlite"
        engine_settings.DATABASE_URL = ""
        yield


def test_clean_period_saves_artifact_and_matches_metric_snapshot(tmp_path) -> None:
    db_path = str(tmp_path / "briefing_artifact_clean.db")
    _seed_board_pack_db(db_path)
    series = {
        "id": "",
        "tenant_id": "tenant_alpha",
        "kind": "board_pack",
        "title": "Board pack",
        "frequency": "monthly",
        "config": {"metric_names": ["sales_revenue"]},
        "owner_user_id": "",
    }
    org = {
        "org_id": "tenant_alpha",
        "org_name": "Alpha Mechanical",
        "industry": "mechanical_manufacturing",
        "active_import_batch_id": "batch-123",
        "active_sqlite_db_path": db_path,
    }
    access_context = {"org_id": "tenant_alpha", "role": "admin", "rbac_enabled": False, "policy": {}, "user_id": "admin@example.com"}

    with _patch_settings(db_path):
        stored = create_series(
            kind="board_pack",
            title="Board pack",
            frequency="monthly",
            config={"metric_names": ["sales_revenue"]},
            tenant_id="tenant_alpha",
        )
        series["id"] = stored["id"]
        payload = asyncio.run(
            run_series_period(series=series, period_key="2026-07", access_context=access_context, org=org)
        )

    assert payload["status"] == "saved"
    assert payload["artifact"]["type"] == "board_pack"
    assert payload["run"]["status"] == "saved"
    assert payload["artifact"]["content"]["snapshots"][0]["value"] == 2000


def test_stale_or_missing_rows_finalize_as_degraded(tmp_path) -> None:
    db_path = str(tmp_path / "briefing_artifact_degraded.db")
    _seed_board_pack_db(db_path, stale=True, include_empty_ar=True)
    org = {
        "org_id": "tenant_alpha",
        "org_name": "Alpha Mechanical",
        "industry": "mechanical_manufacturing",
        "active_import_batch_id": "batch-123",
        "active_sqlite_db_path": db_path,
    }
    access_context = {"org_id": "tenant_alpha", "role": "admin", "rbac_enabled": False, "policy": {}, "user_id": "admin@example.com"}

    with _patch_settings(db_path):
        series = create_series(
            kind="monthly_close",
            title="Monthly close",
            frequency="monthly",
            config={"metric_names": ["sales_revenue", "ar_days_outstanding"]},
            tenant_id="tenant_alpha",
        )
        payload = asyncio.run(
            run_series_period(series=series, period_key="2026-07", access_context=access_context, org=org)
        )

    assert payload["status"] == "degraded"
    assert payload["run"]["status"] == "degraded"
    assert payload["artifact"]["status"] == "degraded"
    assert "missing_rows:ar_days_outstanding" in str(payload["error"])


def test_preview_never_persists_artifact_or_ledger(tmp_path) -> None:
    db_path = str(tmp_path / "briefing_artifact_preview.db")
    _seed_board_pack_db(db_path)
    org = {
        "org_id": "tenant_alpha",
        "org_name": "Alpha Mechanical",
        "industry": "mechanical_manufacturing",
        "active_import_batch_id": "batch-123",
        "active_sqlite_db_path": db_path,
    }
    access_context = {"org_id": "tenant_alpha", "role": "admin", "rbac_enabled": False, "policy": {}, "user_id": "admin@example.com"}

    with _patch_settings(db_path):
        series = create_series(
            kind="board_pack",
            title="Preview pack",
            frequency="monthly",
            config={"metric_names": ["sales_revenue"]},
            tenant_id="tenant_alpha",
        )
        before_count = len(list_artifacts(tenant_id="tenant_alpha"))
        payload = asyncio.run(
            run_series_period(
                series=series,
                period_key="2026-07",
                access_context=access_context,
                org=org,
                preview=True,
            )
        )
        after_count = len(list_artifacts(tenant_id="tenant_alpha"))
        run = find_series_run_for_period(series_id=series["id"], period_key="2026-07")

    assert payload["preview"] is True
    assert payload["artifact"]["id"] == ""
    assert before_count == after_count == 0
    assert run is None


def test_rerun_same_period_reuses_saved_run_without_duplicate_artifact(tmp_path) -> None:
    db_path = str(tmp_path / "briefing_artifact_idempotent.db")
    _seed_board_pack_db(db_path)
    org = {
        "org_id": "tenant_alpha",
        "org_name": "Alpha Mechanical",
        "industry": "mechanical_manufacturing",
        "active_import_batch_id": "batch-123",
        "active_sqlite_db_path": db_path,
    }
    access_context = {"org_id": "tenant_alpha", "role": "admin", "rbac_enabled": False, "policy": {}, "user_id": "admin@example.com"}

    with _patch_settings(db_path):
        series = create_series(
            kind="board_pack",
            title="Board pack",
            frequency="monthly",
            config={"metric_names": ["sales_revenue"]},
            tenant_id="tenant_alpha",
        )
        first = asyncio.run(
            run_series_period(series=series, period_key="2026-07", access_context=access_context, org=org)
        )
        second = asyncio.run(
            run_series_period(series=series, period_key="2026-07", access_context=access_context, org=org)
        )
        artifacts = list_artifacts(tenant_id="tenant_alpha")

    assert first["run"]["id"] == second["run"]["id"]
    assert second["reused"] is True
    assert len(artifacts) == 1
