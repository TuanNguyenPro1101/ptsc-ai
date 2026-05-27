"""Agent endpoints — trigger Data Quality and Investigation agents.

RBAC: org member can trigger agents; results are artifacts scoped to tenant.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from request_context import get_current_user_role

router = APIRouter(prefix="/api/agents", tags=["agents"])


class InvestigationRequest(BaseModel):
    metric: str
    period: str


def _require_member(request: Request) -> None:
    role = get_current_user_role()
    if not role or role.lower() in ("", "anonymous"):
        raise HTTPException(status_code=401, detail="Authentication required")


@router.post("/data-quality/run")
async def run_data_quality(request: Request):
    """Run Data Quality agent — produces a data_health artifact."""
    _require_member(request)
    from agents.data_quality import run_and_create_artifact
    result = run_and_create_artifact()
    return result


@router.post("/investigation/run")
async def run_investigation(body: InvestigationRequest, request: Request):
    """Run Investigation agent — produces an investigation artifact.

    Body: { "metric": "revenue", "period": "Q1 2024" }
    """
    _require_member(request)
    if not body.metric or not body.period:
        raise HTTPException(status_code=400, detail="metric and period are required")
    from agents.investigation import run_and_create_artifact
    result = run_and_create_artifact(metric=body.metric, period=body.period)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result
