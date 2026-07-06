"""Agent endpoints — trigger Data Quality and Investigation agents."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from org_store import get_org
from routers._deps import _require_admin_or_analyst_role, _require_authenticated_access

router = APIRouter(prefix="/api/agents", tags=["agents"])


class InvestigationRequest(BaseModel):
    metric: str
    period: str


async def _require_member(request: Request) -> dict:
    """401 unless authenticated — same gate as /api/sessions."""
    return await _require_authenticated_access(request)


@router.post("/data-quality/run")
async def run_data_quality(request: Request):
    """Run Data Quality agent — produces a data_health artifact."""
    access_context = await _require_admin_or_analyst_role(request)
    from agents.data_quality import run_and_create_artifact
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    template_slug = str((org or {}).get("industry") or (org or {}).get("setup_template") or "heavy_industry")
    result = await asyncio.to_thread(
        run_and_create_artifact,
        tenant_id=org_id,
        template_slug=template_slug,
    )
    return result


@router.post("/investigation/run")
async def run_investigation(body: InvestigationRequest, request: Request):
    """Run Investigation agent — produces an investigation artifact.

    Body: { "metric": "revenue", "period": "Q1 2024" }
    """
    access_context = await _require_member(request)
    if not body.metric or not body.period:
        raise HTTPException(status_code=400, detail="metric and period are required")
    from agents.investigation import run_and_create_artifact
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    template_slug = str(
        (org or {}).get("industry")
        or (org or {}).get("setup_template")
        or "heavy_industry"
    )
    result = run_and_create_artifact(
        metric=body.metric,
        period=body.period,
        tenant_id=org_id,
        template_slug=template_slug,
    )
    if "error" in result:
        raise HTTPException(status_code=404, detail=result.get("message") or result["error"])
    return result
