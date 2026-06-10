"""User Memory router — private per-user memory (Phase 1 M1, capture-only).

Every authenticated user can read and delete their own memory. Entries are
captured automatically after successful queries; nothing here is injected
back into answers in this phase.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from routers._deps import _require_authenticated_access
from user_memory_store import delete_all, delete_entry, list_entries

router = APIRouter(prefix="/api/users/me/memory", tags=["user_memory"])


@router.get("")
async def list_user_memory(request: Request):
    """List the current user's memory entries."""
    access_context = await _require_authenticated_access(request)
    org_id = str(access_context.get("org_id") or "default")
    user_id = str(access_context.get("user_id") or "")
    if not user_id:
        return []
    return list_entries(org_id=org_id, user_id=user_id)


@router.delete("/{entry_id}")
async def delete_user_memory_entry(entry_id: str, request: Request):
    """Delete one of the current user's memory entries."""
    access_context = await _require_authenticated_access(request)
    org_id = str(access_context.get("org_id") or "default")
    user_id = str(access_context.get("user_id") or "")
    if not user_id:
        raise HTTPException(status_code=404, detail="Not found")
    if not delete_entry(org_id=org_id, user_id=user_id, entry_id=entry_id):
        raise HTTPException(status_code=404, detail="Not found")
    return {"deleted": True}


@router.delete("")
async def delete_all_user_memory(request: Request):
    """Delete all of the current user's memory entries."""
    access_context = await _require_authenticated_access(request)
    org_id = str(access_context.get("org_id") or "default")
    user_id = str(access_context.get("user_id") or "")
    return {"deleted": delete_all(org_id=org_id, user_id=user_id) if user_id else 0}
