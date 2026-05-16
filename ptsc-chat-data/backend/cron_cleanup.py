"""Cron stub: hard-delete orgs past their 30-day soft-delete grace period.

SEC ref: SEC-12.1 / P4.
Intended to be invoked by a scheduled task (Railway cron, external scheduler, etc.).
Only operates in Postgres mode; SQLite demo DB is not affected.

Suggested schedule: daily at 02:00 UTC.
"""
import logging
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)


def hard_delete_expired_orgs() -> int:
    """Delete orgs where deleted_at < NOW() - 30 days. Returns count deleted.

    Idempotent — safe to run multiple times.
    """
    from config import settings

    if str(settings.DATA_CONNECTOR or "").strip().lower() != "postgres":
        logger.debug("hard_delete_expired_orgs: skipping (not postgres mode)")
        return 0

    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    from org_store import _postgres_connect

    with _postgres_connect() as conn:
        result = conn.execute(
            "DELETE FROM public.orgs WHERE deleted_at IS NOT NULL AND deleted_at < %s",
            (cutoff,),
        )
        count = int(result.rowcount or 0)

    if count:
        logger.info("hard_delete_expired_orgs: permanently removed %d expired orgs (cutoff=%s)", count, cutoff.isoformat())
    else:
        logger.debug("hard_delete_expired_orgs: no expired orgs found (cutoff=%s)", cutoff.isoformat())

    return count


if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO)
    deleted = hard_delete_expired_orgs()
    print(f"Deleted {deleted} org(s).")
    sys.exit(0)
