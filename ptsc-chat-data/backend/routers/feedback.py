"""Feedback endpoint: thumbs up/down on prior queries; promotes positive feedback to few-shot store."""

from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, HTTPException, Request

from config import settings
from learning_store import promote_feedback_example, promote_feedback_example_postgres
from observability import utcnow_iso
from routers._audit import _find_query_log_entry
from routers._deps import (
    _check_feedback_rate_limit,
    _connect_app_db,
    _ensure_feedback_tables,
    _ops_store,
    _verify_api_key,
)
from schemas import FeedbackRequest, FeedbackResponse

router = APIRouter()
logger = logging.getLogger(__name__)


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


@router.post("/api/feedback", response_model=FeedbackResponse)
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
