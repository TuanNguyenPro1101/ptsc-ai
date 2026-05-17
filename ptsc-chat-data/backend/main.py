from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
import asyncio
import time
import json
import os
import hashlib
import logging
import uuid
import inspect
import re
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from statistics import mean
from typing import Any
from collections import deque, defaultdict

from config import settings

# Sentry — init before app creation so all errors are captured
if settings.SENTRY_DSN:
    import sentry_sdk
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    from sentry_sdk.integrations.starlette import StarletteIntegration
    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.SENTRY_ENVIRONMENT,
        traces_sample_rate=settings.SENTRY_TRACES_SAMPLE_RATE,
        integrations=[StarletteIntegration(), FastApiIntegration()],
        before_send=lambda event, hint: event,
    )

from auth import AuthPrincipal, resolve_request_principal
from billing import (
    billing_status,
    create_checkout_session_scaffold,
    create_portal_session_scaffold,
    maybe_send_usage_warning,
    select_billing_plan,
)
from billing_webhooks import parse_billing_event, process_billing_event, verify_stripe_signature
from definitions_store import get_org_definitions, update_org_definitions
from org_store import add_org_member, create_org_with_admin, get_org, list_org_members, update_org_dataset_state, update_org_profile, update_org_vn_tax
from plan_enforcement import query_limit_status, seat_limit_status
from privacy_ops import delete_org_bundle, export_org_bundle, pii_mask_payload, prune_audit_log
from template_catalog import apply_template_to_org, template_catalog
from import_preview import preview_import_source
from data_uploader import import_excel
from schemas import (
    AuthPostSignupRequest,
    AuthStatusResponse,
    BillingStatusResponse,
    BillingPlanSelectionRequest,
    BillingPlanSelectionResponse,
    BillingCheckoutSessionRequest,
    BillingCheckoutSessionResponse,
    BillingPortalSessionRequest,
    BillingPortalSessionResponse,
    BillingWebhookResponse,
    ChatSessionDetail,
    ChatSessionListResponse,
    ChatSessionRenameRequest,
    ChatSessionSummary,
    ChatSessionUpsertRequest,
    OrgMemberCreateRequest,
    OrgProfileUpdateRequest,
    VnTaxUpdateRequest,
    OrgDataExportResponse,
    OrgDeleteResponse,
    OrgMemberRecord,
    OrgSummaryResponse,
    OrgTemplateApplyRequest,
    OrgTemplateApplyResponse,
    OrgUsageResponse,
    DataImportPreviewResponse,
    DataImportCommitResponse,
    OrgDefinitionsResponse,
    OrgDefinitionsUpdateRequest,
    DefinitionsAutoSuggestRequest,
    DefinitionsAutoSuggestResponse,
    SemanticOverrideResponse,
    SemanticOverrideSaveRequest,
    PrivacyMaskRequest,
    PrivacyMaskResponse,
    FeedbackRequest,
    FeedbackResponse,
    LogsResponse,
    LogsSummary,
    QueryLogEntry,
    QueryRequest,
    QueryResponse,
    PublicQueryResponse,
    PublicRagSearchHit,
    RagSearchHit,
    RagSearchRequest,
    RagSearchResponse,
    TemplateCatalogResponse,
    PersonaListResponse,
    PersonaItem,
    TaskRequest,
    ActionItem,
    InsightResponse,
    ChartConfig,
    RequestIntentDecision,
    ObservabilitySummary,
)
import sqlite3
from mock_data import init_db
from sqlite_migrations import run_migrations
from mdm import mdm_resolver
from data_connector import build_data_connector
from learning_store import (
    ensure_learning_tables,
    ensure_postgres_learning_tables,
    promote_feedback_example,
    promote_feedback_example_postgres,
    promote_recent_positive_feedback,
)
from document_store import ensure_document_tables, search_documents
from rag_reranker import rerank as rag_rerank
from sql_engine import run_pipeline
from semantic import field_labels
from request_intent import build_direct_response, classify_request_intent, default_suggested_questions
from units import build_unit_metadata, metric_family_for_column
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
    utcnow,
    utcnow_iso,
)
from operational_store import OperationalStore, operations_store_type
from request_context import RequestContext, reset_request_context, set_request_context
from usage_metrics import org_usage_summary
from workspace_dataset import build_dataset_db_path, resolve_workspace_db_path
from fusion import fuse_responses, run_hybrid_pipelines
import rate_limit

logger = logging.getLogger(__name__)

app = FastAPI(title="PTSC Chat-to-Data API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-XSS-Protection"] = "0"
    return response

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
MEANINGFUL_SUGGESTION_PATTERN = re.compile(
    r"\b(top|doanh\s*thu|lợi\s*nhuận|chi\s*phí|biên\s*lợi\s*nhuận|dự\s*án|hợp\s*đồng|khách\s*hàng|billing|tiến\s*độ|công\s*nợ|so\s*sánh|xu\s*hướng|rủi\s*ro|phân\s*rã|theo\s*tháng|theo\s*quý|theo\s*năm)\b",
    flags=re.IGNORECASE,
)
NOISY_SUGGESTION_PATTERN = re.compile(
    r"^(ok|oke|yes|no|uh|um|hi|hello|xin\s*chào|chào|test|123+|\.{2,}|[-_ ]+)$",
    flags=re.IGNORECASE,
)


@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    principal = resolve_request_principal(request)
    request.state.auth_principal = principal
    ctx = RequestContext(
        org_id=(principal.org_id if principal else (str(request.headers.get(settings.AUTH_ORG_HEADER) or "default").strip() or "default")),
        user_id=(principal.user_id if principal else (str(request.headers.get(settings.AUTH_USER_HEADER) or settings.DEFAULT_USER_ID).strip() or "anonymous")),
        role=(principal.role if principal else str(request.headers.get(settings.AUTH_ROLE_HEADER) or settings.DEFAULT_USER_ROLE).strip()),
        department=(principal.department if principal else str(request.headers.get(settings.AUTH_DEPARTMENT_HEADER) or "").strip()),
    )
    token = set_request_context(ctx)
    if settings.SENTRY_DSN:
        import sentry_sdk as _sentry
        _sentry.set_tag("org_id", ctx.org_id)
        _sentry.set_user({"id": ctx.user_id, "org_id": ctx.org_id})
    try:
        return await call_next(request)
    finally:
        reset_request_context(token)


def _ops_store() -> OperationalStore:
    return OperationalStore(DB_PATH)


def _new_query_id() -> str:
    return uuid.uuid4().hex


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


def _connect_app_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_pilot_tables() -> None:
    _ops_store().ensure_tables()
    if str(settings.LEARNING_STORE or "").strip().lower() != "postgres":
        conn = _connect_app_db()
        try:
            ensure_learning_tables(conn)
            conn.commit()
        finally:
            conn.close()


def _ensure_feedback_tables() -> None:
    _ensure_pilot_tables()


def _get_pilot_user(request: Request) -> dict[str, str]:
    principal = getattr(request.state, "auth_principal", None)
    if isinstance(principal, AuthPrincipal):
        role = str(principal.role or settings.DEFAULT_USER_ROLE).strip() or settings.DEFAULT_USER_ROLE
        if role not in FINANCE_ROLES and role.lower() not in {"admin", "analyst", "viewer"}:
            raise HTTPException(status_code=403, detail="Invalid pilot role")
        return {
            "user_id": principal.user_id,
            "role": role,
            "department": principal.department,
            "org_id": principal.org_id,
        }
    raw_user = request.headers.get(settings.AUTH_USER_HEADER)
    if settings.AUTH_ENABLED and not str(raw_user or "").strip():
        raise HTTPException(status_code=401, detail="Missing pilot user header")
    user_id = str(raw_user or settings.DEFAULT_USER_ID).strip()
    role = str(request.headers.get(settings.AUTH_ROLE_HEADER) or settings.DEFAULT_USER_ROLE).strip()
    if role not in FINANCE_ROLES:
        raise HTTPException(status_code=403, detail="Invalid pilot role")
    department = str(request.headers.get(settings.AUTH_DEPARTMENT_HEADER) or "").strip()
    org_id = str(request.headers.get(settings.AUTH_ORG_HEADER) or "default").strip() or "default"
    return {"user_id": user_id or "anonymous", "role": role, "department": department, "org_id": org_id}


def _verify_api_key(request: Request) -> None:
    expected = str(settings.APP_API_KEY or "").strip()
    if not expected:
        return
    header_name = str(settings.APP_API_KEY_HEADER or "X-App-Key").strip() or "X-App-Key"
    provided = str(request.headers.get(header_name) or "").strip()
    if provided != expected:
        raise HTTPException(status_code=401, detail="Invalid or missing pilot API key")


def _get_user_policy_sync(user_id: str, role: str) -> dict[str, list[str]]:
    return _ops_store().get_user_policy(user_id, role)


async def _build_access_context(request: Request) -> dict[str, Any]:
    _verify_api_key(request)
    user = _get_pilot_user(request)
    policy = await asyncio.to_thread(_get_user_policy_sync, user["user_id"], user["role"])
    return {
        "user_id": user["user_id"],
        "role": user["role"],
        "department": user.get("department", ""),
        "org_id": user.get("org_id", "default"),
        "rbac_enabled": bool(settings.RBAC_ENABLED and user["role"] != "Admin"),
        "policy": policy,
    }


