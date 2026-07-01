"""Machine-to-machine internal endpoints."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request  # noqa: F401

from artifact_store import list_series
from briefing_artifact_engine import current_period_key, run_series_period
from config import settings
from jobs.email_briefing import run_daily_briefings
from org_store import list_all_orgs_summary
from routers._deps import _verify_internal_secret

router = APIRouter()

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
    _verify_internal_secret(request)
    if not settings.EMAIL_BRIEFINGS_ENABLED:
        return {"status": "disabled", "sent": 0, "skipped": 0, "failed": 0, "total": 0}

    results = await asyncio.to_thread(run_daily_briefings, dry_run=bool(dry_run))
    return {"status": "ok", **_summarize_briefing_results(results)}


@router.post("/api/internal/cron/run-artifact-series")
async def run_artifact_series_cron(request: Request):
    _verify_internal_secret(request)
    if not settings.ARTIFACT_SERIES_ENABLED:
        return {
            "status": "disabled",
            "processed": 0,
            "saved": 0,
            "degraded": 0,
            "failed": 0,
        }

    summary = {"processed": 0, "saved": 0, "degraded": 0, "failed": 0}
    for org in list_all_orgs_summary():
        org_id = str(org.get("org_id") or "").strip()
        if not org_id:
            continue
        for series in list_series(enabled_only=True, tenant_id=org_id):
            summary["processed"] += 1
            try:
                result = await run_series_period(
                    series=series,
                    period_key=current_period_key(frequency=str(series.get("frequency") or "monthly")),
                    org=org,
                    preview=False,
                )
                status = str(result.get("status") or "")
                if status == "saved":
                    summary["saved"] += 1
                elif status == "degraded":
                    summary["degraded"] += 1
                else:
                    summary["failed"] += 1
            except Exception:
                summary["failed"] += 1
    return {"status": "ok", **summary}
