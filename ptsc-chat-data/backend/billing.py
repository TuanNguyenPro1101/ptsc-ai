from __future__ import annotations

from typing import Any, Literal
from urllib.parse import urlencode
from uuid import uuid4

from config import settings
from org_store import get_org, update_org_billing_state


# ─── C3.7 — Subscription state machine ───────────────────────────────────────

_READ_ONLY_STATUSES: frozenset[str] = frozenset({
    "trial_ended",
    "past_due",
    "suspended",
})

_ACTIVE_STATUSES: frozenset[str] = frozenset({
    "trialing",
    "trial",
    "active",
    "checkout_completed",
})

_TRANSITIONS: dict[str, dict[str, str]] = {
    "trialing": {
        "active": "active",
        "past_due": "past_due",
        "canceled": "canceled",
        "unpaid": "trial_ended",
        "incomplete_expired": "trial_ended",
    },
    "trial_ended": {
        "active": "active",
        "checkout_completed": "active",
    },
    "active": {
        "past_due": "past_due",
        "canceled": "canceled",
    },
    "past_due": {
        "active": "active",
        "canceled": "canceled",
        "unpaid": "suspended",
    },
    "suspended": {
        "active": "active",
        "canceled": "deleted",
    },
    "canceled": {},
    "deleted": {},
}


class SubscriptionStateMachine:
    def __init__(self, billing_status: str) -> None:
        self._status = str(billing_status or "trialing").strip()

    @property
    def status(self) -> str:
        return self._status

    @property
    def is_read_only(self) -> bool:
        return self._status in _READ_ONLY_STATUSES

    @property
    def is_active(self) -> bool:
        return self._status in _ACTIVE_STATUSES

    def apply_stripe_status(self, stripe_status: str) -> str:
        stripe_s = str(stripe_status or "").strip().lower()
        transitions = _TRANSITIONS.get(self._status, {})
        new_status = transitions.get(stripe_s, self._status)
        self._status = new_status
        return new_status

    def apply_checkout_completed(self) -> str:
        transitions = _TRANSITIONS.get(self._status, {})
        new_status = transitions.get("checkout_completed", transitions.get("active", "active"))
        self._status = new_status
        return new_status


def is_subscription_active(billing_status: str) -> bool:
    return str(billing_status or "").strip() in _ACTIVE_STATUSES


def is_subscription_read_only(billing_status: str) -> bool:
    return str(billing_status or "").strip() in _READ_ONLY_STATUSES


# ─── Pricing catalog (USD only) ──────────────────────────────────────────────

_BASE_PLANS: list[dict[str, Any]] = [
    {
        "slug": "starter",
        "name": "ORCA Starter",
        "monthly_query_limit": 500,
        "seat_limit": 3,
        "rag_doc_limit": 250,
        "prices": [
            {"currency": "USD", "cycle": "monthly", "amount": 149, "price_id_env": "STRIPE_PRICE_STARTER_USD_MONTHLY"},
            {"currency": "USD", "cycle": "yearly",  "amount": 1432, "price_id_env": "STRIPE_PRICE_STARTER_USD_YEARLY"},
        ],
    },
    {
        "slug": "growth",
        "name": "ORCA Growth",
        "monthly_query_limit": 2000,
        "seat_limit": 10,
        "rag_doc_limit": 1500,
        "prices": [
            {"currency": "USD", "cycle": "monthly", "amount": 499,  "price_id_env": "STRIPE_PRICE_GROWTH_USD_MONTHLY"},
            {"currency": "USD", "cycle": "yearly",  "amount": 4790, "price_id_env": "STRIPE_PRICE_GROWTH_USD_YEARLY"},
        ],
    },
    {
        "slug": "business",
        "name": "ORCA Business",
        "monthly_query_limit": 10000,
        "seat_limit": 30,
        "rag_doc_limit": 10000,
        "prices": [
            {"currency": "USD", "cycle": "monthly", "amount": 1499,  "price_id_env": "STRIPE_PRICE_BUSINESS_USD_MONTHLY"},
            {"currency": "USD", "cycle": "yearly",  "amount": 14390, "price_id_env": "STRIPE_PRICE_BUSINESS_USD_YEARLY"},
        ],
    },
]


def pricing_catalog() -> list[dict[str, Any]]:
    catalog = []
    for plan in _BASE_PLANS:
        item = dict(plan)
        item["prices"] = [
            {
                "currency": p["currency"],
                "cycle": p["cycle"],
                "amount": p["amount"],
                "price_id": str(getattr(settings, p["price_id_env"], "") or "").strip() or None,
            }
            for p in plan["prices"]
        ]
        catalog.append(item)
    return catalog


