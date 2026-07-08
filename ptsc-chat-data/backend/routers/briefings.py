from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from briefing_engine import (
    BriefingError,
    append_briefing_audit,
    default_schedule_payload,
    enforce_schedule_count_limit,
    ensure_feature_available,
    resolve_allowed_recipient_ids,
    run_daily_briefings_impl,
    send_schedule_run,
    validate_metric_names,
)
from briefing_store import BriefingStore
from config import settings
from observability import utcnow_iso
from org_store import get_org, get_org_member
from routers._deps import _build_access_context, _verify_internal_secret

router = APIRouter()


def _briefing_disabled() -> None:
    if not settings.EMAIL_BRIEFINGS_ENABLED:
        raise HTTPException(status_code=404, detail="Briefings are disabled.")


def _current_member_email(*, org_id: str, user_id: str, request: Request) -> str:
    principal = getattr(request.state, "auth_principal", None)
    email = str(getattr(principal, "email", "") or "").strip()
    if email:
        return email
    member = get_org_member(org_id=org_id, user_id=user_id)
    email = str((member or {}).get("user_email") or "").strip()
    if not email:
        raise HTTPException(status_code=400, detail="User email is required for briefings.")
    return email


@router.get("/api/briefings")
async def list_briefings(request: Request):
    _briefing_disabled()
    access_context = await _build_access_context(request)
    org = await asyncio.to_thread(get_org, str(access_context.get("org_id") or "default"))
    try:
        ensure_feature_available(org=org)
    except BriefingError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    store = BriefingStore()
    owner_user_id = None if str(access_context.get("role") or "").strip().lower() in {"admin", "owner"} else str(access_context.get("user_id") or "")
    schedules = await asyncio.to_thread(
        store.list_schedules,
        org_id=str(access_context.get("org_id") or "default"),
        owner_user_id=owner_user_id,
    )
    history = await asyncio.to_thread(
        store.list_history,
        org_id=str(access_context.get("org_id") or "default"),
        owner_user_id=None if str(access_context.get("role") or "").strip().lower() in {"admin", "owner"} else str(access_context.get("user_id") or ""),
        limit=50,
    )
    return {
        "items": schedules,
        "history": history,
        "org_tier": str((org or {}).get("tier") or ""),
        "flag_enabled": True,
        "actor_user_id": str(access_context.get("user_id") or ""),
    }


@router.post("/api/briefings")
async def create_briefing(request: Request, body: dict[str, Any]):
    _briefing_disabled()
    access_context = await _build_access_context(request)
    org = await asyncio.to_thread(get_org, str(access_context.get("org_id") or "default"))
    try:
        ensure_feature_available(org=org)
    except BriefingError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    owner_user_id = str(access_context.get("user_id") or "")
    store = BriefingStore()
    try:
        await asyncio.to_thread(
            enforce_schedule_count_limit,
            store=store,
            org=org or {},
            owner_user_id=owner_user_id,
        )
        payload = default_schedule_payload(org=org or {}, owner_user_id=owner_user_id, created_by=owner_user_id)
        payload["name"] = str(body.get("name") or payload["name"])
        payload["enabled"] = bool(body.get("enabled", payload["enabled"]))
        if "kpi_set" in body:
            payload["kpi_set"] = validate_metric_names(list(body.get("kpi_set") or []))
        else:
            payload["kpi_set"] = validate_metric_names(list(payload["kpi_set"]))
        payload["sections"] = dict(body.get("sections") or payload["sections"])
        payload["recipients"] = resolve_allowed_recipient_ids(
            org=org or {},
            actor_user_id=owner_user_id,
            actor_role=str(access_context.get("role") or ""),
            owner_user_id=owner_user_id,
            requested_recipients=list(body.get("recipients") or payload["recipients"]),
        )
        created = await asyncio.to_thread(store.create_schedule, payload)
    except BriefingError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    await asyncio.to_thread(
        append_briefing_audit,
        org_id=str(access_context.get("org_id") or "default"),
        user_id=owner_user_id,
        action="briefing.created",
        source="briefings_api",
    )
    return created


@router.patch("/api/briefings/{schedule_id}")
async def update_briefing(schedule_id: int, request: Request, body: dict[str, Any]):
    _briefing_disabled()
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    try:
        ensure_feature_available(org=org)
    except BriefingError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    store = BriefingStore()
    schedule = await asyncio.to_thread(store.get_schedule, org_id=org_id, schedule_id=schedule_id)
    if not schedule:
        raise HTTPException(status_code=404, detail="Briefing not found")
    if str(schedule.get("owner_user_id") or "") != str(access_context.get("user_id") or ""):
        raise HTTPException(status_code=403, detail="Users can only manage their own briefing schedules.")

    updates = {}
    if "name" in body:
        updates["name"] = str(body.get("name") or "")
    if "enabled" in body:
        updates["enabled"] = bool(body.get("enabled"))
    if "kpi_set" in body:
        updates["kpi_set"] = validate_metric_names(list(body.get("kpi_set") or []))
    if "sections" in body:
        updates["sections"] = dict(body.get("sections") or {})
    if "recipients" in body:
        try:
            updates["recipients"] = resolve_allowed_recipient_ids(
                org=org or {},
                actor_user_id=str(access_context.get("user_id") or ""),
                actor_role=str(access_context.get("role") or ""),
                owner_user_id=str(schedule.get("owner_user_id") or ""),
                requested_recipients=list(body.get("recipients") or []),
            )
        except BriefingError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    updated = await asyncio.to_thread(store.update_schedule, org_id=org_id, schedule_id=schedule_id, updates=updates)
    if not updated:
        raise HTTPException(status_code=404, detail="Briefing not found")

    action = "briefing.paused" if body.get("enabled") is False else "briefing.updated"
    await asyncio.to_thread(
        append_briefing_audit,
        org_id=org_id,
        user_id=str(access_context.get("user_id") or ""),
        action=action,
        source="briefings_api",
    )
    return updated


@router.post("/api/briefings/{schedule_id}/send-test")
async def send_test_briefing(schedule_id: int, request: Request):
    _briefing_disabled()
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    try:
        ensure_feature_available(org=org)
    except BriefingError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    store = BriefingStore()
    schedule = await asyncio.to_thread(store.get_schedule, org_id=org_id, schedule_id=schedule_id)
    if not schedule:
        raise HTTPException(status_code=404, detail="Briefing not found")
    if str(schedule.get("owner_user_id") or "") != str(access_context.get("user_id") or ""):
        raise HTTPException(status_code=403, detail="Users can only test their own briefing schedules.")

    _current_member_email(org_id=org_id, user_id=str(access_context.get("user_id") or ""), request=request)
    result = await send_schedule_run(
        store=store,
        org=org or {"org_id": org_id},
        schedule={**schedule, "recipients": [str(access_context.get("user_id") or "")]},
        recipient_user_ids=[str(access_context.get("user_id") or "")],
        scheduled_at=utcnow_iso(),
        dry_run=False,
    )
    return {"ok": True, **result}


@router.post("/api/internal/briefings/replay")
async def replay_briefings_internal(request: Request):
    _briefing_disabled()
    _verify_internal_secret(request)
    results = await run_daily_briefings_impl(dry_run=True)
    return {"results": results}
