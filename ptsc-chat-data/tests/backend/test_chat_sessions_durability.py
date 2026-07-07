"""chat_sessions durability (SQLite path) — local/test behaviour unchanged.

Bug: routers/sessions.py stored chat history in the container-local SQLite DB_PATH
file regardless of DATA_CONNECTOR, so every Railway deploy (ephemeral FS, no backend
volume) wiped it. Fix: use Postgres (public.chat_sessions) when DATA_CONNECTOR=postgres.

This file locks the unchanged SQLite round-trip. The durable Postgres path (and the
"survives a deploy" proof) is in test_chat_sessions_postgres.py (the -m postgres lane).
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import settings
from schemas import ChatSessionUpsertRequest


def _req(sid: str, title: str = "T1", msgs=None) -> ChatSessionUpsertRequest:
    return ChatSessionUpsertRequest(
        id=sid,
        title=title,
        first_question="câu hỏi đầu?",
        messages=msgs if msgs is not None else [{"role": "user", "content": "xin chào"}],
    )


def test_chat_sessions_sqlite_roundtrip(tmp_path, monkeypatch):
    import main as _main
    import routers.sessions as S

    monkeypatch.setattr(_main, "DB_PATH", str(tmp_path / "sess.db"))
    monkeypatch.setattr(settings, "DATA_CONNECTOR", "sqlite")

    org, user, sid = "o1", "u1", "s1"
    detail = S._upsert_session_sync(org, user, _req(sid))
    assert detail.id == sid and detail.message_count == 1

    assert any(s.id == sid for s in S._list_sessions_sync(org, user))
    got = S._get_session_sync(org, user, sid)
    assert got is not None and got.messages == [{"role": "user", "content": "xin chào"}]

    # update keeps created_at, bumps message_count
    detail2 = S._upsert_session_sync(
        org, user, _req(sid, "T2", msgs=[{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}])
    )
    assert detail2.created_at == detail.created_at
    assert detail2.message_count == 2

    assert S._rename_session_sync(org, user, sid, "T3").title == "T3"
    # tenant isolation: another user can't see it
    assert S._get_session_sync(org, "other-user", sid) is None
    assert S._delete_session_sync(org, user, sid) is True
    assert S._get_session_sync(org, user, sid) is None


def test_chat_session_upsert_does_not_shrink_existing_history(tmp_path, monkeypatch):
    import main as _main
    import routers.sessions as S

    monkeypatch.setattr(_main, "DB_PATH", str(tmp_path / "sess_guard.db"))
    monkeypatch.setattr(settings, "DATA_CONNECTOR", "sqlite")

    org, user, sid = "o1", "u1", "s1"
    S._upsert_session_sync(
        org,
        user,
        ChatSessionUpsertRequest(
            id=sid,
            title="T1",
            first_question="câu hỏi đầu?",
            messages=[
                {"role": "user", "content": "xin chào"},
                {"role": "assistant", "content": "chào bạn"},
            ],
        ),
    )

    shrunk = S._upsert_session_sync(
        org,
        user,
        ChatSessionUpsertRequest(
            id=sid,
            title="T2",
            first_question="câu hỏi đầu?",
            messages=[{"role": "user", "content": "xin chào"}],
        ),
    )

    assert shrunk.message_count == 2
    assert len(shrunk.messages) == 2
    assert shrunk.messages[-1]["content"] == "chào bạn"
