from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
import asyncio
import time
import json
import os
import hashlib
import logging
import uuid
import inspect
from datetime import datetime
from statistics import mean
from typing import Any
from collections import deque, defaultdict

from config import settings
from schemas import (
    ChatSessionDetail,
    ChatSessionListResponse,
    ChatSessionRenameRequest,
    ChatSessionSummary,
    ChatSessionUpsertRequest,
    FeedbackRequest,
    FeedbackResponse,
    LogsResponse,
    LogsSummary,
    QueryLogEntry,
    QueryRequest,
    QueryResponse,
    TaskRequest,
    InsightResponse,
    ChartConfig,
    RequestIntentDecision,
    ObservabilitySummary,
)
import sqlite3
from mock_data import init_db
from mdm import mdm_resolver
from data_connector import build_data_connector
from learning_store import ensure_learning_tables, promote_feedback_example, promote_recent_positive_feedback
from sql_engine import run_pipeline
from semantic import field_labels
from request_intent import build_direct_response, classify_request_intent
from units import build_unit_metadata
from conversation_store import build_conversation_state_store
from insight import (
    _fallback_chart_configs,
    build_deterministic_insight_payload,
    generate_chart_configs,
    generate_insight_payload,
)
from evals import get_latest_eval_result, run_all_evals
from observability import (
    abort_trace,
    activate_trace,
    begin_trace,
    finalize_trace,
    get_trace_summary,
    record_stage_latency,
    reset_trace,
)

logger = logging.getLogger(__name__)

