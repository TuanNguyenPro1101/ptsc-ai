"""Feedback endpoint: thumbs up/down on prior queries; promotes positive feedback to few-shot store."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from config import settings
from feedback_exporter import export_negative_feedback
from learning_store import promote_feedback_example, promote_feedback_example_postgres
from observability import utcnow_iso
from org_store import get_org
from routers._audit import _find_query_log_entry
from routers._deps import (
    _build_access_context,
    _check_feedback_rate_limit,
    _connect_app_db,
    _ensure_feedback_tables,
    _ops_store,
)
from schemas import FeedbackRequest, FeedbackResponse

router = APIRouter()
logger = logging.getLogger(__name__)


def _save_feedback_sync(req: FeedbackRequest, access_context: dict[str, Any]) -> tuple[FeedbackResponse, dict[str, Any], bool]:
    query_id = req.query_id.strip()
    log_item = _find_query_log_entry(query_id)
    session_hash = str(log_item.get("session_hash") or "")
    tenant_id = str(access_context.get("org_id") or "default").strip() or "default"
    user_id = str(access_context.get("user_id") or settings.DEFAULT_USER_ID).strip() or "anonymous"
    org = get_org(tenant_id) or {}
    feedback_row = {
        "tenant_id": tenant_id,
        "org_name": str(org.get("org_name") or ""),
        "industry": str(org.get("industry") or ""),
        "query_id": query_id,
        "session_id": session_hash,
        "question": str(log_item.get("question") or ""),
        "sql": str(log_item.get("sql") or ""),
        "rating": req.rating,
        "reason": req.reason,
        "user_id": user_id,
        "user_email": str(access_context.get("email") or ""),
        "user_role": str(access_context.get("role") or ""),
        "query_mode": str(req.query_mode or log_item.get("query_mode") or ""),
        "answer_preview": str(req.answer_preview or ""),
        "created_at": utcnow_iso(),
    }
    inserted = _ops_store().save_feedback(feedback_row)
    if req.rating == "up" and settings.ENABLE_FEWSHOT_RETRIEVAL:
        if str(settings.LEARNING_STORE or "").strip().lower() == "postgres":
            promote_feedback_example_postgres(
                tenant_id=tenant_id,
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
                    tenant_id=tenant_id,
                    query_id=query_id,
                    question=str(log_item.get("question") or ""),
                    sql=str(log_item.get("sql") or ""),
                    tables_used=json.dumps(log_item.get("tables_used") or [], ensure_ascii=False),
                    user_id=user_id,
                )
                conn.commit()
            finally:
                conn.close()
    return FeedbackResponse(ok=True, query_id=query_id, rating=req.rating), feedback_row, inserted


@router.post("/api/feedback", response_model=FeedbackResponse)
async def submit_feedback(req: FeedbackRequest, request: Request):
    try:
        access_context = await _build_access_context(request)
        _check_feedback_rate_limit(request)
        await asyncio.to_thread(_ensure_feedback_tables)
        response, feedback_row, inserted = await asyncio.to_thread(_save_feedback_sync, req, access_context)
        if req.rating == "down" and inserted:
            asyncio.create_task(asyncio.to_thread(export_negative_feedback, feedback_row))
            # Org Memory flywheel: suggest unrecognized terms from dislike feedback
            asyncio.create_task(asyncio.to_thread(_suggest_org_memory_from_dislike, feedback_row, access_context))
        return response
    except HTTPException:
        raise
    except Exception:
        logger.exception("Failed to save feedback")
        raise HTTPException(status_code=500, detail="Could not save feedback")


def _suggest_org_memory_from_dislike(feedback_row: dict[str, Any], access_context: dict[str, Any]) -> None:
    """Flywheel: when user dislikes an answer, suggest unrecognized terms as org_memory entries.

    Best-effort — failures are silent. Only creates 'proposed' entries for admin review.
    """
    try:
        question = str(feedback_row.get("question", "")).strip()
        tenant_id = str(feedback_row.get("tenant_id", "default")).strip()
        if not question or not tenant_id:
            return
        # Extract potential unrecognized terms (simple heuristic: words > 3 chars not in common list)
        from org_memory_store import suggest_from_feedback
        # Use the question itself as the term suggestion (admin will refine)
        reason = str(feedback_row.get("reason", "")).strip()
        term = reason if reason and len(reason) < 100 else question[:100]
        suggest_from_feedback(term=term, tenant_id=tenant_id)
    except Exception:
        pass
