"""Artifact router — CRUD + export for AI-generated artifacts.

RBAC: any org member can read artifacts for their org; creation is done by
agents (W3/W4); archive requires member role.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import HTMLResponse

from artifact_store import (
    archive_artifact,
    export_artifact_html,
    get_artifact,
    list_artifacts,
)
from request_context import get_current_org_id, get_current_user_role

router = APIRouter(prefix="/api/artifacts", tags=["artifacts"])


def _require_member(request: Request) -> None:
    """Ensure the caller is at least a member of the current org."""
    role = get_current_user_role()
    if not role or role.lower() in ("", "anonymous"):
        raise HTTPException(status_code=401, detail="Authentication required")


@router.get("")
async def list_artifacts_endpoint(request: Request, type: str | None = None):
    """List artifacts for the current tenant, optionally filtered by type."""
    _require_member(request)
    items = list_artifacts(type=type)
    return {"artifacts": items, "count": len(items)}


@router.get("/{artifact_id}")
async def get_artifact_endpoint(artifact_id: str, request: Request):
    """Get a single artifact with full content, evidence, and lineage."""
    _require_member(request)
    artifact = get_artifact(artifact_id)
    if not artifact:
        raise HTTPException(status_code=404, detail="Artifact not found")
    return artifact.to_dict()


@router.post("/{artifact_id}/archive")
async def archive_artifact_endpoint(artifact_id: str, request: Request):
    """Archive an artifact (soft delete)."""
    _require_member(request)
    success = archive_artifact(artifact_id)
    if not success:
        raise HTTPException(status_code=404, detail="Artifact not found")
    return {"status": "archived", "id": artifact_id}


@router.get("/{artifact_id}/export")
async def export_artifact_endpoint(artifact_id: str, request: Request):
    """Export artifact as HTML (board-ready, can be printed to PDF)."""
    _require_member(request)
    html = export_artifact_html(artifact_id)
    if not html:
        raise HTTPException(status_code=404, detail="Artifact not found")
    return HTMLResponse(content=html, media_type="text/html")
