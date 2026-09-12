"""Audit log writes, JSONL query log, retention loop, alert emission.

Used by query, orgs, billing routers (and _query_pipeline). Re-exported
from `main.py` for backward-compat (tests patch `main._append_query_log`,
`main._purge_audit_log_sync`).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from datetime import datetime
from typing import Any

from config import settings
from learning_store import (
    ensure_learning_tables,
    promote_feedback_example_postgres,
    promote_recent_positive_feedback,
)
from observability import utcnow_iso
from routers._deps import _connect_app_db, _ops_store
from schemas import QueryRequest, RequestIntentDecision

logger = logging.getLogger(__name__)

_ALERT_STATE: dict[str, int] = {"consecutive_schema_validation_failures": 0}


def _extract_observability_audit_fields(observability: Any) -> dict[str, Any]:
    """Pull token / cost / model-tier fields from an observability summary.

    Defensive: observability can be a Pydantic model, a dict, or None depending
    on whether `finalize_trace` has run. Anything missing is reduced to a safe
    default so audit_log writes never raise.
    """
    if observability is None:
        return {}
    if hasattr(observability, "model_dump"):
        try:
            data = observability.model_dump()  # type: ignore[union-attr]
        except Exception:
            data = {}
    elif isinstance(observability, dict):
        data = dict(observability)
    else:
        data = {}
    extracted = {
        "prompt_tokens": int(data.get("total_prompt_tokens") or data.get("prompt_tokens") or 0),
        "completion_tokens": int(data.get("total_completion_tokens") or data.get("completion_tokens") or 0),
        "estimated_cost_usd": float(data.get("estimated_cost_usd") or data.get("total_cost_usd") or 0.0),
    }
    model_used = str(data.get("primary_model") or data.get("model") or "").lower()
    if model_used:
        if "nano" in model_used:
            extracted["llm_tier"] = "intent"
        elif "mini" in model_used:
            extracted["llm_tier"] = "sql"
        else:
            extracted["llm_tier"] = "reasoning"
    return extracted


def _append_audit_log(
    *,
    query_id: str,
    access_context: dict[str, Any],
    session_id: str,
    question: str,
    sql: str,
    tables_used: list[str],
    row_count: int,
    duration_ms: int,
    status: str,
    error: str | None = None,
    decision_mode: str = "",
    llm_tier: str = "",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    estimated_cost_usd: float = 0.0,
    cache_layer: str = "",
    observability: Any = None,
    decision: Any = None,
    action: str = "",
    source: str = "",
    template_id: str | None = None,
    evidence_token: str = "",
) -> None:
    """Insert an audit row. Optional `observability` / `decision` arguments
    let call sites pass already-built objects so the function self-extracts
    LLM tier, token counts, cost, and decision mode.
    """
    obs_fields = _extract_observability_audit_fields(observability)
    if not llm_tier:
        llm_tier = obs_fields.get("llm_tier", "")
    if not prompt_tokens:
        prompt_tokens = obs_fields.get("prompt_tokens", 0)
    if not completion_tokens:
        completion_tokens = obs_fields.get("completion_tokens", 0)
    if not estimated_cost_usd:
        estimated_cost_usd = obs_fields.get("estimated_cost_usd", 0.0)
    if not decision_mode and decision is not None:
        if hasattr(decision, "mode"):
            decision_mode = str(getattr(decision, "mode", "") or "")
        elif isinstance(decision, dict):
            decision_mode = str(decision.get("mode", "") or "")

    _ops_store().append_audit_log(
        {
            "tenant_id": str(access_context.get("org_id") or "default"),
            "query_id": query_id,
            "user_id": str(access_context.get("user_id") or "anonymous"),
            "user_role": str(access_context.get("role") or ""),
            "session_id": session_id,
            "question": question,
            "sql": sql,
            "tables_used": tables_used,
            "row_count": int(row_count),
            "duration_ms": int(duration_ms),
            "connector": settings.DATA_CONNECTOR,
            "status": status,
            "error": error,
            "decision_mode": str(decision_mode or ""),
            "llm_tier": str(llm_tier or ""),
            "prompt_tokens": int(prompt_tokens or 0),
            "completion_tokens": int(completion_tokens or 0),
            "estimated_cost_usd": float(estimated_cost_usd or 0.0),
            "cache_layer": str(cache_layer or ""),
            "action": str(action or ""),
            "source": str(source or ""),
            "template_id": template_id,
            "evidence_token": str(evidence_token or ""),
            "created_at": utcnow_iso(),
        }
    )


def _promote_recent_feedback_sync() -> int:
    if str(settings.LEARNING_STORE or "").strip().lower() == "postgres":
        rows = _ops_store().recent_positive_feedback(limit=500)
        promoted = 0
        for row in rows:
            promote_feedback_example_postgres(
                tenant_id=str(row.get("tenant_id") or "default"),
                query_id=str(row["query_id"]),
                question=str(row["question"]),
                sql=str(row["sql"]),
                tables_used="[]",
                user_id=str(row["user_id"] or "anonymous"),
            )
            promoted += 1
        return promoted

    conn = _connect_app_db()
    try:
        ensure_learning_tables(conn)
        promoted = promote_recent_positive_feedback(conn)
        conn.commit()
        return promoted
    finally:
        conn.close()


async def _feedback_promotion_loop() -> None:
    while True:
        try:
            if settings.ENABLE_FEWSHOT_RETRIEVAL:
                promoted = await asyncio.to_thread(_promote_recent_feedback_sync)
                if promoted:
                    logger.info("Promoted %s positive feedback examples into few-shot store", promoted)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Failed to promote positive feedback examples")
        await asyncio.sleep(24 * 60 * 60)


def _purge_audit_log_sync() -> int:
    """Delete audit_log rows older than `AUDIT_RETENTION_DAYS`. Returns row count."""
    days = max(int(settings.AUDIT_RETENTION_DAYS or 0), 0)
    return _ops_store().purge_audit_log(days)


async def _audit_retention_loop() -> None:
    while True:
        try:
            removed = await asyncio.to_thread(_purge_audit_log_sync)
            if removed:
                logger.info("Purged %s audit_log rows older than %s days", removed, settings.AUDIT_RETENTION_DAYS)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Audit log retention purge failed")
        await asyncio.sleep(max(int(settings.AUDIT_RETENTION_INTERVAL_SECONDS or 1), 60))


def _count_planner_llm_calls(observability: dict | None) -> int:
    if not isinstance(observability, dict):
        return 0
    total = 0
    for stage in observability.get("stage_metrics", []) or []:
        if not isinstance(stage, dict):
            continue
        if str(stage.get("stage", "")).strip() == "llm_planner":
            total += int(stage.get("llm_calls", 0) or 0)
    return total


def _emit_runtime_alerts(correction_attempts: int, correction_reasons: list[str] | None) -> None:
    reasons = [str(item).strip().lower() for item in (correction_reasons or []) if str(item).strip()]
    has_schema_failure = "schema_mismatch" in reasons

    if has_schema_failure:
        _ALERT_STATE["consecutive_schema_validation_failures"] += 1
    else:
        _ALERT_STATE["consecutive_schema_validation_failures"] = 0

    if correction_attempts > 1:
        logger.warning(
            "High correction attempts detected: correction_attempts=%s reasons=%s",
            correction_attempts,
            reasons,
        )

    if _ALERT_STATE["consecutive_schema_validation_failures"] >= 3:
        logger.warning(
            "Consecutive schema validation failures detected: count=%s",
            _ALERT_STATE["consecutive_schema_validation_failures"],
        )


def _append_query_log(
    req: QueryRequest,
    tables_used: list[str],
    latency: int,
    cached: bool,
    query_id: str,
    sql: str = "",
    query_mode: str | None = None,
    planner_profile: str | None = None,
    plan_violations: list[str] | None = None,
    correction_attempts: int = 0,
    correction_reasons: list[str] | None = None,
    sql_generation_attempts: int = 0,
    observability: dict | None = None,
    request_intent: RequestIntentDecision | dict | None = None,
    postprocess_quality: dict[str, Any] | None = None,
) -> None:
    reasons = [str(item).strip().lower() for item in (correction_reasons or []) if str(item).strip()]
    planner_llm_calls = _count_planner_llm_calls(observability)
    sql_retry_count = max(int(correction_attempts), 0)
    schema_validation_failures = sum(1 for reason in reasons if reason == "schema_mismatch")
    sql_timeout = sum(1 for reason in reasons if reason == "sql_timeout")

    # org_id is what makes this line attributable. /api/suggestions mines this
    # log for "questions people here ask"; without a tenant on every line it
    # served one workspace's real questions to another.
    from request_context import get_current_org_id

    log_entry = {
        "ts": datetime.now().isoformat(),
        "query_id": query_id,
        "org_id": get_current_org_id() or "",
        "question": req.question,
        "session_hash": hashlib.sha256(req.session_id.encode("utf-8")).hexdigest(),
        "question_hash": hashlib.sha256(req.question.strip().lower().encode("utf-8")).hexdigest(),
        "tables_used": tables_used,
        "sql": sql,
        "latency_ms": latency,
        "cached": cached,
        "query_mode": query_mode,
        "planner_profile": planner_profile,
        "plan_violations": plan_violations or [],
        "correction_attempts": correction_attempts,
        "correction_reasons": correction_reasons or [],
        "sql_generation_attempts": sql_generation_attempts,
        "planner_llm_calls": planner_llm_calls,
        "sql_retry_count": sql_retry_count,
        "schema_validation_failures": schema_validation_failures,
        "sql_timeout": sql_timeout,
        "request_intent": request_intent.model_dump() if hasattr(request_intent, "model_dump") else request_intent,
        "observability": observability,
        "postprocess_quality": postprocess_quality or {},
    }
    with open(settings.LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(log_entry, ensure_ascii=False) + "\n")


def _read_recent_logs(limit: int) -> list[dict]:
    if limit <= 0 or not os.path.exists(settings.LOG_FILE):
        return []
    try:
        with open(settings.LOG_FILE, "r", encoding="utf-8") as f:
            lines = [line for line in f.readlines() if line.strip()]
    except Exception:
        return []

    items: list[dict] = []
    for line in reversed(lines):
        try:
            parsed = json.loads(line)
            if isinstance(parsed, dict):
                items.append(parsed)
            if len(items) >= limit:
                break
        except Exception:
            continue
    return items


def _find_query_log_entry(query_id: str) -> dict[str, Any]:
    """Look up a prior query by id.

    P2/D3 fast path: read straight from `audit_log` (has `idx_audit_query_id`
    UNIQUE-ish index from D1), avoiding the O(n) JSONL scan that previously
    re-read the entire trace file. Falls back to the JSONL scan only if the
    audit row is missing — e.g. when feedback arrives for a query that was
    direct-routed (greeting/out_of_scope) before audit_log was added.
    """
    qid = str(query_id or "").strip()
    if not qid:
        return {}
    row = _ops_store().find_audit_log(qid)

    if row:
        # `session_hash` field is what callers expect (legacy JSONL shape);
        # session_id from audit_log is the canonical session identifier.
        return {
            "query_id": row["query_id"],
            "session_id": row["session_id"],
            "session_hash": row["session_id"],
            "question": row["question"],
            "sql": row["sql"],
            "tables_used": row["tables_used"],
            "row_count": row["row_count"],
            "latency_ms": row["duration_ms"],
            "duration_ms": row["duration_ms"],
            "connector": row["connector"],
            "status": row["status"],
            "error": row["error"],
            "decision_mode": row["decision_mode"],
            "llm_tier": row["llm_tier"],
            "prompt_tokens": row["prompt_tokens"],
            "completion_tokens": row["completion_tokens"],
            "estimated_cost_usd": row["estimated_cost_usd"],
            "cache_layer": row["cache_layer"],
            "created_at": row["created_at"],
        }

    # Fallback: legacy JSONL scan (covers entries written before audit_log existed).
    for item in _read_recent_logs(500):
        if str(item.get("query_id", "")).strip() == qid:
            return item
    return {}
