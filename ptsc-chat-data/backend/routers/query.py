"""Chat-to-data query endpoints: POST /api/query, /api/query/stream, /api/tasks, /api/rag/search.

Pipeline orchestration lives in `routers/_query_pipeline.py`. Compat wrappers
(`_run_pipeline_with_access`, `_resolve_postprocess_results`) stay in `main.py`
because tests patch `main.run_pipeline`, `main.generate_insight_payload`,
`main.generate_chart_configs` — handlers call those wrappers via lazy import.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import unicodedata
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse

from config import settings
from document_store import search_documents
from feature_settings_store import resolve_sql_rag_fusion_feature_state, resolve_web_search_feature_state
from mdm import mdm_resolver
from observability import (
    abort_trace,
    activate_trace,
    begin_trace,
    finalize_trace,
    get_trace_summary,
    record_stage_latency,
    reset_trace,
)
from request_intent import build_direct_response
from routers._audit import _append_audit_log, _append_query_log, _emit_runtime_alerts
from routers._deps import (
    _build_access_context,
    _check_rate_limit,
    _enforce_trial_query_access,
    _enforce_public_demo_query_quota,
    _enforce_subscription_active,
    _enforce_workspace_query_limit,
    _extract_forwarded_ip,
    _new_query_id,
    _reject_public_demo_admin_access,
)
from routers._public import (
    _map_runtime_error,
    _mask_public_identifier_text,
    _public_error_payload,
    _public_http_exception,
    _sanitize_pipeline_error_detail,
    _sanitize_public_column_labels,
    _sanitize_public_columns,
    _sanitize_public_insight,
    _sanitize_public_request_intent,
    _sanitize_public_rows,
    _serialize_query_response,
)
from routers._query_pipeline import (
    _build_debug_metadata,
    _build_direct_query_response,
    _build_rag_sources_payload,
    _build_missing_data_insight,
    _maybe_empty_table_insight,
    _cache_key_version,
    _capture_user_memory_signal,
    _clarification_detail_from_ambiguity,
    _clarification_prompt_from_ambiguity,
    _compute_postprocess_quality,
    _finalize_document_lookup_from_hits,
    _resolve_postprocess_results,
    _resolve_query_db_path,
    _search_rag_hits,
    _sse_envelope,
    _strip_markdown_artifacts,
)
from schemas import (
    ChartDrillLineage,
    ChartDrillRequest,
    ChartDrillResponse,
    EvidencePackage,
    InsightResponse,
    ObservabilitySummary,
    PublicQueryResponse,
    QueryRequest,
    QueryResponse,
    RagSearchHit,
    RagSearchRequest,
    RagSearchResponse,
    TaskRequest,
)
from semantic import field_labels
from template_catalog import template_exists
from units import build_unit_metadata
from org_store import get_org
from fusion import FusionResult, fuse_responses
from rag_scope import resolve_rag_scope
from metric_registry import get_current_org_template

router = APIRouter()
logger = logging.getLogger(__name__)

_WEB_FUSION_SQL_SIGNAL = re.compile(
    r"\b(doanh\s*thu|revenue|loi\s*nhuan|profit|chi\s*phi|cost|oee|san\s*luong|"
    r"defect|loi|downtime|dung\s*may|ton\s*kho|inventory|cong\s*no|ar|don\s*hang|"
    r"khach\s*hang|customer|sku|san\s*pham|machine|may|kpi|so\s*lieu|du\s*lieu)\b",
    flags=re.IGNORECASE,
)

# Fix 3 (chat-trust batch): a refinement-style question ("so với tháng 5 thì
# sao?") in a session with NO prior turns has no metric to refine — answering
# it anyway silently drops the "so với" referent. Ask which metric instead of
# guessing. Kept separate from the entity-ambiguity clarification prompt
# above/below (different cause: no metric named vs. multiple matching entity
# groups).
_METRIC_REFINEMENT_CLARIFICATION_PROMPT = "Bạn muốn so sánh chỉ số nào? (ví dụ: doanh thu, OEE, tỷ lệ giao đúng hạn)"

_METRIC_REFINEMENT_CLARIFICATION_PROMPTS: dict[str, str] = {
    "pmo_task_tracking": "Bạn muốn so sánh chỉ số nào? (ví dụ: số nhiệm vụ quá hạn, tỷ lệ cập nhật kết quả)",
}


def _metric_refinement_prompt() -> str:
    return _METRIC_REFINEMENT_CLARIFICATION_PROMPTS.get(
        get_current_org_template(), _METRIC_REFINEMENT_CLARIFICATION_PROMPT
    )


def _pmo_plans_standalone(question: str) -> bool:
    """A question the deterministic PMO planner fully resolves — including an honest
    abstain — is a complete first question, not a dangling "so với …?" refinement
    (e.g. "chưa có tiến triển so với kỳ trước" is a progress_status filter)."""
    if get_current_org_template() != "pmo_task_tracking":
        return False
    from planner import _pmo_heuristic_plan

    return _pmo_heuristic_plan(question) is not None

# Only the genuinely DANGLING comparison phrases — ones that reference a prior
# turn and have no standalone meaning ("so với X thì sao?"). Deliberately NOT
# the full REFINEMENT_MARKERS set: those also match self-contained scoping
# ("top 5", "năm nay", "latest") which are complete first questions the
# pipeline answers with a sensible default — clarifying them would be wrong.
_DANGLING_REFINEMENT_MARKERS = re.compile(
    r"(so\s*với|so\s*voi|thì\s*sao|thi\s*sao|còn\s+(xét\s+)?theo|con\s+theo|còn\s+về|con\s+ve)",
    flags=re.IGNORECASE,
)


def _is_empty_session_refinement(question: str, followup_context: dict[str, Any] | None, session_store: Any, session_id: str) -> bool:
    """True only for a refinement-marker question in a session with ZERO prior
    turns. Deliberately narrower than "followup_context is None" — several
    OTHER things also return None (topic reset, dataset-version change, the
    KPI-topic-switch guard in conversation_context._is_kpi_topic_switch) and
    all of those require history to already exist, so gating on has_history()
    (not just followup_context) avoids re-asking for a metric the question
    already named (e.g. "OEE theo ngày trong tháng gần nhất" after a customer
    query — see test_followup_topic_switch.py)."""
    if followup_context is not None:
        return False
    if not _DANGLING_REFINEMENT_MARKERS.search(str(question or "")):
        return False
    # Even a dangling marker can appear in a COMPLETE comparison that names its
    # own metric ("doanh thu Q2 so với Q1") — answer those. Only a metric-LESS
    # dangling comparison ("so với tháng 5 thì sao?") actually needs clarifying.
    from planner_intent import detect_kpis
    if detect_kpis(question):
        return False
    return not session_store.has_history(session_id)


def _record_trial_query_success(access_context: dict[str, Any], snapshot: dict[str, Any]) -> int:
    if not snapshot.get("enforced"):
        return 0
    from org_store import increment_trial_query_count

    org_id = str(access_context.get("org_id") or "").strip()
    if not org_id or org_id == "default":
        return 0
    return int(increment_trial_query_count(org_id) or 0)


def _resolve_workspace_template_slug(access_context: dict[str, Any]) -> str | None:
    org_id = str(access_context.get("org_id") or "").strip()
    if not org_id:
        return None
    try:
        org = get_org(org_id) or {}
    except Exception:
        return None
    slug = str(org.get("setup_template") or org.get("industry") or "").strip()
    # The `default` pilot org historically implied the heavy_industry demo, so it
    # returned None here (→ heavy fallbacks). When a `default` workspace is
    # explicitly pointed at a non-heavy template on disk, honour it so the
    # template-aware paths (suggestions, capability menu) stop leaking heavy copy.
    if org_id == "default":
        if slug and slug != "heavy_industry" and template_exists(slug):
            return slug
        return None
    return slug or None


def _normalize_web_fusion_text(text: str) -> str:
    lowered = str(text or "").lower()
    decomposed = unicodedata.normalize("NFKD", lowered)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.replace("đ", "d")


def _should_run_company_sql_leg(question: str) -> bool:
    return bool(_WEB_FUSION_SQL_SIGNAL.search(_normalize_web_fusion_text(question)))


# Keywords (diacritic-stripped form) that auto-activate web search even when the
# chat toggle is off — mirrors the client-side list in frontend AppShell.tsx, but
# this server check is the AUTHORITATIVE trigger: the client `includes()` match is
# NFC-sensitive (macOS can feed NFD-composed text), so it silently misses. Keep the
# two lists roughly in sync; the backend wins on correctness.
_WEB_SEARCH_AUTO_KEYWORDS: tuple[str, ...] = (
    "tin tuc", "moi nhat", "cap nhat", "hom nay", "gan day", "xu huong",
    "doi thu", "thi truong", "ty gia", "lai suat", "thong tu", "nghi dinh",
    "tren web", "tren mang", "google", "internet", "news", "latest", "trend",
)


def _question_wants_web_search(question: str) -> bool:
    """True when the question carries a fresh-external-info keyword. Diacritic-safe:
    normalizes via NFKD + combining-mark strip + đ→d before matching."""
    normalized = re.sub(r"\s+", " ", _normalize_web_fusion_text(question)).strip()
    return any(kw in normalized for kw in _WEB_SEARCH_AUTO_KEYWORDS)


def _apply_web_search_intent_override(req: QueryRequest, request_intent: Any, access_context: dict[str, Any]) -> Any:
    """Force web-fusion only when the workspace feature is enabled AND the chat
    toggle is not hard-off. Founder decision for R2-6: mode='off' is a privacy/cost
    hard stop, even if the question contains web-search keywords."""
    mode = str(req.web_search_mode or "auto").strip().lower()
    already_web_fusion = request_intent.request_intent == "web_company_fusion"

    if mode == "off":
        if already_web_fusion:
            return request_intent.model_copy(update={"request_intent": "analytics_query"})
        return request_intent

    if already_web_fusion:
        return request_intent

    # globe ON (mode != 'off') but not yet web_company_fusion → upgrade if feature enabled
    feature_state = resolve_web_search_feature_state(org_id=str(access_context.get("org_id") or "default"))
    if not (feature_state.get("allowed") and feature_state.get("enabled")):
        return request_intent
    return request_intent.model_copy(update={"request_intent": "web_company_fusion"})


def _apply_sql_rag_fusion_tier_gate(request_intent: Any, access_context: dict[str, Any]) -> Any:
    """Gate only the fused SQL+RAG path; preserve the primary one-sided route."""
    if not getattr(request_intent, "hybrid_mode", False):
        return request_intent
    if getattr(request_intent, "request_intent", "") not in {"analytics_query", "document_lookup"}:
        return request_intent

    org_id = str(access_context.get("org_id") or "default")
    org: dict[str, Any] | None = None
    try:
        org = get_org(org_id)
    except Exception:
        org = None
    feature_state = resolve_sql_rag_fusion_feature_state(org_id=org_id, org=org)
    if feature_state.get("allowed") and feature_state.get("enabled"):
        return request_intent

    locked_reason = str(feature_state.get("locked_reason") or "SQL+RAG fusion locked").strip()
    reason = str(getattr(request_intent, "reason", "") or "hybrid_detected").strip()
    suggestions = list(getattr(request_intent, "suggested_questions", []) or [])
    if not suggestions:
        suggestions = [
            "Tách câu hỏi thành phần phân tích số liệu trước",
            "Sau đó hỏi riêng phần điều khoản hoặc tài liệu liên quan",
        ]
    return request_intent.model_copy(update={
        "hybrid_mode": False,
        "secondary_intent": None,
        "reason": f"{reason}|sql_rag_fusion_locked:{locked_reason}",
        "suggested_questions": suggestions,
    })


def _apply_user_memory_suggestion_ranking(request_intent: Any, access_context: dict[str, Any]) -> Any:
    """M2: reorder suggested questions by the user's learned KPI/dimension affinity.

    Suggestions only — never alters intent, SQL, or numbers. Flag-gated + fail-open
    inside ``rank_suggestions``; a no-op when there is nothing to reorder.
    """
    suggestions = list(getattr(request_intent, "suggested_questions", []) or [])
    if not suggestions:
        return request_intent
    try:
        from user_memory_inject import rank_suggestions

        ranked = rank_suggestions(suggestions, access_context=access_context)
    except Exception:
        return request_intent
    if ranked == suggestions:
        return request_intent
    return request_intent.model_copy(update={"suggested_questions": ranked})


def _resolve_request_persona_id(req: QueryRequest, access_context: dict[str, Any] | None) -> str:
    """M2: an explicit persona selection always wins; otherwise fall back to the
    user's learned default lens (narrative tone only — never SQL/numbers).
    Fail-open to the explicit value (or neutral '') on any error."""
    explicit = str(getattr(req, "persona_id", "") or "")
    try:
        from user_memory_inject import resolve_persona_id

        return resolve_persona_id(explicit, access_context=access_context)
    except Exception:
        return explicit


def _resolve_web_search_runtime(
    *,
    req: QueryRequest,
    access_context: dict[str, Any],
) -> tuple[bool, str, str | None]:
    feature_state = resolve_web_search_feature_state(org_id=str(access_context.get("org_id") or "default"))
    if not feature_state.get("allowed"):
        return False, "locked", str(feature_state.get("locked_reason") or "").strip() or None
    if not feature_state.get("enabled"):
        return False, "off", "Workspace admin đang tắt Web Search."
    if str(req.web_search_mode or "auto").strip().lower() == "off":
        return False, "off", "Web Search đã được tắt cho câu hỏi này."
    return True, "enabled", None


async def _build_web_company_fusion_payload(
    *,
    main_module: Any,
    req: QueryRequest,
    access_context: dict[str, Any],
    followup_context: dict[str, Any] | None,
    session_context_store: Any,
    web_search_enabled: bool,
    web_search_status: str,
    web_search_notice: str | None,
) -> dict[str, Any]:
    from agents.web_company_fusion import run_web_company_fusion

    sql_answer: dict[str, Any] | None = None
    rag_answer: dict[str, Any] | None = None

    if _should_run_company_sql_leg(req.question):
        sql_started = time.perf_counter()
        try:
            query_db_path = _resolve_query_db_path(access_context)
            await mdm_resolver.load_from_db(query_db_path)
            sql_answer = await asyncio.wait_for(
                main_module._run_pipeline_with_access(req.question, query_db_path, followup_context, access_context),
                timeout=max(float(settings.SQL_PIPELINE_TIMEOUT_SECONDS), 1.0),
            )
        except Exception as exc:
            sql_answer = {"error": str(exc)}
        finally:
            record_stage_latency("web_fusion_sql", int((time.perf_counter() - sql_started) * 1000))

    if settings.ENABLE_RAG:
        rag_started = time.perf_counter()
        try:
            hits = await _search_rag_hits(
                req=req,
                access_context=access_context,
                session_context_store=session_context_store,
            )
            rag_answer = {"hits": hits} if hits else None
        except Exception as exc:
            rag_answer = {"error": str(exc), "hits": []}
        finally:
            record_stage_latency("web_fusion_rag", int((time.perf_counter() - rag_started) * 1000))

    fusion_started = time.perf_counter()
    try:
        return await asyncio.to_thread(
            run_web_company_fusion,
            req.question,
            tenant_id=str(access_context.get("org_id") or "default"),
            sql_answer=sql_answer,
            rag_answer=rag_answer,
            web_search_enabled=web_search_enabled,
            web_search_status=web_search_status,
            web_search_notice=web_search_notice,
        )
    finally:
        record_stage_latency("web_fusion", int((time.perf_counter() - fusion_started) * 1000))


def _classify_request_intent_for_workspace(main_module: Any, question: str, template_slug: str | None):
    try:
        return main_module.classify_request_intent(question, template_slug=template_slug)
    except TypeError:
        return main_module.classify_request_intent(question)


def _resolve_followup_context(
    session_store: Any,
    session_id: str,
    question: str,
    clarification_entity_set_id: str | None,
    access_context: dict[str, Any] | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    from sql_engine import resolve_dataset_cache_state

    dataset_meta, dataset_cache_safe = resolve_dataset_cache_state(access_context)
    current_dataset_version = dataset_meta.get("dataset_version") if dataset_cache_safe else None
    selected_scope_id = str(clarification_entity_set_id or "").strip()
    if selected_scope_id and hasattr(session_store, "resolve_clarification_context"):
        structured_context = session_store.resolve_clarification_context(
            session_id,
            question,
            selected_scope_id,
            current_dataset_version=current_dataset_version,
        )
        if structured_context:
            return structured_context, None
    followup_context = session_store.get_followup_context(
        session_id,
        question,
        current_dataset_version=current_dataset_version,
    )
    notice = None
    if hasattr(session_store, "consume_pending_notice"):
        notice = session_store.consume_pending_notice(session_id)
    return followup_context, notice


async def _resolve_empty_table_insight(
    *,
    res: dict[str, Any],
    query_db_path: str,
    access_context: dict[str, Any],
) -> InsightResponse | None:
    if res.get("rows"):
        return None
    if isinstance(res.get("data_gap"), dict):
        return None

    org: dict[str, Any] | None = None
    org_id = str((access_context or {}).get("org_id") or "").strip()
    if org_id:
        try:
            org = await asyncio.to_thread(get_org, org_id)
        except Exception:
            org = None

    return await _maybe_empty_table_insight(
        list(res.get("tables_used") or []),
        query_db_path,
        access_context,
        org,
    )


def _merge_user_notice(*parts: str | None) -> str | None:
    cleaned = [str(part or "").strip() for part in parts if str(part or "").strip()]
    if not cleaned:
        return None
    return " ".join(cleaned)


def _derive_investigation_period(rows: list[dict[str, Any]], columns: list[str]) -> str | None:
    if not rows:
        return None
    candidate_column = ""
    for name in columns:
        normalized = str(name or "").strip().lower()
        if normalized == "period":
            candidate_column = name
            break
        if normalized in {"date", "run_date", "order_date", "invoice_date", "snapshot_date", "incident_date"}:
            candidate_column = name
            break
    if not candidate_column:
        return None
    values = [
        str(row.get(candidate_column) or "").strip()
        for row in rows
        if str(row.get(candidate_column) or "").strip()
    ]
    if not values:
        return None
    latest = max(values)
    month_match = re.match(r"^(\d{4})-(\d{2})(?:-\d{2})?$", latest)
    if month_match:
        return f"{month_match.group(2)}/{month_match.group(1)}"
    quarter_match = re.match(r"^(\d{4})-Q([1-4])$", latest, re.IGNORECASE)
    if quarter_match:
        return f"Q{quarter_match.group(2)} {quarter_match.group(1)}"
    year_match = re.match(r"^(\d{4})$", latest)
    if year_match:
        return year_match.group(1)
    return None


def _resolve_investigation_metadata(
    *,
    rows: list[dict[str, Any]],
    columns: list[str],
    planner: dict[str, Any] | None,
    access_context: dict[str, Any],
) -> tuple[bool | None, str | None]:
    from agents.investigation import investigation_supported

    kpis = list((planner or {}).get("kpis") or [])
    metric_id = str((kpis[0] if kpis else "") or "").strip()
    if not metric_id:
        return None, None
    template_slug = _resolve_workspace_template_slug(access_context)
    if not template_slug:
        return None, None
    supported = investigation_supported(template_slug, metric_id)
    if not supported:
        return False, None
    return True, _derive_investigation_period(rows, columns)


def _build_stream_table_payload(
    *,
    query_id: str,
    res: dict[str, Any],
    request_intent: Any,
    sanitized_request_intent: Any,
    followup_context: dict[str, Any] | None,
    followup_notice: str | None,
    access_context: dict[str, Any],
    latency_ms: int,
    trace_id: str | None = None,
) -> dict[str, Any]:
    from sql_engine import resolve_dataset_cache_state

    dataset_meta, dataset_cache_safe = resolve_dataset_cache_state(access_context)
    investigation_ok, investigation_period = _resolve_investigation_metadata(
        rows=res["rows"],
        columns=res["columns"],
        planner=res.get("planner") or {},
        access_context=access_context,
    )
    if settings.PUBLIC_DEMO_MODE:
        return {
            "query_id": query_id,
            "question": _mask_public_identifier_text(res["question"]),
            "columns": _sanitize_public_columns(res["columns"]),
            "column_labels": _sanitize_public_column_labels(res.get("column_labels") or field_labels(res["columns"])),
            "rows": _sanitize_public_rows(res["rows"]),
            "cached": res.get("cached", False),
            "latency_ms": latency_ms,
            "query_mode": res.get("query_mode"),
            "request_intent": sanitized_request_intent.model_dump() if sanitized_request_intent else request_intent.model_dump(),
            "response_type": "analytics",
            "dataset_version": dataset_meta.get("dataset_version", "") if dataset_cache_safe else "",
            "data_period_notice": _merge_user_notice(followup_notice, res.get("data_period_notice")),
            "investigation_supported": investigation_ok,
            "investigation_period": investigation_period,
        }

    payload = {
        "query_id": query_id,
        "question": res["question"],
        "columns": res["columns"],
        "column_labels": res.get("column_labels") or field_labels(res["columns"]),
        "rows": res["rows"],
        "cached": res.get("cached", False),
        "latency_ms": latency_ms,
        "query_mode": res.get("query_mode"),
            "request_intent": request_intent.model_dump(),
            "response_type": "analytics",
            "dataset_version": dataset_meta.get("dataset_version", "") if dataset_cache_safe else "",
            "data_period_notice": _merge_user_notice(followup_notice, res.get("data_period_notice")),
            "investigation_supported": investigation_ok,
            "investigation_period": investigation_period,
        }
    payload.update(
        {
            "sql": res["sql"],
            "entity_resolutions": res["entity_resolutions"],
            "planner": res.get("planner"),
            "debug_metadata": _build_debug_metadata(followup_context, res["sql"]),
            "observability": get_trace_summary(trace_id, total_latency_ms=latency_ms).model_dump() if trace_id else None,
            "unit_metadata": {key: unit.model_dump() for key, unit in build_unit_metadata(res["rows"], res["columns"]).items()},
            "user_id": str(access_context.get("user_id") or ""),
            "user_role": str(access_context.get("role") or ""),
            "rbac_filters_applied": res.get("rbac_filters_applied", []),
            "decision": res.get("decision"),
        }
    )
    return payload


def _build_web_fusion_response(
    *,
    query_id: str,
    question: str,
    request_intent: Any,
    payload: dict[str, Any],
    access_context: dict[str, Any],
    latency_ms: int,
    trace_id: str | None = None,
) -> QueryResponse:
    summary = str(payload.get("answer") or "").strip()
    external_sources = list(payload.get("external_sources") or [])
    company_data = payload.get("company_data") if isinstance(payload.get("company_data"), dict) else {}
    internal_documents = payload.get("internal_documents") if isinstance(payload.get("internal_documents"), dict) else {}
    rows = list((company_data or {}).get("rows") or [])
    columns = list((company_data or {}).get("columns") or [])
    sql = str((company_data or {}).get("sql") or "")
    rag_hit_models: list[RagSearchHit] = []
    for hit in list((internal_documents or {}).get("hits") or []):
        try:
            rag_hit_models.append(RagSearchHit(**hit))
        except Exception:
            continue
    insight = InsightResponse(
        summary=summary,
        trends=[],
        anomalies=[],
        causes=[],
        actions=[],
        confidence=0.7 if external_sources else 0.3,
        data_sources=[str(item.get("url") or "") for item in external_sources if str(item.get("url") or "").strip()],
    )
    observability = get_trace_summary(trace_id, total_latency_ms=latency_ms) if trace_id else None
    return QueryResponse(
        query_id=query_id,
        question=question,
        sql=sql,
        columns=columns,
        column_labels=field_labels(columns) if columns else {},
        rows=rows,
        charts=[],
        chart_config=None,
        insight=insight,
        entity_resolutions=[],
        cached=False,
        latency_ms=latency_ms,
        query_mode="web_company_fusion",
        planner=None,
        observability=observability,
        debug_metadata=None,
        request_intent=request_intent,
        direct_response=summary,
        unit_metadata=build_unit_metadata(rows, columns) if rows and columns else {},
        user_id=str(access_context.get("user_id") or ""),
        user_role=str(access_context.get("role") or ""),
        rbac_filters_applied=[],
        decision=None,
        rag_hits=rag_hit_models,
        external_sources=external_sources,
        response_type="web_fusion",
        web_search_status=str(payload.get("web_search_status") or "enabled"),
        web_search_notice=str(payload.get("web_search_notice") or "").strip() or None,
    )


@router.post("/api/rag/search", response_model=RagSearchResponse)
async def rag_search(req: RagSearchRequest, request: Request):
    if not settings.ENABLE_RAG:
        raise HTTPException(status_code=503, detail="RAG is not enabled")
    access_context = await _build_access_context(request)
    scope = resolve_rag_scope(
        access_context,
        requested_department=req.department,
        requested_project_ids=req.project_ids,
    )
    if scope.blocked:
        return RagSearchResponse(question=req.question, hits=[])
    hits = await asyncio.to_thread(
        search_documents,
        req.question,
        top_k=req.top_k,
        doc_types=req.doc_types,
        department=scope.department,
        project_ids=list(scope.project_ids),
    )
    return RagSearchResponse(question=req.question, hits=hits)


@router.post("/api/query", response_model=QueryResponse | PublicQueryResponse)
async def query(req: QueryRequest, request: Request, http_response: Response):
    import main as _main  # compat wrappers + session_context_store live in main

    client_ip = _extract_forwarded_ip(request)
    _enforce_public_demo_query_quota(request)
    query_id = _new_query_id()
    access_context = await _build_access_context(request)
    _check_rate_limit(req, client_ip, user_id=str(access_context.get("user_id") or ""))
    _enforce_workspace_query_limit(req=req, access_context=access_context, query_id=query_id)
    trial_snapshot = await asyncio.to_thread(_enforce_trial_query_access, access_context)
    await asyncio.to_thread(_enforce_subscription_active, access_context)
    start = time.time()
    trace_id = begin_trace(req.question, req.session_id)
    trace_token = activate_trace(trace_id)
    from personas import set_current_persona_id, reset_current_persona_id
    persona_token = set_current_persona_id(_resolve_request_persona_id(req, access_context))
    try:
        template_slug = _resolve_workspace_template_slug(access_context)
        intent_started = time.perf_counter()
        request_intent = _classify_request_intent_for_workspace(_main, req.question, template_slug)
        record_stage_latency("intent", int((time.perf_counter() - intent_started) * 1000))
        request_intent = _apply_web_search_intent_override(req, request_intent, access_context)
        request_intent = _apply_sql_rag_fusion_tier_gate(request_intent, access_context)
        request_intent = _apply_user_memory_suggestion_ranking(request_intent, access_context)
        followup_context, followup_notice = _resolve_followup_context(
            _main.session_context_store,
            req.session_id,
            req.question,
            req.clarification_entity_set_id,
            access_context,
        )

        # C5.2: Hybrid mode — run SQL + RAG in parallel when intent straddles both
        if request_intent.hybrid_mode and request_intent.request_intent in {"analytics_query", "document_lookup"}:
            query_db_path = _resolve_query_db_path(access_context)
            await mdm_resolver.load_from_db(query_db_path)
            response = await _main._handle_hybrid_query(
                req=req, request_intent=request_intent, start=start, trace_id=trace_id,
                query_id=query_id, access_context=access_context,
                followup_context=followup_context, query_db_path=query_db_path,
            )
            return _serialize_query_response(response)

        if request_intent.request_intent == "document_lookup":
            response = await _main._handle_document_lookup(
                req=req,
                request_intent=request_intent,
                start=start,
                trace_id=trace_id,
                query_id=query_id,
                access_context=access_context,
            )
            return _serialize_query_response(response)
        if request_intent.request_intent == "web_company_fusion":
            web_search_enabled, web_search_status, web_search_notice = _resolve_web_search_runtime(
                req=req,
                access_context=access_context,
            )
            fusion_payload = await _build_web_company_fusion_payload(
                main_module=_main,
                req=req,
                access_context=access_context,
                followup_context=followup_context,
                session_context_store=_main.session_context_store,
                web_search_enabled=web_search_enabled,
                web_search_status=web_search_status,
                web_search_notice=web_search_notice,
            )
            latency = int((time.time() - start) * 1000)
            observability = finalize_trace(trace_id, total_latency_ms=latency)
            response = _build_web_fusion_response(
                query_id=query_id,
                question=req.question,
                request_intent=request_intent,
                payload=fusion_payload,
                access_context=access_context,
                latency_ms=latency,
                trace_id=trace_id,
            )
            company_data = fusion_payload.get("company_data") if isinstance(fusion_payload.get("company_data"), dict) else {}
            _append_query_log(
                req,
                list((company_data or {}).get("tables_used") or []),
                latency,
                False,
                query_id=query_id,
                sql=str((company_data or {}).get("sql") or ""),
                query_mode="web_company_fusion",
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
                sql=str((company_data or {}).get("sql") or ""),
                tables_used=list((company_data or {}).get("tables_used") or []),
                row_count=len(list((company_data or {}).get("rows") or [])),
                duration_ms=latency,
                status="success",
                observability=observability,
            )
            return _serialize_query_response(response)
        if request_intent.request_intent != "analytics_query":
            message = build_direct_response(request_intent, template_slug=template_slug)
            latency = int((time.time() - start) * 1000)
            observability = finalize_trace(trace_id, total_latency_ms=latency)
            response = _build_direct_query_response(req, request_intent, message, latency, query_id, access_context)
            response.observability = ObservabilitySummary(**observability) if isinstance(observability, dict) else observability
            _append_query_log(
                req, [], latency, False,
                query_id=query_id, query_mode=request_intent.request_intent,
                observability=observability, request_intent=request_intent,
            )
            _append_audit_log(
                query_id=query_id, access_context=access_context, session_id=req.session_id,
                question=req.question, sql="", tables_used=[], row_count=0,
                duration_ms=latency, status="success",
            )
            return _serialize_query_response(response)

        ambiguity = (followup_context or {}).get("ambiguity") or {}
        if isinstance(ambiguity, dict) and ambiguity.get("requires_clarification"):
            raise HTTPException(status_code=409, detail=_clarification_prompt_from_ambiguity(ambiguity))

        if not _pmo_plans_standalone(req.question) and _is_empty_session_refinement(
            req.question, followup_context, _main.session_context_store, req.session_id
        ):
            raise HTTPException(status_code=409, detail=_metric_refinement_prompt())

        sql_started = time.perf_counter()
        query_db_path = _resolve_query_db_path(access_context)
        await mdm_resolver.load_from_db(query_db_path)
        try:
            res = await asyncio.wait_for(
                _main._run_pipeline_with_access(req.question, query_db_path, followup_context, access_context),
                timeout=max(float(settings.SQL_PIPELINE_TIMEOUT_SECONDS), 1.0),
            )
        except asyncio.TimeoutError as exc:
            raise RuntimeError("sql_pipeline_timeout") from exc
        record_stage_latency("sql_pipeline", int((time.perf_counter() - sql_started) * 1000))

        data_gap = res.get("data_gap") if isinstance(res.get("data_gap"), dict) else None
        empty_insight = await _resolve_empty_table_insight(
            res=res,
            query_db_path=query_db_path,
            access_context=access_context,
        )
        if empty_insight:
            insight, charts = empty_insight, []
        else:
            insight, charts = await _main._resolve_postprocess_results(
                question=req.question,
                sql=res["sql"],
                rows=res["rows"],
                columns=res["columns"],
                tables_used=res.get("tables_used", []),
                planner=res.get("planner"),
            )
        if data_gap:
            insight = _build_missing_data_insight(data_gap)
            charts = []

        latency = int((time.time() - start) * 1000)
        observability = finalize_trace(trace_id, total_latency_ms=latency)

        from sql_engine import resolve_dataset_cache_state
        dataset_meta, _dataset_cache_safe = resolve_dataset_cache_state(access_context)
        investigation_ok, investigation_period = _resolve_investigation_metadata(
            rows=res["rows"],
            columns=res["columns"],
            planner=res.get("planner") or {},
            access_context=access_context,
        )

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
            dataset_version=dataset_meta.get("dataset_version", "") if _dataset_cache_safe else "",
            data_period_notice=_merge_user_notice(followup_notice, res.get("data_period_notice")),
            investigation_supported=investigation_ok,
            investigation_period=investigation_period,
            evidence=EvidencePackage.build(
                sql=res["sql"],
                question=res["question"],
                schema_version=str(settings.SCHEMA_VERSION) if hasattr(settings, "SCHEMA_VERSION") else "",
                cache_key_version=_cache_key_version(),
                persona_id=getattr(req, "persona_id", None),
                source_tables=res.get("tables_used") or [],
                pii_masked=bool(access_context.get("pii_masked")),
                rbac_role=str(access_context.get("role") or ""),
                cache_layer="hit" if res.get("cached") else "miss",
            ),
        )

        # Fail-open user memory capture — must not affect response
        try:
            _capture_user_memory_signal(request_intent, res, access_context)
        except Exception:
            logger.debug("user_memory capture skipped", exc_info=True)

        _main.session_context_store.record_turn(
            session_id=req.session_id,
            question=res["question"],
            sql=res["sql"],
            columns=res["columns"],
            rows=res["rows"],
            resolved_reference=(followup_context or {}).get("resolved_reference") if followup_context else None,
            planner=res.get("planner") or {},
            dataset_version=dataset_meta.get("dataset_version", "") if _dataset_cache_safe else "",
        )

        _append_query_log(
            req, res.get("tables_used", []), latency, res.get("cached", False),
            query_id=query_id, sql=res.get("sql", ""), query_mode=res.get("query_mode"),
            planner_profile=res.get("planner_profile"),
            plan_violations=res.get("plan_violations", []),
            correction_attempts=int(res.get("correction_attempts", 0) or 0),
            correction_reasons=res.get("correction_reasons", []),
            sql_generation_attempts=int(res.get("sql_generation_attempts", 0) or 0),
            observability=observability, request_intent=request_intent,
            postprocess_quality=_compute_postprocess_quality(
                insight=insight, charts=charts, request_intent=request_intent, data_gap=data_gap,
            ),
        )
        _append_audit_log(
            query_id=query_id, access_context=access_context, session_id=req.session_id,
            question=req.question, sql=res.get("sql", ""),
            tables_used=res.get("tables_used", []),
            row_count=len(res.get("rows", []) or []),
            duration_ms=latency, status="success",
            observability=observability, decision=getattr(response, "decision", None),
            cache_layer=("cache" if res.get("from_cache") else (
                "semantic_cache" if res.get("semantic_sql_cache_hit") else (
                    "fewshot" if res.get("few_shot_examples_used") else ""
                )
            )),
            evidence_token=response.evidence.reproducibility_token if response.evidence else "",
        )
        _emit_runtime_alerts(
            correction_attempts=int(res.get("correction_attempts", 0) or 0),
            correction_reasons=res.get("correction_reasons", []),
        )
        await asyncio.to_thread(_record_trial_query_success, access_context, trial_snapshot)
        if trial_snapshot.get("should_warn_on_success"):
            http_response.headers["X-Trial-Warning"] = "30"

        return _serialize_query_response(response)
    except ValueError as e:
        abort_trace(trace_id)
        _append_audit_log(
            query_id=query_id, access_context=access_context, session_id=req.session_id,
            question=req.question, sql="", tables_used=[], row_count=0,
            duration_ms=int((time.time() - start) * 1000),
            status="error", error=str(e),
        )
        raise _public_http_exception(HTTPException(status_code=400, detail=_sanitize_pipeline_error_detail(str(e))))
    except HTTPException as exc:
        abort_trace(trace_id)
        raise _public_http_exception(exc)
    except RuntimeError as e:
        abort_trace(trace_id)
        status_code, detail = _map_runtime_error(str(e))
        logger.exception("LLM runtime failure while handling query")
        _append_audit_log(
            query_id=query_id, access_context=access_context, session_id=req.session_id,
            question=req.question, sql="", tables_used=[], row_count=0,
            duration_ms=int((time.time() - start) * 1000),
            status="error", error=str(e),
        )
        raise _public_http_exception(HTTPException(status_code=status_code, detail=detail))
    except Exception:
        abort_trace(trace_id)
        logger.exception("Unexpected error while handling query")
        _append_audit_log(
            query_id=query_id, access_context=access_context, session_id=req.session_id,
            question=req.question, sql="", tables_used=[], row_count=0,
            duration_ms=int((time.time() - start) * 1000),
            status="error", error="Internal server error",
        )
        raise _public_http_exception(HTTPException(status_code=500, detail="Internal server error"))
    finally:
        reset_current_persona_id(persona_token)
        reset_trace(trace_token)


@router.post("/api/query/stream")
async def query_stream(req: QueryRequest, request: Request):
    import main as _main  # compat wrappers + session_context_store live in main

    client_ip = _extract_forwarded_ip(request)
    _enforce_public_demo_query_quota(request)
    query_id = _new_query_id()
    access_context = await _build_access_context(request)
    _check_rate_limit(req, client_ip, user_id=str(access_context.get("user_id") or ""))
    _enforce_workspace_query_limit(req=req, access_context=access_context, query_id=query_id)
    trial_snapshot = await asyncio.to_thread(_enforce_trial_query_access, access_context)
    await asyncio.to_thread(_enforce_subscription_active, access_context)

    async def event_generator():
        start = time.time()
        trace_id = begin_trace(req.question, req.session_id)
        trace_token = activate_trace(trace_id)
        from personas import set_current_persona_id, reset_current_persona_id
        persona_token = set_current_persona_id(_resolve_request_persona_id(req, access_context))
        try:
            template_slug = _resolve_workspace_template_slug(access_context)
            intent_started = time.perf_counter()
            request_intent = _classify_request_intent_for_workspace(_main, req.question, template_slug)
            record_stage_latency("intent", int((time.perf_counter() - intent_started) * 1000))
            request_intent = _apply_web_search_intent_override(req, request_intent, access_context)
            request_intent = _apply_sql_rag_fusion_tier_gate(request_intent, access_context)
            request_intent = _apply_user_memory_suggestion_ranking(request_intent, access_context)
            sanitized_request_intent = _sanitize_public_request_intent(request_intent)
            record_stage_latency("time_to_first_sse", int((time.time() - start) * 1000))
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
            followup_context, followup_notice = _resolve_followup_context(
                _main.session_context_store,
                req.session_id,
                req.question,
                req.clarification_entity_set_id,
                access_context,
            )

            # C5.2: Hybrid mode — parallel SQL+RAG via SSE done envelope
            if request_intent.hybrid_mode and request_intent.request_intent in {"analytics_query", "document_lookup"}:
                query_db_path = _resolve_query_db_path(access_context)
                await mdm_resolver.load_from_db(query_db_path)
                sql_timeout = max(float(settings.SQL_PIPELINE_TIMEOUT_SECONDS), 1.0)

                async def _sql_leg() -> dict[str, Any]:
                    sql_leg_started = time.perf_counter()
                    try:
                        return await asyncio.wait_for(
                            _main._run_pipeline_with_access(req.question, query_db_path, followup_context, access_context),
                            timeout=sql_timeout,
                        )
                    finally:
                        record_stage_latency("fusion_sql", int((time.perf_counter() - sql_leg_started) * 1000))

                async def _rag_leg() -> list[dict[str, Any]]:
                    rag_leg_started = time.perf_counter()
                    try:
                        return await _search_rag_hits(
                            req=req,
                            access_context=access_context,
                            session_context_store=_main.session_context_store,
                        )
                    finally:
                        record_stage_latency("fusion_rag", int((time.perf_counter() - rag_leg_started) * 1000))

                sql_task = asyncio.create_task(_sql_leg())
                rag_task = asyncio.create_task(_rag_leg())
                pending: set[asyncio.Task[Any]] = {sql_task, rag_task}
                sql_result: dict[str, Any] | None = None
                rag_hits: list[dict[str, Any]] = []
                sql_error = ""
                rag_error = ""

                while pending:
                    done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                    for task in done:
                        if task is sql_task:
                            try:
                                sql_result = task.result()
                                table_latency = int((time.time() - start) * 1000)
                                record_stage_latency("time_to_table", table_latency)
                                table_payload = _build_stream_table_payload(
                                    query_id=query_id,
                                    res=sql_result,
                                    request_intent=request_intent,
                                    sanitized_request_intent=sanitized_request_intent,
                                    followup_context=followup_context,
                                    access_context=access_context,
                                    latency_ms=table_latency,
                                    trace_id=trace_id,
                                )
                                table_payload["query_mode"] = "hybrid_sql_rag"
                                yield _sse_envelope("table", table_payload)
                            except asyncio.TimeoutError:
                                sql_error = "sql_timeout"
                            except Exception as exc:
                                sql_error = str(exc)
                        elif task is rag_task:
                            try:
                                rag_hits = task.result()
                                sources_latency = int((time.time() - start) * 1000)
                                record_stage_latency("time_to_rag_sources", sources_latency)
                                yield _sse_envelope(
                                    "rag_sources",
                                    _build_rag_sources_payload(
                                        req=req,
                                        request_intent=request_intent,
                                        query_id=query_id,
                                        hits=rag_hits,
                                        latency_ms=sources_latency,
                                        access_context=access_context,
                                    ),
                                )
                            except Exception as exc:
                                rag_error = str(exc)

                if not sql_result:
                    response = await _finalize_document_lookup_from_hits(
                        req=req,
                        request_intent=request_intent,
                        start=start,
                        trace_id=trace_id,
                        query_id=query_id,
                        access_context=access_context,
                        session_context_store=_main.session_context_store,
                        hits=rag_hits,
                    )
                    yield _sse_envelope("message", {"message": response.direct_response or ""})
                    yield _sse_envelope("done", {"response": _serialize_query_response(response).model_dump()})
                    return

                fusion = FusionResult(
                    sql_answer=sql_result,
                    rag_answer={
                        "hits": rag_hits,
                        "passages": [
                            {
                                "source": h.get("citation", h.get("title", "")),
                                "source_kind": h.get("source_kind", "document"),
                                "content": h.get("content", ""),
                                "doc_id": h.get("doc_id", ""),
                            }
                            for h in rag_hits
                        ],
                    } if rag_hits else None,
                    sql_error=sql_error,
                    rag_error=rag_error,
                    has_result=True,
                )
                if fusion.sql_answer and fusion.rag_answer:
                    synthesis_started = time.perf_counter()
                    fusion = await asyncio.to_thread(fuse_responses, req.question, fusion)
                    record_stage_latency("fusion_synthesis", int((time.perf_counter() - synthesis_started) * 1000))
                if fusion.narrative:
                    fusion.narrative = _strip_markdown_artifacts(fusion.narrative)

                res = sql_result
                insight, charts = await _main._resolve_postprocess_results(
                    question=req.question,
                    sql=res["sql"],
                    rows=res["rows"],
                    columns=res["columns"],
                    tables_used=res.get("tables_used", []),
                    planner=res.get("planner"),
                )
                data_gap = res.get("data_gap") if isinstance(res.get("data_gap"), dict) else None
                if data_gap:
                    insight = _build_missing_data_insight(data_gap)
                    charts = []
                if fusion.narrative and insight:
                    rag_sources = [h.get("citation", "") for h in rag_hits[:3] if h.get("citation")]
                    insight = InsightResponse(
                        summary=fusion.narrative,
                        trends=insight.trends,
                        anomalies=insight.anomalies,
                        causes=insight.causes,
                        actions=insight.actions,
                        confidence=insight.confidence,
                        data_sources=list(insight.data_sources) + rag_sources,
                    )

                rag_hit_models: list[RagSearchHit] = []
                for hit in rag_hits:
                    try:
                        rag_hit_models.append(RagSearchHit(**hit))
                    except Exception:
                        continue
                latency = int((time.time() - start) * 1000)
                record_stage_latency("time_to_final_answer", latency)
                observability = finalize_trace(trace_id, total_latency_ms=latency)
                from sql_engine import resolve_dataset_cache_state
                dataset_meta, _dataset_cache_safe = resolve_dataset_cache_state(access_context)
                investigation_ok, investigation_period = _resolve_investigation_metadata(
                    rows=res["rows"],
                    columns=res["columns"],
                    planner=res.get("planner") or {},
                    access_context=access_context,
                )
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
                    observability=ObservabilitySummary(**observability) if isinstance(observability, dict) else observability,
                    debug_metadata=_build_debug_metadata(followup_context, res["sql"]),
                    request_intent=request_intent,
                    unit_metadata=build_unit_metadata(res["rows"], res["columns"]),
                    user_id=str(access_context.get("user_id") or ""),
                    user_role=str(access_context.get("role") or ""),
                    rbac_filters_applied=res.get("rbac_filters_applied", []),
                    decision=res.get("decision"),
                    rag_hits=rag_hit_models,
                    response_type="analytics",
                    dataset_version=dataset_meta.get("dataset_version", "") if _dataset_cache_safe else "",
                    data_period_notice=_merge_user_notice(followup_notice, res.get("data_period_notice")),
                    investigation_supported=investigation_ok,
                    investigation_period=investigation_period,
                )
                _main.session_context_store.record_turn(
                    session_id=req.session_id,
                    question=res["question"],
                    sql=res["sql"],
                    columns=res["columns"],
                    rows=res["rows"],
                    resolved_reference=(followup_context or {}).get("resolved_reference") if followup_context else None,
                    planner=res.get("planner") or {},
                    dataset_version=dataset_meta.get("dataset_version", "") if _dataset_cache_safe else "",
                )
                _append_query_log(
                    req,
                    res.get("tables_used", []),
                    latency,
                    res.get("cached", False),
                    query_id=query_id,
                    sql=res.get("sql", ""),
                    query_mode="hybrid_sql_rag",
                    planner_profile=res.get("planner_profile"),
                    plan_violations=res.get("plan_violations", []),
                    correction_attempts=int(res.get("correction_attempts", 0) or 0),
                    correction_reasons=res.get("correction_reasons", []),
                    sql_generation_attempts=int(res.get("sql_generation_attempts", 0) or 0),
                    observability=observability,
                    request_intent=request_intent,
                    postprocess_quality=_compute_postprocess_quality(
                        insight=insight, charts=charts, request_intent=request_intent, data_gap=data_gap,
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
                )
                _emit_runtime_alerts(
                    correction_attempts=int(res.get("correction_attempts", 0) or 0),
                    correction_reasons=res.get("correction_reasons", []),
                )
                await asyncio.to_thread(_record_trial_query_success, access_context, trial_snapshot)
                yield _sse_envelope("message", {"message": response.direct_response or (response.insight.summary if response.insight else "")})
                yield _sse_envelope("done", {"response": _serialize_query_response(response).model_dump()})
                return

            if request_intent.request_intent == "document_lookup":
                hits = await _search_rag_hits(
                    req=req,
                    access_context=access_context,
                    session_context_store=_main.session_context_store,
                )
                sources_latency = int((time.time() - start) * 1000)
                record_stage_latency("time_to_rag_sources", sources_latency)
                yield _sse_envelope(
                    "rag_sources",
                    _build_rag_sources_payload(
                        req=req,
                        request_intent=request_intent,
                        query_id=query_id,
                        hits=hits,
                        latency_ms=sources_latency,
                        access_context=access_context,
                    ),
                )
                response = await _finalize_document_lookup_from_hits(
                    req=req,
                    request_intent=request_intent,
                    start=start,
                    trace_id=trace_id,
                    query_id=query_id,
                    access_context=access_context,
                    session_context_store=_main.session_context_store,
                    hits=hits,
                )
                yield _sse_envelope("message", {"message": response.direct_response or ""})
                yield _sse_envelope("done", {"response": _serialize_query_response(response).model_dump()})
                return
            if request_intent.request_intent == "web_company_fusion":
                web_search_enabled, web_search_status, web_search_notice = _resolve_web_search_runtime(
                    req=req,
                    access_context=access_context,
                )
                fusion_payload = await _build_web_company_fusion_payload(
                    main_module=_main,
                    req=req,
                    access_context=access_context,
                    followup_context=followup_context,
                    session_context_store=_main.session_context_store,
                    web_search_enabled=web_search_enabled,
                    web_search_status=web_search_status,
                    web_search_notice=web_search_notice,
                )
                latency = int((time.time() - start) * 1000)
                record_stage_latency("time_to_final_answer", latency)
                observability = finalize_trace(trace_id, total_latency_ms=latency)
                response = _build_web_fusion_response(
                    query_id=query_id,
                    question=req.question,
                    request_intent=request_intent,
                    payload=fusion_payload,
                    access_context=access_context,
                    latency_ms=latency,
                    trace_id=trace_id,
                )
                company_data = fusion_payload.get("company_data") if isinstance(fusion_payload.get("company_data"), dict) else {}
                _append_query_log(
                    req,
                    list((company_data or {}).get("tables_used") or []),
                    latency,
                    False,
                    query_id=query_id,
                    sql=str((company_data or {}).get("sql") or ""),
                    query_mode="web_company_fusion",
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
                    sql=str((company_data or {}).get("sql") or ""),
                    tables_used=list((company_data or {}).get("tables_used") or []),
                    row_count=len(list((company_data or {}).get("rows") or [])),
                    duration_ms=latency,
                    status="success",
                    observability=observability,
                )
                yield _sse_envelope(
                    "web_sources",
                    {
                        "query_id": query_id,
                        "question": req.question,
                        "request_intent": request_intent.model_dump(),
                        "response_type": "web_fusion",
                        "external_sources": [
                            item.model_dump() if hasattr(item, "model_dump") else item
                            for item in response.external_sources
                        ],
                        "web_search_status": response.web_search_status,
                        "web_search_notice": response.web_search_notice,
                        "latency_ms": latency,
                    },
                )
                yield _sse_envelope("message", {"message": response.direct_response or ""})
                yield _sse_envelope("done", {"response": _serialize_query_response(response).model_dump()})
                return
            if request_intent.request_intent != "analytics_query":
                message = build_direct_response(request_intent, template_slug=template_slug)
                yield _sse_envelope("message", {"message": message})
                latency = int((time.time() - start) * 1000)
                record_stage_latency("time_to_final_answer", latency)
                observability = finalize_trace(trace_id, total_latency_ms=latency)
                response = _build_direct_query_response(req, request_intent, message, latency, query_id, access_context)
                response.observability = ObservabilitySummary(**observability) if isinstance(observability, dict) else observability
                _append_query_log(
                    req, [], latency, False,
                    query_id=query_id, query_mode=request_intent.request_intent,
                    observability=observability, request_intent=request_intent,
                    postprocess_quality=_compute_postprocess_quality(
                        insight=response.insight, charts=response.charts, request_intent=request_intent,
                    ),
                )
                _append_audit_log(
                    query_id=query_id, access_context=access_context, session_id=req.session_id,
                    question=req.question, sql="", tables_used=[], row_count=0,
                    duration_ms=latency, status="success",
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

            if not _pmo_plans_standalone(req.question) and _is_empty_session_refinement(
                req.question, followup_context, _main.session_context_store, req.session_id
            ):
                yield _sse_envelope("error", _public_error_payload(409, _metric_refinement_prompt()))
                return

            sql_started = time.perf_counter()
            query_db_path = _resolve_query_db_path(access_context)
            await mdm_resolver.load_from_db(query_db_path)
            try:
                res = await asyncio.wait_for(
                    _main._run_pipeline_with_access(req.question, query_db_path, followup_context, access_context),
                    timeout=max(float(settings.SQL_PIPELINE_TIMEOUT_SECONDS), 1.0),
                )
            except asyncio.TimeoutError as exc:
                raise RuntimeError("sql_pipeline_timeout") from exc
            record_stage_latency("sql_pipeline", int((time.perf_counter() - sql_started) * 1000))
            sql_stage_latency = int((time.time() - start) * 1000)
            record_stage_latency("time_to_table", sql_stage_latency)

            from sql_engine import resolve_dataset_cache_state
            dataset_meta, _dataset_cache_safe = resolve_dataset_cache_state(access_context)

            table_payload = _build_stream_table_payload(
                query_id=query_id,
                res=res,
                request_intent=request_intent,
                sanitized_request_intent=sanitized_request_intent,
                followup_context=followup_context,
                followup_notice=followup_notice,
                access_context=access_context,
                latency_ms=sql_stage_latency,
                trace_id=trace_id,
            )
            yield _sse_envelope("table", table_payload)

            # W3b: stream insight summary token-by-token before full insight resolves.
            # We run two tasks concurrently:
            # 1. _resolve_postprocess_results (full structured insight + charts)
            # 2. A lightweight summary-only text generation that streams tokens via SSE
            # The summary stream gives users immediate feedback while structured fields resolve.
            # Contract: insight_summary_delta events carry {"delta": "<token>"}.
            # FE renders summary incrementally; full InsightResponse replaces it at "insight" event.
            data_gap = res.get("data_gap") if isinstance(res.get("data_gap"), dict) else None
            empty_insight = await _resolve_empty_table_insight(
                res=res,
                query_db_path=query_db_path,
                access_context=access_context,
            )

            # Fast-path: deterministic postprocess — no streaming needed, emit directly
            planner_payload = res.get("planner") or {}
            fast_postprocess = (
                bool(getattr(settings, "ENABLE_FAST_DETERMINISTIC_POSTPROCESS", True))
                and str(planner_payload.get("strategy") or "").strip().lower() == "deterministic"
                and str(planner_payload.get("complexity") or "").strip().lower() != "hard"
                and len(res.get("rows") or []) <= int(getattr(settings, "FAST_POSTPROCESS_MAX_ROWS", 25) or 25)
            )

            if empty_insight:
                insight, charts = empty_insight, []
            elif not fast_postprocess and not data_gap and getattr(settings, "ENABLE_INSIGHT_STREAM", True):
                # Start full postprocess in background
                postprocess_task = asyncio.create_task(
                    _main._resolve_postprocess_results(
                        question=req.question, sql=res["sql"], rows=res["rows"],
                        columns=res["columns"], tables_used=res.get("tables_used", []),
                        planner=res.get("planner"),
                    )
                )
                # Stream summary words while postprocess runs
                try:
                    from insight import _build_deterministic_summary
                    det_summary = _build_deterministic_summary(
                        req.question, res["rows"], res["columns"], res.get("tables_used", [])
                    )
                    if det_summary:
                        words = det_summary.split()
                        for i, word in enumerate(words):
                            token = word if i == 0 else f" {word}"
                            yield _sse_envelope("insight_summary_delta", {"delta": token})
                            if i % 8 == 7:
                                await asyncio.sleep(0)  # yield control to event loop
                except Exception:
                    pass  # streaming summary is best-effort; full insight still resolves
                insight, charts = await postprocess_task
            else:
                insight, charts = await _main._resolve_postprocess_results(
                    question=req.question, sql=res["sql"], rows=res["rows"],
                    columns=res["columns"], tables_used=res.get("tables_used", []),
                    planner=res.get("planner"),
                )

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
            record_stage_latency("time_to_final_answer", latency)
            observability = finalize_trace(trace_id, total_latency_ms=latency)
            evidence = EvidencePackage.build(
                sql=res["sql"],
                question=res["question"],
                schema_version=str(settings.SCHEMA_VERSION) if hasattr(settings, "SCHEMA_VERSION") else "",
                cache_key_version=_cache_key_version(),
                persona_id=getattr(req, "persona_id", None),
                source_tables=res.get("tables_used") or [],
                pii_masked=bool(access_context.get("pii_masked")),
                rbac_role=str(access_context.get("role") or ""),
                cache_layer="hit" if res.get("cached") else "miss",
            )
            _append_query_log(
                req, res.get("tables_used", []), latency, res.get("cached", False),
                query_id=query_id, sql=res.get("sql", ""), query_mode=res.get("query_mode"),
                planner_profile=res.get("planner_profile"),
                plan_violations=res.get("plan_violations", []),
                correction_attempts=int(res.get("correction_attempts", 0) or 0),
                correction_reasons=res.get("correction_reasons", []),
                sql_generation_attempts=int(res.get("sql_generation_attempts", 0) or 0),
                observability=observability, request_intent=request_intent,
                postprocess_quality=_compute_postprocess_quality(
                    insight=insight, charts=charts, request_intent=request_intent, data_gap=data_gap,
                ),
            )
            _append_audit_log(
                query_id=query_id, access_context=access_context, session_id=req.session_id,
                question=req.question, sql=res.get("sql", ""),
                tables_used=res.get("tables_used", []),
                row_count=len(res.get("rows", []) or []),
                duration_ms=latency, status="success",
                observability=observability, decision=res.get("decision"),
                cache_layer=("cache" if res.get("from_cache") else (
                    "semantic_cache" if res.get("semantic_sql_cache_hit") else (
                        "fewshot" if res.get("few_shot_examples_used") else ""
                    )
                )),
                evidence_token=evidence.reproducibility_token,
            )
            _emit_runtime_alerts(
                correction_attempts=int(res.get("correction_attempts", 0) or 0),
                correction_reasons=res.get("correction_reasons", []),
            )
            await asyncio.to_thread(_record_trial_query_success, access_context, trial_snapshot)

            investigation_ok, investigation_period = _resolve_investigation_metadata(
                rows=res["rows"],
                columns=res["columns"],
                planner=res.get("planner") or {},
                access_context=access_context,
            )
            done_response = QueryResponse(
                query_id=query_id,
                question=res["question"], sql=res["sql"],
                columns=res["columns"],
                column_labels=res.get("column_labels") or field_labels(res["columns"]),
                rows=res["rows"], charts=charts,
                chart_config=charts[0] if charts else None,
                entity_resolutions=res["entity_resolutions"],
                cached=res.get("cached", False),
                latency_ms=latency, insight=insight,
                query_mode=res.get("query_mode"), planner=res.get("planner"),
                observability=observability,
                debug_metadata=_build_debug_metadata(followup_context, res["sql"]),
                request_intent=request_intent,
                unit_metadata=build_unit_metadata(res["rows"], res["columns"]),
                user_id=str(access_context.get("user_id") or ""),
                user_role=str(access_context.get("role") or ""),
                rbac_filters_applied=res.get("rbac_filters_applied", []),
                decision=res.get("decision"),
                dataset_version=dataset_meta.get("dataset_version", "") if _dataset_cache_safe else "",
                data_period_notice=_merge_user_notice(followup_notice, res.get("data_period_notice")),
                investigation_supported=investigation_ok,
                investigation_period=investigation_period,
                evidence=evidence,
            )
            _main.session_context_store.record_turn(
                session_id=req.session_id,
                question=res["question"],
                sql=res["sql"],
                columns=res["columns"],
                rows=res["rows"],
                resolved_reference=(followup_context or {}).get("resolved_reference") if followup_context else None,
                planner=res.get("planner") or {},
                dataset_version=dataset_meta.get("dataset_version", "") if _dataset_cache_safe else "",
            )
            # Fail-open user memory capture — must not affect response
            try:
                _capture_user_memory_signal(request_intent, res, access_context)
            except Exception:
                logger.debug("user_memory capture skipped", exc_info=True)
            yield _sse_envelope("done", {"response": _serialize_query_response(done_response).model_dump()})
        except ValueError as e:
            abort_trace(trace_id)
            _append_audit_log(
                query_id=query_id, access_context=access_context, session_id=req.session_id,
                question=req.question, sql="", tables_used=[], row_count=0,
                duration_ms=int((time.time() - start) * 1000),
                status="error", error=str(e),
            )
            yield _sse_envelope("error", _public_error_payload(400, _sanitize_pipeline_error_detail(str(e))))
        except RuntimeError as e:
            abort_trace(trace_id)
            status_code, detail = _map_runtime_error(str(e))
            logger.exception("LLM runtime failure while streaming query")
            _append_audit_log(
                query_id=query_id, access_context=access_context, session_id=req.session_id,
                question=req.question, sql="", tables_used=[], row_count=0,
                duration_ms=int((time.time() - start) * 1000),
                status="error", error=str(e),
            )
            yield _sse_envelope("error", _public_error_payload(status_code, detail))
        except Exception:
            abort_trace(trace_id)
            logger.exception("Unexpected error while streaming query")
            _append_audit_log(
                query_id=query_id, access_context=access_context, session_id=req.session_id,
                question=req.question, sql="", tables_used=[], row_count=0,
                duration_ms=int((time.time() - start) * 1000),
                status="error", error="Internal server error",
            )
            yield _sse_envelope("error", _public_error_payload(500, "Internal server error"))
        finally:
            reset_current_persona_id(persona_token)
            reset_trace(trace_token)

    stream_response = StreamingResponse(event_generator(), media_type="text/event-stream")
    if trial_snapshot.get("should_warn_on_success"):
        stream_response.headers["X-Trial-Warning"] = "30"
    return stream_response


@router.post("/api/tasks")
async def create_task(req: TaskRequest):
    _reject_public_demo_admin_access()
    import uuid
    return {"task_id": str(uuid.uuid4())[:8], "status": "created", "message": f"Tạo task thành công: {req.action.title}"}


# ---------------------------------------------------------------------------
# C2 (Phase 2) — Chart drill-down endpoint
# ---------------------------------------------------------------------------

@router.post("/api/query/drill")
async def chart_drill(req: ChartDrillRequest, request: Request):
    """Pipeline-backed chart drill-down.

    Every drill goes through the full query pipeline (allowlist, AST guard,
    column validator, LIMIT clamp). Client-side row slicing is explicitly
    forbidden. Lineage is recorded in artifact_store.

    Gated by CHART_DRILL_ENABLED (default off).  Returns ChartDrillResponse.
    """

    _reject_public_demo_admin_access()

    if not settings.CHART_DRILL_ENABLED:
        raise HTTPException(status_code=404, detail="Chart drill is not enabled on this server.")

    client_ip = _extract_forwarded_ip(request)
    _enforce_public_demo_query_quota(request)
    access_context = await _build_access_context(request)
    _check_rate_limit(req, client_ip, user_id=str(access_context.get("user_id") or ""))
    await asyncio.to_thread(_enforce_trial_query_access, access_context)
    _enforce_subscription_active(access_context)

    t_start = time.monotonic()
    db_path = _resolve_query_db_path(access_context)

    from chart_drill import execute_drill
    drill_result = await execute_drill(
        parent_query_id=req.parent_query_id,
        parent_question=req.parent_question,
        parent_dataset_version=req.parent_dataset_version,
        dimension=req.dimension,
        value=req.value,
        date_from=req.date_from,
        date_to=req.date_to,
        target_grain=req.target_grain,
        db_path=db_path,
        access_context=access_context,
        session_id=req.session_id,
        parent_metric=req.parent_metric,
        parent_metric_label=req.parent_metric_label,
    )

    if "error" in drill_result and not drill_result.get("sql"):
        raise HTTPException(
            status_code=400,
            detail=drill_result.get("error", "Drill query failed"),
        )

    # Build insight for the drill result (reuse existing pipeline helpers)
    insight = None
    charts: list = []
    pipeline_result = drill_result.pop("_pipeline_result", {})
    if pipeline_result and pipeline_result.get("rows"):
        try:
            insight, charts = await _resolve_postprocess_results(
                question=drill_result["drill_question"],
                sql=pipeline_result.get("sql") or "",
                rows=pipeline_result.get("rows") or [],
                columns=pipeline_result.get("columns") or [],
                tables_used=pipeline_result.get("tables_used", []),
                planner=pipeline_result.get("planner"),
            )
        except Exception as pp_err:
            logger.debug("chart_drill: postprocess failed (non-critical): %s", pp_err)

    # Ensure column_labels is always populated — fall back to field_labels when
    # the pipeline result didn't populate them (e.g. some abstain paths).
    col_labels = drill_result.get("column_labels") or {}
    if not col_labels and drill_result.get("columns"):
        from semantic import field_labels as _field_labels
        col_labels = _field_labels(drill_result["columns"])

    lineage = ChartDrillLineage(
        parent_query_id=drill_result["lineage"]["parent_query_id"],
        drill_dimension=drill_result["lineage"]["drill_dimension"],
        drill_value=drill_result["lineage"].get("drill_value"),
        date_from=drill_result["lineage"].get("date_from"),
        date_to=drill_result["lineage"].get("date_to"),
        target_grain=drill_result["lineage"].get("target_grain"),
        artifact_id=drill_result["lineage"].get("artifact_id"),
    )

    return ChartDrillResponse(
        query_id=drill_result.get("query_id", ""),
        drill_question=drill_result["drill_question"],
        sql=drill_result.get("sql", ""),
        columns=drill_result.get("columns", []),
        column_labels=col_labels,
        rows=drill_result.get("rows", []),
        charts=charts,
        unit_metadata=(
            build_unit_metadata(drill_result.get("rows", []), drill_result.get("columns", []))
            if drill_result.get("rows") and drill_result.get("columns")
            else {}
        ),
        insight=insight,
        latency_ms=int((time.monotonic() - t_start) * 1000),
        lineage=lineage,
        abstained=drill_result.get("abstained", False),
        abstain_message=drill_result.get("abstain_message"),
        self_verify_passed=drill_result.get("self_verify_passed"),
        ast_enforced=drill_result.get("ast_enforced", False),
        cached=drill_result.get("cached", False),
        parent_metric=req.parent_metric,
        parent_metric_label=req.parent_metric_label,
    )
