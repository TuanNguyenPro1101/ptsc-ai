"""Chat session CRUD endpoints: list, get, upsert, rename, delete.

Durable storage: chat history (the `chat_sessions` table) lives in Postgres when
`DATA_CONNECTOR=postgres` (control-plane `public.chat_sessions`, tenant-scoped by
org_id+user_id, mirroring document_store/feature_settings_store) and in the SQLite
`DB_PATH` file otherwise. The SQLite file on a container is ephemeral, so storing
history there would lose it on every deploy — Postgres is the durable home on prod.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading

from fastapi import APIRouter, HTTPException, Request

from config import settings
from observability import utcnow_iso
from routers._deps import _reject_public_demo_admin_access, _require_authenticated_access
from schemas import (
    ChatSessionDetail,
    ChatSessionListResponse,
    ChatSessionRenameRequest,
    ChatSessionSummary,
    ChatSessionUpsertRequest,
)

router = APIRouter()

_pg_tables_ensured = False
_pg_tables_lock = threading.Lock()


def _is_postgres() -> bool:
    return str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres"


def _connect_sqlite() -> sqlite3.Connection:
    """Tests patch `main.DB_PATH`; lazy-import to read the patched value at call time."""
    import main as _main
    conn = sqlite3.connect(_main.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_sqlite_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS chat_sessions (
            org_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            id TEXT NOT NULL,
            title TEXT NOT NULL,
            first_question TEXT,
            messages TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            message_count INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (org_id, user_id, id)
        );
        CREATE INDEX IF NOT EXISTS idx_chat_sessions_owner_updated
            ON chat_sessions (org_id, user_id, updated_at DESC);
        """
    )


def _pg_tables_sql() -> str:
    # created_at/updated_at/messages kept as TEXT (not TIMESTAMPTZ/JSONB) so the Python
    # read/write path is byte-identical to SQLite; ISO-8601 strings still sort correctly
    # for ORDER BY updated_at DESC.
    return """
CREATE TABLE IF NOT EXISTS public.chat_sessions (
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    id TEXT NOT NULL,
    title TEXT NOT NULL,
    first_question TEXT,
    messages TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    message_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (org_id, user_id, id)
);
CREATE INDEX IF NOT EXISTS idx_chat_sessions_owner_updated
    ON public.chat_sessions (org_id, user_id, updated_at DESC);
"""


def _ensure_postgres_tables(database_url: str) -> None:
    global _pg_tables_ensured
    if _pg_tables_ensured:
        return
    from postgres_pool import acquire_public

    with _pg_tables_lock:
        if _pg_tables_ensured:
            return
        with acquire_public(database_url) as conn:
            conn.execute(_pg_tables_sql())
        _pg_tables_ensured = True


def _connect_postgres():
    from postgres_pool import acquire_public

    database_url = str(settings.DATABASE_URL or "").strip()
    if not database_url:
        raise RuntimeError("Chat sessions require DATABASE_URL for Postgres mode")
    _ensure_postgres_tables(database_url)
    return acquire_public(database_url)


