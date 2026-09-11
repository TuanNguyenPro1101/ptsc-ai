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


class ReportReviewRequest(BaseModel):
    mode: str
    limit: int | None = None


class PmoMeetingBriefRequest(BaseModel):
    department: str


async def _require_member(request: Request) -> dict:
    """401 unless authenticated — same gate as /api/sessions."""
    return await _require_authenticated_access(request)


async def _require_pmo(access_context: dict) -> str:
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    if str((org or {}).get("industry") or "").strip() != "pmo_task_tracking":
        raise HTTPException(status_code=400, detail="PMO meeting brief chỉ khả dụng cho workspace pmo_task_tracking")
    return org_id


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


@router.get("/report-review/modes")
async def report_review_modes(request: Request):
    """List available Report Review POC modes."""
    access_context = await _require_member(request)
    from config import settings
    if not getattr(settings, "REPORT_REVIEW_ENABLED", False):
        raise HTTPException(status_code=404, detail="Report review đang tắt theo chính sách pilot")
    await _require_pmo(access_context)
    from agents.report_review import available_modes

    return {"modes": available_modes()}


@router.post("/report-review/run")
async def run_report_review(body: ReportReviewRequest, request: Request):
    """Report Review POC — LLM semantic classification of PMO report text.

    Body: { "mode": "overdue_reason_class", "limit": 25 }
    Modes: overdue_reason_class | report_substance | status_vs_taskforce
    """
    access_context = await _require_admin_or_analyst_role(request)
    from config import settings
    if not getattr(settings, "REPORT_REVIEW_ENABLED", False):
        raise HTTPException(status_code=404, detail="Report review đang tắt theo chính sách pilot")
    await _require_pmo(access_context)
    from agents.report_review import run as run_report_review_agent

    result = await asyncio.to_thread(run_report_review_agent, body.mode, limit=body.limit)
    if isinstance(result, dict) and result.get("error"):
        if result.get("error") == "disabled":
            raise HTTPException(status_code=404, detail=result.get("message"))
        raise HTTPException(status_code=400, detail=result.get("message") or result["error"])
    return result


@router.get("/pmo-meeting-brief/departments")
async def list_pmo_meeting_brief_departments(request: Request):
    """List Ban/đơn vị chủ trì available in the current PMO snapshot."""
    access_context = await _require_member(request)
    await _require_pmo(access_context)
    from pmo_meeting_brief import list_departments

    return {"departments": await asyncio.to_thread(list_departments)}


@router.post("/pmo-meeting-brief/run")
async def run_pmo_meeting_brief(body: PmoMeetingBriefRequest, request: Request):
    """Create a deterministic per-Ban meeting brief artifact."""
    access_context = await _require_member(request)
    org_id = await _require_pmo(access_context)
    department = str(body.department or "").strip()
    if not department:
        raise HTTPException(status_code=400, detail="department is required")

    from artifact_store import create_artifact
    from cache import CACHE_KEY_VERSION
    from pmo_meeting_brief import UnknownDepartment, _SELECT, build

    try:
        brief = await asyncio.to_thread(build, department)
    except UnknownDepartment:
        raise HTTPException(status_code=404, detail="Không tìm thấy Ban/đơn vị trong snapshot hiện tại")

    snapshot = str(brief.get("snapshot") or "")[:10]
    snapshot_label = f"{snapshot[8:10]}/{snapshot[5:7]}/{snapshot[:4]}" if len(snapshot) == 10 else snapshot
    overview = brief.get("overview") or {}
    summary = " · ".join([
        f"{overview.get('tasks', 0)} nhiệm vụ", f"{overview.get('subtasks', 0)} hạng mục",
        f"{overview.get('focus', 0)} trọng tâm", f"{overview.get('overdue', 0)} quá hạn",
        f"{overview.get('overdue_unexplained', 0)} quá hạn chưa giải trình",
    ])
    source_ref = f"{_SELECT} WHERE lead_department = '{department.replace(chr(39), chr(39) * 2)}'"
    artifact = await asyncio.to_thread(
        create_artifact,
        type="pmo_meeting_brief",
        title=f"Báo cáo giao ban — {department} — dữ liệu {snapshot_label}",
        summary=summary,
        content_json=brief,
        generated_by_capability="pmo_meeting_brief",
        model="none-deterministic",
        prompt_version="none-deterministic",
        evidence=[{"source_type": "sql", "source_ref": source_ref, "citation": "fact_dtl_obt_task", "confidence": 1.0}],
        lineage={"snapshot": snapshot, "cache_key": CACHE_KEY_VERSION, "prompt_version": "none-deterministic"},
        tenant_id=org_id,
    )
    return {"artifact_id": artifact.id, "title": artifact.title, "overview": overview}
