"""Organization Memory router — admin CRUD + approve/deprecate.

RBAC: admin-only for create/update/approve/deprecate; member can read.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from org_memory_store import (
    approve_entry,
    create_entry,
    deprecate_entry,
    get_approved,
    get_entry,
    list_entries,
)
from request_context import get_current_user_role

router = APIRouter(prefix="/api/org-memory", tags=["org_memory"])


class CreateEntryRequest(BaseModel):
    category: str
    key: str
    value: str = ""
    aliases: list[str] | None = None
    source: str = ""
    confidence: float | None = None


def _require_member(request: Request) -> None:
    role = get_current_user_role()
    if not role or role.lower() in ("", "anonymous"):
        raise HTTPException(status_code=401, detail="Authentication required")


def _require_admin(request: Request) -> None:
    role = get_current_user_role()
    if not role:
        raise HTTPException(status_code=401, detail="Authentication required")
    if role.lower() not in ("admin",):
        raise HTTPException(status_code=403, detail="Admin role required")


@router.get("")
async def list_entries_endpoint(
    request: Request,
    category: str | None = None,
    status: str | None = None,
):
    """List org memory entries (member can read)."""
    _require_member(request)
    items = list_entries(category=category, status=status)
    return {"entries": items, "count": len(items)}


@router.get("/approved")
async def get_approved_endpoint(request: Request, category: str | None = None):
    """Get all approved entries for runtime (member can read)."""
    _require_member(request)
    items = get_approved(category=category)
    return {"entries": items, "count": len(items)}


@router.get("/{entry_id}")
async def get_entry_endpoint(entry_id: str, request: Request):
    """Get a single entry."""
    _require_member(request)
    entry = get_entry(entry_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")
    return entry


@router.post("")
async def create_entry_endpoint(body: CreateEntryRequest, request: Request):
    """Create a new org memory entry (admin only)."""
    _require_admin(request)
    if body.category not in ("glossary", "entity_alias", "metric_definition"):
        raise HTTPException(status_code=400, detail="Invalid category")
    entry = create_entry(
        category=body.category,
        key=body.key,
        value=body.value,
        aliases=body.aliases,
        source=body.source,
        confidence=body.confidence,
    )
    return entry


@router.post("/{entry_id}/approve")
async def approve_entry_endpoint(entry_id: str, request: Request):
    """Approve a proposed entry (admin only)."""
    _require_admin(request)
    success = approve_entry(entry_id)
    if not success:
        raise HTTPException(status_code=404, detail="Entry not found")
    return {"status": "approved", "id": entry_id}


@router.post("/{entry_id}/deprecate")
async def deprecate_entry_endpoint(entry_id: str, request: Request):
    """Deprecate an entry (admin only)."""
    _require_admin(request)
    success = deprecate_entry(entry_id)
    if not success:
        raise HTTPException(status_code=404, detail="Entry not found")
    return {"status": "deprecated", "id": entry_id}
