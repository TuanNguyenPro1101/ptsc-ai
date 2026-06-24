# ruff: noqa: E402
"""ADR-019 structural guard on real Postgres: the DDL event trigger blocks a
control-plane table inside an ``org_*`` schema, leaves tenant business tables and
``public`` alone, and the runtime detector finds any shadow that exists."""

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


@pytest.fixture()
def pg_conn():
    url = _database_url()
    if not url.startswith("postgres"):
        pytest.skip("no Postgres DATABASE_URL for the postgres lane")
    try:
        import psycopg
        from psycopg.rows import dict_row
    except Exception:  # pragma: no cover
        pytest.skip("psycopg not available")
    try:
        conn = psycopg.connect(url, autocommit=True, row_factory=dict_row, connect_timeout=3)
    except Exception as exc:  # pragma: no cover - env dependent
        pytest.skip(f"Postgres not reachable ({exc}); `docker compose up -d postgres --wait`")
    try:
        yield conn
    finally:
        conn.close()


def test_detector_finds_then_clears_shadow(pg_conn) -> None:
    from control_plane_guard import detect_control_plane_shadows

    schema = f"org_det_{uuid.uuid4().hex[:8]}"
    try:
        pg_conn.execute(f'CREATE SCHEMA "{schema}"')
        pg_conn.execute(f'CREATE TABLE "{schema}".org_memory (id text primary key)')
        found = detect_control_plane_shadows(pg_conn)
        assert (schema, "org_memory") in found
    finally:
        pg_conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
    assert (schema, "org_memory") not in detect_control_plane_shadows(pg_conn)


def test_event_trigger_blocks_shadow_but_allows_business_and_public(pg_conn) -> None:
    import psycopg

    from control_plane_guard import _install_trigger_sql, _trigger_function_sql

    tenant = f"org_trg_{uuid.uuid4().hex[:8]}"
    notorg = f"biz_trg_{uuid.uuid4().hex[:8]}"  # NOT an org_* schema → never matched
    try:
        pg_conn.execute(_trigger_function_sql())
        pg_conn.execute(_install_trigger_sql())
        pg_conn.execute(f'CREATE SCHEMA "{tenant}"')
        pg_conn.execute(f'CREATE SCHEMA "{notorg}"')

        # 1) control-plane table inside a tenant schema → BLOCKED.
        with pytest.raises(psycopg.errors.RaiseException) as exc:
            pg_conn.execute(f'CREATE TABLE "{tenant}".documents (doc_id text primary key)')
        assert "ADR-019" in str(exc.value)

        # 2) tenant business table → ALLOWED (not a control-plane name).
        pg_conn.execute(f'CREATE TABLE "{tenant}".dim_widget (id int)')
        assert pg_conn.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_schema=%s AND table_name='dim_widget'",
            (tenant,),
        ).fetchone() is not None

        # 3) control-plane NAME in a non-org schema → ALLOWED (only org_* is locked).
        pg_conn.execute(f'CREATE TABLE "{notorg}".documents (doc_id text primary key)')
        assert pg_conn.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_schema=%s AND table_name='documents'",
            (notorg,),
        ).fetchone() is not None
    finally:
        pg_conn.execute("DROP EVENT TRIGGER IF EXISTS orca_block_control_plane_shadow_trg")
        pg_conn.execute("DROP FUNCTION IF EXISTS public.orca_block_control_plane_shadow()")
        pg_conn.execute(f'DROP SCHEMA IF EXISTS "{tenant}" CASCADE')
        pg_conn.execute(f'DROP SCHEMA IF EXISTS "{notorg}" CASCADE')