def _extract_forwarded_ip(request: Request) -> str:
    for header_name in ("cf-connecting-ip", "x-forwarded-for", "x-real-ip"):
        raw_value = str(request.headers.get(header_name) or "").strip()
        if not raw_value:
            continue
        if header_name == "x-forwarded-for":
            raw_value = raw_value.split(",")[0].strip()
        if raw_value:
            return raw_value[:128]
    if request.client and request.client.host:
        return str(request.client.host).strip()[:128]
    return "unknown"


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


def _rate_limit_key(req: QueryRequest, client_host: str | None, *, user_id: str | None = None) -> str:
    if settings.PUBLIC_DEMO_MODE:
        return f"ip:{str(client_host or 'unknown').strip()}"
    # SEC-7.2: prefer JWT user_id to prevent session_id rotation bypass
    if user_id:
        return f"user:{user_id}"
    session = str(req.session_id or "").strip()
    if session:
        return f"session:{session}"
    return f"ip:{str(client_host or 'unknown').strip()}"


def _check_bucket_rate_limit(key: str, *, window_seconds: float, max_requests: int, detail: str) -> None:
    if not rate_limit.allow(key, max_requests=max_requests, window_sec=int(window_seconds)):
        raise HTTPException(status_code=429, detail=detail)


def _check_rate_limit(req: QueryRequest, client_host: str | None, *, user_id: str | None = None) -> None:
    if not settings.RATE_LIMIT_ENABLED:
        return

    window = float(settings.RATE_LIMIT_WINDOW_SECONDS)
    max_requests = int(settings.RATE_LIMIT_MAX_REQUESTS)
    key = _rate_limit_key(req, client_host, user_id=user_id)
    _check_bucket_rate_limit(
        f"query:{key}",
        window_seconds=window,
        max_requests=max_requests,
        detail=(
            "Demo đang nhận nhiều yêu cầu. Vui lòng thử lại sau ít phút."
            if settings.PUBLIC_DEMO_MODE
            else (
                f"Rate limit exceeded for {key}. "
                f"Try again in ~{int(window)} seconds."
            )
        ),
    )


def _check_feedback_rate_limit(request: Request) -> None:
    if not settings.FEEDBACK_RATE_LIMIT_ENABLED:
        return

    client_ip = _extract_forwarded_ip(request)
    window = float(settings.FEEDBACK_RATE_LIMIT_WINDOW_SECONDS)
    max_requests = int(settings.FEEDBACK_RATE_LIMIT_MAX_REQUESTS)
    _check_bucket_rate_limit(
        f"feedback:ip:{client_ip}",
        window_seconds=window,
        max_requests=max_requests,
        detail=(
            "Demo đang nhận nhiều yêu cầu. Vui lòng thử lại sau ít phút."
            if settings.PUBLIC_DEMO_MODE
            else (
                f"Feedback rate limit exceeded for ip:{client_ip}. "
                f"Try again in ~{int(window)} seconds."
            )
        ),
    )


def _enforce_public_demo_query_quota(request: Request) -> None:
    if not settings.PUBLIC_DEMO_MODE:
        return
    usage = _ops_store().consume_demo_ip_quota(
        _extract_forwarded_ip(request),
        settings.PUBLIC_DEMO_MAX_REQUESTS_PER_IP,
    )
    if usage.get("allowed"):
        return
    raise HTTPException(
        status_code=429,
        detail="Demo đang nhận nhiều yêu cầu. Vui lòng thử lại sau ít phút.",
    )


def _raise_plan_limit_http(payload: dict[str, Any]) -> None:
    raise HTTPException(
        status_code=403,
        detail={
            "detail": str(payload.get("detail") or "Workspace limit reached"),
            "code": str(payload.get("code") or "plan_limit"),
            "message": str(payload.get("message") or ""),
            "dimension": str(payload.get("dimension") or ""),
            "limit": int(payload.get("limit") or 0),
            "current": int(payload.get("current") or 0),
            "org_id": str(payload.get("org_id") or ""),
            "notes": list(payload.get("notes") or []),
            "options": list(payload.get("options") or []),
        },
    )


def _enforce_workspace_query_limit(
    *,
    req: QueryRequest,
    access_context: dict[str, Any],
    query_id: str,
) -> None:
    payload = query_limit_status(str(access_context.get("org_id") or ""))
    if payload.get("allowed"):
        org_id = str(access_context.get("org_id") or "")
        current = int(payload.get("current") or 0)
        if org_id and org_id != "default" and current > 0:
            import threading
            threading.Thread(
                target=maybe_send_usage_warning,
                args=(org_id, current),
                daemon=True,
            ).start()
        return
    _append_audit_log(
        query_id=query_id,
        access_context=access_context,
        session_id=req.session_id,
        question=req.question,
        sql="",
        tables_used=[],
        row_count=0,
        duration_ms=0,
        status="blocked_plan_limit",
        error=str(payload.get("message") or payload.get("detail") or "Query limit reached"),
    )
    _raise_plan_limit_http(payload)


def _enforce_subscription_active(access_context: dict[str, Any]) -> None:
    """C3.7 — Raise HTTP 402 when org is in read-only billing state."""
    org_id = str(access_context.get("org_id") or "").strip()
    if not org_id or org_id == "default":
        return  # demo/unauthenticated — let through
    try:
        from org_store import get_org as _get_org
        from billing import is_subscription_read_only
        org = _get_org(org_id) or {}
        billing_status = str(org.get("billing_status") or "").strip()
        if billing_status and is_subscription_read_only(billing_status):
            raise HTTPException(
                status_code=402,
                detail="Subscription required — thời gian dùng thử đã hết. Vui lòng thêm phương thức thanh toán.",
            )
    except HTTPException:
        raise
    except Exception:
        pass  # don't block on lookup errors


def _reject_public_demo_admin_access() -> None:
    if settings.PUBLIC_DEMO_MODE and settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS:
        raise HTTPException(status_code=404, detail="Not found")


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


_ENTITY_TYPE_VI: dict[str, str] = {
    "project": "nhóm dự án",
    "contract": "nhóm hợp đồng",
    "customer": "nhóm khách hàng",
    "asset": "nhóm tài sản",
    "vendor": "nhà cung cấp",
    "work_package": "gói công việc",
    "employee": "nhân sự",
    "business_unit": "đơn vị kinh doanh",
    "service_type": "loại dịch vụ",
}


def _entity_vi_label(entity_type: str) -> str:
    return _ENTITY_TYPE_VI.get(entity_type.strip().lower(), entity_type)


def _clarification_prompt_from_ambiguity(ambiguity: dict[str, Any]) -> str:
    candidates = ambiguity.get("candidates") or []
    labels = [_entity_vi_label(str(item.get("entity_type", "")).strip()) for item in candidates[:3] if item.get("entity_type")]
    if labels:
        joined = ", ".join(labels)
        return f"Câu hỏi chưa đủ rõ — hệ thống tìm thấy nhiều nhóm liên quan. Bạn muốn phân tích theo: {joined}?"
    return "Câu hỏi chưa đủ rõ. Bạn muốn xem theo nhóm dự án, khách hàng hay hợp đồng?"


def _clarification_detail_from_ambiguity(ambiguity: dict[str, Any]) -> dict[str, Any]:
    options: list[dict[str, Any]] = []
    for idx, item in enumerate((ambiguity.get("candidates") or [])[:3]):
        entity_type = str(item.get("entity_type", "")).strip()
        vi_label = _entity_vi_label(entity_type) if entity_type else f"Lựa chọn {idx + 1}"
        options.append(
            {
                "id": str(item.get("entity_set_id") or entity_type or idx + 1),
                "label": vi_label,
                "entity_type": entity_type or None,
                "confidence": float(item.get("confidence", 0.0) or 0.0),
            }
        )
    return {"detail": _clarification_prompt_from_ambiguity(ambiguity), "options": options}


_PUBLIC_IDENTIFIER_PATTERN = re.compile(r"\b[A-Z]{2,6}-\d{2,}\b")


def _is_public_internal_id_field(field_name: str) -> bool:
    lowered = field_name.strip().lower()
    return lowered == "id" or lowered.endswith("_id")


def _mask_public_identifier_text(text: str) -> str:
    if not text:
        return text
    return _PUBLIC_IDENTIFIER_PATTERN.sub("mã nội bộ", text)


def _sanitize_public_record(row: dict[str, Any]) -> dict[str, Any]:
    sanitized: dict[str, Any] = {}
    for key, value in row.items():
        normalized_key = str(key)
        if _is_public_internal_id_field(normalized_key):
            continue
        if isinstance(value, str):
            sanitized[normalized_key] = _mask_public_identifier_text(value)
        else:
            sanitized[normalized_key] = value
    return sanitized


def _sanitize_public_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        _sanitize_public_record(row)
        for row in rows
        if isinstance(row, dict)
    ]


def _sanitize_public_columns(columns: list[str]) -> list[str]:
    return [column for column in columns if not _is_public_internal_id_field(str(column))]


def _sanitize_public_column_labels(labels: dict[str, str]) -> dict[str, str]:
    return {
        key: value
        for key, value in (labels or {}).items()
        if not _is_public_internal_id_field(str(key))
    }


