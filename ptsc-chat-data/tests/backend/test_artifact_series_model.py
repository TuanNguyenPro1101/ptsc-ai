"""Tests for artifact_series data model — moat #3 (recurring cadence) foundation.

Covers the extended artifact enums (board_pack / monthly_close / degraded) plus
the series + per-period run ledger: round-trip, UNIQUE(series_id, period_key)
idempotency, fail-loud status/kind validation, and the finalize gate.
"""

import sqlite3
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from artifact_store import (  # noqa: E402
    create_artifact,
    create_series,
    create_series_run,
    finalize_series_run,
    find_series_run_for_period,
    get_series,
)


@pytest.fixture
def tmp_db(tmp_path):
    db_path = str(tmp_path / "test_series.db")
    with patch("artifact_store.settings") as mock_settings:
        mock_settings.DB_PATH = db_path
        mock_settings.DATA_CONNECTOR = "sqlite"
        mock_settings.DATABASE_URL = ""
        yield db_path, mock_settings


def _ctx(mock_settings, tenant="tenant_a"):
    """Patch settings + tenant/user context for a series/artifact call."""
    return (
        patch("artifact_store.settings", mock_settings),
        patch("artifact_store.get_current_org_id", return_value=tenant),
        patch("artifact_store.get_current_user_id", return_value="agent:test"),
    )


@pytest.mark.parametrize("art_type", ["board_pack", "monthly_close"])
def test_new_artifact_types_accepted(tmp_db, art_type):
    """The two cadence artifact types are now valid (enum extension)."""
    _, mock_settings = tmp_db
    s, o, u = _ctx(mock_settings)
    with s, o, u:
        art = create_artifact(type=art_type, title=f"{art_type} 2026-06")
    assert art.type == art_type
    assert art.status == "saved"


def test_degraded_status_accepted(tmp_db):
    """A held/degraded artifact is a first-class status (fail-loud gate result)."""
    _, mock_settings = tmp_db
    s, o, u = _ctx(mock_settings)
    with s, o, u:
        art = create_artifact(type="board_pack", title="Held pack", status="degraded")
    assert art.status == "degraded"


def test_create_and_get_series_round_trip(tmp_db):
    _, mock_settings = tmp_db
    s, o, u = _ctx(mock_settings)
    with s, o, u:
        series = create_series(
            kind="board_pack",
            title="Monthly board pack",
            frequency="monthly",
            enabled=True,
            owner_user_id="user_1",
            config={"sections": ["revenue", "risk"]},
        )
        fetched = get_series(series["id"])

    assert series["id"].startswith("ser_")
    assert fetched is not None
    assert fetched["kind"] == "board_pack"
    assert fetched["frequency"] == "monthly"
    assert fetched["enabled"] is True
    assert fetched["config"] == {"sections": ["revenue", "risk"]}
    assert fetched["tenant_id"] == "tenant_a"


def test_series_tenant_isolation(tmp_db):
    _, mock_settings = tmp_db
    s, o, u = _ctx(mock_settings, tenant="tenant_a")
    with s, o, u:
        series = create_series(kind="data_health", title="A's series")
    # tenant_b cannot read tenant_a's series
    s2, o2, u2 = _ctx(mock_settings, tenant="tenant_b")
    with s2, o2, u2:
        assert get_series(series["id"]) is None


def test_series_run_idempotency_ledger(tmp_db):
    """find_series_run_for_period is empty until a run exists, then returns it."""
    _, mock_settings = tmp_db
    s, o, u = _ctx(mock_settings)
    with s, o, u:
        series = create_series(kind="monthly_close", title="Close")
        assert find_series_run_for_period(series_id=series["id"], period_key="2026-06") is None

        run = create_series_run(series_id=series["id"], period_key="2026-06", batch_id="b1")
        found = find_series_run_for_period(series_id=series["id"], period_key="2026-06")

    assert run["id"].startswith("run_")
    assert run["status"] == "pending"
    assert found is not None
    assert found["id"] == run["id"]
    assert found["period_key"] == "2026-06"


def test_series_run_unique_period(tmp_db):
    """A second run for the same (series, period) violates the UNIQUE constraint."""
    _, mock_settings = tmp_db
    s, o, u = _ctx(mock_settings)
    with s, o, u:
        series = create_series(kind="board_pack", title="Board")
        create_series_run(series_id=series["id"], period_key="2026-Q2")
        with pytest.raises(sqlite3.IntegrityError):
            create_series_run(series_id=series["id"], period_key="2026-Q2")


