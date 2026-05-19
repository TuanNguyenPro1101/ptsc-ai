"""Billing endpoints: plan catalog, plan selection, checkout/portal sessions, Stripe webhook."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request

from billing import (
    billing_status,
    create_checkout_session_scaffold,
    create_portal_session_scaffold,
    select_billing_plan,
)
from billing_webhooks import parse_billing_event, process_billing_event, verify_stripe_signature
from config import settings
from routers._deps import _build_access_context, _require_admin_role
from schemas import (
    BillingCheckoutSessionRequest,
    BillingCheckoutSessionResponse,
    BillingPlanSelectionRequest,
    BillingPlanSelectionResponse,
    BillingPortalSessionRequest,
    BillingPortalSessionResponse,
    BillingStatusResponse,
    BillingWebhookResponse,
)

router = APIRouter()


@router.get("/api/billing/catalog", response_model=BillingStatusResponse)
async def billing_catalog():
    return BillingStatusResponse(**billing_status())


@router.post("/api/orgs/current/billing/selection", response_model=BillingPlanSelectionResponse)
async def current_org_billing_selection(
    req: BillingPlanSelectionRequest,
    access_context: dict[str, str] = Depends(_require_admin_role),
):
    try:
        payload = await asyncio.to_thread(
            select_billing_plan,
            org_id=str(access_context.get("org_id") or "default"),
            plan_slug=req.plan,
            currency=req.currency,
            cycle=req.cycle,
            start_trial=bool(req.start_trial),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return BillingPlanSelectionResponse(**payload)


@router.post("/api/orgs/current/billing/checkout-session", response_model=BillingCheckoutSessionResponse)
async def current_org_checkout_session(
    req: BillingCheckoutSessionRequest,
    access_context: dict[str, str] = Depends(_require_admin_role),
):
    try:
        payload = await asyncio.to_thread(
            create_checkout_session_scaffold,
            org_id=str(access_context.get("org_id") or "default"),
            plan_slug=req.plan,
            currency=req.currency,
            cycle=req.cycle,
            success_url=str(req.success_url or ""),
            cancel_url=str(req.cancel_url or ""),
            start_trial=bool(req.start_trial),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return BillingCheckoutSessionResponse(**payload)


@router.post("/api/orgs/current/billing/portal-session", response_model=BillingPortalSessionResponse)
async def current_org_portal_session(
    req: BillingPortalSessionRequest,
    access_context: dict[str, str] = Depends(_require_admin_role),
):
    try:
        payload = await asyncio.to_thread(
            create_portal_session_scaffold,
            org_id=str(access_context.get("org_id") or "default"),
            return_url=str(req.return_url or ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return BillingPortalSessionResponse(**payload)


@router.post("/api/billing/webhook", response_model=BillingWebhookResponse)
@router.post("/api/webhooks/stripe", response_model=BillingWebhookResponse)
async def billing_webhook(request: Request):
    raw_body = await request.body()
    endpoint_secret = str(settings.STRIPE_WEBHOOK_SECRET or "").strip()
    if endpoint_secret:
        verify_stripe_signature(
            raw_body,
            str(request.headers.get("Stripe-Signature") or ""),
            endpoint_secret,
        )
    event = parse_billing_event(raw_body)
    result = process_billing_event(event)
    return BillingWebhookResponse(**result)
