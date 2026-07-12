"""Public-demo sanitization: mask internal IDs, redact reasons, narrow payloads.

Used by query.py (POST /query + /query/stream) and ops error responses.
PUBLIC_DEMO_MODE strips internal_id-shaped fields and rewrites HTTP errors
so demo users never see backend stack traces or raw identifiers.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException

from config import settings
from schemas import (
    ActionItem,
    InsightResponse,
    PublicQueryResponse,
    PublicRagSearchHit,
    QueryResponse,
    RagSearchHit,
    RequestIntentDecision,
)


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
                source_kind=str(payload.get("source_kind") or "document"),
                doc_date=payload.get("doc_date"),
                page=payload.get("page"),
                section=str(payload.get("section") or ""),
                content=str(payload.get("content") or ""),
                score=float(payload.get("score") or 0.0),
                vector_score=float(payload.get("vector_score") or 0.0),
                text_score=float(payload.get("text_score") or 0.0),
                fusion_score=float(payload.get("fusion_score") or payload.get("score") or 0.0),
                reranker_score=(
                    float(payload.get("reranker_score"))
                    if payload.get("reranker_score") is not None
                    else None
                ),
                reranker_applied=bool(payload.get("reranker_applied")),
                rerank_mode=str(payload.get("rerank_mode") or ""),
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
        external_sources=list(response.external_sources or []),
        response_type=response.response_type,
        web_search_status=response.web_search_status,
        web_search_notice=response.web_search_notice,
        data_period_notice=response.data_period_notice,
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


_INTERNAL_PIPELINE_ERROR_MARKERS = (
    "disallowed table access",
    "unknown column reference",
    "unknown selected column",
    "cte alias collides",
    "forbidden sql operation",
    "sql comments are not allowed",
    "only one sql statement",
    "only select queries",
    "model returned empty sql",
    "sql không tương thích schema hiện tại",
    "sql không hợp lệ hoặc lỗi sqlite runtime",
    # F5 hardening (CTO nghiệm thu 2026-07-11): the D6-exact leak was the plan-profile
    # WRAPPER message raised at sql_engine.py:2774 —
    # "Planner profile '<name>' chưa đáp ứng: Thiếu bảng bắt buộc: dim_asset, ..." —
    # which embeds raw table names via the joined residual_violations (e.g. :1553) but
    # matched none of the lower-level markers above. Redact the wrapper + its
    # table-name violation so this class can never reach chat via any path, not only
    # the (now layer-1-closed) heavy-asset follow-up.
    "planner profile",
    "chưa đáp ứng",
    "thiếu bảng bắt buộc",
)

_HONEST_ABSTAIN_MESSAGE = (
    "Chưa đủ dữ liệu để trả lời câu hỏi này theo đúng ngữ cảnh hiện tại. "
    "Vui lòng thử hỏi cụ thể hơn hoặc chọn một câu hỏi gợi ý khác."
)


def _sanitize_pipeline_error_detail(message: str) -> str:
    """Never let a planner/SQL-validator internal message (table/column names, raw
    DB driver text) reach chat, for ANY tenant — unlike `_public_error_payload`,
    this is NOT gated on PUBLIC_DEMO_MODE. F5 (dev brief 2026-07-11): a
    profile-resolution failure (e.g. a heavy-only metric/table resolving for a
    non-heavy tenant) must degrade to an honest abstain, not a raw ValueError
    with table/column names embedded — those names were shown to real users as
    the chat error text (and, via it, any FE-derived follow-up chips).
    """
    lowered = str(message or "").strip().lower()
    if any(marker in lowered for marker in _INTERNAL_PIPELINE_ERROR_MARKERS):
        return _HONEST_ABSTAIN_MESSAGE
    return str(message or "").strip() or _HONEST_ABSTAIN_MESSAGE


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
