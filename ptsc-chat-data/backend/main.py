"""ORCA backend composition root.

`main.py` owns FastAPI app construction, middleware, lifecycle, and router
mounting. All route handlers live in `backend/routers/<domain>.py`; shared
helpers live in `backend/routers/_*.py`.

Several symbols are re-exported below for backward compatibility with tests
that patch `main.X` directly (DB_PATH, _RATE_LIMIT_EVENTS, _append_query_log,
etc.). Query-pipeline tests should patch the canonical modules instead of
`main.py`. See `docs/refactor/main-router-split-plan.md` and ADR-013.
"""

from __future__ import annotations

import asyncio
import json  # noqa: F401 (re-exported for tests that import json via main)
import logging
import sqlite3  # noqa: F401 (re-exported for tests that import sqlite3 via main)
import sys
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from config import settings

# Sentry — init before app creation so all errors are captured
if settings.SENTRY_DSN:
    import sentry_sdk
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    from sentry_sdk.integrations.starlette import StarletteIntegration

    # Drop expected, benign noise so it never pages or burns quota. Matched as
    # exact substrings against the exception value / log message. Defensive: any
    # unexpected event shape falls through and the event is KEPT (we never want
    # the filter to swallow a real error). See docs/runbook/sentry-failloud-net.md.
    _SENTRY_DROP_SUBSTRINGS = (
        "JWT verification failed: Signature has expired",  # expired client token — expected
    )

    def _sentry_before_send(event, hint):
        try:
            haystacks = [
                exc.get("value") or ""
                for exc in (event.get("exception") or {}).get("values") or []
            ]
            haystacks.append((event.get("logentry") or {}).get("message") or "")
            haystacks.append(event.get("message") or "")
            blob = "\n".join(h for h in haystacks if h)
            if any(s in blob for s in _SENTRY_DROP_SUBSTRINGS):
                return None
        except Exception:
            pass
        return event

    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.SENTRY_ENVIRONMENT,
        traces_sample_rate=settings.SENTRY_TRACES_SAMPLE_RATE,
        integrations=[StarletteIntegration(), FastApiIntegration()],
        before_send=_sentry_before_send,
    )

from auth import get_header_value, hydrate_principal_membership, resolve_request_principal
from conversation_store import build_conversation_state_store
from document_store import ensure_document_tables
from evals import get_latest_eval_result, run_all_evals  # noqa: F401 (re-exported for tests)
from learning_store import ensure_postgres_learning_tables
from mdm import mdm_resolver
from mock_data import init_db
from observability import utcnow_iso  # noqa: F401 (used by re-exported helpers historically)
from request_context import RequestContext, reset_request_context, set_request_context
from request_intent import classify_request_intent  # noqa: F401 (re-exported for tests)
from sqlite_migrations import run_migrations

# Helpers extracted into router-aware modules; re-exported so tests patching
# `main.X` continue to work without changes.
from routers._deps import (  # noqa: F401
    _RATE_LIMIT_EVENTS,
    FINANCE_ROLES,
    _build_access_context,
    _check_bucket_rate_limit,
    _check_feedback_rate_limit,
    _check_rate_limit,
    _connect_app_db,
    _enforce_public_demo_query_quota,
    _enforce_subscription_active,
    _enforce_trial_query_access,
    _enforce_workspace_query_limit,
    _ensure_feedback_tables,
    _ensure_pilot_tables,
    _extract_forwarded_ip,
    _get_pilot_user,
    _get_user_policy_sync,
    _new_query_id,
    _ops_store,
    _raise_plan_limit_http,
    _rate_limit_key,
    _reject_public_demo_admin_access,
    _verify_api_key,
)
from routers._audit import (  # noqa: F401
    _ALERT_STATE,
    _append_audit_log,
    _append_query_log,
    _audit_retention_loop,
    _count_planner_llm_calls,
    _emit_runtime_alerts,
    _extract_observability_audit_fields,
    _feedback_promotion_loop,
    _find_query_log_entry,
    _promote_recent_feedback_sync,
    _purge_audit_log_sync,
    _read_recent_logs,
)
from routers._public import (  # noqa: F401
    _is_public_internal_id_field,
    _map_runtime_error,
    _mask_public_identifier_text,
    _public_error_payload,
    _public_http_exception,
    _sanitize_public_column_labels,
    _sanitize_public_columns,
    _sanitize_public_insight,
    _sanitize_public_rag_hits,
    _sanitize_public_record,
    _sanitize_public_request_intent,
    _sanitize_public_rows,
    _serialize_query_response,
    _to_public_query_response,
)
from routers._query_pipeline import (  # noqa: F401
    _build_debug_metadata,
    _build_direct_query_response,
    _build_missing_data_insight,
    _build_rag_query_response,
    _clarification_detail_from_ambiguity,
    _clarification_prompt_from_ambiguity,
    _collect_insight_text,
    _compute_postprocess_quality,
    _entity_vi_label,
    _handle_document_lookup as __handle_document_lookup,
    _handle_hybrid_query as __handle_hybrid_query,
    _has_renderable_insight,
    _resolve_postprocess_results as _pipeline_resolve_postprocess_results,
    _resolve_query_db_path,
    _run_pipeline_with_access as _pipeline_run_pipeline_with_access,
    _sse_envelope,
)
from routers.ops import (  # noqa: F401 (re-export for tests calling main.get_logs etc.)
    _get_cost_summary_sync,
    _get_feedback_summary_sync,
    get_logs,
    run_evals_endpoint,
)

