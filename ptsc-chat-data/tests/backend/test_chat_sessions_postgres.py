"""chat_sessions durability — Postgres lane (-m postgres).

Proves chat history (a) is stored in Postgres when DATA_CONNECTOR=postgres and
(b) SURVIVES A CONNECTION-POOL RESET — the proxy for a backend restart/deploy, which
is exactly what wiped the old container-local SQLite history. Auto-skips without a
Postgres URL so the default suite stays green.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import settings
from schemas import ChatSessionUpsertRequest

pytestmark = pytest.mark.postgres


def _req(sid: str) -> ChatSessionUpsertRequest:
    return ChatSessionUpsertRequest(
        id=sid,
        title="T1",
        first_question="câu hỏi đầu?",
        messages=[{"role": "user", "content": "xin chào"}],
    )


def test_chat_sessions_persist_in_postgres_across_pool_reset():
    import routers.sessions as S
    from postgres_pool import close_all_pools

    pg_url = os.getenv("DATABASE_URL") or os.getenv("PTSC_TEST_POSTGRES_URL") or ""
    if not pg_url.startswith("postgres"):
        pytest.skip("Postgres lane requires DATABASE_URL/PTSC_TEST_POSTGRES_URL")

    orig_url, orig_conn = settings.DATABASE_URL, settings.DATA_CONNECTOR
    settings.DATABASE_URL = pg_url
    settings.DATA_CONNECTOR = "postgres"
    S._pg_tables_ensured = False
    close_all_pools()

    org, user, sid = "chat_durability_org", "u1", "s-pg-1"
    try:
        detail = S._upsert_session_sync(org, user, _req(sid))
        assert detail.id == sid and detail.message_count == 1
        assert any(s.id == sid for s in S._list_sessions_sync(org, user))

        # Durability proxy: drop the pool (≈ a backend restart/deploy) and re-read.
        # The row lives in Postgres, not the pool, so it must still be there.
        close_all_pools()
        got = S._get_session_sync(org, user, sid)
        assert got is not None, "chat history did NOT survive a pool reset — would be lost on deploy"
        assert got.messages == [{"role": "user", "content": "xin chào"}]

        grown = S._upsert_session_sync(
            org,
            user,
            ChatSessionUpsertRequest(
                id=sid,
                title="T2",
                first_question="câu hỏi đầu?",
                messages=[
                    {"role": "user", "content": "xin chào"},
                    {"role": "assistant", "content": "chào bạn"},
                ],
            ),
        )
        assert grown.message_count == 2

        shrunk = S._upsert_session_sync(org, user, _req(sid))
        assert shrunk.message_count == 2
        assert len(shrunk.messages) == 2

        # tenant isolation + rename + delete on the PG path
        assert S._get_session_sync(org, "other-user", sid) is None
        assert S._rename_session_sync(org, user, sid, "Renamed").title == "Renamed"
        assert S._delete_session_sync(org, user, sid) is True
        assert S._get_session_sync(org, user, sid) is None
    finally:
        import psycopg
        with psycopg.connect(pg_url) as conn:
            conn.execute("DELETE FROM public.chat_sessions WHERE org_id = %s", (org,))
            conn.commit()
        settings.DATABASE_URL, settings.DATA_CONNECTOR = orig_url, orig_conn
        S._pg_tables_ensured = False
        close_all_pools()
