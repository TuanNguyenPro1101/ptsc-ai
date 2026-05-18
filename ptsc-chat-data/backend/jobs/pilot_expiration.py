"""Pilot expiration lifecycle job.

Transitions pilot orgs into a read-only plan after a 7-day grace window.
During the grace window, a single warning email is sent to the org admin/owner.

Can run two ways:
  1. Inngest cron (if INNGEST_SIGNING_KEY configured)
  2. Standalone: python backend/jobs/pilot_expiration.py --dry-run
"""
from __future__ import annotations

import argparse
import datetime as dt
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
from observability import utcnow_iso
from operational_store import OperationalStore
from org_store import update_org_billing_state

_GRACE_DAYS = 7
_WARNING_TEMPLATE = "pilot_ending"
_ENDED_TEMPLATE = "pilot_ended"
_WARNING_AUDIT_ACTION = "billing.pilot_ending"
_ENDED_AUDIT_ACTION = "billing.pilot_ended"


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _parse_iso_datetime(value: Any) -> dt.datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return dt.datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(dt.timezone.utc)
    except Exception:
        return None


def _connect_app_db():
    connector = str(settings.DATA_CONNECTOR or "").strip().lower()
    if connector == "postgres":
        from postgres_pool import acquire

        return acquire(settings.DATABASE_URL)
    conn = sqlite3.connect(str(settings.DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def _fetch_pilot_org_contacts() -> list[dict[str, Any]]:
    connector = str(settings.DATA_CONNECTOR or "").strip().lower()
    placeholder = "%s" if connector == "postgres" else "?"
    sql = f"""
        SELECT
            o.org_id,
            o.org_name,
            o.industry,
            o.plan,
            o.billing_status,
            o.created_at,
            o.updated_at,
            o.discount_code,
            o.discount_applied_at,
            o.pilot_expires_at,
            o.payment_method_added_at,
            m.user_id,
            m.user_email,
            m.role,
            m.joined_at
        FROM orgs o
        LEFT JOIN org_members m
          ON m.org_id = o.org_id
         AND m.role IN ('owner', 'admin')
        WHERE o.plan = {placeholder}
          AND o.pilot_expires_at IS NOT NULL
        ORDER BY o.org_id, CASE WHEN m.role = 'owner' THEN 0 ELSE 1 END, m.joined_at
    """
    rows: list[Any]
    if connector == "postgres":
        with _connect_app_db() as conn:
            rows = conn.execute(sql, ("pilot",)).fetchall()
    else:
        conn = _connect_app_db()
        try:
            rows = conn.execute(sql, ("pilot",)).fetchall()
        finally:
            conn.close()

    orgs: dict[str, dict[str, Any]] = {}
    for row in rows:
        payload = dict(row)
        org_id = str(payload.get("org_id") or "").strip()
        if not org_id:
            continue
        existing = orgs.get(org_id)
        if existing is None:
            orgs[org_id] = payload
            continue
        if not str(existing.get("user_email") or "").strip() and str(payload.get("user_email") or "").strip():
            orgs[org_id] = payload
    return list(orgs.values())


def _append_audit(store: OperationalStore, *, org_id: str, action: str, question: str, template_id: str | None = None) -> None:
    store.append_audit_log(
        {
            "tenant_id": org_id,
            "query_id": f"{action}:{org_id}:{utcnow_iso()}",
            "user_id": "system",
            "user_role": "system",
            "session_id": "pilot_expiration",
            "question": question,
            "sql": "",
            "tables_used": ["orgs", "org_members"],
            "row_count": 1,
            "duration_ms": 0,
            "connector": "pilot_expiration",
            "status": "ok",
            "action": action,
            "source": "pilot_expiration",
            "template_id": template_id,
        }
    )


def _maybe_send_warning(
    *,
    org: dict[str, Any],
    expires_at: dt.datetime,
    now: dt.datetime,
    dry_run: bool,
    store: OperationalStore,
) -> dict[str, Any]:
    org_id = str(org.get("org_id") or "").strip()
    if not org_id:
        return {"skipped": True, "reason": "missing_org_id"}
    if store.has_audit_action(tenant_id=org_id, action=_WARNING_AUDIT_ACTION, template_id=_WARNING_TEMPLATE):
        return {"org_id": org_id, "skipped": True, "reason": "already_warned"}
    user_email = str(org.get("user_email") or "").strip()
    if not user_email:
        return {"org_id": org_id, "skipped": True, "reason": "no_email"}

    send_result = send_lifecycle_email(
        template_id=_WARNING_TEMPLATE,
        org=dict(org),
        user_id=str(org.get("user_id") or ""),
        user_email=user_email,
        dry_run=dry_run,
    )
    if not dry_run:
        grace_ends_at = expires_at + dt.timedelta(days=_GRACE_DAYS)
        _append_audit(
            store,
            org_id=org_id,
            action=_WARNING_AUDIT_ACTION,
            question=(
                f"pilot warning sent after expiry={expires_at.isoformat()} "
                f"grace_ends_at={grace_ends_at.isoformat()} "
                f"now={now.isoformat()}"
            ),
            template_id=_WARNING_TEMPLATE,
        )
    return {
        "org_id": org_id,
        "action": "warning_sent",
        "template": _WARNING_TEMPLATE,
        "dry_run": bool(dry_run),
        "send_result": send_result,
    }


def _maybe_end_pilot(
    *,
    org: dict[str, Any],
    expires_at: dt.datetime,
    now: dt.datetime,
    dry_run: bool,
    store: OperationalStore,
) -> dict[str, Any]:
    org_id = str(org.get("org_id") or "").strip()
    if not org_id:
        return {"skipped": True, "reason": "missing_org_id"}
    if not dry_run:
        update_org_billing_state(org_id=org_id, plan="pilot_ended")
        _append_audit(
            store,
            org_id=org_id,
            action=_ENDED_AUDIT_ACTION,
            question=(
                f"pilot transitioned to pilot_ended expiry={expires_at.isoformat()} "
                f"grace_days={_GRACE_DAYS} now={now.isoformat()}"
            ),
            template_id=_ENDED_TEMPLATE,
        )

    user_email = str(org.get("user_email") or "").strip()
    if not user_email:
        return {"org_id": org_id, "action": "pilot_ended", "skipped": True, "reason": "no_email"}
    send_result = send_lifecycle_email(
        template_id=_ENDED_TEMPLATE,
        org={**org, "plan": "pilot_ended"},
        user_id=str(org.get("user_id") or ""),
        user_email=user_email,
        dry_run=dry_run,
    )
    return {
        "org_id": org_id,
        "action": "pilot_ended",
        "template": _ENDED_TEMPLATE,
        "dry_run": bool(dry_run),
        "send_result": send_result,
    }


def run_daily(*, dry_run: bool = False, now: dt.datetime | None = None) -> list[dict[str, Any]]:
    current_time = (now or _utcnow()).astimezone(dt.timezone.utc)
    store = OperationalStore(str(settings.DB_PATH))
    store.ensure_tables()
    results: list[dict[str, Any]] = []
    for org in _fetch_pilot_org_contacts():
        expires_at = _parse_iso_datetime(org.get("pilot_expires_at"))
        if expires_at is None:
            results.append({"org_id": org.get("org_id"), "skipped": True, "reason": "invalid_expiry"})
            continue
        if expires_at > current_time:
            results.append({"org_id": org.get("org_id"), "skipped": True, "reason": "not_due"})
            continue
        if expires_at <= current_time - dt.timedelta(days=_GRACE_DAYS):
            results.append(
                _maybe_end_pilot(
                    org=org,
                    expires_at=expires_at,
                    now=current_time,
                    dry_run=dry_run,
                    store=store,
                )
            )
            continue
        results.append(
            _maybe_send_warning(
                org=org,
                expires_at=expires_at,
                now=current_time,
                dry_run=dry_run,
                store=store,
            )
        )
    return results


def _make_inngest_function():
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
            fn_id="daily-pilot-expiration",
            trigger=inngest.TriggerCron(cron="0 9 * * *"),
        )
        async def daily_pilot_expiration(ctx: inngest.Context, step: inngest.Step) -> list[dict]:
            return await step.run("pilot-expiration", lambda: run_daily(dry_run=False))

        return inngest_client, daily_pilot_expiration
    except Exception:
        return None, None


inngest_client, inngest_daily_fn = _make_inngest_function()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run pilot expiration batch")
    parser.add_argument("--dry-run", action="store_true", help="Simulate lifecycle without persisting transitions")
    args = parser.parse_args()
    output = run_daily(dry_run=args.dry_run)
    print(f"Processed: {len(output)}")
    for item in output:
        print(item)