from routers import (
    agents as _agents_router,
    artifacts as _artifacts_router,
    auth as _auth_router,
    billing as _billing_router,
    briefings as _briefings_router,
    feedback as _feedback_router,
    health as _health_router,
    internal as _internal_router,
    invites as _invites_router,
    ops as _ops_router,
    org_memory as _org_memory_router,
    orgs as _orgs_router,
    privacy as _privacy_router,
    query as _query_router,
    sessions as _sessions_router,
    templates as _templates_router,
    user_memory as _user_memory_router,
    users as _users_router,
)

logger = logging.getLogger(__name__)


def _configure_app_logging() -> None:
    """Make application-level ``logger.info()`` reach stdout (→ Railway logs).

    Uvicorn configures only its own named loggers (``uvicorn`` / ``uvicorn.access``
    / ``uvicorn.error``) and leaves the ROOT logger unconfigured, so module-level
    ``logging.getLogger(__name__).info(...)`` calls fall through to Python's
    last-resort handler (WARNING+ to stderr) and INFO is silently dropped — which
    is why the ``chart_drill:`` diagnostics never appeared in prod logs. Set the
    root logger to INFO and attach a single stdout StreamHandler when none exists
    (idempotent; in tests an existing handler — e.g. pytest's caplog — is left
    untouched so capture still works)."""
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not any(isinstance(h, logging.StreamHandler) for h in root.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        root.addHandler(handler)


def _fastapi_docs_kwargs() -> dict[str, str | None]:
    if settings.PRODUCTION_MODE:
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {}


app = FastAPI(title="ORCA Chat-to-Data API", **_fastapi_docs_kwargs())

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class _SecurityAndErrorMiddleware:
    """Pure-ASGI replacement for the former BaseHTTPMiddleware security-headers handler.

    BaseHTTPMiddleware wraps ``call_next`` in an anyio TaskGroup, so exceptions
    that escape route handlers surface as BaseExceptionGroup or CancelledError
    (both BaseException subclasses) — invisible to ``except Exception``.  A
    pure-ASGI middleware receives the inner app's exceptions directly without
    that TaskGroup layer, so ``except Exception`` works as intended.
    """

    __slots__ = ("app",)

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def _send(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                headers = list(message.get("headers") or [])
                headers += [
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                    (b"x-xss-protection", b"0"),
                ]
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, _send)
        except Exception as exc:  # pragma: no cover
            if response_started:
                raise  # headers already flushed; cannot start a new response
            _logger = logging.getLogger(__name__)
            _logger.exception(
                "Unhandled exception escaped route handler: %s",
                scope.get("path", ""),
            )
            if settings.SENTRY_DSN:
                import sentry_sdk as _sentry
                _sentry.capture_exception(exc)
            body = b'{"detail":"Internal server error"}'
            await send({
                "type": "http.response.start",
                "status": 500,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                ],
            })
            await send({"type": "http.response.body", "body": body})


app.add_middleware(_SecurityAndErrorMiddleware)


DB_PATH = settings.DB_PATH
session_context_store = build_conversation_state_store(
    store_type=settings.CONVERSATION_STORE,
    redis_url=settings.REDIS_URL,
    session_ttl_seconds=settings.SESSION_TTL_SECONDS,
    clarify_confidence_threshold=settings.AMBIGUITY_CLARIFY_CONFIDENCE_THRESHOLD,
    clarify_confidence_gap_threshold=settings.AMBIGUITY_CONFIDENCE_GAP_THRESHOLD,
)
_BACKGROUND_TASKS: list[asyncio.Task] = []


@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    try:
        principal = resolve_request_principal(request)
        principal = hydrate_principal_membership(principal)
    except HTTPException:
        # Expected auth outcome (e.g. expired or absent JWT). Continue as
        # anonymous — the route's own auth dependency returns the proper 401.
        # Deliberately NOT logged as an error: this fires routinely every time
        # a user's 1h access token expires and would otherwise flood Sentry.
        principal = None
    except Exception:
        # Unexpected infra failure (e.g. Postgres pool timeout on startup).
        # Continue as anonymous rather than letting the exception escape into
        # Starlette's anyio task group where it becomes "No response returned."
        logging.getLogger(__name__).exception(
            "Principal resolution failed for %s — continuing as anonymous", request.url.path
        )
        principal = None
    request.state.auth_principal = principal
    ctx = RequestContext(
        org_id=(principal.org_id if principal else (str(get_header_value(request, settings.AUTH_ORG_HEADER, "default") or "default").strip() or "default")),
        user_id=(principal.user_id if principal else (str(get_header_value(request, settings.AUTH_USER_HEADER, settings.DEFAULT_USER_ID) or settings.DEFAULT_USER_ID).strip() or "anonymous")),
        role=(principal.role if principal else str(get_header_value(request, settings.AUTH_ROLE_HEADER, settings.DEFAULT_USER_ROLE) or settings.DEFAULT_USER_ROLE).strip()),
        department=(principal.department if principal else str(get_header_value(request, settings.AUTH_DEPARTMENT_HEADER, "") or "").strip()),
    )
    token = set_request_context(ctx)
    # Per-request org cache: collapses the 4-5 get_org() reads in one request to a
    # single DB hit. Scoped to this request only (no cross-request staleness).
    from org_store import begin_request_org_cache, end_request_org_cache
    org_cache_token = begin_request_org_cache()
    if settings.SENTRY_DSN:
        import sentry_sdk as _sentry
        _sentry.set_tag("org_id", ctx.org_id)
        _sentry.set_user({"id": ctx.user_id, "org_id": ctx.org_id})
    try:
        return await call_next(request)
    finally:
        end_request_org_cache(org_cache_token)
        reset_request_context(token)


