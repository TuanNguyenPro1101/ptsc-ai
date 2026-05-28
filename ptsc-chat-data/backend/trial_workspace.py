"""Trial workspace bootstrap — seed a per-tenant SQLite copy of the demo data.

When a new user signs up (role='trial'), they need a workspace that already has
data so they can actually try the product. The brief calls for "Pre-loaded
heavy_industry sample data" so trial users see meaningful queries instead of an
empty workspace.

Approach: copy the canonical demo seed DB (`ptsc_demo.db`) to a per-org file
under `TENANT_DATASET_DIR`. Set `orgs.active_sqlite_db_path` to that file so the
query pipeline + readiness endpoint route to it. Idempotent — if the org
already has `active_sqlite_db_path` set, this is a no-op.

Postgres mode: deferred — production deploys use tenant_provisioner to create a
schema per org, and the seed data flow there is a follow-up. For Year 1 VN
direct-sales motion, SQLite-only trial seed is acceptable since the first
pilots will all run on the SQLite-backed dev/staging stack.
"""
from __future__ import annotations

import logging
import shutil
import sqlite3
from pathlib import Path

from config import settings
from observability import utcnow_iso

logger = logging.getLogger(__name__)


def _demo_seed_path() -> Path:
    """Canonical demo seed DB shipped with the repo."""
    return Path(__file__).resolve().parent.parent / "ptsc_demo.db"


def _tenant_dataset_path(org_id: str) -> Path:
    base = Path(str(settings.TENANT_DATASET_DIR or "./tenant_datasets")).expanduser()
    base.mkdir(parents=True, exist_ok=True)
    return base / f"{org_id}.db"


def seed_trial_workspace(*, org_id: str, db_path: str) -> dict[str, object]:
    """Seed a trial org's workspace with the heavy_industry demo data.

    Returns: {"seeded": bool, "active_sqlite_db_path": str | None, "reason": str}

    Skips work in 3 cases:
    - org already has active_sqlite_db_path set (idempotent)
    - demo seed DB missing from repo (defensive, should never happen)
    - DATA_CONNECTOR is postgres (handled by tenant_provisioner separately)
    """
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        return {"seeded": False, "active_sqlite_db_path": None, "reason": "postgres_mode_deferred"}

    seed = _demo_seed_path()
    if not seed.exists():
        logger.warning("Trial seed DB missing at %s — skipping seed for org_id=%s", seed, org_id)
        return {"seeded": False, "active_sqlite_db_path": None, "reason": "seed_db_missing"}

    target = _tenant_dataset_path(org_id)
    conn = sqlite3.connect(db_path)
    try:
        existing = conn.execute(
            "SELECT active_sqlite_db_path FROM orgs WHERE org_id = ?", (org_id,)
        ).fetchone()
    finally:
        conn.close()

    if existing and existing[0]:
        return {"seeded": False, "active_sqlite_db_path": str(existing[0]), "reason": "already_seeded"}

    shutil.copyfile(seed, target)
    now = utcnow_iso()
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            UPDATE orgs
            SET active_sqlite_db_path = ?,
                active_imported_at = ?,
                active_import_batch_id = ?,
                active_import_source_path = ?,
                updated_at = ?
            WHERE org_id = ?
            """,
            (str(target), now, f"trial_seed_{now}", str(seed), now, org_id),
        )
        conn.commit()
    finally:
        conn.close()
    try:
        from org_store import org_cache_invalidate
        org_cache_invalidate(org_id)
    except Exception:
        pass

    logger.info("Seeded trial workspace for org_id=%s at %s", org_id, target)
    return {"seeded": True, "active_sqlite_db_path": str(target), "reason": "ok"}
