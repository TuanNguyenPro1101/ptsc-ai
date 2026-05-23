"""Auth endpoints: status check + post-signup org creation."""

from __future__ import annotations

import asyncio
import logging
import secrets

from fastapi import APIRouter, HTTPException, Request

from auth import AuthPrincipal
from config import settings
from jobs.email_lifecycle import send_welcome
from observability import utcnow_iso
from org_store import claim_org_invite, create_org_with_admin, get_org, get_org_member, mark_welcome_email_sent
from routers._deps import _ops_store, _verify_api_key
from schemas import AuthPostSignupRequest, AuthStatusResponse, OrgSummaryResponse
from trial_workspace import seed_trial_workspace

router = APIRouter()
logger = logging.getLogger(__name__)


def _org_response_payload(org: dict[str, object], *, role: str, is_pre_invited: bool = False) -> dict[str, object]:
    payload = dict(org)
    payload["role"] = role
    payload["is_pre_invited"] = is_pre_invited
    return payload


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


def _is_email_verified(principal: AuthPrincipal) -> bool:
    claims = principal.claims if isinstance(principal.claims, dict) else {}
    if not claims:
        return False
    # Supabase access tokens carry email_verified / email_confirmed_at inside
    # user_metadata (this is where Google OAuth and most email signups put it),
    # while some tokens also expose it top-level. Check both so OAuth users are
    # not falsely rejected with 403 "Email not verified" during provisioning.
    user_meta = claims.get("user_metadata") if isinstance(claims.get("user_metadata"), dict) else {}
    if bool(claims.get("email_verified") or user_meta.get("email_verified")):
        return True
    return bool(
        claims.get("email_confirmed_at")
        or claims.get("confirmed_at")
        or user_meta.get("email_confirmed_at")
        or user_meta.get("confirmed_at")
    )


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


def _auto_provision_org_for_principal(principal: AuthPrincipal) -> dict[str, object]:
    user_id = str(principal.user_id or "").strip()
    user_email = str(principal.email or "").strip()
    if not user_id:
        raise HTTPException(status_code=400, detail="Missing principal user id")
    if not _is_email_verified(principal):
        raise HTTPException(status_code=403, detail="Email not verified")

    try:
        claimed_membership, is_pre_invited = claim_org_invite(user_id=user_id, user_email=user_email)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if claimed_membership:
        org = get_org(str(claimed_membership.get("org_id") or "default"))
        if not org:
            raise HTTPException(status_code=404, detail="Organization not found")
        if is_pre_invited:
            _append_membership_audit_log(
                org_id=str(claimed_membership.get("org_id") or "default"),
                user_id=user_id,
                user_role=str(claimed_membership.get("role") or "viewer"),
                action="member.joined",
                source="post_signup",
            )
        return _org_response_payload(
            org,
            role=str(claimed_membership.get("role") or "viewer"),
            is_pre_invited=is_pre_invited,
        )

    org = create_org_with_admin(
        user_id=user_id,
        user_email=user_email,
        org_id=f"org_{secrets.token_hex(8)}",
        org_name="",
        industry="heavy_industry",
        role="trial",
        plan="trial",
    )
    org_id = str(org.get("org_id") or "default")
    _append_membership_audit_log(
        org_id=org_id,
        user_id=user_id,
        user_role="trial",
        action="org.auto_provisioned",
        source="post_signup",
    )
    # Seed heavy_industry sample data so trial users have something to query immediately.
    try:
        import main as _main  # picks up patched DB_PATH in tests
        seed_result = seed_trial_workspace(org_id=org_id, db_path=str(_main.DB_PATH))
        if seed_result.get("seeded"):
            _append_membership_audit_log(
                org_id=org_id,
                user_id=user_id,
                user_role="trial",
                action="org.trial_seeded",
                source="post_signup",
            )
            org = get_org(org_id) or org  # refresh to surface active_sqlite_db_path
    except Exception:
        logger.exception("Failed to seed trial workspace for org_id=%s", org_id)
    # Trial RAG: ingest up to 2 sample-corpus docs so document_lookup works on
    # trial. No-op when ENABLE_RAG is disabled. Capped at 2 per product decision.
    try:
        from template_catalog import ingest_sample_corpus

        corpus_result = ingest_sample_corpus(
            org_id,
            "heavy_industry",
            limit=2,
            # Seed exactly the docs that back the showcase RAG/fusion starter
            # questions so trial users get real hits when they click them.
            filenames=("hop_dong_dich_vu_ky_thuat_dau_khi.md", "quy_che_thanh_toan_nha_thau.md"),
        )
        if int(corpus_result.get("ingested") or 0) > 0:
            _append_membership_audit_log(
                org_id=org_id,
                user_id=user_id,
                user_role="trial",
                action="org.trial_corpus_seeded",
                source="post_signup",
            )
    except Exception:
        logger.exception("Failed to seed trial RAG corpus for org_id=%s", org_id)
    return _org_response_payload(org, role="trial")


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
async def auth_post_signup(request: Request, req: AuthPostSignupRequest | None = None):
    principal = getattr(request.state, "auth_principal", None)
    if isinstance(principal, AuthPrincipal):
        payload = await asyncio.to_thread(_auto_provision_org_for_principal, principal)
        return OrgSummaryResponse(**payload)

    _verify_api_key(request)
    if req is None:
        raise HTTPException(status_code=400, detail="Request body required")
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
    return OrgSummaryResponse(**_org_response_payload(org, role=req.role))
