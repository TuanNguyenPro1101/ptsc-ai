from __future__ import annotations

from typing import Literal
from typing import Any
from urllib.parse import urlencode
from uuid import uuid4

from config import settings
from org_store import get_org, update_org_billing_state


# ─── C3.7 — Subscription state machine ───────────────────────────────────────

#  State diagram:
#  trialing ──(trial expires)──► trial_ended ──(payment added)──► active
#  trialing ──(payment added)──► active
#  active   ──(payment fails)──► past_due ──(dunning fails)──► suspended ──► deleted
#  any      ──(explicit cancel)──► canceled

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

# Valid transitions: {current_status: {stripe_event_status: new_billing_status}}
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
    """C3.7 — Trial → paid lifecycle state transitions.

    Usage::
        ssm = SubscriptionStateMachine(current_billing_status)
        new_status = ssm.apply_stripe_status(stripe_subscription_status)
        if ssm.is_read_only:
            raise HTTPException(402, detail="Subscription required")
    """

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
        """Return new billing_status given a Stripe subscription status.

        Returns the current status unchanged if the transition is not in the
        allowed graph (unknown events are ignored rather than crashing).
        """
        stripe_s = str(stripe_status or "").strip().lower()
        transitions = _TRANSITIONS.get(self._status, {})
        new_status = transitions.get(stripe_s, self._status)
        self._status = new_status
        return new_status

    def apply_checkout_completed(self) -> str:
        """Payment method added / checkout completed → attempt → active."""
        transitions = _TRANSITIONS.get(self._status, {})
        new_status = transitions.get("checkout_completed", transitions.get("active", "active"))
        self._status = new_status
        return new_status


def is_subscription_active(billing_status: str) -> bool:
    return str(billing_status or "").strip() in _ACTIVE_STATUSES


def is_subscription_read_only(billing_status: str) -> bool:
    return str(billing_status or "").strip() in _READ_ONLY_STATUSES


_BASE_PLANS: list[dict[str, Any]] = [
    {
        "slug": "starter",
        "name": "ORCA Starter",
        "monthly_query_limit": 500,
        "seat_limit": 3,
        "rag_doc_limit": 250,
        "prices": [
            {"currency": "USD", "cycle": "monthly", "amount": 149, "price_id_env": "STRIPE_PRICE_STARTER_USD_MONTHLY"},
            {"currency": "USD", "cycle": "yearly", "amount": 1432, "price_id_env": "STRIPE_PRICE_STARTER_USD_YEARLY"},
            {"currency": "VND", "cycle": "monthly", "amount": 3654000, "price_id_env": "STRIPE_PRICE_STARTER_VND_MONTHLY"},
            {"currency": "VND", "cycle": "yearly", "amount": 35078000, "price_id_env": "STRIPE_PRICE_STARTER_VND_YEARLY"},
        ],
    },
    {
        "slug": "growth",
        "name": "ORCA Growth",
        "monthly_query_limit": 2000,
        "seat_limit": 10,
        "rag_doc_limit": 1500,
        "prices": [
            {"currency": "USD", "cycle": "monthly", "amount": 499, "price_id_env": "STRIPE_PRICE_GROWTH_USD_MONTHLY"},
            {"currency": "USD", "cycle": "yearly", "amount": 4790, "price_id_env": "STRIPE_PRICE_GROWTH_USD_YEARLY"},
            {"currency": "VND", "cycle": "monthly", "amount": 12234000, "price_id_env": "STRIPE_PRICE_GROWTH_VND_MONTHLY"},
            {"currency": "VND", "cycle": "yearly", "amount": 117448000, "price_id_env": "STRIPE_PRICE_GROWTH_VND_YEARLY"},
        ],
    },
    {
        "slug": "business",
        "name": "ORCA Business",
        "monthly_query_limit": 10000,
        "seat_limit": 30,
        "rag_doc_limit": 10000,
        "prices": [
            {"currency": "USD", "cycle": "monthly", "amount": 1499, "price_id_env": "STRIPE_PRICE_BUSINESS_USD_MONTHLY"},
            {"currency": "USD", "cycle": "yearly", "amount": 14390, "price_id_env": "STRIPE_PRICE_BUSINESS_USD_YEARLY"},
            {"currency": "VND", "cycle": "monthly", "amount": 36732000, "price_id_env": "STRIPE_PRICE_BUSINESS_VND_MONTHLY"},
            {"currency": "VND", "cycle": "yearly", "amount": 352659000, "price_id_env": "STRIPE_PRICE_BUSINESS_VND_YEARLY"},
        ],
    },
]