def _normalize_cycle(value: str) -> str:
    v = str(value or "").strip().lower()
    return v if v in {"monthly", "yearly"} else "monthly"


def _find_price(plan_slug: str, cycle: str) -> dict[str, Any] | None:
    slug = str(plan_slug or "").strip().lower()
    resolved_cycle = _normalize_cycle(cycle)
    for plan in pricing_catalog():
        if plan["slug"] == slug:
            for p in plan["prices"]:
                if p["cycle"] == resolved_cycle:
                    return dict(p)
    return None


def _app_base_url() -> str:
    return str(settings.APP_BASE_URL or "http://localhost:5173").strip().rstrip("/")


def _stripe_client():
    import stripe as _stripe
    _stripe.api_key = str(settings.STRIPE_SECRET_KEY or "").strip()
    return _stripe


# ─── C3.2 — Checkout session ─────────────────────────────────────────────────

def create_checkout_session(
    *,
    org_id: str,
    plan_slug: Literal["starter", "growth", "business"] | str,
    cycle: str = "monthly",
    user_email: str = "",
    success_url: str = "",
    cancel_url: str = "",
    start_trial: bool = True,
) -> dict[str, Any]:
    org = get_org(org_id)
    if not org:
        raise ValueError(f"Organization not found: {org_id}")

    price = _find_price(plan_slug, cycle)
    if not price or not price.get("price_id"):
        raise ValueError(f"No price configured for {plan_slug}/{cycle}/USD")

    base = _app_base_url()
    resolved_success = success_url or str(settings.BILLING_SUCCESS_URL or "").strip() or f"{base}/dashboard/billing?checkout=success"
    resolved_cancel  = cancel_url  or str(settings.BILLING_CANCEL_URL  or "").strip() or f"{base}/dashboard/billing?checkout=cancel"

    secret_key = str(settings.STRIPE_SECRET_KEY or "").strip()
    if not secret_key:
        return {
            "org": org,
            "selected_price": price,
            "mode": "config_required",
            "session_id": f"scaffold_{uuid4().hex[:16]}",
            "checkout_url": None,
            "success_url": resolved_success,
            "cancel_url": resolved_cancel,
            "missing_config": ["STRIPE_SECRET_KEY"],
            "next_action": "configure_stripe",
            "notes": ["STRIPE_SECRET_KEY not configured — returning scaffold response."],
        }

    stripe = _stripe_client()
    params: dict[str, Any] = {
        "mode": "subscription",
        "line_items": [{"price": price["price_id"], "quantity": 1}],
        "client_reference_id": org_id,
        "success_url": resolved_success + "&session_id={CHECKOUT_SESSION_ID}",
        "cancel_url": resolved_cancel,
        "metadata": {"org_id": org_id, "plan": plan_slug},
        "subscription_data": {
            "metadata": {"org_id": org_id, "plan": plan_slug},
        },
    }
    if user_email or org.get("billing_email"):
        params["customer_email"] = user_email or org["billing_email"]
    if str(org.get("stripe_customer_id") or "").strip():
        params.pop("customer_email", None)
        params["customer"] = org["stripe_customer_id"]
    if start_trial:
        params["subscription_data"]["trial_period_days"] = int(settings.BILLING_TRIAL_DAYS or 14)
        params["payment_method_collection"] = "if_required"

    session = stripe.checkout.Session.create(**params)

    # Record plan selection immediately (billing_status confirmed on webhook)
    update_org_billing_state(
        org_id=org_id,
        plan=str(plan_slug).lower(),
        billing_currency="USD",
    )

    return {
        "org_id": org_id,
        "checkout_url": session.url,
        "session_id": session.id,
        "mode": "live",
        "price": price,
    }


# ─── C3.4 — Customer portal session ─────────────────────────────────────────

def create_portal_session(*, org_id: str, return_url: str = "") -> dict[str, Any]:
    org = get_org(org_id)
    if not org:
        raise ValueError(f"Organization not found: {org_id}")

    base = _app_base_url()
    resolved_return = return_url or str(settings.BILLING_PORTAL_RETURN_URL or "").strip() or f"{base}/dashboard/billing"

    customer_id = str(org.get("stripe_customer_id") or "").strip()
    secret_key  = str(settings.STRIPE_SECRET_KEY or "").strip()

    if not secret_key or not customer_id:
        missing_config = []
        if not secret_key:   missing_config.append("STRIPE_SECRET_KEY")
        if not customer_id:  missing_config.append("stripe_customer_id")
        return {
            "org_id": org_id,
            "portal_url": None,
            "mode": "config_required",
            "return_url": resolved_return,
            "missing_config": missing_config,
            "next_action": "configure_stripe",
        }

    stripe = _stripe_client()
    session = stripe.billing_portal.Session.create(
        customer=customer_id,
        return_url=resolved_return,
    )
    return {
        "org_id": org_id,
        "portal_url": session.url,
        "mode": "live",
        "return_url": resolved_return,
    }