def test_finalize_run_degraded_holds_artifact(tmp_db):
    """finalize to degraded records the held artifact + reason, never over-writes clean."""
    _, mock_settings = tmp_db
    s, o, u = _ctx(mock_settings)
    with s, o, u:
        series = create_series(kind="board_pack", title="Board")
        run = create_series_run(series_id=series["id"], period_key="2026-06")
        art = create_artifact(type="board_pack", title="Held", status="degraded")
        finalize_series_run(
            run_id=run["id"],
            status="degraded",
            artifact_id=art.id,
            data_as_of="2026-06-30T00:00:00+00:00",
            error="missing_rows",
        )
        found = find_series_run_for_period(series_id=series["id"], period_key="2026-06")

    assert found["status"] == "degraded"
    assert found["artifact_id"] == art.id
    assert found["error"] == "missing_rows"


def test_invalid_kind_frequency_status_raise(tmp_db):
    _, mock_settings = tmp_db
    s, o, u = _ctx(mock_settings)
    with s, o, u:
        with pytest.raises(ValueError):
            create_series(kind="not_a_kind", title="x")
        with pytest.raises(ValueError):
            create_series(kind="board_pack", title="x", frequency="weekly")
        series = create_series(kind="board_pack", title="x")
        run = create_series_run(series_id=series["id"], period_key="2026-06")
        with pytest.raises(ValueError):
            finalize_series_run(run_id=run["id"], status="sent")


# ---------------------------------------------------------------------------
# Postgres lane — validates the new DDL creates on real Postgres AND that the
# artifacts DO-block re-adds the type CHECK to accept `board_pack`. SQLite has
# no CHECK on these columns, so Postgres is the only place these are exercised.
# ---------------------------------------------------------------------------


def _pg_url() -> str:
    import os
    return (
        os.environ.get("TEST_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or "postgresql://ptsc:ptsc@localhost:5432/ptsc_ai"
    ).strip()


@pytest.fixture()
def pg_ctx():
    import uuid

    url = _pg_url()
    if not url.startswith("postgres"):
        pytest.skip("no Postgres DATABASE_URL for the postgres lane")
    try:
        import psycopg
    except Exception:
        pytest.skip("psycopg not available")

    import artifact_store as _as

    _as._pg_tables_ensured = False  # force re-ensure so the new tables get created
    tenant = f"tn_{uuid.uuid4().hex[:10]}"
    with patch("artifact_store.settings") as mock_settings, \
         patch("artifact_store.get_current_org_id", return_value=tenant), \
         patch("artifact_store.get_current_user_id", return_value="agent:test"):
        mock_settings.DATA_CONNECTOR = "postgres"
        mock_settings.DATABASE_URL = url
        mock_settings.DB_PATH = ":memory:"
        try:
            _as._ensure_pg_tables(url)
        except Exception as exc:  # pragma: no cover - env dependent
            pytest.skip(f"Postgres not reachable ({exc}); `docker compose up -d postgres --wait`")
        try:
            yield tenant
        finally:
            try:
                with psycopg.connect(url, autocommit=True, connect_timeout=3) as c:
                    c.execute("DELETE FROM public.artifact_series WHERE tenant_id = %s", (tenant,))
                    c.execute("DELETE FROM public.artifacts WHERE tenant_id = %s", (tenant,))
            except Exception:
                pass


@pytest.mark.postgres
def test_pg_board_pack_artifact_accepted(pg_ctx):
    """The DO-block re-added the artifacts type CHECK to include board_pack."""
    art = create_artifact(type="board_pack", title="PG board pack", status="degraded")
    assert art.type == "board_pack"
    assert art.status == "degraded"


@pytest.mark.postgres
def test_pg_series_round_trip_and_idempotency(pg_ctx):
    import psycopg

    series = create_series(
        kind="monthly_close", title="PG close", frequency="quarterly",
        enabled=True, config={"k": "v"},
    )
    fetched = get_series(series["id"])
    assert fetched is not None
    assert fetched["frequency"] == "quarterly"
    assert fetched["enabled"] is True
    assert fetched["config"] == {"k": "v"}

    assert find_series_run_for_period(series_id=series["id"], period_key="2026-Q2") is None
    run = create_series_run(series_id=series["id"], period_key="2026-Q2", batch_id="b1")
    found = find_series_run_for_period(series_id=series["id"], period_key="2026-Q2")
    assert found["id"] == run["id"]

    art = create_artifact(type="monthly_close", title="Q2 close")
    finalize_series_run(run_id=run["id"], status="saved", artifact_id=art.id,
                        data_as_of="2026-06-30T00:00:00+00:00")
    assert find_series_run_for_period(series_id=series["id"], period_key="2026-Q2")["status"] == "saved"

    # UNIQUE(series_id, period_key) enforced on Postgres
    with pytest.raises(psycopg.errors.UniqueViolation):
        create_series_run(series_id=series["id"], period_key="2026-Q2")