def pricing_catalog() -> list[dict[str, Any]]:
    catalog: list[dict[str, Any]] = []
    for plan in _BASE_PLANS:
        item = dict(plan)
        item["prices"] = [
            {
                "currency": price["currency"],
                "cycle": price["cycle"],
                "amount": price["amount"],
                "price_id": str(getattr(settings, price["price_id_env"], "") or "").strip() or None,
            }
            for price in plan["prices"]
        ]
        catalog.append(item)
    return catalog


def _normalize_currency(value: str) -> str:
    normalized = str(value or "").strip().upper()
    return normalized if normalized in {"USD", "VND"} else "USD"


def _normalize_cycle(value: str) -> str:
    normalized = str(value or "").strip().lower()
    return normalized if normalized in {"monthly", "yearly"} else "monthly"


def _find_plan(plan_slug: str) -> dict[str, Any] | None:
    normalized = str(plan_slug or "").strip().lower()
    for plan in pricing_catalog():
        if str(plan.get("slug") or "").strip().lower() == normalized:
            return plan
    return None


def _find_price(plan_slug: str, currency: str, cycle: str) -> dict[str, Any] | None:
    plan = _find_plan(plan_slug)
    if not plan:
        return None
    resolved_currency = _normalize_currency(currency)
    resolved_cycle = _normalize_cycle(cycle)
    for price in plan.get("prices") or []:
        if (
            str(price.get("currency") or "").strip().upper() == resolved_currency
            and str(price.get("cycle") or "").strip().lower() == resolved_cycle
        ):
            return dict(price)
    return None


def _app_base_url() -> str:
    return str(settings.APP_BASE_URL or "http://localhost:5173").strip().rstrip("/")


def _resolve_checkout_urls(success_url: str = "", cancel_url: str = "") -> tuple[str, str]:
    base = _app_base_url()
    resolved_success = str(success_url or "").strip() or str(settings.BILLING_SUCCESS_URL or "").strip()
    resolved_cancel = str(cancel_url or "").strip() or str(settings.BILLING_CANCEL_URL or "").strip()
    if not resolved_success:
        resolved_success = f"{base}/dashboard/billing?checkout=success"
    if not resolved_cancel:
        resolved_cancel = f"{base}/dashboard/billing?checkout=cancel"
    return resolved_success, resolved_cancel


def _resolve_portal_return_url(return_url: str = "") -> str:
    base = _app_base_url()
    resolved = str(return_url or "").strip() or str(settings.BILLING_PORTAL_RETURN_URL or "").strip()
    return resolved or f"{base}/dashboard/billing"


def _price_or_raise(plan_slug: str, currency: str, cycle: str) -> dict[str, Any]:
    price = _find_price(plan_slug, currency, cycle)
    if not price:
        raise ValueError(f"No billing price configured in code for {plan_slug}/{currency}/{cycle}")
    return price


def select_billing_plan(
    *,
    org_id: str,
    plan_slug: Literal["starter", "growth", "business"] | str,
    currency: str = "USD",
    cycle: str = "monthly",
    start_trial: bool = True,
) -> dict[str, Any]:
    resolved_org = get_org(org_id)
    if not resolved_org:
        raise ValueError(f"Organization not found: {org_id}")
    resolved_plan = str(plan_slug or "").strip().lower()
    if resolved_plan not in {"starter", "growth", "business"}:
        raise ValueError(f"Unsupported plan slug: {resolved_plan}")
    price = _price_or_raise(resolved_plan, currency, cycle)
    billing_status_value = str(resolved_org.get("billing_status") or "").strip() or "trialing"
    if start_trial and billing_status_value not in {"active", "past_due", "canceled"}:
        billing_status_value = "trialing"
    updated = update_org_billing_state(
        org_id=org_id,
        plan=resolved_plan,
        billing_status=billing_status_value,
        billing_currency=str(price.get("currency") or "").upper(),
    )
    return {
        "org": updated or resolved_org,
        "selected_price": price,
        "trial_started": bool(start_trial),
        "next_action": "checkout_optional_during_trial" if start_trial else "checkout_required",
        "notes": [
            "Plan limits update immediately for the workspace scaffold.",
            "Live payment capture still requires Stripe credentials and SDK wiring.",
        ],
    }


