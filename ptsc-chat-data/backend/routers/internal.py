"""Machine-to-machine internal endpoints."""

from __future__ import annotations

import asyncio
import hmac
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from config import settings
from jobs.email_briefing import run_daily_briefings

router = APIRouter()


def _validate_cron_secret(request: Request) -> None:
    expected = str(settings.INTERNAL_CRON_SECRET or "").strip()
    provided = str(request.headers.get("X-Cron-Secret") or "").strip()
    if not expected or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=403, detail="Invalid cron secret")


def _summarize_briefing_results(results: list[dict[str, Any]]) -> dict[str, int]:
    summary = {"sent": 0, "skipped": 0, "failed": 0, "total": len(results)}
    for item in results:
        status = str(item.get("status") or "").strip().lower()
        if status == "sent":
            summary["sent"] += 1
        elif status == "skipped":
            summary["skipped"] += 1
        elif status == "failed":
            summary["failed"] += 1
    return summary


@router.post("/api/internal/cron/run-briefings")
async def run_briefings_cron(
    request: Request,
    dry_run: bool = Query(False, description="Simulate sends without calling the email provider."),
):
    _validate_cron_secret(request)
    if not settings.EMAIL_BRIEFINGS_ENABLED:
        return {"status": "disabled", "sent": 0, "skipped": 0, "failed": 0, "total": 0}

    results = await asyncio.to_thread(run_daily_briefings, dry_run=bool(dry_run))
    return {"status": "ok", **_summarize_briefing_results(results)}
