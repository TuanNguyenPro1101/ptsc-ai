"""Artifact router — CRUD + export for AI-generated artifacts.

RBAC: any org member can read artifacts for their org; creation is done by
agents (W3/W4); archive requires member role.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from artifact_store import (
    archive_artifact,
    delete_series,
    export_artifact_html,
    get_series,
    get_artifact,
    list_series,
    list_series_runs,
    list_artifacts,
    update_series,
    create_series,
)
from briefing_artifact_engine import run_series_period
from routers._deps import _has_admin_role, _require_authenticated_access

router = APIRouter(prefix="/api/artifacts", tags=["artifacts"])


async def _require_member(request: Request) -> dict:
    """401 unless authenticated — same gate as /api/sessions."""
    return await _require_authenticated_access(request)


async def _require_admin(request: Request) -> dict:
    ctx = await _require_authenticated_access(request)
    if not _has_admin_role(ctx.get("role")):
        raise HTTPException(status_code=403, detail="Admin role required")
    return ctx


class SeriesCreateRequest(BaseModel):
    kind: str
    title: str
    frequency: str = "monthly"
    enabled: bool = False
    config: dict[str, Any] = Field(default_factory=dict)


class SeriesUpdateRequest(BaseModel):
    title: str | None = None
    frequency: str | None = None
    enabled: bool | None = None
    config: dict[str, Any] | None = None


class SeriesPreviewRequest(BaseModel):
    period_key: str | None = None


@router.get("/series")
async def list_series_endpoint(request: Request, enabled_only: bool = False):
    await _require_admin(request)
    items = list_series(enabled_only=bool(enabled_only))
    return {"series": items, "count": len(items)}


@router.post("/series")
async def create_series_endpoint(body: SeriesCreateRequest, request: Request):
    access_context = await _require_admin(request)
    item = create_series(
        kind=body.kind,
        title=body.title,
        frequency=body.frequency,
        enabled=body.enabled,
        owner_user_id=str(access_context.get("user_id") or ""),
        config=body.config,
        tenant_id=str(access_context.get("org_id") or "default"),
    )
    return item


@router.get("/series/{series_id}")
async def get_series_endpoint(series_id: str, request: Request):
    await _require_admin(request)
    item = get_series(series_id)
    if not item:
        raise HTTPException(status_code=404, detail="Series not found")
    return {"series": item, "runs": list_series_runs(series_id=series_id)}


@router.patch("/series/{series_id}")
async def update_series_endpoint(series_id: str, body: SeriesUpdateRequest, request: Request):
    await _require_admin(request)
    item = update_series(
        series_id,
        title=body.title,
        frequency=body.frequency,
        enabled=body.enabled,
        config=body.config,
    )
    if not item:
        raise HTTPException(status_code=404, detail="Series not found")
    return item


@router.delete("/series/{series_id}")
async def delete_series_endpoint(series_id: str, request: Request):
    await _require_admin(request)
    success = delete_series(series_id)
    if not success:
        raise HTTPException(status_code=404, detail="Series not found")
    return {"status": "deleted", "id": series_id}


@router.post("/series/{series_id}/preview")
async def preview_series_endpoint(series_id: str, body: SeriesPreviewRequest, request: Request):
    access_context = await _require_admin(request)
    item = get_series(series_id)
    if not item:
        raise HTTPException(status_code=404, detail="Series not found")
    return await run_series_period(
        series=item,
        period_key=body.period_key,
        access_context=access_context,
        preview=True,
    )


@router.get("")
async def list_artifacts_endpoint(request: Request, type: str | None = None):
    """List artifacts for the current tenant, optionally filtered by type."""
    await _require_member(request)
    items = list_artifacts(type=type)
    return {"artifacts": items, "count": len(items)}


@router.get("/{artifact_id}")
async def get_artifact_endpoint(artifact_id: str, request: Request):
    """Get a single artifact with full content, evidence, and lineage."""
    await _require_member(request)
    artifact = get_artifact(artifact_id)
    if not artifact:
        raise HTTPException(status_code=404, detail="Artifact not found")
    return artifact.to_dict()


@router.post("/{artifact_id}/archive")
async def archive_artifact_endpoint(artifact_id: str, request: Request):
    """Archive an artifact (soft delete)."""
    await _require_member(request)
    success = archive_artifact(artifact_id)
    if not success:
        raise HTTPException(status_code=404, detail="Artifact not found")
    return {"status": "archived", "id": artifact_id}


@router.get("/{artifact_id}/export")
async def export_artifact_endpoint(artifact_id: str, request: Request):
    """Export artifact as HTML (board-ready, can be printed to PDF)."""
    await _require_member(request)
    html = export_artifact_html(artifact_id)
    if not html:
        raise HTTPException(status_code=404, detail="Artifact not found")
    return HTMLResponse(content=html, media_type="text/html")
