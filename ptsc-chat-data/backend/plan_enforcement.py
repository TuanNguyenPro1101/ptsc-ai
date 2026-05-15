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

    usage = org_usage_summary(org_id)
    limit = int(((usage.get("limits") or {}).get("seat_limit")) or 0)
    current = int(((usage.get("usage") or {}).get("seats_used")) or 0)
    if limit > 0 and current >= limit:
        plan = str(usage.get("plan") or "trial").strip()
        payload = _limit_payload(
            org_id=org_id,
            code="seat_limit_reached",
            title="Seat limit reached",
            detail=f"Workspace {org_id} already uses {current}/{limit} seats on plan '{plan}'.",
            limit=limit,
            current=current,
            dimension="seats",
            notes=list(usage.get("notes") or []),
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