def _sanitize_public_insight(insight: InsightResponse) -> InsightResponse:
    return InsightResponse(
        summary=_mask_public_identifier_text(str(insight.summary or "")),
        trends=[_mask_public_identifier_text(str(item or "")) for item in (insight.trends or []) if str(item or "").strip()],
        anomalies=[_mask_public_identifier_text(str(item or "")) for item in (insight.anomalies or []) if str(item or "").strip()],
        causes=[_mask_public_identifier_text(str(item or "")) for item in (insight.causes or []) if str(item or "").strip()],
        actions=[
            ActionItem(
                title=_mask_public_identifier_text(str(action.title or "")),
                type=action.type,
                priority=action.priority,
                target_id=None,
            )
            for action in (insight.actions or [])
        ],
        confidence=insight.confidence,
        data_sources=[],
    )


def _sanitize_public_request_intent(decision: RequestIntentDecision | dict[str, Any] | None) -> RequestIntentDecision | None:
    if decision is None:
        return None
    if isinstance(decision, RequestIntentDecision):
        return RequestIntentDecision(
            request_intent=decision.request_intent,
            confidence=decision.confidence,
            reason="",
            blocked=decision.blocked,
            suggested_questions=list(decision.suggested_questions[:3]),
        )
    if isinstance(decision, dict):
        return RequestIntentDecision(
            request_intent=str(decision.get("request_intent") or "analytics_query"),
            confidence=float(decision.get("confidence") or 0.0),
            reason="",
            blocked=bool(decision.get("blocked")),
            suggested_questions=[
                str(item).strip()
                for item in (decision.get("suggested_questions") or [])[:3]
                if str(item).strip()
            ],
        )
    return None


def _sanitize_public_rag_hits(hits: list[Any] | None) -> list[PublicRagSearchHit]:
    safe_hits: list[PublicRagSearchHit] = []
    for item in hits or []:
        if isinstance(item, RagSearchHit):
            payload = item.model_dump()
        elif isinstance(item, dict):
            payload = item
        else:
            continue
        safe_hits.append(
            PublicRagSearchHit(
                title=str(payload.get("title") or ""),
                doc_type=str(payload.get("doc_type") or ""),
                doc_date=payload.get("doc_date"),
                page=payload.get("page"),
                section=str(payload.get("section") or ""),
                content=str(payload.get("content") or ""),
                score=float(payload.get("score") or 0.0),
                citation=str(payload.get("citation") or ""),
            )
        )
    return safe_hits


def _to_public_query_response(response: QueryResponse) -> PublicQueryResponse:
    sanitized_columns = _sanitize_public_columns(response.columns)
    sanitized_rows = _sanitize_public_rows(response.rows)
    return PublicQueryResponse(
        query_id=response.query_id,
        question=_mask_public_identifier_text(response.question),
        columns=sanitized_columns,
        column_labels=_sanitize_public_column_labels(dict(response.column_labels or {})),
        rows=sanitized_rows,
        charts=list(response.charts),
        chart_config=response.chart_config,
        insight=_sanitize_public_insight(response.insight),
        cached=bool(response.cached),
        latency_ms=int(response.latency_ms),
        query_mode=response.query_mode,
        request_intent=_sanitize_public_request_intent(response.request_intent),
        direct_response=_mask_public_identifier_text(response.direct_response or "") or None,
        rag_hits=_sanitize_public_rag_hits(response.rag_hits),
        response_type=response.response_type,
    )


def _serialize_query_response(response: QueryResponse) -> QueryResponse | PublicQueryResponse:
    if not settings.PUBLIC_DEMO_MODE:
        return response
    return _to_public_query_response(response)


def _public_error_payload(status_code: int, detail: str, options: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if not settings.PUBLIC_DEMO_MODE:
        payload = {"status_code": status_code, "detail": detail}
        if options:
            payload["options"] = options
        return payload

    if status_code == 409:
        payload = {
            "status_code": status_code,
            "detail": "Câu hỏi chưa đủ rõ. Vui lòng chọn một hướng để tiếp tục.",
        }
        if options:
            payload["options"] = options
        return payload
    if status_code == 429:
        return {
            "status_code": status_code,
            "detail": "Demo đang nhận nhiều yêu cầu. Vui lòng thử lại sau ít phút.",
        }
    return {
        "status_code": status_code,
        "detail": "Không thể xử lý yêu cầu lúc này. Vui lòng thử lại sau.",
    }


def _public_http_exception(exc: HTTPException) -> HTTPException:
    if not settings.PUBLIC_DEMO_MODE:
        return exc
    options: list[dict[str, Any]] | None = None
    if isinstance(exc.detail, dict):
        options = exc.detail.get("options") if isinstance(exc.detail.get("options"), list) else None
    elif exc.status_code == 409:
        options = None
    payload = _public_error_payload(exc.status_code, str(exc.detail), options=options)
    return HTTPException(status_code=exc.status_code, detail=payload)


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
    postprocess_quality: dict[str, Any] | None = None,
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
        "postprocess_quality": postprocess_quality or {},
    }
    with open(settings.LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(log_entry, ensure_ascii=False) + "\n")


def _collect_insight_text(insight: InsightResponse | None) -> str:
    if not isinstance(insight, InsightResponse):
        return ""
    parts: list[str] = [str(insight.summary or "")]
    parts.extend(str(item or "") for item in (insight.trends or []))
    parts.extend(str(item or "") for item in (insight.anomalies or []))
    parts.extend(str(item or "") for item in (insight.causes or []))
    for action in insight.actions or []:
        if getattr(action, "title", None):
            parts.append(str(action.title))
    return " ".join(part for part in parts if part).strip()


def _build_missing_data_insight(data_gap: dict[str, Any] | None) -> InsightResponse:
    gap = data_gap or {}
    requested_metric = str(gap.get("requested_metric") or "").strip()
    missing_fields = [str(item).strip() for item in (gap.get("missing_fields") or []) if str(item).strip()]
    available_metrics = [str(item).strip() for item in (gap.get("available_metrics") or []) if str(item).strip()]
    suggestions = [str(item).strip() for item in (gap.get("suggested_questions") or []) if str(item).strip()]

    labels = field_labels([requested_metric, *available_metrics]) if requested_metric or available_metrics else {}
    requested_label = labels.get(requested_metric, requested_metric or "chỉ số yêu cầu")
    available_labels = [labels.get(metric, metric) for metric in available_metrics]

    missing_summary = (
        f"Không đủ dữ liệu phù hợp để trả lời chính xác theo chỉ số '{requested_label}'."
        if requested_label
        else "Không đủ dữ liệu phù hợp để trả lời chính xác câu hỏi này."
    )
    detail = (
        f"Thiếu các trường bắt buộc: {', '.join(missing_fields)}."
        if missing_fields
        else "Thiếu một số trường bắt buộc trong payload hiện tại."
    )
    available_text = (
        f"Dữ liệu hiện có gần nhất: {', '.join(available_labels[:5])}."
        if available_labels
        else "Dữ liệu hiện có chưa có chỉ số tương đương rõ ràng."
    )

    actions = [
        ActionItem(
            title=suggestion,
            type="task",
            priority="medium",
        )
        for suggestion in suggestions[:3]
    ]

    return InsightResponse(
        summary=missing_summary,
        trends=[detail, available_text],
        anomalies=[],
        causes=["Hệ thống đã dừng suy diễn proxy để tránh trả lời lệch intent metric."],
        actions=actions,
        confidence=0.8,
        data_sources=[],
    )


def _compute_postprocess_quality(
    *,
    insight: InsightResponse | None,
    charts: list[ChartConfig] | None,
    request_intent: RequestIntentDecision | None,
    data_gap: dict[str, Any] | None = None,
) -> dict[str, Any]:
    text = _collect_insight_text(insight)
    lowered = text.lower()
    is_analytics = not request_intent or request_intent.request_intent == "analytics_query"
    has_placeholder = lowered in {"đang phân tích dữ liệu...", "dang phan tich du lieu..."}
    has_malformed_number = bool(re.search(r"(\d+\.\d+%[,\.]\d)|(%\d{3,})", text))
    has_missing_data_guard = bool(re.search(r"chưa thể|không đủ|không có dữ liệu|không thể trả lời", lowered))

    mixed_unit_single_axis = 0
    for chart in charts or []:
        if chart.type not in {"bar", "line", "area"}:
            continue
        families = {
            ("percent" if metric_family_for_column(key) in {"ratio", "percentage"} else metric_family_for_column(key))
            for key in (chart.y_keys or [])
        }
        if len(families) > 1:
            mixed_unit_single_axis += 1

    critical_failures = []
    if is_analytics and has_placeholder:
        critical_failures.append("insight_placeholder")
    if has_malformed_number:
        critical_failures.append("malformed_number")
    if mixed_unit_single_axis > 0:
        critical_failures.append("mixed_unit_single_axis")
    if data_gap:
        critical_failures.append("missing_data_controlled_fallback")

    return {
        "is_analytics": is_analytics,
        "has_placeholder_insight": has_placeholder,
        "has_malformed_number": has_malformed_number,
        "has_missing_data_guard": has_missing_data_guard,
        "mixed_unit_single_axis_count": mixed_unit_single_axis,
        "has_data_gap": bool(data_gap),
        "requested_metric": (data_gap or {}).get("requested_metric", ""),
        "critical_failures": critical_failures,
    }