# ----------------------------------------------------------------------------
# Compat wrappers — kept here so routers/query.py can lazy-import `main` without
# pulling router-local state into tests. Query-pipeline tests should patch the
# canonical modules (`sql_engine`, `insight`) rather than `main.py`.
# ----------------------------------------------------------------------------

async def _run_pipeline_with_access(
    question: str,
    db_path: str,
    followup_context: dict[str, Any] | None,
    access_context: dict[str, Any],
) -> dict[str, Any]:
    return await _pipeline_run_pipeline_with_access(
        question=question,
        db_path=db_path,
        followup_context=followup_context,
        access_context=access_context,
    )


async def _resolve_postprocess_results(
    *,
    question: str,
    sql: str,
    rows: list[dict[str, Any]],
    columns: list[str],
    tables_used: list[str],
    planner: dict[str, Any] | None = None,
):
    return await _pipeline_resolve_postprocess_results(
        question=question,
        sql=sql,
        rows=rows,
        columns=columns,
        tables_used=tables_used,
        planner=planner,
    )


async def _handle_document_lookup(*, req, request_intent, start, trace_id, query_id, access_context):
    return await __handle_document_lookup(
        req=req, request_intent=request_intent,
        start=start, trace_id=trace_id, query_id=query_id,
        access_context=access_context,
        session_context_store=session_context_store,
    )


async def _handle_hybrid_query(*, req, request_intent, start, trace_id, query_id, access_context, followup_context, query_db_path):
    return await __handle_hybrid_query(
        req=req, request_intent=request_intent,
        start=start, trace_id=trace_id, query_id=query_id,
        access_context=access_context,
        followup_context=followup_context,
        query_db_path=query_db_path,
        session_context_store=session_context_store,
    )


# ----------------------------------------------------------------------------
# Lifecycle
# ----------------------------------------------------------------------------

@app.on_event("startup")
async def startup_event():
    _configure_app_logging()
    settings.validate_runtime_settings()
    settings.validate_required_settings()
    await init_db(DB_PATH)
    await asyncio.to_thread(run_migrations, DB_PATH)
    # M4: apply per-tenant Postgres schema patches (idempotent, no-op on SQLite)
    from tenant_provisioner import apply_postgres_tenant_patches
    await asyncio.to_thread(apply_postgres_tenant_patches)
    # Security: enable RLS on all public tables so Supabase PostgREST can't expose
    # them to the public anon key (idempotent, fail-open, no-op on SQLite).
    from rls_guard import enforce_public_rls
    await asyncio.to_thread(enforce_public_rls)
    # ADR-019: structural lock — a DDL event trigger makes creating a control-plane
    # table inside a tenant org_<tenant> schema impossible, plus a fail-loud detector
    # for any pre-existing shadow (idempotent, fail-open, no-op on SQLite).
    from control_plane_guard import install_control_plane_shadow_guard, warn_control_plane_shadows
    await asyncio.to_thread(install_control_plane_shadow_guard)
    await asyncio.to_thread(warn_control_plane_shadows)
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


# ----------------------------------------------------------------------------
# Mount routers
# ----------------------------------------------------------------------------

app.include_router(_health_router.router)
app.include_router(_agents_router.router)
app.include_router(_artifacts_router.router)
app.include_router(_auth_router.router)
app.include_router(_billing_router.router)
app.include_router(_briefings_router.router)
app.include_router(_internal_router.router)
app.include_router(_invites_router.router)
app.include_router(_org_memory_router.router)
app.include_router(_user_memory_router.router)
app.include_router(_templates_router.router)
app.include_router(_orgs_router.router)
app.include_router(_privacy_router.router)
app.include_router(_ops_router.router)
app.include_router(_feedback_router.router)
app.include_router(_query_router.router)
app.include_router(_sessions_router.router)
app.include_router(_users_router.router)


if settings.MCP_GATEWAY_ENABLED:
    from mcp.gateway import mcp_app
    app.mount("/mcp/v1", mcp_app)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=settings.BACKEND_PORT)