app = FastAPI(title="PTSC Chat-to-Data API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DB_PATH = settings.DB_PATH
session_context_store = build_conversation_state_store(
    store_type=settings.CONVERSATION_STORE,
    redis_url=settings.REDIS_URL,
    session_ttl_seconds=settings.SESSION_TTL_SECONDS,
    clarify_confidence_threshold=settings.AMBIGUITY_CLARIFY_CONFIDENCE_THRESHOLD,
    clarify_confidence_gap_threshold=settings.AMBIGUITY_CONFIDENCE_GAP_THRESHOLD,
)

_RATE_LIMIT_EVENTS: dict[str, deque[float]] = defaultdict(deque)
_ALERT_STATE: dict[str, int] = {"consecutive_schema_validation_failures": 0}
FINANCE_ROLES = {"Finance Viewer", "Finance Analyst", "Admin"}
_BACKGROUND_TASKS: list[asyncio.Task] = []


def _new_query_id() -> str:
    return uuid.uuid4().hex


def _connect_app_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_pilot_tables() -> None:
    conn = _connect_app_db()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                query_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                question TEXT NOT NULL DEFAULT '',
                sql TEXT NOT NULL DEFAULT '',
                rating TEXT NOT NULL CHECK (rating IN ('up', 'down')),
                reason TEXT,
                user_id TEXT NOT NULL DEFAULT 'anonymous',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_query_id ON feedback(query_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_created_at ON feedback(created_at)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS pilot_user_policy (
                user_id TEXT NOT NULL,
                role TEXT NOT NULL,
                scope_type TEXT NOT NULL CHECK (scope_type IN ('business_unit', 'customer', 'project')),
                scope_value TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (user_id, scope_type, scope_value)
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_policy_user ON pilot_user_policy(user_id)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                query_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                user_role TEXT NOT NULL,
                session_id TEXT NOT NULL,
                question TEXT NOT NULL DEFAULT '',
                sql TEXT NOT NULL DEFAULT '',
                tables_used TEXT NOT NULL DEFAULT '[]',
                row_count INTEGER NOT NULL DEFAULT 0,
                duration_ms INTEGER NOT NULL DEFAULT 0,
                connector TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL,
                error TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_query_id ON audit_log(query_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_user_created ON audit_log(user_id, created_at)")
        ensure_learning_tables(conn)
        conn.commit()
    finally:
        conn.close()


def _ensure_feedback_tables() -> None:
    _ensure_pilot_tables()


def _get_pilot_user(request: Request) -> dict[str, str]:
    raw_user = request.headers.get(settings.AUTH_USER_HEADER)
    if settings.AUTH_ENABLED and not str(raw_user or "").strip():
        raise HTTPException(status_code=401, detail="Missing pilot user header")
    user_id = str(raw_user or settings.DEFAULT_USER_ID).strip()
    role = str(request.headers.get(settings.AUTH_ROLE_HEADER) or settings.DEFAULT_USER_ROLE).strip()
    if role not in FINANCE_ROLES:
        raise HTTPException(status_code=403, detail="Invalid pilot role")
    return {"user_id": user_id or "anonymous", "role": role}


def _get_user_policy_sync(user_id: str, role: str) -> dict[str, list[str]]:
    if role == "Admin" or not settings.RBAC_ENABLED:
        return {}
    conn = _connect_app_db()
    try:
        cur = conn.execute(
            "SELECT scope_type, scope_value FROM pilot_user_policy WHERE user_id = ?",
            (user_id,),
        )
        policy: dict[str, list[str]] = {}
        for row in cur.fetchall():
            policy.setdefault(str(row["scope_type"]), []).append(str(row["scope_value"]))
        return policy
    finally:
        conn.close()


async def _build_access_context(request: Request) -> dict[str, Any]:
    user = _get_pilot_user(request)
    policy = await asyncio.to_thread(_get_user_policy_sync, user["user_id"], user["role"])
    return {
        "user_id": user["user_id"],
        "role": user["role"],
        "rbac_enabled": bool(settings.RBAC_ENABLED and user["role"] != "Admin"),
        "policy": policy,
    }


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
) -> None:
    conn = _connect_app_db()
    try:
        conn.execute(
            """
            INSERT INTO audit_log (
                query_id, user_id, user_role, session_id, question, sql, tables_used,
                row_count, duration_ms, connector, status, error, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                query_id,
                str(access_context.get("user_id") or "anonymous"),
                str(access_context.get("role") or ""),
                session_id,
                question,
                sql,
                json.dumps(tables_used, ensure_ascii=False),
                int(row_count),
                int(duration_ms),
                settings.DATA_CONNECTOR,
                status,
                error,
                datetime.utcnow().isoformat() + "Z",
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _promote_recent_feedback_sync() -> int:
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


def _rate_limit_key(req: QueryRequest, client_host: str | None) -> str:
    session = str(req.session_id or "").strip()
    if session:
        return f"session:{session}"
    return f"ip:{str(client_host or 'unknown').strip()}"


def _check_rate_limit(req: QueryRequest, client_host: str | None) -> None:
    if not settings.RATE_LIMIT_ENABLED:
        return

    now = time.time()
    window = float(settings.RATE_LIMIT_WINDOW_SECONDS)
    max_requests = int(settings.RATE_LIMIT_MAX_REQUESTS)
    key = _rate_limit_key(req, client_host)
    bucket = _RATE_LIMIT_EVENTS[key]

    while bucket and (now - bucket[0]) > window:
        bucket.popleft()

    if len(bucket) >= max_requests:
        raise HTTPException(
            status_code=429,
            detail=(
                f"Rate limit exceeded for {key}. "
                f"Try again in ~{int(window)} seconds."
            ),
        )

    bucket.append(now)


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


def _build_debug_metadata(followup_context: dict[str, Any] | None, sql: str) -> dict[str, Any]:
    resolved = (followup_context or {}).get("resolved_reference") or {}
    ambiguity = (followup_context or {}).get("ambiguity") or None
    focus_dimension = str((followup_context or {}).get("focus_dimension", "")).strip()
    focus_values = (followup_context or {}).get("focus_values") or []
    preview_values = (followup_context or {}).get("preview_focus_values") or focus_values[:8]
    source_scope_payload = resolved.get("source_scope") if isinstance(resolved, dict) else {}
    anchor_scope_payload = resolved.get("anchor_scope") if isinstance(resolved, dict) else {}

    def _scope_snapshot(payload: dict[str, Any] | None) -> dict[str, Any]:
        scope = payload if isinstance(payload, dict) else {}
        scope_ids = scope.get("scope_ids") or []
        scope_values = scope.get("scope_values") or []
        preview = scope.get("preview") or []
        if not isinstance(preview, list):
            preview = []
        if not preview:
            base_preview = scope_ids if isinstance(scope_ids, list) and scope_ids else scope_values
            preview = [str(v) for v in base_preview[:8]] if isinstance(base_preview, list) else []

        count = len(scope_ids) if isinstance(scope_ids, list) and scope_ids else (len(scope_values) if isinstance(scope_values, list) else 0)
        return {
            "entity_type": str(scope.get("entity_type", "")).strip() or None,
            "entity_set_id": str(scope.get("entity_set_id", "")).strip() or None,
            "key_field": str(scope.get("key_field", "")).strip() or None,
            "value_field": str(scope.get("value_field", "")).strip() or None,
            "count": int(count),
            "preview": [str(v) for v in preview[:8]],
        }

    answer_scope = {
        "source_entity_type": str(resolved.get("source_entity_type", "")).strip() or None,
        "source_entity_set_id": str(resolved.get("source_entity_set_id", "")).strip() or None,
        "source_key_field": str(resolved.get("source_key_field", "")).strip() or (focus_dimension or None),
        "source_values_count": len(focus_values) if isinstance(focus_values, list) else 0,
        "source_values_preview": [str(v) for v in preview_values[:8]] if isinstance(preview_values, list) else [],
        "target_entity_type": str(resolved.get("target_entity_type", "")).strip() or None,
        "operation": str(resolved.get("operation", "")).strip() or None,
    }

    lineage = {
        "source_turn_id": str(resolved.get("source_turn_id", "")).strip() or None,
        "relationship_path": resolved.get("relationship_path") or [],
        "must_preserve_source_columns": resolved.get("must_preserve_source_columns") or [],
    }

    filter_field = answer_scope.get("source_key_field")
    sql_lower = (sql or "").lower()
    filter_applied = {
        "applied": bool(filter_field and filter_field.lower() in sql_lower),
        "filter_field": filter_field,
        "value_count": answer_scope.get("source_values_count", 0),
        "sql_contains_filter_field": bool(filter_field and filter_field.lower() in sql_lower),
    }

    source_scope = _scope_snapshot(source_scope_payload if source_scope_payload else (followup_context or {}).get("current_focus"))
    anchor_scope = _scope_snapshot(anchor_scope_payload if anchor_scope_payload else (followup_context or {}).get("root_anchor"))

    filters_applied: list[dict[str, Any]] = []
    for scope_role, scope in (("source_scope", source_scope), ("anchor_scope", anchor_scope)):
        field = str(scope.get("key_field", "") or "").strip()
        count = int(scope.get("count", 0) or 0)
        if not field and count <= 0:
            continue
        contains_field = bool(field and field.lower() in sql_lower)
        filters_applied.append(
            {
                "scope_role": scope_role,
                "filter_field": field or None,
                "value_count": count,
                "sql_contains_filter_field": contains_field,
                "applied": contains_field,
            }
        )

    return {
        "answer_scope": answer_scope,
        "source_scope": source_scope,
        "anchor_scope": anchor_scope,
        "lineage": lineage,
        "filter_applied": filter_applied,
        "filters_applied": filters_applied,
        "ambiguity": ambiguity,
    }


def _clarification_prompt_from_ambiguity(ambiguity: dict[str, Any]) -> str:
    candidates = ambiguity.get("candidates") or []
    labels = []
    for item in candidates[:3]:
        entity_type = str(item.get("entity_type", "")).strip()
        if entity_type:
            labels.append(entity_type)
    if labels:
        joined = ", ".join(labels)
        return f"Cụm tham chiếu chưa đủ rõ. Bạn muốn nói tới nhóm nào: {joined}?"
    return "Cụm tham chiếu chưa đủ rõ. Bạn có thể nói rõ bạn muốn theo nhóm dự án, khách hàng hay hợp đồng không?"

def _clarification_detail_from_ambiguity(ambiguity: dict[str, Any]) -> dict[str, Any]:
    options: list[dict[str, Any]] = []
    for idx, item in enumerate((ambiguity.get("candidates") or [])[:3]):
        entity_type = str(item.get("entity_type", "")).strip()
        label = entity_type or str(item.get("label", "")).strip() or f"option_{idx + 1}"
        options.append(
            {
                "id": str(item.get("entity_set_id") or entity_type or idx + 1),
                "label": label,
                "entity_type": entity_type or None,
                "confidence": float(item.get("confidence", 0.0) or 0.0),
            }
        )
    return {"detail": _clarification_prompt_from_ambiguity(ambiguity), "options": options}


def _map_runtime_error(detail: str) -> tuple[int, str]:
    lowered = detail.lower()
    if "timeout" in lowered or "timed out" in lowered:
        return 504, "Yêu cầu xử lý dữ liệu đã hết thời gian chờ. Vui lòng thử lại."
    if "insufficient_quota" in lowered or "exceeded your current quota" in lowered:
        return 429, "OpenAI quota exceeded. Please update billing/quota for OPENAI_API_KEY."
    if "invalid_api_key" in lowered or "incorrect api key" in lowered:
        return 401, "Invalid OPENAI_API_KEY. Please verify your API key."
    if "rate limit" in lowered:
        return 429, "OpenAI rate limit reached. Please retry shortly."
    return 502, "LLM service is unavailable. Please retry after checking API key/quota."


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
) -> None:
    reasons = [str(item).strip().lower() for item in (correction_reasons or []) if str(item).strip()]
    planner_llm_calls = _count_planner_llm_calls(observability)
    sql_retry_count = max(int(correction_attempts), 0)
    schema_validation_failures = sum(1 for reason in reasons if reason == "schema_mismatch")
    sql_timeout = sum(1 for reason in reasons if reason == "sql_timeout")

    log_entry = {
        "ts": datetime.now().isoformat(),
        "query_id": query_id,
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
    }
    with open(settings.LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(log_entry, ensure_ascii=False) + "\n")


async def _resolve_postprocess_results(
    *,
    question: str,
    sql: str,
    rows: list[dict[str, Any]],
    columns: list[str],
    tables_used: list[str],
) -> tuple[InsightResponse, list[ChartConfig]]:
    labels_map = field_labels(columns)
    fallback_charts = _fallback_chart_configs(question, rows, columns, labels_map)
    fallback_insight = build_deterministic_insight_payload(question, rows, columns, tables_used)
    timeout = max(float(settings.STREAM_POSTPROCESS_TIMEOUT_SECONDS), 1.0)

    async def _resolve_insight() -> InsightResponse:
        started = time.perf_counter()
        try:
            generated = await asyncio.wait_for(
                generate_insight_payload(question, sql, rows, tables_used),
                timeout=timeout,
            )
            if isinstance(generated, InsightResponse):
                return generated
            if isinstance(generated, dict):
                return InsightResponse(**generated)
            return fallback_insight
        except Exception:
            logger.exception("Insight postprocess failed; falling back to deterministic insight")
            return fallback_insight
        finally:
            record_stage_latency("insight", int((time.perf_counter() - started) * 1000))

    async def _resolve_charts() -> list[ChartConfig]:
        started = time.perf_counter()
        try:
            generated = await asyncio.wait_for(
                generate_chart_configs(question, sql, rows, columns, tables_used),
                timeout=timeout,
            )
            charts: list[ChartConfig] = []
            for item in generated or []:
                if isinstance(item, ChartConfig):
                    charts.append(item)
                elif isinstance(item, dict):
                    charts.append(ChartConfig(**item))
            return charts or fallback_charts
        except Exception:
            logger.exception("Chart postprocess failed; falling back to deterministic charts")
            return fallback_charts
        finally:
            record_stage_latency("charts", int((time.perf_counter() - started) * 1000))

    insight, charts = await asyncio.gather(_resolve_insight(), _resolve_charts())
    return insight, charts


def _sse_envelope(event: str, data: dict) -> str:
    payload = {"event": event, "data": data}
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _build_direct_query_response(
    req: QueryRequest,
    decision: RequestIntentDecision,
    message: str,
    latency_ms: int,
    query_id: str,
    access_context: dict[str, Any] | None = None,
) -> QueryResponse:
    insight = InsightResponse(
        summary=message,
        trends=[],
        anomalies=[],
        causes=[],
        actions=[],
        confidence=decision.confidence,
        data_sources=[],
    )
    return QueryResponse(
        query_id=query_id,
        question=req.question,
        sql="",
        columns=[],
        column_labels={},
        rows=[],
        charts=[],
        chart_config=None,
        entity_resolutions=[],
        cached=False,
        latency_ms=latency_ms,
        insight=insight,
        query_mode=decision.request_intent,
        planner=None,
        observability=None,
        debug_metadata=None,
        request_intent=decision,
        direct_response=message,
        unit_metadata={},
        user_id=str((access_context or {}).get("user_id") or ""),
        user_role=str((access_context or {}).get("role") or ""),
        decision={
            "mode": "auto",
            "confidence": decision.confidence,
            "explanation": decision.reason,
            "options": decision.suggested_questions[:3],
        },
    )


async def _run_pipeline_with_access(
    question: str,
    db_path: str,
    followup_context: dict[str, Any] | None,
    access_context: dict[str, Any],
) -> dict[str, Any]:
    signature = inspect.signature(run_pipeline)
    if "access_context" in signature.parameters:
        return await run_pipeline(
            question,
            db_path,
            conversation_context=followup_context,
            access_context=access_context,
        )
    return await run_pipeline(question, db_path, conversation_context=followup_context)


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


def _build_logs_summary(items: list[dict]) -> LogsSummary:
    if not items:
        return LogsSummary(**_get_feedback_summary_sync())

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
    )


def _get_feedback_summary_sync() -> dict[str, int | float]:
    try:
        conn = _connect_app_db()
    except Exception:
        return {
            "feedback_total": 0,
            "feedback_positive": 0,
            "feedback_negative": 0,
            "feedback_positive_rate": 0.0,
        }

    try:
        cur = conn.execute(
            """
            SELECT
                COUNT(1) AS total,
                SUM(CASE WHEN rating = 'up' THEN 1 ELSE 0 END) AS positive,
                SUM(CASE WHEN rating = 'down' THEN 1 ELSE 0 END) AS negative
            FROM feedback
            """
        )
        row = cur.fetchone()
        total = int(row["total"] or 0) if row else 0
        positive = int(row["positive"] or 0) if row else 0
        negative = int(row["negative"] or 0) if row else 0
        return {
            "feedback_total": total,
            "feedback_positive": positive,
            "feedback_negative": negative,
            "feedback_positive_rate": round(positive / max(total, 1), 4),
        }
    except sqlite3.Error:
        return {
            "feedback_total": 0,
            "feedback_positive": 0,
            "feedback_negative": 0,
            "feedback_positive_rate": 0.0,
        }
    finally:
        conn.close()


def _find_query_log_entry(query_id: str) -> dict[str, Any]:
    for item in _read_recent_logs(500):
        if str(item.get("query_id", "")).strip() == query_id:
            return item
    return {}


def _save_feedback_sync(req: FeedbackRequest, request: Request) -> FeedbackResponse:
    query_id = req.query_id.strip()
    log_item = _find_query_log_entry(query_id)
    session_hash = str(log_item.get("session_hash") or "")
    user_id = str(request.headers.get(settings.AUTH_USER_HEADER) or settings.DEFAULT_USER_ID).strip() or "anonymous"
    conn = _connect_app_db()
    try:
        conn.execute(
            """
            INSERT INTO feedback (query_id, session_id, question, sql, rating, reason, user_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                query_id,
                session_hash,
                str(log_item.get("question") or ""),
                str(log_item.get("sql") or ""),
                req.rating,
                req.reason,
                user_id,
                datetime.utcnow().isoformat() + "Z",
            ),
        )
        if req.rating == "up" and settings.ENABLE_FEWSHOT_RETRIEVAL:
            promote_feedback_example(
                conn,
                query_id=query_id,
                question=str(log_item.get("question") or ""),
                sql=str(log_item.get("sql") or ""),
                tables_used=json.dumps(log_item.get("tables_used") or [], ensure_ascii=False),
                user_id=user_id,
            )
        conn.commit()
    finally:
        conn.close()
    return FeedbackResponse(ok=True, query_id=query_id, rating=req.rating)

@app.on_event("startup")
async def startup_event():
    settings.validate_runtime_settings()
    settings.validate_required_settings()
    await init_db(DB_PATH)
    await asyncio.to_thread(_ensure_pilot_tables)
    await mdm_resolver.load_from_db(DB_PATH)
    if settings.ENABLE_FEWSHOT_RETRIEVAL:
        await asyncio.to_thread(_promote_recent_feedback_sync)
        _BACKGROUND_TASKS.append(asyncio.create_task(_feedback_promotion_loop()))
    logger.info("Backend initialized and ready")

@app.get("/api/health")
async def health():
    return {"status": "ok", "message": "PTSC Data Engine running"}


@app.get("/api/ops/summary")
async def ops_summary():
    raw_items = _read_recent_logs(200)
    summary = _build_logs_summary(raw_items)
    connector = build_data_connector(DB_PATH)
    connector_ok = await connector.test_connection()
    return {
        "summary": summary.model_dump(),
        "data_connector": settings.DATA_CONNECTOR,
        "connector_ok": connector_ok,
        "conversation_store": settings.CONVERSATION_STORE,
        "redis_configured": bool(str(settings.REDIS_URL or "").strip()),
    }

@app.get("/api/suggestions")
async def suggestions():
    # Read query log or fallback
    if os.path.exists(settings.LOG_FILE):
        try:
            with open(settings.LOG_FILE, "r", encoding="utf-8") as f:
                lines = f.readlines()
                # Basic frequency
                freq = {}
                for l in lines:
                    try:
                        q = json.loads(l).get("question", "")
                        if q:
                            freq[q] = freq.get(q, 0) + 1
                    except Exception:
                        pass
                sorted_qs = sorted(freq.items(), key=lambda x: x[1], reverse=True)
                if sorted_qs:
                    return {"suggestions": [k for k, v in sorted_qs[:3]]}
        except Exception:
            pass

    return {
        "suggestions": [
            "Top 5 khách hàng theo doanh thu hiện tại",
            "Top 5 dự án có lợi nhuận cao nhất",
            "Hợp đồng nào có tiến độ billing chậm?"
        ]
    }


@app.get("/api/logs", response_model=LogsResponse)
async def get_logs(limit: int = 30):
    safe_limit = max(1, min(200, int(limit)))
    raw_items = _read_recent_logs(safe_limit)
    items: list[QueryLogEntry] = []

    for item in raw_items:
        try:
            items.append(QueryLogEntry(**item))
        except Exception:
            continue

    summary = _build_logs_summary([entry.model_dump() for entry in items])
    latest_eval = get_latest_eval_result()

    return LogsResponse(
        items=items,
        summary=summary,
        latest_eval=latest_eval,
    )


@app.post("/api/feedback", response_model=FeedbackResponse)
async def submit_feedback(req: FeedbackRequest, request: Request):
    try:
        await asyncio.to_thread(_ensure_feedback_tables)
        return await asyncio.to_thread(_save_feedback_sync, req, request)
    except Exception:
        logger.exception("Failed to save feedback")
        raise HTTPException(status_code=500, detail="Could not save feedback")


@app.post("/api/evals/run")
async def run_evals_endpoint():
    try:
        return await run_all_evals(DB_PATH)
    except RuntimeError as e:
        status_code, detail = _map_runtime_error(str(e))
        raise HTTPException(status_code=status_code, detail=detail)
    except Exception:
        logger.exception("Failed to run eval suites")
        raise HTTPException(status_code=500, detail="Could not run eval suites")

@app.post("/api/query", response_model=QueryResponse)
async def query(req: QueryRequest, request: Request):
    _check_rate_limit(req, request.client.host if request.client else None)
    query_id = _new_query_id()
    access_context = await _build_access_context(request)
    start = time.time()
    trace_id = begin_trace(req.question, req.session_id)
    trace_token = activate_trace(trace_id)
    try:
        request_intent = classify_request_intent(req.question)
        if request_intent.request_intent != "analytics_query":
            message = build_direct_response(request_intent)
            latency = int((time.time() - start) * 1000)
            observability = finalize_trace(trace_id, total_latency_ms=latency)
            response = _build_direct_query_response(req, request_intent, message, latency, query_id, access_context)
            response.observability = ObservabilitySummary(**observability) if isinstance(observability, dict) else observability
            _append_query_log(
                req,
                [],
                latency,
                False,
                query_id=query_id,
                query_mode=request_intent.request_intent,
                observability=observability,
                request_intent=request_intent,
            )
            _append_audit_log(
                query_id=query_id,
                access_context=access_context,
                session_id=req.session_id,
                question=req.question,
                sql="",
                tables_used=[],
                row_count=0,
                duration_ms=latency,
                status="success",
            )
            return response

        followup_context = session_context_store.get_followup_context(req.session_id, req.question)
        ambiguity = (followup_context or {}).get("ambiguity") or {}
        if isinstance(ambiguity, dict) and ambiguity.get("requires_clarification"):
            raise HTTPException(status_code=409, detail=_clarification_prompt_from_ambiguity(ambiguity))

        sql_started = time.perf_counter()
        try:
            res = await asyncio.wait_for(
                _run_pipeline_with_access(req.question, DB_PATH, followup_context, access_context),
                timeout=max(float(settings.SQL_PIPELINE_TIMEOUT_SECONDS), 1.0),
            )
        except asyncio.TimeoutError as exc:
            raise RuntimeError("sql_pipeline_timeout") from exc
        record_stage_latency("sql_pipeline", int((time.perf_counter() - sql_started) * 1000))

        insight, charts = await _resolve_postprocess_results(
            question=req.question,
            sql=res["sql"],
            rows=res["rows"],
            columns=res["columns"],
            tables_used=res.get("tables_used", []),
        )

        latency = int((time.time() - start) * 1000)
        observability = finalize_trace(trace_id, total_latency_ms=latency)

        response = QueryResponse(
            query_id=query_id,
            question=res["question"],
            sql=res["sql"],
            columns=res["columns"],
            column_labels=res.get("column_labels") or field_labels(res["columns"]),
            rows=res["rows"],
            charts=charts,
            chart_config=charts[0] if charts else None,
            entity_resolutions=res["entity_resolutions"],
            cached=res.get("cached", False),
            latency_ms=latency,
            insight=insight,
            query_mode=res.get("query_mode"),
            planner=res.get("planner"),
            observability=observability,
            debug_metadata=_build_debug_metadata(followup_context, res["sql"]),
            request_intent=request_intent,
            unit_metadata=build_unit_metadata(res["rows"], res["columns"]),
            user_id=str(access_context.get("user_id") or ""),
            user_role=str(access_context.get("role") or ""),
            rbac_filters_applied=res.get("rbac_filters_applied", []),
            decision=res.get("decision"),
        )

        session_context_store.record_turn(
            session_id=req.session_id,
            question=res["question"],
            sql=res["sql"],
            columns=res["columns"],
            rows=res["rows"],
            resolved_reference=(followup_context or {}).get("resolved_reference") if followup_context else None,
            planner=res.get("planner") or {},
        )

        _append_query_log(
            req,
            res.get("tables_used", []),
            latency,
            res.get("cached", False),
            query_id=query_id,
            sql=res.get("sql", ""),
            query_mode=res.get("query_mode"),
            planner_profile=res.get("planner_profile"),
            plan_violations=res.get("plan_violations", []),
            correction_attempts=int(res.get("correction_attempts", 0) or 0),
            correction_reasons=res.get("correction_reasons", []),
            sql_generation_attempts=int(res.get("sql_generation_attempts", 0) or 0),
            observability=observability,
            request_intent=request_intent,
        )
        _append_audit_log(
            query_id=query_id,
            access_context=access_context,
            session_id=req.session_id,
            question=req.question,
            sql=res.get("sql", ""),
            tables_used=res.get("tables_used", []),
            row_count=len(res.get("rows", []) or []),
            duration_ms=latency,
            status="success",
        )
        _emit_runtime_alerts(
            correction_attempts=int(res.get("correction_attempts", 0) or 0),
            correction_reasons=res.get("correction_reasons", []),
        )

        return response
    except ValueError as e:
        abort_trace(trace_id)
        _append_audit_log(
            query_id=query_id,
            access_context=access_context,
            session_id=req.session_id,
            question=req.question,
            sql="",
            tables_used=[],
            row_count=0,
            duration_ms=int((time.time() - start) * 1000),
            status="error",
            error=str(e),
        )
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        abort_trace(trace_id)
        raise
    except RuntimeError as e:
        abort_trace(trace_id)
        status_code, detail = _map_runtime_error(str(e))
        logger.exception("LLM runtime failure while handling query")
        _append_audit_log(
            query_id=query_id,
            access_context=access_context,
            session_id=req.session_id,
            question=req.question,
            sql="",
            tables_used=[],
            row_count=0,
            duration_ms=int((time.time() - start) * 1000),
            status="error",
            error=str(e),
        )
        raise HTTPException(status_code=status_code, detail=detail)
    except Exception:
        abort_trace(trace_id)
        logger.exception("Unexpected error while handling query")
        _append_audit_log(
            query_id=query_id,
            access_context=access_context,
            session_id=req.session_id,
            question=req.question,
            sql="",
            tables_used=[],
            row_count=0,
            duration_ms=int((time.time() - start) * 1000),
            status="error",
            error="Internal server error",
        )
        raise HTTPException(status_code=500, detail="Internal server error")
    finally:
        reset_trace(trace_token)


@app.post("/api/query/stream")
async def query_stream(req: QueryRequest, request: Request):
    _check_rate_limit(req, request.client.host if request.client else None)
    query_id = _new_query_id()
    access_context = await _build_access_context(request)

    async def event_generator():
        start = time.time()
        trace_id = begin_trace(req.question, req.session_id)
        trace_token = activate_trace(trace_id)
        try:
            request_intent = classify_request_intent(req.question)
            yield _sse_envelope("request_intent", {"request_intent": request_intent.model_dump()})
            if request_intent.request_intent != "analytics_query":
                message = build_direct_response(request_intent)
                yield _sse_envelope("message", {"message": message})
                latency = int((time.time() - start) * 1000)
                observability = finalize_trace(trace_id, total_latency_ms=latency)
                response = _build_direct_query_response(req, request_intent, message, latency, query_id, access_context)
                response.observability = ObservabilitySummary(**observability) if isinstance(observability, dict) else observability
                _append_query_log(
                    req,
                    [],
                    latency,
                    False,
                    query_id=query_id,
                    query_mode=request_intent.request_intent,
                    observability=observability,
                    request_intent=request_intent,
                )
                _append_audit_log(
                    query_id=query_id,
                    access_context=access_context,
                    session_id=req.session_id,
                    question=req.question,
                    sql="",
                    tables_used=[],
                    row_count=0,
                    duration_ms=latency,
                    status="success",
                )
                yield _sse_envelope("done", {"response": response.model_dump()})
                return

            followup_context = session_context_store.get_followup_context(req.session_id, req.question)
            ambiguity = (followup_context or {}).get("ambiguity") or {}
            if isinstance(ambiguity, dict) and ambiguity.get("requires_clarification"):
                yield _sse_envelope(
                    "error",
                    {
                        "status_code": 409,
                        **_clarification_detail_from_ambiguity(ambiguity),
                    },
                )
                return

            sql_started = time.perf_counter()
            try:
                res = await asyncio.wait_for(
                    _run_pipeline_with_access(req.question, DB_PATH, followup_context, access_context),
                    timeout=max(float(settings.SQL_PIPELINE_TIMEOUT_SECONDS), 1.0),
                )
            except asyncio.TimeoutError as exc:
                raise RuntimeError("sql_pipeline_timeout") from exc
            record_stage_latency("sql_pipeline", int((time.perf_counter() - sql_started) * 1000))
            sql_stage_latency = int((time.time() - start) * 1000)

            session_context_store.record_turn(
                session_id=req.session_id,
                question=res["question"],
                sql=res["sql"],
                columns=res["columns"],
                rows=res["rows"],
                resolved_reference=(followup_context or {}).get("resolved_reference") if followup_context else None,
                planner=res.get("planner") or {},
            )

            table_payload = {
                "query_id": query_id,
                "question": res["question"],
                "sql": res["sql"],
                "columns": res["columns"],
                "column_labels": res.get("column_labels") or field_labels(res["columns"]),
                "rows": res["rows"],
                "entity_resolutions": res["entity_resolutions"],
                "cached": res.get("cached", False),
                "latency_ms": sql_stage_latency,
                "query_mode": res.get("query_mode"),
                "planner": res.get("planner"),
                "debug_metadata": _build_debug_metadata(followup_context, res["sql"]),
                "observability": get_trace_summary(trace_id, total_latency_ms=sql_stage_latency).model_dump(),
                "request_intent": request_intent.model_dump(),
                "unit_metadata": {key: unit.model_dump() for key, unit in build_unit_metadata(res["rows"], res["columns"]).items()},
                "user_id": str(access_context.get("user_id") or ""),
                "user_role": str(access_context.get("role") or ""),
                "rbac_filters_applied": res.get("rbac_filters_applied", []),
                "decision": res.get("decision"),
            }
            yield _sse_envelope("table", table_payload)

            insight, charts = await _resolve_postprocess_results(
                question=req.question,
                sql=res["sql"],
                rows=res["rows"],
                columns=res["columns"],
                tables_used=res.get("tables_used", []),
            )

            yield _sse_envelope("insight", {"insight": insight.model_dump()})
            chart_payload = {
                "charts": [chart.model_dump() for chart in charts],
                "chart_config": charts[0].model_dump() if charts else None,
            }
            yield _sse_envelope("charts", chart_payload)

            latency = int((time.time() - start) * 1000)
            observability = finalize_trace(trace_id, total_latency_ms=latency)
            _append_query_log(
                req,
                res.get("tables_used", []),
                latency,
                res.get("cached", False),
                query_id=query_id,
                sql=res.get("sql", ""),
                query_mode=res.get("query_mode"),
                planner_profile=res.get("planner_profile"),
                plan_violations=res.get("plan_violations", []),
                correction_attempts=int(res.get("correction_attempts", 0) or 0),
                correction_reasons=res.get("correction_reasons", []),
                sql_generation_attempts=int(res.get("sql_generation_attempts", 0) or 0),
                observability=observability,
                request_intent=request_intent,
            )
            _append_audit_log(
                query_id=query_id,
                access_context=access_context,
                session_id=req.session_id,
                question=req.question,
                sql=res.get("sql", ""),
                tables_used=res.get("tables_used", []),
                row_count=len(res.get("rows", []) or []),
                duration_ms=latency,
                status="success",
            )
            _emit_runtime_alerts(
                correction_attempts=int(res.get("correction_attempts", 0) or 0),
                correction_reasons=res.get("correction_reasons", []),
            )

            done_response = QueryResponse(
                query_id=query_id,
                question=res["question"],
                sql=res["sql"],
                columns=res["columns"],
                column_labels=res.get("column_labels") or field_labels(res["columns"]),
                rows=res["rows"],
                charts=charts,
                chart_config=charts[0] if charts else None,
                entity_resolutions=res["entity_resolutions"],
                cached=res.get("cached", False),
                latency_ms=latency,
                insight=insight,
                query_mode=res.get("query_mode"),
                planner=res.get("planner"),
                observability=observability,
                debug_metadata=_build_debug_metadata(followup_context, res["sql"]),
                request_intent=request_intent,
                unit_metadata=build_unit_metadata(res["rows"], res["columns"]),
                user_id=str(access_context.get("user_id") or ""),
                user_role=str(access_context.get("role") or ""),
                rbac_filters_applied=res.get("rbac_filters_applied", []),
                decision=res.get("decision"),
            )
            yield _sse_envelope("done", {"response": done_response.model_dump()})
        except ValueError as e:
            abort_trace(trace_id)
            _append_audit_log(
                query_id=query_id,
                access_context=access_context,
                session_id=req.session_id,
                question=req.question,
                sql="",
                tables_used=[],
                row_count=0,
                duration_ms=int((time.time() - start) * 1000),
                status="error",
                error=str(e),
            )
            yield _sse_envelope("error", {"status_code": 400, "detail": str(e)})
        except RuntimeError as e:
            abort_trace(trace_id)
            status_code, detail = _map_runtime_error(str(e))
            logger.exception("LLM runtime failure while streaming query")
            _append_audit_log(
                query_id=query_id,
                access_context=access_context,
                session_id=req.session_id,
                question=req.question,
                sql="",
                tables_used=[],
                row_count=0,
                duration_ms=int((time.time() - start) * 1000),
                status="error",
                error=str(e),
            )
            yield _sse_envelope("error", {"status_code": status_code, "detail": detail})
        except Exception:
            abort_trace(trace_id)
            logger.exception("Unexpected error while streaming query")
            _append_audit_log(
                query_id=query_id,
                access_context=access_context,
                session_id=req.session_id,
                question=req.question,
                sql="",
                tables_used=[],
                row_count=0,
                duration_ms=int((time.time() - start) * 1000),
                status="error",
                error="Internal server error",
            )
            yield _sse_envelope("error", {"status_code": 500, "detail": "Internal server error"})
        finally:
            reset_trace(trace_token)

    return StreamingResponse(event_generator(), media_type="text/event-stream")

@app.post("/api/tasks")
async def create_task(req: TaskRequest):
    import uuid
    return {"task_id": str(uuid.uuid4())[:8], "status": "created", "message": f"Tạo task thành công: {req.action.title}"}


def _connect_sessions_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _row_to_summary(row: sqlite3.Row) -> ChatSessionSummary:
    return ChatSessionSummary(
        id=row["id"],
        title=row["title"],
        first_question=row["first_question"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        message_count=row["message_count"] or 0,
    )


def _list_sessions_sync() -> list[ChatSessionSummary]:
    conn = _connect_sessions_db()
    try:
        cur = conn.execute(
            "SELECT id, title, first_question, created_at, updated_at, message_count "
            "FROM chat_sessions ORDER BY updated_at DESC"
        )
        return [_row_to_summary(r) for r in cur.fetchall()]
    finally:
        conn.close()


def _get_session_sync(session_id: str) -> ChatSessionDetail | None:
    conn = _connect_sessions_db()
    try:
        cur = conn.execute(
            "SELECT id, title, first_question, messages, created_at, updated_at, message_count "
            "FROM chat_sessions WHERE id = ?",
            (session_id,),
        )
        row = cur.fetchone()
        if not row:
            return None
        try:
            messages = json.loads(row["messages"]) if row["messages"] else []
        except json.JSONDecodeError:
            messages = []
        return ChatSessionDetail(
            id=row["id"],
            title=row["title"],
            first_question=row["first_question"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            message_count=row["message_count"] or 0,
            messages=messages,
        )
    finally:
        conn.close()


def _upsert_session_sync(req: ChatSessionUpsertRequest) -> ChatSessionDetail:
    conn = _connect_sessions_db()
    try:
        now = datetime.utcnow().isoformat() + "Z"
        messages_json = json.dumps(req.messages, ensure_ascii=False)
        message_count = len(req.messages)

        cur = conn.execute("SELECT created_at FROM chat_sessions WHERE id = ?", (req.id,))
        existing = cur.fetchone()
        if existing:
            conn.execute(
                "UPDATE chat_sessions SET title = ?, first_question = COALESCE(?, first_question), "
                "messages = ?, updated_at = ?, message_count = ? WHERE id = ?",
                (req.title, req.first_question, messages_json, now, message_count, req.id),
            )
            created_at = existing["created_at"]
        else:
            conn.execute(
                "INSERT INTO chat_sessions (id, title, first_question, messages, created_at, updated_at, message_count) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (req.id, req.title, req.first_question, messages_json, now, now, message_count),
            )
            created_at = now
        conn.commit()
        return ChatSessionDetail(
            id=req.id,
            title=req.title,
            first_question=req.first_question,
            created_at=created_at,
            updated_at=now,
            message_count=message_count,
            messages=req.messages,
        )
    finally:
        conn.close()


def _rename_session_sync(session_id: str, title: str) -> ChatSessionSummary | None:
    conn = _connect_sessions_db()
    try:
        now = datetime.utcnow().isoformat() + "Z"
        cur = conn.execute(
            "UPDATE chat_sessions SET title = ?, updated_at = ? WHERE id = ?",
            (title, now, session_id),
        )
        if cur.rowcount == 0:
            return None
        conn.commit()
        cur = conn.execute(
            "SELECT id, title, first_question, created_at, updated_at, message_count "
            "FROM chat_sessions WHERE id = ?",
            (session_id,),
        )
        row = cur.fetchone()
        return _row_to_summary(row) if row else None
    finally:
        conn.close()


def _delete_session_sync(session_id: str) -> bool:
    conn = _connect_sessions_db()
    try:
        cur = conn.execute("DELETE FROM chat_sessions WHERE id = ?", (session_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


@app.get("/api/sessions", response_model=ChatSessionListResponse)
async def list_chat_sessions():
    sessions = await asyncio.to_thread(_list_sessions_sync)
    return ChatSessionListResponse(sessions=sessions)


@app.get("/api/sessions/{session_id}", response_model=ChatSessionDetail)
async def get_chat_session(session_id: str):
    detail = await asyncio.to_thread(_get_session_sync, session_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Session not found")
    return detail


@app.post("/api/sessions", response_model=ChatSessionDetail)
async def upsert_chat_session(req: ChatSessionUpsertRequest):
    return await asyncio.to_thread(_upsert_session_sync, req)


@app.patch("/api/sessions/{session_id}", response_model=ChatSessionSummary)
async def rename_chat_session(session_id: str, req: ChatSessionRenameRequest):
    summary = await asyncio.to_thread(_rename_session_sync, session_id, req.title)
    if not summary:
        raise HTTPException(status_code=404, detail="Session not found")
    return summary


@app.delete("/api/sessions/{session_id}", status_code=204)
async def delete_chat_session(session_id: str):
    deleted = await asyncio.to_thread(_delete_session_sync, session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Session not found")
    return None


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=settings.BACKEND_PORT)
