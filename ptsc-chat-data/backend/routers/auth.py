"""Auth endpoints: status check + post-signup org creation."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request

from auth import AuthPrincipal
from config import settings
from org_store import create_org_with_admin
from routers._deps import _verify_api_key
from schemas import AuthPostSignupRequest, AuthStatusResponse, OrgSummaryResponse

router = APIRouter()


@router.get("/api/auth/status", response_model=AuthStatusResponse)
async def auth_status(request: Request):
    principal = getattr(request.state, "auth_principal", None)
    if isinstance(principal, AuthPrincipal):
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
