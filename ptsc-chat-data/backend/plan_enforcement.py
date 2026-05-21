from __future__ import annotations

from typing import Any

from org_store import get_org, list_org_members
from usage_metrics import org_usage_summary


def _configured_org(org_id: str) -> dict[str, Any] | None:
    resolved_org_id = str(org_id or "").strip()
    if not resolved_org_id:
        return None
    return get_org(resolved_org_id)


def _limit_payload(
    *,
    org_id: str,
    code: str,
    title: str,
    detail: str,
    limit: int,
    current: int,
    dimension: str,
    notes: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "allowed": False,
        "code": code,
        "org_id": org_id,
        "dimension": dimension,
        "limit": int(limit),
        "current": int(current),
        "detail": title,
        "message": detail,
        "notes": notes or [],
        "options": [
            {"id": "upgrade_plan", "label": "Upgrade plan"},
            {"id": "review_usage", "label": "Review usage"},
        ],
    }


def monthly_query_limit_for_org(org_id: str) -> int:
    usage = org_usage_summary(str(org_id or "").strip() or None)
    return int(((usage.get("limits") or {}).get("monthly_query_limit")) or 0)


def query_limit_status(org_id: str) -> dict[str, Any]:
    org = _configured_org(org_id)
    if not org:
        return {"allowed": True, "enforced": False, "reason": "org_not_provisioned"}

    usage = org_usage_summary(org_id)
    limit = int(((usage.get("limits") or {}).get("monthly_query_limit")) or 0)
    current = int(((usage.get("usage") or {}).get("queries_this_month")) or 0)
    if limit > 0 and current >= limit:
        plan = str(usage.get("plan") or "trial").strip()
        return _limit_payload(
            org_id=org_id,
            code="query_limit_reached",
            title="Monthly query limit reached",
            detail=f"Workspace {org_id} has used {current}/{limit} queries for the current month on plan '{plan}'.",
            limit=limit,
            current=current,
            dimension="queries",
            notes=list(usage.get("notes") or []),
        )
    return {
        "allowed": True,
        "enforced": True,
        "dimension": "queries",
        "limit": limit,
        "current": current,
        "org_id": org_id,
    }


def rag_doc_limit_status(org_id: str) -> dict[str, Any]:
    """Whether the org can index another RAG document under its tier limit."""
    org = _configured_org(org_id)
    if not org:
        return {"allowed": True, "enforced": False, "reason": "org_not_provisioned"}

    usage = org_usage_summary(org_id)
    limit = int(((usage.get("limits") or {}).get("rag_doc_limit")) or 0)
    current = int(((usage.get("usage") or {}).get("rag_docs_uploaded")) or 0)
    if limit > 0 and current >= limit:
        tier = str(org.get("tier") or org.get("plan") or "").strip()
        return _limit_payload(
            org_id=org_id,
            code="rag_doc_limit_reached",
            title="RAG document limit reached",
            detail=f"Workspace {org_id} has indexed {current}/{limit} RAG documents on tier '{tier}'.",
            limit=limit,
            current=current,
            dimension="rag_docs",
            notes=list(usage.get("notes") or []),
        )
    return {
        "allowed": True,
        "enforced": True,
        "dimension": "rag_docs",
        "limit": limit,
        "current": current,
        "org_id": org_id,
    }


def seat_limit_status(org_id: str, *, prospective_user_id: str = "") -> dict[str, Any]:
    org = _configured_org(org_id)
    if not org:
        return {"allowed": True, "enforced": False, "reason": "org_not_provisioned"}

    members = list_org_members(org_id)
    normalized_user_id = str(prospective_user_id or "").strip()
    if normalized_user_id and any(str(member.get("user_id") or "").strip() == normalized_user_id for member in members):
        return {
            "allowed": True,
            "enforced": True,
            "dimension": "seats",
            "limit": int(((org_usage_summary(org_id).get("limits") or {}).get("seat_limit")) or 0),
            "current": len(members),
            "org_id": org_id,
            "reason": "existing_member_update",
        }

    # Use orgs.seat_limit if explicitly set (activation key model), else fall
    # back to billing-catalog limit from usage_metrics.
    org_seat_limit = org.get("seat_limit")
    if org_seat_limit is not None and int(org_seat_limit) > 0:
        limit = int(org_seat_limit)
        current = len(members)
    else:
        usage = org_usage_summary(org_id)
        limit = int(((usage.get("limits") or {}).get("seat_limit")) or 0)
        current = int(((usage.get("usage") or {}).get("seats_used")) or 0)

    # Trial orgs (no seat_limit set, no plan-catalog limit) default to 1 seat
    if limit == 0:
        limit = 1
        current = len(members)

    plan = str(org.get("plan") or "trial").strip()
    tier = str(org.get("tier") or "").strip()

    if limit > 0 and current >= limit:
        tier_label = tier or plan
        payload = _limit_payload(
            org_id=org_id,
            code="seat_limit_reached",
            title="Seat limit reached",
            detail=f"Workspace {org_id} already uses {current}/{limit} seats on tier '{tier_label}'. Upgrade to add more.",
            limit=limit,
            current=current,
            dimension="seats",
            notes=[f"Current tier: {tier_label}"] if tier_label else [],
        )
        payload["options"] = [
            {"id": "upgrade_plan", "label": "Upgrade plan"},
            {"id": "remove_unused_seat", "label": "Remove unused seat"},
        ]
        return payload
    return {
        "allowed": True,
        "enforced": True,
        "dimension": "seats",
        "limit": limit,
        "current": current,
        "org_id": org_id,
    }