def _has_renderable_insight(insight: InsightResponse | None) -> bool:
    if not isinstance(insight, InsightResponse):
        return False
    summary = str(insight.summary or "").strip()
    if not summary:
        return False
    lowered = summary.lower()
    return lowered not in {
        "đang phân tích dữ liệu...",
        "dang phan tich du lieu...",
    }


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
                return generated if _has_renderable_insight(generated) else fallback_insight
            if isinstance(generated, dict):
                candidate = InsightResponse(**generated)
                return candidate if _has_renderable_insight(candidate) else fallback_insight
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
    if not _has_renderable_insight(insight):
        insight = fallback_insight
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
        response_type="direct",
    )


def _build_rag_query_response(
    req: QueryRequest,
    decision: RequestIntentDecision,
    hits: list[dict[str, Any]],
    latency_ms: int,
    query_id: str,
    access_context: dict[str, Any] | None = None,
) -> QueryResponse:
    """Build a `document_lookup` response that surfaces RAG hits as the answer.

    Phase 2 carve-out: this is *retrieval-only* — no LLM synthesis or hybrid
    SQL+RAG fusion (T3.21 stays in Phase 3). Frontend renders citations from
    `rag_hits` directly; `direct_response` carries the human summary.
    """
    if hits:
        head = hits[0]
        title = head.get("title", "")
        page = head.get("page")
        section = head.get("section") or ""
        loc = f"trang {page}" if page else section
        message = (
            f"Đã tìm thấy {len(hits)} đoạn tài liệu liên quan, dẫn đầu là "
            f"'{title}' ({loc}). Bấm vào trích dẫn bên dưới để mở nguồn."
        )
    else:
        message = (
            "Chưa tìm thấy đoạn tài liệu nào khớp trong kho RAG hiện tại. "
            "Bạn có thể thử lại với từ khóa cụ thể hơn (số hợp đồng, tên quy chế)."
        )
    insight = InsightResponse(
        summary=message,
        trends=[],
        anomalies=[],
        causes=[],
        actions=[],
        confidence=decision.confidence,
        data_sources=[h.get("title", "") for h in hits[:3]],
    )
    rag_hits = [RagSearchHit(**h) for h in hits]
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
        query_mode="document_lookup",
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
            "explanation": "Routed to RAG document store (Phase 2 retrieval-only).",
            "options": [],
        },
        rag_hits=rag_hits,
        response_type="rag",
    )


async def _handle_document_lookup(
    *,
    req: QueryRequest,
    request_intent: RequestIntentDecision,
    start: float,
    trace_id: str,
    query_id: str,
    access_context: dict[str, Any] | None,
) -> QueryResponse:
    """Phase 2 RAG branch — retrieval-only, no LLM synthesis or SQL+RAG fusion."""
    department = ""
    scoped_projects: list[str] = []
    if isinstance(access_context, dict):
        department = str(access_context.get("department") or "").strip()
        policy = access_context.get("policy") if isinstance(access_context.get("policy"), dict) else {}
        if isinstance(policy, dict):
            scoped_projects = [str(v) for v in (policy.get("project") or [])]

    # B3: thread previous RAG doc ids to bias follow-ups like
    # "trong hợp đồng đó, điều 5 nói gì?" toward the prior document set.
    last_rag_ids: list[str] = []
    try:
        last_rag_ids = list(session_context_store.get_last_rag_doc_ids(req.session_id) or [])
    except Exception:
        last_rag_ids = []

    hits = await asyncio.to_thread(
        search_documents,
        req.question,
        top_k=settings.RAG_TOP_K,
        doc_types=[],
        department=department,
        project_ids=scoped_projects,
    )
    # If a follow-up has prior RAG doc ids and the new search didn't hit any of
    # them, fall back to those documents (Phase 2 carve-out: chunk-level RBAC
    # is Phase 3; we trust that prior hits already passed the access filter).
    if last_rag_ids and not any(h.get("doc_id") in last_rag_ids for h in hits):
        prior = await asyncio.to_thread(
            search_documents,
            req.question,
            top_k=settings.RAG_TOP_K,
            doc_types=[],
            department=department,
            project_ids=scoped_projects,
            threshold=0.0,
        )
        hits = [h for h in prior if h.get("doc_id") in last_rag_ids][: settings.RAG_TOP_K] or hits

    if hits:
        hits = await asyncio.to_thread(rag_rerank, req.question, hits)

    latency = int((time.time() - start) * 1000)
    observability = finalize_trace(trace_id, total_latency_ms=latency)
    response = _build_rag_query_response(req, request_intent, hits, latency, query_id, access_context)
    response.observability = ObservabilitySummary(**observability) if isinstance(observability, dict) else observability

    # Persist RAG context for follow-ups (CTO-compliant: store doc/chunk IDs only,
    # never raw chunk content).
    try:
        session_context_store.record_rag_turn(
            session_id=req.session_id,
            question=req.question,
            doc_ids=[h.get("doc_id", "") for h in hits if h.get("doc_id")],
            chunk_ids=[h.get("chunk_id", "") for h in hits if h.get("chunk_id")],
        )
    except Exception:
        logger.exception("Failed to record RAG turn in conversation store")

    _append_query_log(
        req,
        [],
        latency,
        False,
        query_id=query_id,
        query_mode="document_lookup",
        observability=observability,
        request_intent=request_intent,
    )
    _append_audit_log(
        query_id=query_id,
        access_context=access_context,
        session_id=req.session_id,
        question=req.question,
        sql="",
        tables_used=[h.get("doc_id", "") for h in hits[:5]],
        row_count=len(hits),
        duration_ms=latency,
        status="success",
    )
    return response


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


def _resolve_query_db_path(access_context: dict[str, Any]) -> str:
    return resolve_workspace_db_path(DB_PATH, str(access_context.get("org_id") or "default"))


async def _handle_hybrid_query(
    *,
    req: Any,
    request_intent: Any,
    start: float,
    trace_id: str,
    query_id: str,
    access_context: dict[str, Any],
    followup_context: dict[str, Any] | None,
    query_db_path: str,
) -> Any:
    """C5.2 — Parallel SQL+RAG executor with C5.3 fusion narrative."""
    sql_timeout = max(float(settings.SQL_PIPELINE_TIMEOUT_SECONDS), 1.0)

    async def sql_runner(_q: str) -> dict[str, Any]:
        return await _run_pipeline_with_access(_q, query_db_path, followup_context, access_context)

    async def rag_runner(_q: str) -> dict[str, Any]:
        department = str((access_context or {}).get("department") or "")
        hits = await asyncio.to_thread(
            search_documents, _q,
            top_k=settings.RAG_TOP_K, doc_types=[], department=department, project_ids=[],
        )
        if hits:
            hits = await asyncio.to_thread(rag_rerank, _q, hits)
        return {
            "hits": hits,
            "passages": [
                {"source": h.get("citation", h.get("title", "")), "content": h.get("content", ""), "doc_id": h.get("doc_id", "")}
                for h in hits
            ],
        }

    fusion = await run_hybrid_pipelines(
        req.question, sql_runner=sql_runner, rag_runner=rag_runner,
        sql_timeout=sql_timeout, rag_timeout=15.0,
    )

    if fusion.sql_answer and fusion.rag_answer:
        fusion = await asyncio.to_thread(fuse_responses, req.question, fusion)

    latency = int((time.time() - start) * 1000)
    observability = finalize_trace(trace_id, total_latency_ms=latency)

    # Degrade: SQL failed → RAG-only
    if not fusion.sql_answer:
        rag_hits_raw = (fusion.rag_answer or {}).get("hits", [])
        response = _build_rag_query_response(req, request_intent, rag_hits_raw, latency, query_id, access_context)
        response.observability = ObservabilitySummary(**observability) if isinstance(observability, dict) else observability
        _append_query_log(req, [], latency, False, query_id=query_id, query_mode="hybrid_sql_rag_degraded",
                          observability=observability, request_intent=request_intent)
        _append_audit_log(query_id=query_id, access_context=access_context, session_id=req.session_id,
                          question=req.question, sql="", tables_used=[], row_count=0, duration_ms=latency, status="degraded")
        return response

    res = fusion.sql_answer
    insight, charts = await _resolve_postprocess_results(
        question=req.question, sql=res["sql"], rows=res["rows"],
        columns=res["columns"], tables_used=res.get("tables_used", []),
    )
    data_gap = res.get("data_gap") if isinstance(res.get("data_gap"), dict) else None
    if data_gap:
        insight = _build_missing_data_insight(data_gap)
        charts = []

    if fusion.narrative and insight:
        rag_sources = [h.get("citation", "") for h in (fusion.rag_answer or {}).get("hits", [])[:3] if h.get("citation")]
        insight = InsightResponse(
            summary=fusion.narrative,
            trends=insight.trends,
            anomalies=insight.anomalies,
            causes=insight.causes,
            actions=insight.actions,
            confidence=insight.confidence,
            data_sources=list(insight.data_sources) + rag_sources,
        )

    rag_hits_raw = (fusion.rag_answer or {}).get("hits", []) if fusion.rag_answer else []
    rag_hits = [RagSearchHit(**h) for h in rag_hits_raw]

    response = QueryResponse(
        query_id=query_id,
        question=res["question"],
        sql=res["sql"],
        columns=res["columns"],
        column_labels=res.get("column_labels") or field_labels(res["columns"]),
        rows=res["rows"],
        charts=charts,
        chart_config=charts[0] if charts else None,
        entity_resolutions=res.get("entity_resolutions", []),
        cached=res.get("cached", False),
        latency_ms=latency,
        insight=insight,
        query_mode="hybrid_sql_rag",
        planner=res.get("planner"),
        observability=None,
        debug_metadata=_build_debug_metadata(followup_context, res["sql"]),
        request_intent=request_intent,
        unit_metadata=build_unit_metadata(res["rows"], res["columns"]),
        user_id=str((access_context or {}).get("user_id") or ""),
        user_role=str((access_context or {}).get("role") or ""),
        decision=res.get("decision"),
        rag_hits=rag_hits,
        response_type="analytics",
    )
    response.observability = ObservabilitySummary(**observability) if isinstance(observability, dict) else observability

    session_context_store.record_turn(
        session_id=req.session_id, question=res["question"], sql=res["sql"],
        columns=res["columns"], rows=res["rows"],
        resolved_reference=(followup_context or {}).get("resolved_reference") if followup_context else None,
        planner=res.get("planner") or {},
    )
    _append_query_log(req, res.get("tables_used", []), latency, res.get("cached", False),
                      query_id=query_id, sql=res.get("sql", ""), query_mode="hybrid_sql_rag",
                      observability=observability, request_intent=request_intent,
                      postprocess_quality=_compute_postprocess_quality(insight=insight, charts=charts,
                                                                       request_intent=request_intent, data_gap=data_gap))
    _append_audit_log(query_id=query_id, access_context=access_context, session_id=req.session_id,
                      question=req.question, sql=res.get("sql", ""), tables_used=res.get("tables_used", []),
                      row_count=len(res.get("rows", []) or []), duration_ms=latency, status="success",
                      observability=observability, decision=getattr(response, "decision", None))
    return response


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


