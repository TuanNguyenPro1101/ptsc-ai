from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

from config import settings
from observability import utcnow_iso
from billing import SubscriptionStateMachine
from org_store import find_org_by_billing_refs, update_org_billing_state, get_org
import rate_limit

# In-memory dedup — fallback for single-process dev/test when Redis is unavailable.
# In production (REDIS_URL set), rate_limit.is_duplicate_stripe_event() handles
# cross-worker dedup via Redis SET NX. SEC-4.1 / P2.
_processed_event_ids: set[str] = set()
_event_id_lock = threading.Lock()


def verify_stripe_signature(payload: bytes, signature_header: str, endpoint_secret: str, tolerance_seconds: int = 300) -> None:
    if not endpoint_secret:
        return
    if not signature_header:
        raise HTTPException(status_code=400, detail="Missing Stripe-Signature header")

    parts = {}
    for item in signature_header.split(","):
        key, _, value = item.partition("=")
        if key and value:
            parts[key.strip()] = value.strip()
    timestamp = parts.get("t")
    signature = parts.get("v1")
    if not timestamp or not signature:
        raise HTTPException(status_code=400, detail="Malformed Stripe-Signature header")
    if abs(int(time.time()) - int(timestamp)) > tolerance_seconds:
        raise HTTPException(status_code=400, detail="Stripe webhook timestamp outside tolerance")

    signed_payload = f"{timestamp}.{payload.decode('utf-8')}".encode("utf-8")
    expected = hmac.new(endpoint_secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=400, detail="Invalid Stripe webhook signature")


def _plan_from_price_id(price_id: str) -> str | None:
    mapping = {
        str(settings.STRIPE_PRICE_STARTER_USD_MONTHLY or "").strip(): "starter",
        str(settings.STRIPE_PRICE_STARTER_USD_YEARLY or "").strip(): "starter",
        str(settings.STRIPE_PRICE_GROWTH_USD_MONTHLY or "").strip(): "growth",
        str(settings.STRIPE_PRICE_GROWTH_USD_YEARLY or "").strip(): "growth",
        str(settings.STRIPE_PRICE_BUSINESS_USD_MONTHLY or "").strip(): "business",
        str(settings.STRIPE_PRICE_BUSINESS_USD_YEARLY or "").strip(): "business",
    }
    normalized = str(price_id or "").strip()
    return mapping.get(normalized) if normalized else None


def _org_id_from_object(obj: dict[str, Any]) -> str:
    metadata = obj.get("metadata") if isinstance(obj.get("metadata"), dict) else {}
    return str(
        metadata.get("org_id")
        or obj.get("client_reference_id")
        or ""
    ).strip()


def _epoch_to_iso(value: Any) -> str | None:
    if value in (None, ""):
        return None
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc).isoformat().replace("+00:00", "Z")
    except Exception:
        return None


