from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

pytestmark = pytest.mark.postgres


def _database_url() -> str:
    return (
        os.environ.get("TEST_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or "postgresql://ptsc:ptsc@localhost:5432/ptsc_ai"
    ).strip()


@pytest.fixture(scope="module")
def pg_url() -> str:
    url = _database_url()
    if not url.startswith("postgres"):
        pytest.skip("no Postgres DATABASE_URL for the postgres lane")
    try:
        import psycopg

        with psycopg.connect(url, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"Postgres not reachable ({exc}); `docker compose up -d postgres`")
    return url


def test_postgres_org_data_versions_are_org_scoped(monkeypatch, pg_url) -> None:
    from data_batch_store import ensure_data_batch_tables
    from data_version import current_org_data_version, record_version_event
    from postgres_pool import acquire

    monkeypatch.setattr("config.settings.DATA_CONNECTOR", "postgres")
    monkeypatch.setattr("config.settings.DATABASE_URL", pg_url)

    org_a = f"pg-dv-a-{uuid.uuid4().hex[:8]}"
    org_b = f"pg-dv-b-{uuid.uuid4().hex[:8]}"
    ensure_data_batch_tables()
    try:
        a1 = record_version_event(org_a, "commit", "batch-a1")
        b1 = record_version_event(org_b, "commit", "batch-b1")
        a2 = record_version_event(org_a, "rollback", "batch-a2")

        assert a2 > a1
        assert b1 > a1
        assert current_org_data_version(org_a) == a2
        assert current_org_data_version(org_b) == b1
        assert current_org_data_version(org_a) != current_org_data_version(org_b)
    finally:
        with acquire(pg_url) as conn:
            conn.execute("DELETE FROM org_data_versions WHERE org_id IN (%s, %s)", (org_a, org_b))
