"""Organization Memory router — admin CRUD + approve/deprecate.

RBAC: admin-only for create/update/approve/deprecate; member can read.
"""

from __future__ import annotations


from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from org_memory_store import (
    approve_entry,
    create_entry,
    delete_entry,
    deprecate_entry,
    get_approved,
    get_entry,
    list_entries,
    update_entry,
)
from routers._deps import _has_admin_role, _require_authenticated_access

router = APIRouter(prefix="/api/org-memory", tags=["org_memory"])


class CreateEntryRequest(BaseModel):
    category: str
    key: str
    value: str = ""
    aliases: list[str] | None = None
    source: str = ""
    confidence: float | None = None
    formula_expression: str = ""
    value_type: str = "kpi_key"


class UpdateEntryRequest(BaseModel):
    category: str | None = None
    key: str | None = None
    value: str | None = None
    aliases: list[str] | None = None
    source: str | None = None
    confidence: float | None = None
    status: str | None = None
    formula_expression: str | None = None
    value_type: str | None = None


async def _require_member(request: Request) -> dict:
    """401 unless authenticated — same gate as /api/sessions."""
    return await _require_authenticated_access(request)


async def _require_admin(request: Request) -> dict:
    ctx = await _require_authenticated_access(request)
    if not _has_admin_role(ctx.get("role")):
        raise HTTPException(status_code=403, detail="Admin role required")
    return ctx


@router.get("")
async def list_entries_endpoint(
    request: Request,
    category: str | None = None,
    status: str | None = None,
):
    """List org memory entries (member can read)."""
    await _require_member(request)
    items = list_entries(category=category, status=status)
    return {"entries": items, "count": len(items)}


@router.get("/approved")
async def get_approved_endpoint(request: Request, category: str | None = None):
    """Get all approved entries for runtime (member can read)."""
    await _require_member(request)
    items = get_approved(category=category)
    return {"entries": items, "count": len(items)}


@router.get("/export")
async def export_org_memory_endpoint(request: Request):
    """Export the approved dictionary as JSON (admin only) — the curated 'asset'.

    Declared before /{entry_id} so the literal path is not captured by the id route.
    """
    await _require_admin(request)
    items = get_approved()
    return {"entries": items, "count": len(items)}


@router.get("/{entry_id}")
async def get_entry_endpoint(entry_id: str, request: Request):
    """Get a single entry."""
    await _require_member(request)
    entry = get_entry(entry_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")
    return entry


@router.post("")
async def create_entry_endpoint(body: CreateEntryRequest, request: Request):
    """Create a new org memory entry (admin only)."""
    await _require_admin(request)
    if body.category not in ("glossary", "entity_alias", "metric_definition"):
        raise HTTPException(status_code=400, detail="Invalid category")
    if body.value_type not in ("kpi_key", "definition"):
        raise HTTPException(status_code=400, detail="Invalid value_type")
    entry = create_entry(
        category=body.category,
        key=body.key,
        value=body.value,
        aliases=body.aliases,
        source=body.source,
        confidence=body.confidence,
        formula_expression=body.formula_expression,
        value_type=body.value_type,
    )
    return entry


@router.patch("/{entry_id}")
async def update_entry_endpoint(entry_id: str, body: UpdateEntryRequest, request: Request):
    """Edit an existing org memory entry (admin only)."""
    await _require_admin(request)
    if body.category is not None and body.category not in ("glossary", "entity_alias", "metric_definition"):
        raise HTTPException(status_code=400, detail="Invalid category")
    if body.status is not None and body.status not in ("proposed", "approved", "deprecated"):
        raise HTTPException(status_code=400, detail="Invalid status")
    if body.value_type is not None and body.value_type not in ("kpi_key", "definition"):
        raise HTTPException(status_code=400, detail="Invalid value_type")
    entry = update_entry(
        entry_id,
        category=body.category,
        key=body.key,
        value=body.value,
        aliases=body.aliases,
        source=body.source,
        confidence=body.confidence,
        status=body.status,
        formula_expression=body.formula_expression,
        value_type=body.value_type,
    )
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")
    return entry


@router.delete("/{entry_id}")
async def delete_entry_endpoint(entry_id: str, request: Request):
    """Delete an org memory entry (admin only)."""
    await _require_admin(request)
    success = delete_entry(entry_id)
    if not success:
        raise HTTPException(status_code=404, detail="Entry not found")
    return {"status": "deleted", "id": entry_id}


@router.post("/{entry_id}/approve")
async def approve_entry_endpoint(entry_id: str, request: Request):
    """Approve a proposed entry (admin only)."""
    await _require_admin(request)
    success = approve_entry(entry_id)
    if not success:
        raise HTTPException(status_code=404, detail="Entry not found")
    return {"status": "approved", "id": entry_id}


@router.post("/{entry_id}/deprecate")
async def deprecate_entry_endpoint(entry_id: str, request: Request):
    """Deprecate an entry (admin only)."""
    await _require_admin(request)
    success = deprecate_entry(entry_id)
    if not success:
        raise HTTPException(status_code=404, detail="Entry not found")
    return {"status": "deprecated", "id": entry_id}
