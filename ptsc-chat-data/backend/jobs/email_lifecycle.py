"""Email lifecycle cron job — Welcome + Day 3/7/11/14 sequences.

Can run two ways:
  1. Inngest cron (if INNGEST_SIGNING_KEY configured) — mount via main.py
  2. Standalone: python backend/jobs/email_lifecycle.py --dry-run

Pilot orgs (discount_code='PILOT6MO') skip Day 11 and Day 14 emails.
Orgs where the admin user has marketing_opt_in=false are skipped for all marketing emails.
Transactional emails (billing alerts, password reset) never call this module.
"""
from __future__ import annotations

import argparse
import datetime
import sqlite3
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
for p in (str(ROOT / "backend"),):
    if p not in sys.path:
        sys.path.insert(0, p)

from config import settings
from notifications import send_lifecycle_email

# How many days after signup each email fires
_SCHEDULE: list[tuple[int, str]] = [
    (0, "welcome"),   # send on signup day (triggered separately, see below)
    (3, "day3"),
    (7, "day7"),
    (11, "day11"),
    (14, "day14"),
]

# Templates that pilot orgs skip
_PILOT_SKIP = {"day11", "day14"}
_PILOT_DISCOUNT_CODE = "PILOT6MO"


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(settings.DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def _orgs_due_today(conn: sqlite3.Connection, target_day: int) -> list[dict[str, Any]]:
    """Return orgs whose (today - created_at) == target_day."""
    today = datetime.date.today().isoformat()
    rows = conn.execute(
        """
        SELECT o.org_id, o.org_name, o.industry, o.created_at,
               o.discount_code,
               m.user_id, m.user_email, m.marketing_opt_in
        FROM orgs o
        JOIN org_members m ON m.org_id = o.org_id AND m.role IN ('admin', 'owner')
        WHERE DATE(o.created_at) = DATE(?, ?)
          AND (m.marketing_opt_in IS NULL OR m.marketing_opt_in = 1)
        ORDER BY o.created_at
        """,
        (today, f"-{target_day} days"),
    ).fetchall()
    return [dict(r) for r in rows]


def _send_for_day(target_day: int, template_id: str, *, dry_run: bool) -> list[dict[str, Any]]:
    conn = _connect()
    orgs = _orgs_due_today(conn, target_day)
    conn.close()
    results = []
    for org in orgs:
        if template_id in _PILOT_SKIP and str(org.get("discount_code") or "") == _PILOT_DISCOUNT_CODE:
            results.append({"org_id": org["org_id"], "skipped": True, "reason": "pilot_skip"})
            continue
        user_email = str(org.get("user_email") or "")
        if not user_email:
            results.append({"org_id": org["org_id"], "skipped": True, "reason": "no_email"})
            continue
        result = send_lifecycle_email(
            template_id=template_id,
            org=dict(org),
            user_id=str(org.get("user_id") or ""),
            user_email=user_email,
            dry_run=dry_run,
        )
        results.append({"org_id": org["org_id"], "template": template_id, **result})
    return results


def run_daily(*, dry_run: bool = False) -> list[dict[str, Any]]:
    """Process all lifecycle emails due today (Day 3, 7, 11, 14)."""
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        # This job still reads orgs/org_members (incl. marketing_opt_in) from the
        # container-local SQLite file. On the Postgres connector that file is empty
        # and ephemeral, so it would read zero opt-outs and email everyone. Fail
        # loud until the query is ported to Postgres — the port is signal-gated to
        # when marketing email (Inngest) is actually enabled (it is dormant today:
        # no INNGEST_SIGNING_KEY, not mounted). See
        # docs/audit/durability-class-sweep-2026-07-02.md (latent #3).
        raise RuntimeError(
            "email_lifecycle.run_daily is not ported to the Postgres connector; "
            "refusing to run to avoid emailing opted-out users."
        )
    all_results: list[dict[str, Any]] = []
    for day, template_id in _SCHEDULE:
        if day == 0:
            continue  # welcome is triggered at signup, not daily cron
        results = _send_for_day(day, template_id, dry_run=dry_run)
        all_results.extend(results)
    return all_results


def send_welcome(
    *,
    org: dict[str, Any],
    user_id: str,
    user_email: str,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Send welcome email immediately after org creation."""
    return send_lifecycle_email(
        template_id="welcome",
        org=org,
        user_id=user_id,
        user_email=user_email,
        dry_run=dry_run,
    )


# ── Inngest integration (optional) ────────────────────────────────────────────

def _make_inngest_function():
    """Return Inngest function if INNGEST_SIGNING_KEY is set, else None."""
    signing_key = str(settings.INNGEST_SIGNING_KEY or "").strip()
    if not signing_key:
        return None, None
    try:
        import inngest

        inngest_client = inngest.Inngest(
            app_id="orca-ai",
            signing_key=signing_key,
            is_production=bool(settings.PRODUCTION_MODE),
        )

        @inngest_client.create_function(
            fn_id="daily-email-lifecycle",
            trigger=inngest.TriggerCron(cron="0 9 * * *"),  # 9am daily (UTC)
        )
        async def daily_email_lifecycle(ctx: inngest.Context, step: inngest.Step) -> list[dict]:
            results = await step.run("send-lifecycle-emails", lambda: run_daily(dry_run=False))
            return results

        return inngest_client, daily_email_lifecycle
    except Exception:
        return None, None


inngest_client, inngest_daily_fn = _make_inngest_function()


# ── Standalone CLI ─────────────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run email lifecycle batch")
    parser.add_argument("--dry-run", action="store_true", help="Simulate sends without calling Resend")
    args = parser.parse_args()
    results = run_daily(dry_run=args.dry_run)
    sent = sum(1 for r in results if not r.get("skipped"))
    skipped = sum(1 for r in results if r.get("skipped"))
    print(f"Sent: {sent}  Skipped: {skipped}  Total: {len(results)}")
    for r in results:
        print(f"  {r}")
