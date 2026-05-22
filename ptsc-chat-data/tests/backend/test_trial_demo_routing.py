"""Trial orgs query a shared read-only SQLite demo dataset, even when the
platform connector is Postgres. Guards the data-routing for finding #2
(trial workspace had no data on the Postgres prod platform)."""
import asyncio
import sqlite3
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import settings
from request_context import RequestContext, request_context_scope
from routers._query_pipeline import _resolve_query_db_path
from sql_engine import _execute_sql_query
from workspace_dataset import trial_demo_db_path


def _make_demo_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute("CREATE TABLE dim_business_unit (unit_name TEXT)")
        conn.execute("INSERT INTO dim_business_unit (unit_name) VALUES ('Operations South')")
        conn.commit()
    finally:
        conn.close()


def test_resolve_query_db_path_routes_trial_to_shared_demo() -> None:
    # A trial org ignores its own (empty) workspace and reads the shared demo.
    resolved = _resolve_query_db_path({"role": "trial", "org_id": "org_trial_x"})
    assert resolved == trial_demo_db_path()


def test_resolve_query_db_path_non_trial_uses_workspace(monkeypatch) -> None:
    # Non-trial roles keep the normal per-org workspace resolution (base path
    # for the default org in sqlite mode) — the trial demo branch is not taken.
    monkeypatch.setattr(settings, "DATA_CONNECTOR", "sqlite")
    resolved = _resolve_query_db_path({"role": "admin", "org_id": "default"})
    assert resolved == settings.DB_PATH


def test_trial_executes_on_sqlite_demo_even_under_postgres(tmp_path, monkeypatch) -> None:
    # Platform connector is Postgres, but a trial request must still run against
    # the SQLite demo file it was handed — proving the connector is forced.
    demo = tmp_path / "trial_demo.db"
    _make_demo_db(demo)
    monkeypatch.setattr(settings, "DATA_CONNECTOR", "postgres")

    with request_context_scope(RequestContext(org_id="org_trial_x", role="trial")):
        rows, columns = asyncio.run(_execute_sql_query(str(demo), "SELECT unit_name FROM dim_business_unit"))

    assert columns == ["unit_name"]
    assert rows == [{"unit_name": "Operations South"}]


def test_connector_type_is_role_gated(tmp_path, monkeypatch) -> None:
    # The connector override is strictly role-based: trial forces "sqlite",
    # everyone else keeps the platform connector (connector_type=None). Capture
    # the argument instead of hitting a real Postgres so the test is hermetic.
    demo = tmp_path / "trial_demo.db"
    _make_demo_db(demo)
    monkeypatch.setattr(settings, "DATA_CONNECTOR", "postgres")

    captured: list[str | None] = []

    class _FakeConnector:
        async def execute(self, sql: str):
            return ([{"unit_name": "Operations South"}], ["unit_name"])

    def _fake_build(target, connector_type=None):
        captured.append(connector_type)
        return _FakeConnector()

    monkeypatch.setattr("sql_engine.build_data_connector", _fake_build)

    with request_context_scope(RequestContext(org_id="org_trial_x", role="trial")):
        asyncio.run(_execute_sql_query(str(demo), "SELECT unit_name FROM dim_business_unit"))
    with request_context_scope(RequestContext(org_id="org_real", role="admin")):
        asyncio.run(_execute_sql_query(str(demo), "SELECT unit_name FROM dim_business_unit"))

    assert captured == ["sqlite", None]


def test_paid_empty_workspace_relation_error_asks_for_upload(monkeypatch) -> None:
    monkeypatch.setattr(settings, "DATA_CONNECTOR", "postgres")

    class _FakeConnector:
        async def execute(self, sql: str):
            raise RuntimeError('relation "fact_project_finance" does not exist')

    monkeypatch.setattr("sql_engine.build_data_connector", lambda target, connector_type=None: _FakeConnector())
    monkeypatch.setattr("org_store.get_org", lambda org_id: {"org_id": org_id, "industry": "heavy_industry", "plan": "active"})
    monkeypatch.setattr("readiness.build_org_readiness", lambda org: {"has_data": False})

    with request_context_scope(RequestContext(org_id="org_paid_empty", role="admin")):
        with pytest.raises(ValueError, match="chưa có dữ liệu riêng.*upload file Excel"):
            asyncio.run(_execute_sql_query("/tmp/unused.db", "SELECT * FROM fact_project_finance"))