def create_checkout_session_scaffold(
    *,
    org_id: str,
    plan_slug: Literal["starter", "growth", "business"] | str,
    currency: str = "USD",
    cycle: str = "monthly",
    success_url: str = "",
    cancel_url: str = "",
    start_trial: bool = True,
) -> dict[str, Any]:
    selection = select_billing_plan(
        org_id=org_id,
        plan_slug=plan_slug,
        currency=currency,
        cycle=cycle,
        start_trial=start_trial,
    )
    org = dict(selection["org"] or {})
    price = dict(selection["selected_price"] or {})
    resolved_success, resolved_cancel = _resolve_checkout_urls(success_url, cancel_url)
    session_id = f"checkout_intent_{uuid4().hex[:18]}"

    missing_config: list[str] = []
    if not str(settings.STRIPE_SECRET_KEY or "").strip():
        missing_config.append("STRIPE_SECRET_KEY")
    if not str(price.get("price_id") or "").strip():
        missing_config.append(f"price_id:{plan_slug}/{_normalize_currency(currency)}/{_normalize_cycle(cycle)}")

    notes = list(selection.get("notes") or [])
    notes.append("This endpoint returns a production-shaped checkout intent even when Stripe is not installed yet.")
    mode = "config_required" if missing_config else "sdk_missing"
    next_action = (
        "Provide Stripe keys and price IDs to enable live checkout session creation."
        if missing_config
        else "Install and wire the Stripe SDK to replace the scaffold with a live checkout session call."
    )

    preview_payload = {
        "mode": "subscription",
        "client_reference_id": org_id,
        "customer_email": org.get("billing_email") or None,
        "success_url": resolved_success,
        "cancel_url": resolved_cancel,
        "line_items": [
            {
                "price": price.get("price_id"),
                "quantity": 1,
                "lookup_plan": plan_slug,
                "currency": price.get("currency"),
                "cycle": price.get("cycle"),
                "amount": price.get("amount"),
            }
        ],
        "subscription_data": {
            "trial_period_days": int(settings.BILLING_TRIAL_DAYS or 14) if start_trial else 0,
            "metadata": {"org_id": org_id, "plan": plan_slug},
        },
    }

    return {
        "org": org,
        "selected_price": price,
        "mode": mode,
        "session_id": session_id,
        "checkout_url": None,
        "success_url": resolved_success,
        "cancel_url": resolved_cancel,
        "missing_config": missing_config,
        "next_action": next_action,
        "preview_payload": preview_payload,
        "notes": notes,
    }


def create_portal_session_scaffold(*, org_id: str, return_url: str = "") -> dict[str, Any]:
    org = get_org(org_id)
    if not org:
        raise ValueError(f"Organization not found: {org_id}")

    resolved_return_url = _resolve_portal_return_url(return_url)
    missing_config: list[str] = []
    if not str(settings.STRIPE_SECRET_KEY or "").strip():
        missing_config.append("STRIPE_SECRET_KEY")
    if not str(org.get("stripe_customer_id") or "").strip():
        missing_config.append("stripe_customer_id")

    mode = "config_required" if missing_config else "sdk_missing"
    next_action = (
        "Connect Stripe customer data before launching the customer portal."
        if missing_config
        else "Install and wire the Stripe SDK to replace the scaffold with a live billing portal session."
    )
    preview_payload = {
        "customer": org.get("stripe_customer_id"),
        "return_url": resolved_return_url,
        "configuration": "default",
    }
    portal_query = urlencode({"org_id": org_id, "return_url": resolved_return_url})

    return {
        "org_id": org_id,
        "mode": mode,
        "portal_url": None,
        "return_url": resolved_return_url,
        "missing_config": missing_config,
        "next_action": next_action,
        "preview_payload": preview_payload,
        "notes": [
            "Portal session wiring is scaffolded and ready for a live Stripe implementation.",
            f"Preview return flow can route back to {resolved_return_url}.",
            f"Suggested local preview query: {portal_query}",
        ],
    }


def billing_status() -> dict[str, Any]:
    catalog = pricing_catalog()
    configured_prices = sum(1 for plan in catalog for price in plan["prices"] if price["price_id"])
    return {
        "trial_days": int(settings.BILLING_TRIAL_DAYS or 14),
        "stripe_publishable_key_present": bool(str(settings.STRIPE_PUBLISHABLE_KEY or "").strip()),
        "stripe_secret_key_present": bool(str(settings.STRIPE_SECRET_KEY or "").strip()),
        "stripe_webhook_secret_present": bool(str(settings.STRIPE_WEBHOOK_SECRET or "").strip()),
        "stripe_sdk_present": False,
        "configured_price_count": configured_prices,
        "catalog": catalog,
    }