def process_billing_event(event: dict[str, Any]) -> dict[str, Any]:
    event_id = str(event.get("id") or "").strip()
    event_type = str(event.get("type") or "").strip()

    if event_id:
        if rate_limit.has_redis():
            # Distributed dedup via Redis SET NX — cross-worker safe (SEC-4.1 / P2)
            if rate_limit.is_duplicate_stripe_event(event_id):
                _append_webhook_audit(
                    event_id=event_id,
                    event_type=event_type,
                    org_id="default",
                    status="ignored",
                    reason="duplicate_event_id",
                )
                return {"processed": False, "event_type": event_type, "reason": "duplicate_event_id", "event_id": event_id}
        else:
            # In-memory fallback for single-process environments (dev/test without Redis)
            with _event_id_lock:
                if event_id in _processed_event_ids:
                    _append_webhook_audit(
                        event_id=event_id,
                        event_type=event_type,
                        org_id="default",
                        status="ignored",
                        reason="duplicate_event_id",
                    )
                    return {"processed": False, "event_type": event_type, "reason": "duplicate_event_id", "event_id": event_id}
                _processed_event_ids.add(event_id)

    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    obj = data.get("object") if isinstance(data.get("object"), dict) else {}
    org_id = _org_id_from_object(obj)

    if not org_id:
        org = find_org_by_billing_refs(
            stripe_customer_id=str(obj.get("customer") or ""),
            stripe_subscription_id=str(obj.get("id") or obj.get("subscription") or ""),
        )
        org_id = str((org or {}).get("org_id") or "").strip()

    if not org_id:
        result = {
            "processed": False,
            "event_type": event_type,
            "reason": "org_not_resolved",
        }
        _append_webhook_audit(event_id=event_id, event_type=event_type, org_id="default", status="ignored", reason="org_not_resolved")
        return result

    updates: dict[str, Any] = {}

    # Load current org billing_status to drive state machine transitions (C3.7)
    current_org = get_org(org_id) or {}
    current_billing_status = str(current_org.get("billing_status") or "trialing").strip()
    ssm = SubscriptionStateMachine(current_billing_status)

    if event_type == "checkout.session.completed":
        new_status = ssm.apply_checkout_completed()
        updates = {
            "stripe_customer_id": str(obj.get("customer") or ""),
            "stripe_subscription_id": str(obj.get("subscription") or ""),
            "billing_email": str(((obj.get("customer_details") or {}) if isinstance(obj.get("customer_details"), dict) else {}).get("email") or ""),
            "billing_currency": str(obj.get("currency") or "").upper() or None,
            "billing_status": new_status,
        }
    elif event_type in {
        "customer.subscription.created",
        "customer.subscription.updated",
        "customer.subscription.deleted",
        "customer.subscription.trial_will_end",
        "setup_intent.succeeded",
    }:
        if event_type == "setup_intent.succeeded":
            updates = {
                "stripe_customer_id": str(obj.get("customer") or ""),
                "payment_method_added_at": utcnow_iso(),
            }
        else:
            items = ((obj.get("items") or {}) if isinstance(obj.get("items"), dict) else {}).get("data") or []
            price_id = ""
            if isinstance(items, list) and items:
                first = items[0] if isinstance(items[0], dict) else {}
                price = first.get("price") if isinstance(first.get("price"), dict) else {}
                price_id = str(price.get("id") or "").strip()
            plan = _plan_from_price_id(price_id)
            stripe_status = str(obj.get("status") or "").strip()
            if event_type == "customer.subscription.trial_will_end" and not stripe_status:
                stripe_status = "trialing"
            new_status = ssm.apply_stripe_status(stripe_status) if stripe_status else current_billing_status
            discount = obj.get("discount") if isinstance(obj.get("discount"), dict) else {}
            coupon = discount.get("coupon") if isinstance(discount.get("coupon"), dict) else {}
            discount_code = str(coupon.get("id") or "").strip() or None
            updates = {
                "stripe_customer_id": str(obj.get("customer") or ""),
                "stripe_subscription_id": str(obj.get("id") or ""),
                "billing_currency": str(obj.get("currency") or "").upper() or None,
                "billing_status": new_status,
            }
            if plan:
                updates["plan"] = plan
            if discount_code:
                updates["discount_code"] = discount_code
                updates["discount_applied_at"] = utcnow_iso()
                updates["pilot_expires_at"] = _epoch_to_iso(discount.get("end"))
    elif event_type in {"invoice.payment_failed", "invoice.paid"}:
        new_status = ssm.apply_stripe_status("past_due" if event_type == "invoice.payment_failed" else "active")
        updates = {
            "stripe_customer_id": str(obj.get("customer") or ""),
            "stripe_subscription_id": str(obj.get("subscription") or ""),
            "billing_currency": str(obj.get("currency") or "").upper() or None,
            "billing_status": new_status,
        }
    else:
        result = {
            "processed": False,
            "event_type": event_type,
            "reason": "event_type_ignored",
        }
        _append_webhook_audit(event_id=event_id, event_type=event_type, org_id=org_id, status="ignored", reason="event_type_ignored")
        return result

    updated = update_org_billing_state(org_id=org_id, **updates)
    result = {
        "processed": True,
        "event_type": event_type,
        "event_id": event_id,
        "org_id": org_id,
        "applied": updated,
    }
    discount_action = ""
    if event_type in {"customer.subscription.created", "customer.subscription.updated"} and updates.get("discount_code"):
        discount_action = "billing.discount_applied"
    _append_webhook_audit(
        event_id=event_id,
        event_type=event_type,
        org_id=org_id,
        status="ok",
        action=discount_action,
        template_id=str(updates.get("discount_code") or "") or None,
    )
    return result


def parse_billing_event(raw_body: bytes) -> dict[str, Any]:
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid billing webhook JSON payload") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Billing webhook payload must be a JSON object")
    return payload


def _append_webhook_audit(
    *,
    event_id: str,
    event_type: str,
    org_id: str,
    status: str,
    reason: str = "",
    action: str = "",
    template_id: str | None = None,
) -> None:
    try:
        from operational_store import OperationalStore

        store = OperationalStore(settings.DB_PATH)
        store.ensure_tables()
        store.append_audit_log(
            {
                "tenant_id": org_id or "default",
                "query_id": event_id or f"stripe_webhook:{event_type}:{utcnow_iso()}",
                "user_id": "stripe",
                "user_role": "system",
                "session_id": "stripe_webhook",
                "question": event_type,
                "sql": "",
                "tables_used": ["orgs"],
                "row_count": 1 if status == "ok" else 0,
                "duration_ms": 0,
                "connector": "stripe",
                "status": status,
                "error": reason or None,
                "action": action or "billing.webhook",
                "source": "billing_webhooks",
                "template_id": template_id,
                "created_at": utcnow_iso(),
            }
        )
    except Exception:
        pass