def _get_cost_summary_sync() -> dict[str, Any]:
    """D2: PM dashboard cost rollup, sourced from audit_log (D1 schema).

    Returns total cost / per-query cost / cost-by-tier for today and last 7d,
    plus decision-mode and cache-layer counts. All aggregations use
    SQLite-portable date math so demo/dev SQLite path works the same way.
    """
    return _ops_store().cost_summary()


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


def _get_feedback_summary_sync() -> dict[str, int | float]:
    return _ops_store().feedback_summary()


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


def _save_feedback_sync(req: FeedbackRequest, request: Request) -> FeedbackResponse:
    query_id = req.query_id.strip()
    log_item = _find_query_log_entry(query_id)
    session_hash = str(log_item.get("session_hash") or "")
    user_id = str(request.headers.get(settings.AUTH_USER_HEADER) or settings.DEFAULT_USER_ID).strip() or "anonymous"
    _ops_store().save_feedback(
        {
            "tenant_id": str(request.headers.get(settings.AUTH_ORG_HEADER) or "default").strip() or "default",
            "query_id": query_id,
            "session_id": session_hash,
            "question": str(log_item.get("question") or ""),
            "sql": str(log_item.get("sql") or ""),
            "rating": req.rating,
            "reason": req.reason,
            "user_id": user_id,
            "created_at": utcnow_iso(),
        }
    )
    if req.rating == "up" and settings.ENABLE_FEWSHOT_RETRIEVAL:
        if str(settings.LEARNING_STORE or "").strip().lower() == "postgres":
            promote_feedback_example_postgres(
                tenant_id=str(request.headers.get(settings.AUTH_ORG_HEADER) or "default").strip() or "default",
                query_id=query_id,
                question=str(log_item.get("question") or ""),
                sql=str(log_item.get("sql") or ""),
                tables_used=json.dumps(log_item.get("tables_used") or [], ensure_ascii=False),
                user_id=user_id,
            )
        else:
            conn = _connect_app_db()
            try:
                promote_feedback_example(
                    conn,
                    tenant_id=str(request.headers.get(settings.AUTH_ORG_HEADER) or "default").strip() or "default",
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
    await asyncio.to_thread(run_migrations, DB_PATH)
    await asyncio.to_thread(_ensure_pilot_tables)
    if str(settings.LEARNING_STORE or "").strip().lower() == "postgres":
        await asyncio.to_thread(ensure_postgres_learning_tables)
    if settings.ENABLE_RAG:
        await asyncio.to_thread(ensure_document_tables)
    await mdm_resolver.load_from_db(DB_PATH)
    if settings.ENABLE_FEWSHOT_RETRIEVAL:
        await asyncio.to_thread(_promote_recent_feedback_sync)
        _BACKGROUND_TASKS.append(asyncio.create_task(_feedback_promotion_loop()))
    if int(settings.AUDIT_RETENTION_DAYS or 0) > 0:
        _BACKGROUND_TASKS.append(asyncio.create_task(_audit_retention_loop()))
    logger.info("Backend initialized and ready")


@app.on_event("shutdown")
async def shutdown_event():
    from postgres_pool import close_all_pools
    await asyncio.to_thread(close_all_pools)

@app.api_route("/api/health", methods=["GET", "HEAD"])
async def health():
    return {"status": "ok"}


@app.get("/api/auth/status", response_model=AuthStatusResponse)
async def auth_status(request: Request):
    principal = getattr(request.state, "auth_principal", None)
    if isinstance(principal, AuthPrincipal):
        return AuthStatusResponse(
            authenticated=True,
            auth_enabled=bool(settings.AUTH_ENABLED),
            auth_mode=str(settings.AUTH_MODE or "header"),
            source=principal.source,
            user_id=principal.user_id,
            role=principal.role,
            department=principal.department,
            org_id=principal.org_id,
            email=principal.email,
        )
    return AuthStatusResponse(
        authenticated=False,
        auth_enabled=bool(settings.AUTH_ENABLED),
        auth_mode=str(settings.AUTH_MODE or "header"),
        source="anonymous",
        user_id="",
        role="",
        department="",
        org_id="default",
        email="",
    )


@app.post("/api/auth/post-signup", response_model=OrgSummaryResponse)
async def auth_post_signup(req: AuthPostSignupRequest, request: Request):
    _verify_api_key(request)
    org = await asyncio.to_thread(
        create_org_with_admin,
        user_id=req.user_id,
        user_email=str(req.email or ""),
        org_id=str(req.org_id or ""),
        org_name=str(req.org_name or ""),
        industry=req.industry,
        role=req.role,
        plan=req.plan,
    )
    return OrgSummaryResponse(**org)


@app.get("/api/billing/catalog", response_model=BillingStatusResponse)
async def billing_catalog():
    return BillingStatusResponse(**billing_status())


@app.post("/api/orgs/current/billing/selection", response_model=BillingPlanSelectionResponse)
async def current_org_billing_selection(req: BillingPlanSelectionRequest, request: Request):
    access_context = await _build_access_context(request)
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


@app.post("/api/orgs/current/billing/checkout-session", response_model=BillingCheckoutSessionResponse)
async def current_org_checkout_session(req: BillingCheckoutSessionRequest, request: Request):
    access_context = await _build_access_context(request)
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


@app.post("/api/orgs/current/billing/portal-session", response_model=BillingPortalSessionResponse)
async def current_org_portal_session(req: BillingPortalSessionRequest, request: Request):
    access_context = await _build_access_context(request)
    try:
        payload = await asyncio.to_thread(
            create_portal_session_scaffold,
            org_id=str(access_context.get("org_id") or "default"),
            return_url=str(req.return_url or ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return BillingPortalSessionResponse(**payload)


@app.get("/api/templates/catalog", response_model=TemplateCatalogResponse)
async def templates_catalog():
    return TemplateCatalogResponse(templates=template_catalog())


@app.get("/api/templates/{template_slug}/personas", response_model=PersonaListResponse)
async def list_template_personas(template_slug: str):
    safe = str(template_slug or "").strip().lower()
    if not safe or "/" in safe or ".." in safe:
        raise HTTPException(status_code=400, detail="Invalid template slug")
    from personas import load_personas

    return PersonaListResponse(
        template=safe,
        personas=[PersonaItem(**p) for p in load_personas(safe)],
    )


@app.get("/api/templates/{industry}/excel")
async def download_template_excel(industry: str):
    """Stream the Excel import template for a given industry template slug. F3.4."""
    from fastapi.responses import FileResponse

    safe = str(industry or "").strip().lower()
    if not safe or "/" in safe or ".." in safe:
        raise HTTPException(status_code=400, detail="Invalid industry slug")
    xlsx_path = (
        Path(__file__).resolve().parent.parent / "templates" / safe / "excel_template.xlsx"
    )
    if not xlsx_path.exists():
        raise HTTPException(status_code=404, detail=f"Excel template not found for '{safe}'")
    return FileResponse(
        path=str(xlsx_path),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=f"orca_template_{safe}.xlsx",
    )


@app.post("/api/billing/webhook", response_model=BillingWebhookResponse)
@app.post("/api/webhooks/stripe", response_model=BillingWebhookResponse)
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


@app.get("/api/orgs/current", response_model=OrgSummaryResponse)
async def current_org(request: Request):
    access_context = await _build_access_context(request)
    org = await asyncio.to_thread(get_org, str(access_context.get("org_id") or "default"))
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    return OrgSummaryResponse(**org)


@app.patch("/api/orgs/current", response_model=OrgSummaryResponse)
async def update_current_org(req: OrgProfileUpdateRequest, request: Request):
    access_context = await _build_access_context(request)
    org = await asyncio.to_thread(
        update_org_profile,
        org_id=str(access_context.get("org_id") or "default"),
        org_name=str(req.org_name or "") if req.org_name is not None else None,
        industry=str(req.industry or "") if req.industry is not None else None,
        company_size=str(req.company_size or "") if req.company_size is not None else None,
        country=str(req.country or "") if req.country is not None else None,
        phone=str(req.phone or "") if req.phone is not None else None,
        onboarding_completed=req.onboarding_completed,
    )
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    return OrgSummaryResponse(**org)


@app.patch("/api/orgs/current/vn-tax", response_model=OrgSummaryResponse)
async def update_current_org_vn_tax(req: VnTaxUpdateRequest, request: Request):
    access_context = await _build_access_context(request)
    org = await asyncio.to_thread(
        update_org_vn_tax,
        org_id=str(access_context.get("org_id") or "default"),
        vn_company_legal_name=req.vn_company_legal_name,
        vn_tax_code=req.vn_tax_code,
        vn_tax_address=req.vn_tax_address,
        vn_vat_rate=req.vn_vat_rate,
        vn_invoice_email=req.vn_invoice_email,
    )
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    return OrgSummaryResponse(**org)


@app.get("/api/orgs/current/usage", response_model=OrgUsageResponse)
async def current_org_usage(request: Request):
    access_context = await _build_access_context(request)
    usage = await asyncio.to_thread(org_usage_summary, str(access_context.get("org_id") or "default"))
    return OrgUsageResponse(**usage)


@app.get("/api/orgs/current/members", response_model=list[OrgMemberRecord])
async def current_org_members(request: Request):
    access_context = await _build_access_context(request)
    members = await asyncio.to_thread(list_org_members, str(access_context.get("org_id") or "default"))
    return [OrgMemberRecord(**member) for member in members]


@app.post("/api/orgs/current/members", response_model=OrgMemberRecord)
async def create_current_org_member(req: OrgMemberCreateRequest, request: Request):
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")
    seat_payload = seat_limit_status(org_id, prospective_user_id=req.user_id)
    if not seat_payload.get("allowed"):
        _raise_plan_limit_http(seat_payload)
    member = await asyncio.to_thread(
        add_org_member,
        org_id=org_id,
        user_id=req.user_id,
        user_email=str(req.user_email or ""),
        role=req.role,
        invited_by=str(access_context.get("user_id") or ""),
    )
    return OrgMemberRecord(**member)


@app.post("/api/orgs/current/template", response_model=OrgTemplateApplyResponse)
async def apply_current_org_template(req: OrgTemplateApplyRequest, request: Request):
    access_context = await _build_access_context(request)
    try:
        payload = await asyncio.to_thread(
            apply_template_to_org,
            org_id=str(access_context.get("org_id") or "default"),
            template_slug=req.template_slug,
            bootstrap_sample_corpus=bool(req.bootstrap_sample_corpus),
            mode=str(req.mode or "keep"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return OrgTemplateApplyResponse(**payload)


@app.post("/api/orgs/current/data/import-preview", response_model=DataImportPreviewResponse)
async def current_org_data_import_preview(
    request: Request,
    file: UploadFile = File(...),
):
    access_context = await _build_access_context(request)
    org = await asyncio.to_thread(get_org, str(access_context.get("org_id") or "default"))
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    raw = await file.read()
    filename = str(file.filename or "upload.xlsx").strip() or "upload.xlsx"

    with tempfile.TemporaryDirectory(prefix="orca-import-preview-") as temp_dir:
        temp_path = Path(temp_dir) / filename
        temp_path.write_bytes(raw)
        try:
            payload = await asyncio.to_thread(
                preview_import_source,
                source_path=temp_path,
                template=str(org.get("industry") or "heavy_industry"),
                file_name=filename,
                file_size_bytes=len(raw),
                plan=str(org.get("plan") or "trial"),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return DataImportPreviewResponse(**payload)


@app.post("/api/orgs/current/data/import", response_model=DataImportCommitResponse)
async def current_org_data_import(
    request: Request,
    file: UploadFile = File(...),
):
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    if str(settings.DATA_CONNECTOR or "").strip().lower() != "sqlite":
        raise HTTPException(status_code=501, detail="Full import commit is currently implemented for SQLite workspaces only.")

    raw = await file.read()
    filename = str(file.filename or "upload.xlsx").strip() or "upload.xlsx"
    template_slug = str(org.get("industry") or "heavy_industry")

    with tempfile.TemporaryDirectory(prefix="orca-import-commit-") as temp_dir:
        temp_path = Path(temp_dir) / filename
        temp_path.write_bytes(raw)
        try:
            preview = await asyncio.to_thread(
                preview_import_source,
                source_path=temp_path,
                template=template_slug,
                file_name=filename,
                file_size_bytes=len(raw),
                plan=str(org.get("plan") or "trial"),
            )
            dataset_db_path = build_dataset_db_path(org_id, template_slug, utcnow().strftime("%Y%m%d%H%M%S"))
            result = await asyncio.to_thread(
                import_excel,
                temp_path,
                dataset_db_path,
                template=template_slug,
                replace=True,
                backup=False,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    updated_org = await asyncio.to_thread(
        update_org_dataset_state,
        org_id=org_id,
        active_import_batch_id=result.batch_id,
        active_sqlite_db_path=result.db_path,
        active_import_source_path=result.source_path,
        active_imported_at=utcnow_iso(),
    )
    await mdm_resolver.load_from_db(result.db_path)
    return DataImportCommitResponse(
        org=OrgSummaryResponse(**(updated_org or org)),
        batch_id=result.batch_id,
        file_name=filename,
        file_size_bytes=len(raw),
        template_slug=template_slug,
        imported_tables=result.tables,
        warnings=result.warnings,
        activated=True,
        notes=[
            "Imported data was written into an org-isolated SQLite mart.",
            "Subsequent SQLite queries for this workspace now resolve against the imported mart automatically.",
            *preview.get("notes", []),
        ],
    )


@app.get("/api/orgs/current/definitions", response_model=OrgDefinitionsResponse)
async def current_org_definitions(request: Request):
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    payload = await asyncio.to_thread(
        get_org_definitions,
        org_id,
        str(org.get("industry") or "heavy_industry"),
    )
    return OrgDefinitionsResponse(**payload)


@app.patch("/api/orgs/current/definitions", response_model=OrgDefinitionsResponse)
async def update_current_org_definitions(req: OrgDefinitionsUpdateRequest, request: Request):
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    payload = await asyncio.to_thread(
        update_org_definitions,
        org_id=org_id,
        template_slug=str(org.get("industry") or "heavy_industry"),
        metric_updates=[item.model_dump(exclude_none=False) for item in req.metrics],
        column_updates=[item.model_dump(exclude_none=False) for item in req.columns],
    )
    return OrgDefinitionsResponse(**payload)


@app.post("/api/orgs/current/definitions/auto-suggest", response_model=DefinitionsAutoSuggestResponse)
async def definitions_auto_suggest(req: DefinitionsAutoSuggestRequest, request: Request):
    """LLM-based column description generator (F4.3).

    Uses gpt-4o-mini to suggest a business-friendly description for a given
    table.column, optionally seeded with up to 5 sample values.
    Rate limit: 50 calls/org/day enforced via usage_metrics.
    Degrades to an empty suggestion when OPENAI_API_KEY is absent.
    """
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")

    table = str(req.table_name or "").strip()
    column = str(req.column_name or "").strip()
    if not table or not column:
        raise HTTPException(status_code=400, detail="table_name and column_name are required")

    # Daily rate-limit: 50 calls/org (prevent LLM cost blowout)
    _DAILY_AUTO_SUGGEST_LIMIT = 50
    _rate_key = f"auto_suggest_daily:{org_id}"
    today_count = int(cache.get(_rate_key) or 0)
    if today_count >= _DAILY_AUTO_SUGGEST_LIMIT:
        return DefinitionsAutoSuggestResponse(
            table_name=table,
            column_name=column,
            suggested_description="",
            rate_limited=True,
        )

    api_key = str(getattr(settings, "OPENAI_API_KEY", "") or "").strip()
    if not api_key.startswith("sk-"):
        return DefinitionsAutoSuggestResponse(
            table_name=table, column_name=column, suggested_description=""
        )

    samples_str = ""
    if req.sample_values:
        samples_str = "\nSample values: " + ", ".join(str(v) for v in req.sample_values[:5])

    prompt = (
        f"You are a data analyst writing documentation for a Vietnamese enterprise analytics platform.\n"
        f"Write a concise business description (1–2 sentences, in Vietnamese) for the following database column:\n\n"
        f"Table: {table}\nColumn: {column}{samples_str}\n\n"
        f"Description:"
    )

    def _call_llm() -> str:
        try:
            from openai import OpenAI
            client = OpenAI(api_key=api_key)
            resp = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                max_tokens=150,
                temperature=0.3,
            )
            return (resp.choices[0].message.content or "").strip()
        except Exception:
            return ""

    suggestion = await asyncio.to_thread(_call_llm)

    # Increment daily counter (TTL = seconds until midnight)
    import datetime as _dt
    now = _dt.datetime.utcnow()
    seconds_left = int((_dt.datetime(now.year, now.month, now.day) + _dt.timedelta(days=1) - now).total_seconds())
    cache.set(_rate_key, today_count + 1, expire=max(seconds_left, 60))

    return DefinitionsAutoSuggestResponse(
        table_name=table,
        column_name=column,
        suggested_description=suggestion,
    )


@app.get("/api/orgs/current/semantic", response_model=SemanticOverrideResponse)
async def get_current_org_semantic(request: Request):
    """C4.1 — Return latest semantic override YAML + version history."""
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")
    from semantic_overrides import load_latest_override, list_override_versions
    import yaml as _yaml
    payload = await asyncio.to_thread(load_latest_override, org_id)
    history = await asyncio.to_thread(list_override_versions, org_id)
    try:
        override_yaml = _yaml.safe_dump(payload, sort_keys=False, allow_unicode=True) if payload else ""
    except Exception:
        override_yaml = ""
    latest_version = history[0]["version"] if history else None
    return SemanticOverrideResponse(
        org_id=org_id,
        override_yaml=override_yaml,
        version=latest_version,
        history=history,
    )


@app.put("/api/orgs/current/semantic", response_model=SemanticOverrideResponse)
async def put_current_org_semantic(req: SemanticOverrideSaveRequest, request: Request):
    """C4.1 — Save a new semantic override version; atomic, prunes history to 10."""
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")
    user_id = str(access_context.get("user_id") or "")
    from semantic_overrides import save_semantic_override, load_latest_override, list_override_versions
    import yaml as _yaml
    # Validate YAML before saving
    try:
        parsed = _yaml.safe_load(req.override_yaml or "")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid YAML: {exc}") from exc
    if parsed is not None and not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail="Override YAML must be a mapping (dict) at root level")
    await asyncio.to_thread(
        save_semantic_override,
        org_id,
        req.template or "heavy_industry",
        req.override_yaml or "",
        updated_by=req.updated_by or user_id,
    )
    payload = await asyncio.to_thread(load_latest_override, org_id)
    history = await asyncio.to_thread(list_override_versions, org_id)
    try:
        override_yaml = _yaml.safe_dump(payload, sort_keys=False, allow_unicode=True) if payload else ""
    except Exception:
        override_yaml = req.override_yaml or ""
    latest_version = history[0]["version"] if history else None
    return SemanticOverrideResponse(
        org_id=org_id,
        override_yaml=override_yaml,
        version=latest_version,
        history=history,
    )


@app.get("/api/orgs/current/export", response_model=OrgDataExportResponse)
async def current_org_export(request: Request, mask_pii: bool = False):
    access_context = await _build_access_context(request)
    # SEC-12.1 / P4: only admins may export full org data
    if str(access_context.get("role") or "").strip().lower() not in {"admin", "owner"}:
        raise HTTPException(status_code=403, detail="Only admins can export org data")
    export = await asyncio.to_thread(
        export_org_bundle,
        org_id=str(access_context.get("org_id") or "default"),
        mask_pii=bool(mask_pii),
    )
    return OrgDataExportResponse(**export)


@app.delete("/api/orgs/current", response_model=OrgDeleteResponse)
async def current_org_delete(request: Request):
    access_context = await _build_access_context(request)
    # SEC-12.1 / P4: only admins may delete org data
    if str(access_context.get("role") or "").strip().lower() not in {"admin", "owner"}:
        raise HTTPException(status_code=403, detail="Only admins can delete org data")
    deleted = await asyncio.to_thread(
        delete_org_bundle,
        org_id=str(access_context.get("org_id") or "default"),
    )
    return OrgDeleteResponse(**deleted)


@app.post("/api/orgs/current/audit/prune")
async def current_org_audit_prune(request: Request, dry_run: bool = False):
    """C7.6 — Prune audit_log rows older than the org's retention window (floor: 90 days)."""
    access_context = await _build_access_context(request)
    if str((access_context or {}).get("role") or "") not in {"admin", "owner"}:
        raise HTTPException(status_code=403, detail="Admin role required to prune audit log.")
    result = await asyncio.to_thread(
        prune_audit_log,
        org_id=str((access_context or {}).get("org_id") or "default"),
        dry_run=bool(dry_run),
    )
    return result


@app.post("/api/privacy/mask", response_model=PrivacyMaskResponse)
async def privacy_mask(req: PrivacyMaskRequest):
    payload = pii_mask_payload(req.text, placeholder=req.placeholder)
    return PrivacyMaskResponse(**payload)


@app.get("/api/ops/summary")
async def ops_summary():
    _reject_public_demo_admin_access()
    raw_items = _read_recent_logs(200)
    summary = _build_logs_summary(raw_items)
    connector = build_data_connector(DB_PATH)
    connector_ok = await connector.test_connection()
    return {
        "summary": summary.model_dump(),
        "data_connector": settings.DATA_CONNECTOR,
        "connector_ok": connector_ok,
        "conversation_store": settings.CONVERSATION_STORE,
        "operations_store": operations_store_type(),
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
                    learned = [k for k, v in sorted_qs]
                    return {"suggestions": _sanitize_query_suggestions(learned)}
        except Exception:
            pass

    return {"suggestions": _sanitize_query_suggestions([])}


@app.get("/api/logs", response_model=LogsResponse)
async def get_logs(limit: int = 30):
    _reject_public_demo_admin_access()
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
        _verify_api_key(request)
        _check_feedback_rate_limit(request)
        await asyncio.to_thread(_ensure_feedback_tables)
        return await asyncio.to_thread(_save_feedback_sync, req, request)
    except HTTPException:
        raise
    except Exception:
        logger.exception("Failed to save feedback")
        raise HTTPException(status_code=500, detail="Could not save feedback")


@app.post("/api/evals/run")
async def run_evals_endpoint():
    _reject_public_demo_admin_access()
    try:
        return await run_all_evals(DB_PATH)
    except RuntimeError as e:
        status_code, detail = _map_runtime_error(str(e))
        raise HTTPException(status_code=status_code, detail=detail)
    except Exception:
        logger.exception("Failed to run eval suites")
        raise HTTPException(status_code=500, detail="Could not run eval suites")


@app.post("/api/rag/search", response_model=RagSearchResponse)
async def rag_search(req: RagSearchRequest, request: Request):
    if not settings.ENABLE_RAG:
        raise HTTPException(status_code=503, detail="RAG is not enabled")
    access_context = await _build_access_context(request)
    department = req.department or str(access_context.get("department") or "")
    policy = access_context.get("policy") if isinstance(access_context, dict) else {}
    scoped_projects = req.project_ids or (policy or {}).get("project", [])
    hits = await asyncio.to_thread(
        search_documents,
        req.question,
        top_k=req.top_k,
        doc_types=req.doc_types,
        department=department,
        project_ids=scoped_projects,
    )
    return RagSearchResponse(question=req.question, hits=hits)

@app.post("/api/query", response_model=QueryResponse | PublicQueryResponse)
async def query(req: QueryRequest, request: Request):
    client_ip = _extract_forwarded_ip(request)
    _enforce_public_demo_query_quota(request)
    query_id = _new_query_id()
    access_context = await _build_access_context(request)
    _check_rate_limit(req, client_ip, user_id=str(access_context.get("user_id") or ""))
    _enforce_workspace_query_limit(req=req, access_context=access_context, query_id=query_id)
    await asyncio.to_thread(_enforce_subscription_active, access_context)
    start = time.time()
    trace_id = begin_trace(req.question, req.session_id)
    trace_token = activate_trace(trace_id)
    from personas import set_current_persona_id, reset_current_persona_id
    persona_token = set_current_persona_id(req.persona_id or "")
    try:
        request_intent = classify_request_intent(req.question)
        followup_context = session_context_store.get_followup_context(req.session_id, req.question)

        # C5.2: Hybrid mode — run SQL + RAG in parallel when intent straddles both
        if request_intent.hybrid_mode and request_intent.request_intent in {"analytics_query", "document_lookup"}:
            query_db_path = _resolve_query_db_path(access_context)
            await mdm_resolver.load_from_db(query_db_path)
            response = await _handle_hybrid_query(
                req=req, request_intent=request_intent, start=start, trace_id=trace_id,
                query_id=query_id, access_context=access_context,
                followup_context=followup_context, query_db_path=query_db_path,
            )
            return _serialize_query_response(response)

        if request_intent.request_intent == "document_lookup":
            response = await _handle_document_lookup(
                req=req,
                request_intent=request_intent,
                start=start,
                trace_id=trace_id,
                query_id=query_id,
                access_context=access_context,
            )
            return _serialize_query_response(response)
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
            return _serialize_query_response(response)

        ambiguity = (followup_context or {}).get("ambiguity") or {}
        if isinstance(ambiguity, dict) and ambiguity.get("requires_clarification"):
            raise HTTPException(status_code=409, detail=_clarification_prompt_from_ambiguity(ambiguity))

        sql_started = time.perf_counter()
        query_db_path = _resolve_query_db_path(access_context)
        await mdm_resolver.load_from_db(query_db_path)
        try:
            res = await asyncio.wait_for(
                _run_pipeline_with_access(req.question, query_db_path, followup_context, access_context),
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
        data_gap = res.get("data_gap") if isinstance(res.get("data_gap"), dict) else None
        if data_gap:
            insight = _build_missing_data_insight(data_gap)
            charts = []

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
            postprocess_quality=_compute_postprocess_quality(
                insight=insight,
                charts=charts,
                request_intent=request_intent,
                data_gap=data_gap,
            ),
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
            observability=observability,
            decision=getattr(response, "decision", None),
            cache_layer=("cache" if res.get("from_cache") else (
                "semantic_cache" if res.get("semantic_sql_cache_hit") else (
                    "fewshot" if res.get("few_shot_examples_used") else ""
                )
            )),
        )
        _emit_runtime_alerts(
            correction_attempts=int(res.get("correction_attempts", 0) or 0),
            correction_reasons=res.get("correction_reasons", []),
        )

        return _serialize_query_response(response)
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
        raise _public_http_exception(HTTPException(status_code=400, detail=str(e)))
    except HTTPException as exc:
        abort_trace(trace_id)
        raise _public_http_exception(exc)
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
        raise _public_http_exception(HTTPException(status_code=status_code, detail=detail))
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
        raise _public_http_exception(HTTPException(status_code=500, detail="Internal server error"))
    finally:
        reset_current_persona_id(persona_token)
        reset_trace(trace_token)


@app.post("/api/query/stream")
async def query_stream(req: QueryRequest, request: Request):
    client_ip = _extract_forwarded_ip(request)
    _enforce_public_demo_query_quota(request)
    query_id = _new_query_id()
    access_context = await _build_access_context(request)
    _check_rate_limit(req, client_ip, user_id=str(access_context.get("user_id") or ""))
    _enforce_workspace_query_limit(req=req, access_context=access_context, query_id=query_id)
    await asyncio.to_thread(_enforce_subscription_active, access_context)

    async def event_generator():
        start = time.time()
        trace_id = begin_trace(req.question, req.session_id)
        trace_token = activate_trace(trace_id)
        from personas import set_current_persona_id, reset_current_persona_id
        persona_token = set_current_persona_id(req.persona_id or "")
        try:
            request_intent = classify_request_intent(req.question)
            sanitized_request_intent = _sanitize_public_request_intent(request_intent)
            yield _sse_envelope(
                "request_intent",
                {
                    "request_intent": (
                        sanitized_request_intent.model_dump()
                        if settings.PUBLIC_DEMO_MODE and sanitized_request_intent
                        else request_intent.model_dump()
                    )
                },
            )
            followup_context = session_context_store.get_followup_context(req.session_id, req.question)

            # C5.2: Hybrid mode — parallel SQL+RAG via SSE done envelope
            if request_intent.hybrid_mode and request_intent.request_intent in {"analytics_query", "document_lookup"}:
                query_db_path = _resolve_query_db_path(access_context)
                await mdm_resolver.load_from_db(query_db_path)
                response = await _handle_hybrid_query(
                    req=req, request_intent=request_intent, start=start, trace_id=trace_id,
                    query_id=query_id, access_context=access_context,
                    followup_context=followup_context, query_db_path=query_db_path,
                )
                yield _sse_envelope("message", {"message": response.direct_response or (response.insight.summary if response.insight else "")})
                yield _sse_envelope("done", {"response": _serialize_query_response(response).model_dump()})
                return

            if request_intent.request_intent == "document_lookup":
                response = await _handle_document_lookup(
                    req=req,
                    request_intent=request_intent,
                    start=start,
                    trace_id=trace_id,
                    query_id=query_id,
                    access_context=access_context,
                )
                yield _sse_envelope("message", {"message": response.direct_response or ""})
                yield _sse_envelope("done", {"response": _serialize_query_response(response).model_dump()})
                return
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
                    postprocess_quality=_compute_postprocess_quality(
                        insight=response.insight,
                        charts=response.charts,
                        request_intent=request_intent,
                    ),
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
                yield _sse_envelope("done", {"response": _serialize_query_response(response).model_dump()})
                return

            ambiguity = (followup_context or {}).get("ambiguity") or {}
            if isinstance(ambiguity, dict) and ambiguity.get("requires_clarification"):
                yield _sse_envelope(
                    "error",
                    _public_error_payload(409, _clarification_prompt_from_ambiguity(ambiguity), options=_clarification_detail_from_ambiguity(ambiguity).get("options")),
                )
                return

            sql_started = time.perf_counter()
            query_db_path = _resolve_query_db_path(access_context)
            await mdm_resolver.load_from_db(query_db_path)
            try:
                res = await asyncio.wait_for(
                    _run_pipeline_with_access(req.question, query_db_path, followup_context, access_context),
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

            if settings.PUBLIC_DEMO_MODE:
                table_payload = {
                    "query_id": query_id,
                    "question": _mask_public_identifier_text(res["question"]),
                    "columns": _sanitize_public_columns(res["columns"]),
                    "column_labels": _sanitize_public_column_labels(res.get("column_labels") or field_labels(res["columns"])),
                    "rows": _sanitize_public_rows(res["rows"]),
                    "cached": res.get("cached", False),
                    "latency_ms": sql_stage_latency,
                    "query_mode": res.get("query_mode"),
                    "request_intent": sanitized_request_intent.model_dump() if sanitized_request_intent else request_intent.model_dump(),
                    "response_type": "analytics",
                }
            else:
                table_payload = {
                    "query_id": query_id,
                    "question": res["question"],
                    "columns": res["columns"],
                    "column_labels": res.get("column_labels") or field_labels(res["columns"]),
                    "rows": res["rows"],
                    "cached": res.get("cached", False),
                    "latency_ms": sql_stage_latency,
                    "query_mode": res.get("query_mode"),
                    "request_intent": request_intent.model_dump(),
                    "response_type": "analytics",
                }
                table_payload.update(
                    {
                        "sql": res["sql"],
                        "entity_resolutions": res["entity_resolutions"],
                        "planner": res.get("planner"),
                        "debug_metadata": _build_debug_metadata(followup_context, res["sql"]),
                        "observability": get_trace_summary(trace_id, total_latency_ms=sql_stage_latency).model_dump(),
                        "unit_metadata": {key: unit.model_dump() for key, unit in build_unit_metadata(res["rows"], res["columns"]).items()},
                        "user_id": str(access_context.get("user_id") or ""),
                        "user_role": str(access_context.get("role") or ""),
                        "rbac_filters_applied": res.get("rbac_filters_applied", []),
                        "decision": res.get("decision"),
                    }
                )
            yield _sse_envelope("table", table_payload)

            insight, charts = await _resolve_postprocess_results(
                question=req.question,
                sql=res["sql"],
                rows=res["rows"],
                columns=res["columns"],
                tables_used=res.get("tables_used", []),
            )
            data_gap = res.get("data_gap") if isinstance(res.get("data_gap"), dict) else None
            if data_gap:
                insight = _build_missing_data_insight(data_gap)
                charts = []

            streamed_insight = _sanitize_public_insight(insight) if settings.PUBLIC_DEMO_MODE else insight
            yield _sse_envelope("insight", {"insight": streamed_insight.model_dump()})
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
                postprocess_quality=_compute_postprocess_quality(
                    insight=insight,
                    charts=charts,
                    request_intent=request_intent,
                    data_gap=data_gap,
                ),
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
                observability=observability,
                decision=res.get("decision"),
                cache_layer=("cache" if res.get("from_cache") else (
                    "semantic_cache" if res.get("semantic_sql_cache_hit") else (
                        "fewshot" if res.get("few_shot_examples_used") else ""
                    )
                )),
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
            yield _sse_envelope("done", {"response": _serialize_query_response(done_response).model_dump()})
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
            yield _sse_envelope("error", _public_error_payload(400, str(e)))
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
            yield _sse_envelope("error", _public_error_payload(status_code, detail))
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
            yield _sse_envelope("error", _public_error_payload(500, "Internal server error"))
        finally:
            reset_current_persona_id(persona_token)
            reset_trace(trace_token)

    return StreamingResponse(event_generator(), media_type="text/event-stream")

@app.post("/api/tasks")
async def create_task(req: TaskRequest):
    _reject_public_demo_admin_access()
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
        now = utcnow_iso()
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
        now = utcnow_iso()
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
    _reject_public_demo_admin_access()
    sessions = await asyncio.to_thread(_list_sessions_sync)
    return ChatSessionListResponse(sessions=sessions)


@app.get("/api/sessions/{session_id}", response_model=ChatSessionDetail)
async def get_chat_session(session_id: str):
    _reject_public_demo_admin_access()
    detail = await asyncio.to_thread(_get_session_sync, session_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Session not found")
    return detail


@app.post("/api/sessions", response_model=ChatSessionDetail)
async def upsert_chat_session(req: ChatSessionUpsertRequest):
    _reject_public_demo_admin_access()
    return await asyncio.to_thread(_upsert_session_sync, req)


@app.patch("/api/sessions/{session_id}", response_model=ChatSessionSummary)
async def rename_chat_session(session_id: str, req: ChatSessionRenameRequest):
    _reject_public_demo_admin_access()
    summary = await asyncio.to_thread(_rename_session_sync, session_id, req.title)
    if not summary:
        raise HTTPException(status_code=404, detail="Session not found")
    return summary


@app.delete("/api/sessions/{session_id}", status_code=204)
async def delete_chat_session(session_id: str):
    _reject_public_demo_admin_access()
    deleted = await asyncio.to_thread(_delete_session_sync, session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Session not found")
    return None


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=settings.BACKEND_PORT)