def _row_to_summary(row) -> ChatSessionSummary:
    return ChatSessionSummary(
        id=row["id"],
        title=row["title"],
        first_question=row["first_question"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        message_count=row["message_count"] or 0,
    )


def _session_scope(access_context: dict[str, str]) -> tuple[str, str]:
    return (
        str(access_context.get("org_id") or "default"),
        str(access_context.get("user_id") or ""),
    )


def _list_sessions_sync(org_id: str, user_id: str) -> list[ChatSessionSummary]:
    if _is_postgres():
        with _connect_postgres() as conn:
            rows = conn.execute(
                "SELECT id, title, first_question, created_at, updated_at, message_count "
                "FROM public.chat_sessions WHERE org_id = %s AND user_id = %s ORDER BY updated_at DESC",
                (org_id, user_id),
            ).fetchall()
        return [_row_to_summary(r) for r in rows]
    conn = _connect_sqlite()
    try:
        _ensure_sqlite_tables(conn)
        cur = conn.execute(
            "SELECT id, title, first_question, created_at, updated_at, message_count "
            "FROM chat_sessions WHERE org_id = ? AND user_id = ? ORDER BY updated_at DESC",
            (org_id, user_id),
        )
        return [_row_to_summary(r) for r in cur.fetchall()]
    finally:
        conn.close()


def _detail_from_row(row) -> ChatSessionDetail:
    try:
        messages = json.loads(row["messages"]) if row["messages"] else []
    except json.JSONDecodeError:
        messages = []
    return ChatSessionDetail(
        id=row["id"],
        title=row["title"],
        first_question=row["first_question"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        message_count=row["message_count"] or 0,
        messages=messages,
    )


def _get_session_sync(org_id: str, user_id: str, session_id: str) -> ChatSessionDetail | None:
    if _is_postgres():
        with _connect_postgres() as conn:
            row = conn.execute(
                "SELECT id, title, first_question, messages, created_at, updated_at, message_count "
                "FROM public.chat_sessions WHERE org_id = %s AND user_id = %s AND id = %s",
                (org_id, user_id, session_id),
            ).fetchone()
        return _detail_from_row(row) if row else None
    conn = _connect_sqlite()
    try:
        _ensure_sqlite_tables(conn)
        cur = conn.execute(
            "SELECT id, title, first_question, messages, created_at, updated_at, message_count "
            "FROM chat_sessions WHERE org_id = ? AND user_id = ? AND id = ?",
            (org_id, user_id, session_id),
        )
        row = cur.fetchone()
        return _detail_from_row(row) if row else None
    finally:
        conn.close()


def _upsert_session_sync(org_id: str, user_id: str, req: ChatSessionUpsertRequest) -> ChatSessionDetail:
    now = utcnow_iso()
    messages_json = json.dumps(req.messages, ensure_ascii=False)
    message_count = len(req.messages)

    if _is_postgres():
        with _connect_postgres() as conn:
            existing = conn.execute(
                "SELECT created_at, messages, message_count FROM public.chat_sessions WHERE org_id = %s AND user_id = %s AND id = %s",
                (org_id, user_id, req.id),
            ).fetchone()
            if existing and int(existing["message_count"] or 0) > message_count:
                stored = _detail_from_row(
                    {
                        "id": req.id,
                        "title": req.title,
                        "first_question": req.first_question or "",
                        "messages": existing["messages"],
                        "created_at": existing["created_at"],
                        "updated_at": now,
                        "message_count": existing["message_count"],
                    }
                )
                conn.execute(
                    "UPDATE public.chat_sessions SET title = %s, first_question = COALESCE(%s, public.chat_sessions.first_question), updated_at = %s "
                    "WHERE org_id = %s AND user_id = %s AND id = %s",
                    (req.title, req.first_question, now, org_id, user_id, req.id),
                )
                return ChatSessionDetail(
                    id=stored.id,
                    title=req.title,
                    first_question=req.first_question or stored.first_question,
                    created_at=stored.created_at,
                    updated_at=now,
                    message_count=stored.message_count,
                    messages=stored.messages,
                )
            row = conn.execute(
                "INSERT INTO public.chat_sessions "
                "(org_id, user_id, id, title, first_question, messages, created_at, updated_at, message_count) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (org_id, user_id, id) DO UPDATE SET "
                "title = EXCLUDED.title, "
                "first_question = COALESCE(EXCLUDED.first_question, public.chat_sessions.first_question), "
                "messages = EXCLUDED.messages, "
                "updated_at = EXCLUDED.updated_at, "
                "message_count = EXCLUDED.message_count "
                "RETURNING created_at",
                (org_id, user_id, req.id, req.title, req.first_question, messages_json, now, now, message_count),
            ).fetchone()
        created_at = row["created_at"] if row else now
        return ChatSessionDetail(
            id=req.id,
            title=req.title,
            first_question=req.first_question,
            created_at=created_at,
            updated_at=now,
            message_count=message_count,
            messages=req.messages,
        )

    conn = _connect_sqlite()
    try:
        _ensure_sqlite_tables(conn)
        cur = conn.execute(
            "SELECT created_at FROM chat_sessions WHERE org_id = ? AND user_id = ? AND id = ?",
            (org_id, user_id, req.id),
        )
        existing = cur.fetchone()
        if existing:
            existing_count = conn.execute(
                "SELECT messages, message_count FROM chat_sessions WHERE org_id = ? AND user_id = ? AND id = ?",
                (org_id, user_id, req.id),
            ).fetchone()
            if existing_count and int(existing_count["message_count"] or 0) > message_count:
                conn.execute(
                    "UPDATE chat_sessions SET title = ?, first_question = COALESCE(?, first_question), updated_at = ? "
                    "WHERE org_id = ? AND user_id = ? AND id = ?",
                    (req.title, req.first_question, now, org_id, user_id, req.id),
                )
                conn.commit()
                return ChatSessionDetail(
                    id=req.id,
                    title=req.title,
                    first_question=req.first_question,
                    created_at=existing["created_at"],
                    updated_at=now,
                    message_count=int(existing_count["message_count"] or 0),
                    messages=json.loads(existing_count["messages"]) if existing_count["messages"] else [],
                )
            conn.execute(
                "UPDATE chat_sessions SET title = ?, first_question = COALESCE(?, first_question), "
                "messages = ?, updated_at = ?, message_count = ? "
                "WHERE org_id = ? AND user_id = ? AND id = ?",
                (req.title, req.first_question, messages_json, now, message_count, org_id, user_id, req.id),
            )
            created_at = existing["created_at"]
        else:
            conn.execute(
                "INSERT INTO chat_sessions (org_id, user_id, id, title, first_question, messages, created_at, updated_at, message_count) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (org_id, user_id, req.id, req.title, req.first_question, messages_json, now, now, message_count),
            )
            created_at = now
        conn.commit()
        return ChatSessionDetail(
            id=req.id,
            title=req.title,
            first_question=req.first_question,
            created_at=created_at,
            updated_at=now,
            message_count=message_count,
            messages=req.messages,
        )
    finally:
        conn.close()


def _rename_session_sync(org_id: str, user_id: str, session_id: str, title: str) -> ChatSessionSummary | None:
    now = utcnow_iso()
    if _is_postgres():
        with _connect_postgres() as conn:
            row = conn.execute(
                "UPDATE public.chat_sessions SET title = %s, updated_at = %s "
                "WHERE org_id = %s AND user_id = %s AND id = %s "
                "RETURNING id, title, first_question, created_at, updated_at, message_count",
                (title, now, org_id, user_id, session_id),
            ).fetchone()
        return _row_to_summary(row) if row else None
    conn = _connect_sqlite()
    try:
        _ensure_sqlite_tables(conn)
        cur = conn.execute(
            "UPDATE chat_sessions SET title = ?, updated_at = ? "
            "WHERE org_id = ? AND user_id = ? AND id = ?",
            (title, now, org_id, user_id, session_id),
        )
        if cur.rowcount == 0:
            return None
        conn.commit()
        cur = conn.execute(
            "SELECT id, title, first_question, created_at, updated_at, message_count "
            "FROM chat_sessions WHERE org_id = ? AND user_id = ? AND id = ?",
            (org_id, user_id, session_id),
        )
        row = cur.fetchone()
        return _row_to_summary(row) if row else None
    finally:
        conn.close()


def _delete_session_sync(org_id: str, user_id: str, session_id: str) -> bool:
    if _is_postgres():
        with _connect_postgres() as conn:
            cur = conn.execute(
                "DELETE FROM public.chat_sessions WHERE org_id = %s AND user_id = %s AND id = %s",
                (org_id, user_id, session_id),
            )
            return cur.rowcount > 0
    conn = _connect_sqlite()
    try:
        _ensure_sqlite_tables(conn)
        cur = conn.execute(
            "DELETE FROM chat_sessions WHERE org_id = ? AND user_id = ? AND id = ?",
            (org_id, user_id, session_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


@router.get("/api/sessions", response_model=ChatSessionListResponse)
async def list_chat_sessions(request: Request):
    _reject_public_demo_admin_access()
    access_context = await _require_authenticated_access(request)
    org_id, user_id = _session_scope(access_context)
    sessions = await asyncio.to_thread(_list_sessions_sync, org_id, user_id)
    return ChatSessionListResponse(sessions=sessions)


@router.get("/api/sessions/{session_id}", response_model=ChatSessionDetail)
async def get_chat_session(session_id: str, request: Request):
    _reject_public_demo_admin_access()
    access_context = await _require_authenticated_access(request)
    org_id, user_id = _session_scope(access_context)
    detail = await asyncio.to_thread(_get_session_sync, org_id, user_id, session_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Session not found")
    return detail


@router.post("/api/sessions", response_model=ChatSessionDetail)
async def upsert_chat_session(req: ChatSessionUpsertRequest, request: Request):
    _reject_public_demo_admin_access()
    access_context = await _require_authenticated_access(request)
    org_id, user_id = _session_scope(access_context)
    return await asyncio.to_thread(_upsert_session_sync, org_id, user_id, req)


@router.patch("/api/sessions/{session_id}", response_model=ChatSessionSummary)
async def rename_chat_session(session_id: str, req: ChatSessionRenameRequest, request: Request):
    _reject_public_demo_admin_access()
    access_context = await _require_authenticated_access(request)
    org_id, user_id = _session_scope(access_context)
    summary = await asyncio.to_thread(_rename_session_sync, org_id, user_id, session_id, req.title)
    if not summary:
        raise HTTPException(status_code=404, detail="Session not found")
    return summary


@router.delete("/api/sessions/{session_id}", status_code=204)
async def delete_chat_session(session_id: str, request: Request):
    _reject_public_demo_admin_access()
    access_context = await _require_authenticated_access(request)
    org_id, user_id = _session_scope(access_context)
    deleted = await asyncio.to_thread(_delete_session_sync, org_id, user_id, session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Session not found")
    return None