# ─── C3.5 — Soft-block: usage enforcement (80% warn / 100% block) ────────────

_WARN_THRESHOLD = 0.80


def check_query_limit(org_id: str, queries_this_month: int) -> dict[str, Any]:
    """Return {allowed, near_limit, at_limit, utilization, limit}."""
    from plan_enforcement import monthly_query_limit_for_org
    limit = monthly_query_limit_for_org(org_id)
    if limit <= 0:
        return {"allowed": True, "near_limit": False, "at_limit": False, "utilization": 0.0, "limit": 0}
    utilization = queries_this_month / limit
    at_limit   = utilization >= 1.0
    near_limit = utilization >= _WARN_THRESHOLD and not at_limit
    return {
        "allowed": not at_limit,
        "near_limit": near_limit,
        "at_limit": at_limit,
        "utilization": round(utilization, 4),
        "limit": limit,
        "queries_this_month": queries_this_month,
    }


def maybe_send_usage_warning(org_id: str, queries_this_month: int) -> bool:
    """Fire-and-forget email at 80%. Returns True if warning was triggered."""
    status = check_query_limit(org_id, queries_this_month)
    if not status["near_limit"]:
        return False
    try:
        _send_usage_warning_email(org_id, status)
    except Exception:
        pass
    return True


def _send_usage_warning_email(org_id: str, status: dict[str, Any]) -> None:
    org = get_org(org_id)
    if not org:
        return
    email = str(org.get("billing_email") or "").strip()
    if not email:
        return
    pct = int(status["utilization"] * 100)
    limit = status["limit"]
    used  = status["queries_this_month"]
    # Resend / SMTP wiring is a future F8.1 task.
    # Log the intent so it shows up in backend logs until email is wired.
    import logging
    logging.getLogger(__name__).warning(
        "USAGE_WARNING org=%s email=%s used=%d limit=%d pct=%d%%",
        org_id, email, used, limit, pct,
    )


# ─── Legacy scaffold helpers (kept for backwards compat with main.py calls) ──

def select_billing_plan(
    *,
    org_id: str,
    plan_slug: str,
    currency: str = "USD",
    cycle: str = "monthly",
    start_trial: bool = True,
) -> dict[str, Any]:
    org = get_org(org_id)
    if not org:
        raise ValueError(f"Organization not found: {org_id}")
    price = _find_price(plan_slug, cycle)
    billing_status = str(org.get("billing_status") or "trialing").strip()
    if start_trial and billing_status not in {"active", "past_due", "canceled"}:
        billing_status = "trialing"
    updated = update_org_billing_state(org_id=org_id, plan=plan_slug, billing_status=billing_status, billing_currency="USD")
    return {
        "org": updated or org,
        "selected_price": price,
        "trial_started": start_trial,
        "next_action": "checkout_optional_during_trial" if start_trial else "checkout_required",
    }


def create_checkout_session_scaffold(
    *,
    org_id: str,
    plan_slug: str,
    currency: str = "USD",
    cycle: str = "monthly",
    success_url: str = "",
    cancel_url: str = "",
    start_trial: bool = True,
) -> dict[str, Any]:
    """Delegates to live create_checkout_session; kept for API compat."""
    return create_checkout_session(
        org_id=org_id,
        plan_slug=plan_slug,
        cycle=cycle,
        success_url=success_url,
        cancel_url=cancel_url,
        start_trial=start_trial,
    )


def create_portal_session_scaffold(*, org_id: str, return_url: str = "") -> dict[str, Any]:
    return create_portal_session(org_id=org_id, return_url=return_url)


def billing_status() -> dict[str, Any]:
    catalog = pricing_catalog()
    configured = sum(1 for plan in catalog for p in plan["prices"] if p["price_id"])
    return {
        "trial_days": int(settings.BILLING_TRIAL_DAYS or 14),
        "stripe_publishable_key_present": bool(str(settings.STRIPE_PUBLISHABLE_KEY or "").strip()),
        "stripe_secret_key_present": bool(str(settings.STRIPE_SECRET_KEY or "").strip()),
        "stripe_webhook_secret_present": bool(str(settings.STRIPE_WEBHOOK_SECRET or "").strip()),
        "stripe_sdk_present": True,
        "configured_price_count": configured,
        "catalog": catalog,
    }
