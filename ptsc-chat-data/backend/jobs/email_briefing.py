"""Scheduled executive briefing batch job.

MVP foundation only: the cron endpoint and rollout flag land first so the
feature can merge safely with zero user-visible impact while the content and
RBAC pipeline are built out behind it.
"""
from __future__ import annotations

from typing import Any

from briefing_engine import run_daily_briefings_impl


def run_daily_briefings(*, dry_run: bool = False) -> list[dict[str, Any]]:
    """Return per-delivery results for the daily briefing batch.

    Synchronous wrapper for the async briefing engine so cron and tests can call
    a simple function.
    """
    import asyncio

    return asyncio.run(run_daily_briefings_impl(dry_run=dry_run))
