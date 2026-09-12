"""Operator endpoints: ops summary, query logs, evals, suggestion catalog."""

from __future__ import annotations

import json
import logging
import os
import re
from collections import defaultdict
from statistics import mean
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from config import settings
from data_connector import build_data_connector
from operational_store import operations_store_type
from request_intent import classify_request_intent, default_suggested_questions
from routers._audit import _read_recent_logs
from routers._deps import (
    _ops_store,
    _require_authenticated_access,
    _require_superadmin,
    _verify_internal_secret,
)
from routers._public import _map_runtime_error
from schemas import LogsResponse, LogsSummary, QueryLogEntry

router = APIRouter()
logger = logging.getLogger(__name__)


MEANINGFUL_SUGGESTION_PATTERN = re.compile(
    r"\b(top|doanh\s*thu|lợi\s*nhuận|chi\s*phí|biên\s*lợi\s*nhuận|dự\s*án|hợp\s*đồng|khách\s*hàng|billing|tiến\s*độ|công\s*nợ|so\s*sánh|xu\s*hướng|rủi\s*ro|phân\s*rã|theo\s*tháng|theo\s*quý|theo\s*năm)\b",
    flags=re.IGNORECASE,
)
NOISY_SUGGESTION_PATTERN = re.compile(
    r"^(ok|oke|yes|no|uh|um|hi|hello|xin\s*chào|chào|test|123+|\.{2,}|[-_ ]+)$",
    flags=re.IGNORECASE,
)


def _normalize_suggestion_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip())


def _is_meaningful_query_suggestion(text: str) -> bool:
    normalized = _normalize_suggestion_text(text)
    if not normalized:
        return False
    lowered = normalized.lower()
    if len(normalized) < 12 or len(normalized) > 140:
        return False
    if NOISY_SUGGESTION_PATTERN.fullmatch(lowered):
        return False
    if lowered.endswith((":", "-", "/", ",")):
        return False
    if len(lowered.split()) < 3 and not re.search(r"top\s*\d+", lowered):
        return False
    if classify_request_intent(normalized).request_intent != "analytics_query":
        return False
    return bool(MEANINGFUL_SUGGESTION_PATTERN.search(lowered))


def _sanitize_query_suggestions(candidates: list[str], fallback: list[str] | None = None) -> list[str]:
    fallback_items = fallback or default_suggested_questions()[:3]
    out: list[str] = []
    seen: set[str] = set()

    for raw in candidates:
        normalized = _normalize_suggestion_text(raw)
        key = normalized.lower()
        if not _is_meaningful_query_suggestion(normalized):
            continue
        if key in seen:
            continue
        seen.add(key)
        out.append(normalized)
        if len(out) == 3:
            return out

    for raw in fallback_items:
        normalized = _normalize_suggestion_text(raw)
        key = normalized.lower()
        if not normalized or key in seen:
            continue
        seen.add(key)
        out.append(normalized)
        if len(out) == 3:
            break

    return out[:3]


def _get_cost_summary_sync() -> dict[str, Any]:
    """D2: PM dashboard cost rollup, sourced from audit_log (D1 schema)."""
    return _ops_store().cost_summary()


def _get_feedback_summary_sync() -> dict[str, int | float]:
    return _ops_store().feedback_summary()


def _build_logs_summary(items: list[dict]) -> LogsSummary:
    if not items:
        merged = {**_get_feedback_summary_sync(), **_get_cost_summary_sync()}
        return LogsSummary(**merged)

    latencies = [int(item.get("latency_ms", 0) or 0) for item in items]
    sorted_latencies = sorted(latencies)

    def percentile(values: list[int], pct: float) -> float:
        if not values:
            return 0.0
        idx = min(len(values) - 1, max(0, round((len(values) - 1) * pct)))
        return float(values[idx])

    cached_hits = sum(1 for item in items if item.get("cached"))
    llm_queries = sum(1 for item in items if int(item.get("planner_llm_calls", 0) or 0) > 0)
    failure_counts: dict[str, int] = defaultdict(int)
    for item in items:
        for reason in item.get("correction_reasons", []) or []:
            if str(reason).strip():
                failure_counts[str(reason).strip()] += 1
        if int(item.get("schema_validation_failures", 0) or 0) > 0:
            failure_counts["schema_validation_failures"] += int(item.get("schema_validation_failures", 0) or 0)
        if int(item.get("sql_timeout", 0) or 0) > 0:
            failure_counts["sql_timeout"] += int(item.get("sql_timeout", 0) or 0)
    top_failure_patterns = [
        {"pattern": key, "count": count}
        for key, count in sorted(failure_counts.items(), key=lambda item: item[1], reverse=True)[:5]
    ]

    tokens: list[int] = []
    costs: list[float] = []
    for item in items:
        obs = item.get("observability") or {}
        tokens.append(int(obs.get("total_tokens", 0) or 0))
        costs.append(float(obs.get("estimated_cost_usd", 0.0) or 0.0))

    feedback_summary = _get_feedback_summary_sync()
    cost_summary = _get_cost_summary_sync()

    return LogsSummary(
        total_queries=len(items),
        avg_latency_ms=round(mean(latencies), 2),
        p50_latency_ms=round(percentile(sorted_latencies, 0.50), 2),
        p95_latency_ms=round(percentile(sorted_latencies, 0.95), 2),
        avg_tokens=round(mean(tokens), 2),
        avg_cost_usd=round(mean(costs), 8),
        cache_hit_ratio=round(cached_hits / max(len(items), 1), 4),
        llm_query_ratio=round(llm_queries / max(len(items), 1), 4),
        top_failure_patterns=top_failure_patterns,
        **feedback_summary,
        **cost_summary,
    )


