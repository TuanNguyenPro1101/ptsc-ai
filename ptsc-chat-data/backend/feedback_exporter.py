"""Best-effort export of negative feedback to an external review sheet."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Any

from config import settings

logger = logging.getLogger(__name__)


def _trim(value: Any, limit: int = 1200) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "..."


def export_negative_feedback(row: dict[str, Any]) -> None:
    """Append a dislike row to the configured Google Apps Script webhook.

    This is intentionally best-effort: the local operational DB is the source
    of truth, and a sheet outage must never make the user's feedback fail.
    """
    if str(row.get("rating") or "").strip().lower() != "down":
        return
    url = str(settings.FEEDBACK_SHEET_WEBHOOK_URL or "").strip()
    if not url:
        return

    payload = {
        "secret": str(settings.FEEDBACK_SHEET_WEBHOOK_SECRET or "").strip(),
        "created_at": _trim(row.get("created_at"), 80),
        "org_id": _trim(row.get("tenant_id"), 160),
        "org_name": _trim(row.get("org_name"), 240),
        "industry": _trim(row.get("industry"), 120),
        "user_id": _trim(row.get("user_id"), 240),
        "user_email": _trim(row.get("user_email"), 320),
        "user_role": _trim(row.get("user_role"), 120),
        "query_id": _trim(row.get("query_id"), 120),
        "query_mode": _trim(row.get("query_mode"), 120),
        "question": _trim(row.get("question"), 1500),
        "reason": _trim(row.get("reason"), 1500),
        "answer_preview": _trim(row.get("answer_preview"), 1500),
        "sql_preview": _trim(row.get("sql"), 1500),
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        timeout = max(float(settings.FEEDBACK_SHEET_TIMEOUT_SECONDS or 8.0), 0.5)
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 200) or 200)
            if status >= 400:
                logger.warning("Feedback sheet webhook returned status=%s", status)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        logger.warning(
            "Feedback sheet export skipped after webhook failure; query_id=%s",
            payload.get("query_id"),
        )
