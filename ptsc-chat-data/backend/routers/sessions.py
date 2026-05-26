"""Chat session CRUD endpoints: list, get, upsert, rename, delete."""

from __future__ import annotations

import asyncio
import json
import sqlite3

from fastapi import APIRouter, HTTPException, Request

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


def _connect_sessions_db() -> sqlite3.Connection:
    """Tests patch `main.DB_PATH`; lazy-import to read the patched value at call time."""
    import main as _main
    conn = sqlite3.connect(_main.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _row_to_summary(row: sqlite3.Row) -> ChatSessionSummary:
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
    conn = _connect_sessions_db()
    try:
        cur = conn.execute(
            "SELECT id, title, first_question, created_at, updated_at, message_count "
            "FROM chat_sessions WHERE org_id = ? AND user_id = ? ORDER BY updated_at DESC",
            (org_id, user_id),
        )
        return [_row_to_summary(r) for r in cur.fetchall()]
    finally:
        conn.close()


def _get_session_sync(org_id: str, user_id: str, session_id: str) -> ChatSessionDetail | None:
    conn = _connect_sessions_db()
    try:
        cur = conn.execute(
            "SELECT id, title, first_question, messages, created_at, updated_at, message_count "
            "FROM chat_sessions WHERE org_id = ? AND user_id = ? AND id = ?",
            (org_id, user_id, session_id),
        )
        row = cur.fetchone()
        if not row:
            return None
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
    finally:
        conn.close()


def _upsert_session_sync(org_id: str, user_id: str, req: ChatSessionUpsertRequest) -> ChatSessionDetail:
    conn = _connect_sessions_db()
    try:
        now = utcnow_iso()
        messages_json = json.dumps(req.messages, ensure_ascii=False)
        message_count = len(req.messages)

        cur = conn.execute(
            "SELECT created_at FROM chat_sessions WHERE org_id = ? AND user_id = ? AND id = ?",
            (org_id, user_id, req.id),
        )
        existing = cur.fetchone()
        if existing:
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
    conn = _connect_sessions_db()
    try:
        now = utcnow_iso()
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
    conn = _connect_sessions_db()
    try:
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