@router.get("/api/internal/ops/summary")
async def ops_summary(request: Request):
    _verify_internal_secret(request)
    raw_items = _read_recent_logs(200)
    summary = _build_logs_summary(raw_items)
    import main as _main  # tests patch main.DB_PATH; resolve at call time
    connector = build_data_connector(_main.DB_PATH)
    connector_ok = await connector.test_connection()
    return {
        "summary": summary.model_dump(),
        "data_connector": settings.DATA_CONNECTOR,
        "connector_ok": connector_ok,
        "conversation_store": settings.CONVERSATION_STORE,
        "operations_store": operations_store_type(),
        "redis_configured": bool(str(settings.REDIS_URL or "").strip()),
    }


@router.get("/api/suggestions")
async def suggestions(request: Request):
    """Questions this workspace asks most, as chat suggestions.

    Two things guard the answer. The endpoint is authenticated — it used to be
    open, so anyone could read it. And the query log is filtered to the caller's
    own org: the log is one shared file across tenants, so mining it without a
    tenant filter handed one workspace's real questions to another. Lines
    written before org_id was stamped carry no tenant and are never served.
    """
    await _require_authenticated_access(request)
    from request_context import get_current_org_id

    current_org = str(get_current_org_id() or "").strip()
    if current_org and os.path.exists(settings.LOG_FILE):
        try:
            with open(settings.LOG_FILE, "r", encoding="utf-8") as f:
                lines = f.readlines()
                freq: dict[str, int] = {}
                for line in lines:
                    try:
                        entry = json.loads(line)
                        if str(entry.get("org_id") or "").strip() != current_org:
                            continue
                        q = entry.get("question", "")
                        if q:
                            freq[q] = freq.get(q, 0) + 1
                    except Exception:
                        pass
                sorted_qs = sorted(freq.items(), key=lambda x: x[1], reverse=True)
                if sorted_qs:
                    learned = [k for k, v in sorted_qs]
                    return {"suggestions": _sanitize_query_suggestions(learned)}
        except Exception:
            pass

    return {"suggestions": _sanitize_query_suggestions([])}


@router.get("/api/internal/logs", response_model=LogsResponse)
async def get_logs(request: Request, limit: int = 30):
    _verify_internal_secret(request)
    safe_limit = max(1, min(200, int(limit)))
    raw_items = _read_recent_logs(safe_limit)
    items: list[QueryLogEntry] = []

    for item in raw_items:
        try:
            items.append(QueryLogEntry(**item))
        except Exception:
            continue

    summary = _build_logs_summary([entry.model_dump() for entry in items])
    # Tests patch `main.get_latest_eval_result`; resolve at call time so the patch wins.
    import main as _main
    latest_eval = _main.get_latest_eval_result()

    return LogsResponse(
        items=items,
        summary=summary,
        latest_eval=latest_eval,
    )


@router.post("/api/internal/evals/run")
async def run_evals_endpoint(request: Request):
    _verify_internal_secret(request)
    import main as _main  # tests patch main.run_all_evals + main.DB_PATH
    try:
        return await _main.run_all_evals(_main.DB_PATH)
    except RuntimeError as e:
        status_code, detail = _map_runtime_error(str(e))
        raise HTTPException(status_code=status_code, detail=detail)
    except Exception:
        logger.exception("Failed to run eval suites")
        raise HTTPException(status_code=500, detail="Could not run eval suites")


# ─── Superadmin endpoints ─────────────────────────────────────────────────────

@router.get("/api/ops/cohort")
async def get_cohort(request: Request):
    """Pilot cohort monitor: returns all orgs with activation/data/query stats."""
    await _require_superadmin(request)
    import asyncio
    from org_store import list_all_orgs_summary
    rows = await asyncio.to_thread(list_all_orgs_summary)
    total = len(rows)
    activated = sum(1 for r in rows if r.get("is_activated"))
    with_data = sum(1 for r in rows if r.get("has_data"))
    total_queries = sum(int(r.get("query_count") or 0) for r in rows)
    return {
        "summary": {
            "total_orgs": total,
            "activated": activated,
            "with_data": with_data,
            "total_queries": total_queries,
        },
        "orgs": rows,
    }


@router.get("/api/ops/keys")
async def list_keys(request: Request):
    """List all issued activation keys (superadmin only)."""
    await _require_superadmin(request)
    import asyncio
    from activation import list_all_keys
    keys = await asyncio.to_thread(list_all_keys)
    return {"keys": keys, "total": len(keys)}


@router.post("/api/ops/keys")
async def issue_key(request: Request):
    """Issue a new activation key (superadmin only)."""
    await _require_superadmin(request)
    body = await request.json()
    tier = str(body.get("tier") or "").strip().lower()
    email = str(body.get("email") or "").strip().lower() or None
    notes = str(body.get("notes") or "").strip() or None
    issuer_email = str((await _require_superadmin(request)).get("email") or "ops")

    valid_tiers = {"starter", "growth", "business"}
    if tier not in valid_tiers:
        raise HTTPException(status_code=422, detail=f"tier must be one of {sorted(valid_tiers)}")

    import asyncio
    from activation import generate_key, persist_key, TIER_SEAT_LIMITS
    from observability import utcnow_iso

    key = generate_key(tier)  # type: ignore[arg-type]
    await asyncio.to_thread(
        persist_key,
        key=key,
        tier=tier,
        seat_limit=TIER_SEAT_LIMITS[tier],
        issued_to_email=email,
        issued_by=issuer_email,
        issued_at=utcnow_iso(),
        notes=notes,
    )
    return {
        "key": key,
        "tier": tier,
        "seat_limit": TIER_SEAT_LIMITS[tier],
        "issued_to_email": email,
        "notes": notes,
    }
