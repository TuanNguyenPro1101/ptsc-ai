"""Marketing opt-in durability — WS-B of docs/audit/durability-class-sweep-2026-07-02.md.

Proves the unsubscribe write (org_members.marketing_opt_in) is durable: it now goes
through org_store, so on Postgres it lands in public.org_members and survives a
pool reset (the deploy proxy). Before this fix it was a SQLite-only write to an
ephemeral container file, and the Postgres org_members had no marketing_opt_in
column at all — so every real unsubscribe 404'd and no opt-out was ever recorded.

Also locks the two fail-loud guards this fix added (email_lifecycle refuses to run
on Postgres; tenant_override writes warn loudly on Postgres).
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import settings


def _read_optin_sqlite(org_id: str, user_id: str):
    import org_store

    conn = org_store._sqlite_connect()
    try:
        row = conn.execute(
            "SELECT marketing_opt_in FROM org_members WHERE org_id = ? AND user_id = ?",
            (org_id, user_id),
        ).fetchone()
    finally:
        conn.close()
    return None if row is None else row["marketing_opt_in"]


# --- SQLite lane: store mutator + endpoint rewire --------------------------

def test_set_marketing_opt_in_persists_and_rowcount(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "DB_PATH", str(tmp_path / "t.db"))
    import org_store

    created = org_store.create_org_with_admin(
        user_id="u1", user_email="u1@x.com", org_id="mkt_sqlite_org", org_name="X"
    )
    org = created["org_id"]

    assert org_store.set_marketing_opt_in(org, "u1", False) == 1
    assert _read_optin_sqlite(org, "u1") == 0
    # An unknown org/user pair updates nothing — no fabricated row.
    assert org_store.set_marketing_opt_in(org, "ghost", False) == 0
    # Re-opt-in flips back.
    assert org_store.set_marketing_opt_in(org, "u1", True) == 1
    assert _read_optin_sqlite(org, "u1") == 1


def test_unsubscribe_endpoint_flips_optin_and_404s(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "DB_PATH", str(tmp_path / "t.db"))
    import notifications
    import org_store
    from fastapi import HTTPException
    from routers.users import unsubscribe

    created = org_store.create_org_with_admin(
        user_id="u1", user_email="u1@x.com", org_id="unsub_org", org_name="X"
    )
    org = created["org_id"]

    token = notifications._sign_unsubscribe_token("u1", org)
    res = asyncio.run(unsubscribe(token=token))
    assert res["unsubscribed"] is True
    assert _read_optin_sqlite(org, "u1") == 0

    # A validly-signed token for a non-existent member must 404, not silent-200.
    ghost = notifications._sign_unsubscribe_token("ghost", "ghost_org")
    with pytest.raises(HTTPException) as exc:
        asyncio.run(unsubscribe(token=ghost))
    assert exc.value.status_code == 404


# --- Fail-loud guards this fix added ---------------------------------------

def test_email_lifecycle_run_daily_fails_loud_on_postgres(monkeypatch):
    import jobs.email_lifecycle as EL

    monkeypatch.setattr(EL.settings, "DATA_CONNECTOR", "postgres")
    with pytest.raises(RuntimeError, match="not ported to the Postgres connector"):
        EL.run_daily(dry_run=True)


def test_tenant_override_write_warns_on_postgres(monkeypatch, tmp_path, caplog):
    import tenant_overrides as TO

    monkeypatch.setattr(TO.settings, "DATA_CONNECTOR", "postgres")
    monkeypatch.setattr(TO.settings, "TENANT_OVERRIDE_DIR", str(tmp_path))
    with caplog.at_level(logging.WARNING):
        TO.save_override_payload("org-x", {"metrics": {}})
    assert any("tenant_override_ephemeral_write" in r.getMessage() for r in caplog.records)


def test_tenant_override_write_silent_on_sqlite(monkeypatch, tmp_path, caplog):
    import tenant_overrides as TO

    monkeypatch.setattr(TO.settings, "TENANT_OVERRIDE_DIR", str(tmp_path))
    # DATA_CONNECTOR is pinned to sqlite by conftest.
    with caplog.at_level(logging.WARNING):
        TO.save_override_payload("org-y", {"metrics": {}})
    assert not any(
        "tenant_override_ephemeral_write" in r.getMessage() for r in caplog.records
    )


# --- Postgres lane: durability across a pool reset (the deploy proxy) -------

@pytest.mark.postgres
def test_marketing_opt_in_survives_pool_reset_postgres():
    import org_store
    from postgres_pool import close_all_pools

    pg_url = os.getenv("DATABASE_URL") or os.getenv("PTSC_TEST_POSTGRES_URL") or ""
    if not pg_url.startswith("postgres"):
        pytest.skip("Postgres lane requires DATABASE_URL/PTSC_TEST_POSTGRES_URL")

    orig_url, orig_conn = settings.DATABASE_URL, settings.DATA_CONNECTOR
    settings.DATABASE_URL = pg_url
    settings.DATA_CONNECTOR = "postgres"
    org_store._tables_ensured = False
    close_all_pools()

    org = "mkt_optin_pg_org"
    real_org = org
    try:
        created = org_store.create_org_with_admin(
            user_id="u1", user_email="u1@x.com", org_id=org, org_name="MktOrg",
            role="admin", plan="trial",
        )
        real_org = created["org_id"]
        assert org_store.set_marketing_opt_in(real_org, "u1", False) == 1

        # Durability proxy: drop the pool (≈ a deploy) and read straight from PG.
        close_all_pools()
        import psycopg

        with psycopg.connect(pg_url) as conn:
            row = conn.execute(
                "SELECT marketing_opt_in FROM public.org_members "
                "WHERE org_id = %s AND user_id = %s",
                (real_org, "u1"),
            ).fetchone()
        assert row is not None and row[0] == 0, (
            "opt-out did NOT persist in Postgres — would be lost on deploy"
        )
        assert org_store.set_marketing_opt_in(real_org, "ghost", False) == 0
    finally:
        import psycopg

        with psycopg.connect(pg_url) as conn:
            conn.execute("DELETE FROM public.org_members WHERE org_id = %s", (real_org,))
            conn.execute("DELETE FROM public.orgs WHERE org_id = %s", (real_org,))
            conn.commit()
        settings.DATABASE_URL, settings.DATA_CONNECTOR = orig_url, orig_conn
        org_store._tables_ensured = False
        close_all_pools()
