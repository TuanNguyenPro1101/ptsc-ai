"""Pending organization invite endpoints."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from observability import utcnow_iso
from org_store import (
    accept_org_invite,
    decline_org_invite,
    get_org,
    get_pending_invites_for_user,
    invite_expires_at,
    is_invite_expired,
    list_org_members,
)
from routers._deps import _build_access_context, _ops_store
from schemas import (
    PendingInviteAcceptRequest,
    PendingInviteAcceptResponse,
    PendingInviteDeclineRequest,
    PendingInviteDetail,
)

router = APIRouter()
logger = logging.getLogger(__name__)


def _append_membership_audit_log(*, org_id: str, user_id: str, user_role: str, action: str, source: str) -> None:
    try:
        store = _ops_store()
        store.ensure_tables()
        store.append_audit_log(
            {
                "tenant_id": org_id,
                "user_id": user_id,
                "user_role": user_role,
                "action": action,
                "source": source,
                "created_at": utcnow_iso(),
            }
        )
    except Exception:
        logger.exception("Failed to append %s audit log for user_id=%s", action, user_id)


def _auth_identity(access_context: dict[str, Any]) -> tuple[str, str]:
    user_id = str(access_context.get("user_id") or "").strip()
    user_email = str(access_context.get("email") or "").strip().lower()
    if not user_id and not user_email:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user_id or user_email, user_email


@router.get("/api/invites/pending", response_model=list[PendingInviteDetail])
async def get_my_pending_invites(request: Request):
    access_context = await _build_access_context(request)
    user_id, user_email = _auth_identity(access_context)
    current_org_id = str(access_context.get("org_id") or "").strip()

    invites = await asyncio.to_thread(get_pending_invites_for_user, user_id, user_email)
    results: list[dict[str, Any]] = []
    for invite in invites:
        invite_org_id = str(invite.get("org_id") or "").strip()
        if not invite_org_id or invite_org_id == current_org_id:
            continue
        if is_invite_expired(str(invite.get("invited_at") or "")):
            continue

        org = await asyncio.to_thread(get_org, invite_org_id)
        if not org:
            continue

        members = await asyncio.to_thread(list_org_members, invite_org_id)
        confirmed_members = [
            {
                "user_email": str(member.get("user_email") or member.get("user_id") or ""),
                "role": str(member.get("role") or ""),
            }
            for member in members
            if not member.get("invite_token")
        ]
        results.append(
            {
                "org_id": invite_org_id,
                "org_name": str(org.get("org_name") or "").strip() or invite_org_id,
                "industry": str(org.get("industry") or ""),
                "plan": str(org.get("plan") or ""),
                "role_offered": str(invite.get("role") or "viewer"),
                "invited_by": str(invite.get("invited_by") or ""),
                "invited_at": str(invite.get("invited_at") or ""),
                "expires_at": invite_expires_at(str(invite.get("invited_at") or "")) or "",
                "members": confirmed_members,
            }
        )

    return results


@router.post("/api/invites/pending/accept", response_model=PendingInviteAcceptResponse)
async def accept_pending_invite(req: PendingInviteAcceptRequest, request: Request):
    access_context = await _build_access_context(request)
    user_id, user_email = _auth_identity(access_context)
    try:
        membership = await asyncio.to_thread(
            accept_org_invite,
            user_id=user_id,
            user_email=user_email,
            target_org_id=req.org_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    _append_membership_audit_log(
        org_id=req.org_id,
        user_id=user_id,
        user_role=str(membership.get("role") or "viewer"),
        action="member.invite_accepted",
        source="invites_accept",
    )

    org = await asyncio.to_thread(get_org, req.org_id)
    return PendingInviteAcceptResponse(
        org_id=req.org_id,
        org_name=str((org or {}).get("org_name") or ""),
        role=str(membership.get("role") or "viewer"),
        joined_at=str(membership.get("joined_at") or utcnow_iso()),
    )


@router.post("/api/invites/pending/decline")
async def decline_pending_invite(req: PendingInviteDeclineRequest, request: Request):
    access_context = await _build_access_context(request)
    user_id, user_email = _auth_identity(access_context)
    try:
        await asyncio.to_thread(
            decline_org_invite,
            user_id=user_id,
            user_email=user_email,
            target_org_id=req.org_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    _append_membership_audit_log(
        org_id=req.org_id,
        user_id=user_id,
        user_role="",
        action="member.invite_declined",
        source="invites_decline",
    )
    return {"ok": True, "detail": "Invite declined"}
