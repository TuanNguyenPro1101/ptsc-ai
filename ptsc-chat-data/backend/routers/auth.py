"""Auth endpoints: status check + post-signup org creation."""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Request

from auth import AuthPrincipal
from config import settings
from jobs.email_lifecycle import send_welcome
from org_store import create_org_with_admin, get_org, get_org_member, mark_welcome_email_sent
from routers._deps import _verify_api_key
from schemas import AuthPostSignupRequest, AuthStatusResponse, OrgSummaryResponse

router = APIRouter()
logger = logging.getLogger(__name__)


def _is_email_verified(principal: AuthPrincipal) -> bool:
    claims = principal.claims if isinstance(principal.claims, dict) else {}
    if not claims:
        return False
    if bool(claims.get("email_verified")):
        return True
    return bool(claims.get("email_confirmed_at") or claims.get("confirmed_at"))


def _maybe_send_verified_welcome(principal: AuthPrincipal) -> None:
    if principal.source != "jwt" or not _is_email_verified(principal):
        return
    org_id = str(principal.org_id or "").strip() or "default"
    user_id = str(principal.user_id or "").strip()
    if not user_id:
        return
    member = get_org_member(org_id=org_id, user_id=user_id)
    if not member or member.get("welcome_email_sent_at"):
        return
    org = get_org(org_id)
    user_email = str(principal.email or member.get("user_email") or "").strip()
    if not org or not user_email:
        return
    try:
        send_welcome(org=org, user_id=user_id, user_email=user_email)
        mark_welcome_email_sent(org_id=org_id, user_id=user_id)
    except Exception:
        logger.exception("Failed to send welcome email for org_id=%s user_id=%s", org_id, user_id)


@router.get("/api/auth/status", response_model=AuthStatusResponse)
async def auth_status(request: Request):
    principal = getattr(request.state, "auth_principal", None)
    if isinstance(principal, AuthPrincipal):
        await asyncio.to_thread(_maybe_send_verified_welcome, principal)
        return AuthStatusResponse(
            authenticated=True,
            auth_enabled=bool(settings.AUTH_ENABLED),
            auth_mode=str(settings.AUTH_MODE or "header"),
            source=principal.source,
            user_id=principal.user_id,
            role=principal.role,
            department=principal.department,
            org_id=principal.org_id,
            email=principal.email,
        )
    return AuthStatusResponse(
        authenticated=False,
        auth_enabled=bool(settings.AUTH_ENABLED),
        auth_mode=str(settings.AUTH_MODE or "header"),
        source="anonymous",
        user_id="",
        role="",
        department="",
        org_id="default",
        email="",
    )


@router.post("/api/auth/post-signup", response_model=OrgSummaryResponse)
async def auth_post_signup(req: AuthPostSignupRequest, request: Request):
    _verify_api_key(request)
    org = await asyncio.to_thread(
        create_org_with_admin,
        user_id=req.user_id,
        user_email=str(req.email or ""),
        org_id=str(req.org_id or ""),
        org_name=str(req.org_name or ""),
        industry=req.industry,
        role=req.role,
        plan=req.plan,
    )
    return OrgSummaryResponse(**org)
