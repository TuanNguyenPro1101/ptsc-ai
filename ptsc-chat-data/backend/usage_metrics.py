from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from typing import Any

from billing import pricing_catalog
from config import settings
from observability import utcnow
from operational_store import OperationalStore
from org_store import get_org, list_org_members
from request_context import get_current_org_id


def _resolve_org_id(org_id: str | None = None) -> str:
    resolved = str(org_id or "").strip()
    if resolved:
        return resolved
    resolved = str(get_current_org_id() or "").strip()
    return resolved or "default"


def _resolve_plan_limits(plan_slug: str) -> tuple[dict[str, int], list[str]]:
    notes: list[str] = []
    catalog = pricing_catalog()
    normalized = str(plan_slug or "").strip().lower()
    selected = next((plan for plan in catalog if str(plan.get("slug") or "").strip().lower() == normalized), None)
    if selected is None:
        selected = next((plan for plan in catalog if plan.get("slug") == "starter"), catalog[0] if catalog else None)
        notes.append("Plan limits are using Starter defaults until a paid tier is selected.")
    if not selected:
        return {
            "monthly_query_limit": 0,
            "seat_limit": 0,
            "rag_doc_limit": 0,
        }, notes
    return {
        "monthly_query_limit": int(selected.get("monthly_query_limit") or 0),
        "seat_limit": int(selected.get("seat_limit") or 0),
        "rag_doc_limit": int(selected.get("rag_doc_limit") or 0),
    }, notes


def _parse_iso_datetime(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _usage_window_start(org: dict[str, Any], *, is_trial: bool) -> str:
    month_start = utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if month_start.tzinfo is None:
        month_start = month_start.replace(tzinfo=timezone.utc)
    if is_trial:
        return month_start.isoformat().replace("+00:00", "Z")

    activated_at = _parse_iso_datetime(org.get("activated_at"))
    if activated_at is not None and activated_at > month_start:
        month_start = activated_at
    return month_start.isoformat().replace("+00:00", "Z")


def _sqlite_count_documents(org_id: str) -> int:
    conn = sqlite3.connect(settings.DB_PATH)
    try:
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='documents'"
        ).fetchone()
        if not row:
            return 0
        row = conn.execute("SELECT COUNT(*) FROM documents WHERE tenant_id = ?", (org_id,)).fetchone()
        return int((row or [0])[0] or 0)
    finally:
        conn.close()


def _postgres_count_documents(org_id: str) -> int:
    from postgres_pool import acquire

    database_url = str(settings.RAG_DATABASE_URL or settings.LEARNING_DATABASE_URL or settings.DATABASE_URL or "").strip()
    if not database_url:
        return 0
    with acquire(database_url) as conn:
        # RAG documents live in public.documents (mirrors document_store._connect).
        # Under a tenant request the pooled connection carries
        # search_path = 'org_<tenant>', public, so an unqualified `documents`
        # resolves to a tenant-schema shadow table and undercounts. Pin public +
        # qualify so the count matches list_documents().
        conn.execute("SET search_path TO public")
        row = conn.execute("SELECT COUNT(*) AS total FROM public.documents WHERE tenant_id = %s", (org_id,)).fetchone()
        return int((row or {}).get("total") or 0)


def _count_documents(org_id: str) -> tuple[int, list[str]]:
    notes: list[str] = []
    try:
        if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
            return _postgres_count_documents(org_id), notes
        total = _sqlite_count_documents(org_id)
        if total == 0:
            notes.append("No tenant-scoped RAG documents are indexed yet in the current environment.")
        return total, notes
    except Exception:
        notes.append("RAG document usage is currently unavailable until the document store is configured.")
        return 0, notes


def org_usage_summary(org_id: str | None = None) -> dict[str, Any]:
    resolved_org_id = _resolve_org_id(org_id)
    org = get_org(resolved_org_id) or {
        "org_id": resolved_org_id,
        "plan": "trial",
        "billing_status": "trialing",
        "trial_ends_at": None,
    }
    plan_slug = str(org.get("plan") or "trial").strip().lower()
    # Activation model: paid orgs carry plan='active' + tier (starter/growth/business),
    # while the pricing catalog is keyed by tier slug. Resolve limits by tier first so
    # paid tiers get their real query/RAG/seat limits instead of Starter fallbacks.
    tier_slug = str(org.get("tier") or "").strip().lower()
    limit_key = tier_slug if tier_slug in {"starter", "growth", "business"} else plan_slug
    limits, notes = _resolve_plan_limits(limit_key)
    is_trial = plan_slug == "trial"
    # Note: trial entitlement display (50 queries, no RAG, no invite) is rendered
    # on the frontend WorkspaceStatusCard so we don't alter seat/RAG *enforcement*
    # limits here. Only the cost-saved estimate is reframed for trial below.
    audit_usage = OperationalStore(settings.DB_PATH).query_usage_summary(
        since=_usage_window_start(org, is_trial=is_trial)
    )
    seat_count = len(list_org_members(resolved_org_id))
    rag_docs_uploaded, rag_notes = _count_documents(resolved_org_id)
    notes.extend(rag_notes)

    monthly_query_limit = max(int(limits.get("monthly_query_limit") or 0), 1)
    seat_limit = max(int(limits.get("seat_limit") or 0), 1)
    rag_doc_limit = max(int(limits.get("rag_doc_limit") or 0), 1)
    queries_this_month = int(audit_usage.get("queries_this_month") or 0)
    cache_hits_this_month = int(audit_usage.get("cache_hits_this_month") or 0)

    query_ratio = round(queries_this_month / monthly_query_limit, 4)
    seat_ratio = round(seat_count / seat_limit, 4)
    rag_ratio = round(rag_docs_uploaded / rag_doc_limit, 4)
    near_limit_dimensions = [
        name
        for name, ratio in (
            ("queries", query_ratio),
            ("seats", seat_ratio),
            ("rag_docs", rag_ratio),
        )
        if ratio >= 0.8
    ]

    return {
        "org_id": resolved_org_id,
        "plan": str(org.get("plan") or "trial"),
        "billing_status": org.get("billing_status"),
        "trial_ends_at": org.get("trial_ends_at"),
        "limits": limits,
        "usage": {
            "queries_this_month": queries_this_month,
            "seats_used": seat_count,
            "rag_docs_uploaded": rag_docs_uploaded,
            "cache_hits_this_month": cache_hits_this_month,
            # Trial: honest cache-only LLM savings (avoids the inflated analyst-hour
            # valuation that made the figure look arbitrary on the trial card).
            # Paid plans keep F6.3: cache LLM savings + analyst time (0.5h × $25/query).
            "estimated_cost_saved_usd": round(
                cache_hits_this_month * 0.04
                if is_trial
                else cache_hits_this_month * 0.03 + queries_this_month * 0.5 * 25,
                2,
            ),
        },
        "utilization": {
            "queries_ratio": query_ratio,
            "seats_ratio": seat_ratio,
            "rag_docs_ratio": rag_ratio,
        },
        "near_limit_dimensions": near_limit_dimensions,
        "upgrade_recommended": bool(near_limit_dimensions),
        "notes": notes,
    }
