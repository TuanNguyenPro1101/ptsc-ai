"""Tests for the get_org() in-process cache (30s TTL).

Acceptance criteria from brief:
(a) trial_query_count is always fresh on a cached get_org() call
(b) after each mutation path, the next get_org() returns the new value (no staleness)
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_org(db_path: str, org_id: str, industry: str = "mechanical_manufacturing") -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT OR IGNORE INTO orgs (
                org_id, org_name, industry, plan, billing_status,
                trial_started_at, trial_ends_at, created_at, updated_at
            ) VALUES (?, ?, ?, 'trial', 'trialing', datetime('now'), datetime('now', '+14 days'), datetime('now'), datetime('now'))
            """,
            (org_id, org_id, industry),
        )
        conn.commit()
    finally:
        conn.close()


def _increment_trial_count(db_path: str, org_id: str, count: int) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO org_usage_counters (org_id, trial_query_count, updated_at) VALUES (?, ?, datetime('now'))",
            (org_id, count),
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# (a) trial_query_count is always fresh even on cache hit
# ---------------------------------------------------------------------------

def test_trial_query_count_is_fresh_on_cache_hit(tmp_path):
    """get_org() must return a fresh trial_query_count even when the org row
    is served from the in-process cache."""
    import main  # noqa: F401 — ensures DB_PATH is set
    from config import settings
    from org_store import get_org, _ORG_CACHE

    db_path = str(settings.DB_PATH)
    org_id = "cache-trial-fresh-test"
    _make_org(db_path, org_id)

    # First call — populates cache
    result1 = get_org(org_id)
    assert result1 is not None
    assert result1["trial_query_count"] == 0

    # Manually bump the counter in DB (simulates a query being counted)
    _increment_trial_count(db_path, org_id, 5)

    # Second call — should hit cache for org row but return fresh count
    result2 = get_org(org_id)
    assert result2 is not None
    assert result2["trial_query_count"] == 5, (
        f"Expected fresh trial_query_count=5 on cache hit, got {result2['trial_query_count']}"
    )

    # Verify the org row itself IS cached (industry unchanged)
    assert org_id in _ORG_CACHE
    assert result2["industry"] == "mechanical_manufacturing"


# ---------------------------------------------------------------------------
# (b) mutation paths invalidate cache correctly
# ---------------------------------------------------------------------------

def test_update_org_profile_invalidates_cache(tmp_path):
    import main  # noqa: F401
    from config import settings
    from org_store import get_org, update_org_profile, _ORG_CACHE

    db_path = str(settings.DB_PATH)
    org_id = "cache-profile-test"
    _make_org(db_path, org_id, industry="heavy_industry")

    # Warm cache
    r1 = get_org(org_id)
    assert r1["industry"] == "heavy_industry"
    assert org_id in _ORG_CACHE

    # Mutate
    update_org_profile(org_id=org_id, industry="mechanical_manufacturing")

    # Cache must be invalidated — next get_org hits DB
    assert org_id not in _ORG_CACHE
    r2 = get_org(org_id)
    assert r2["industry"] == "mechanical_manufacturing", (
        f"Expected industry=mechanical_manufacturing after update, got {r2['industry']}"
    )


def test_update_org_setup_state_invalidates_cache(tmp_path):
    import main  # noqa: F401
    from config import settings
    from org_store import get_org, update_org_setup_state, _ORG_CACHE

    db_path = str(settings.DB_PATH)
    org_id = "cache-setup-test"
    _make_org(db_path, org_id)

    get_org(org_id)  # warm cache
    assert org_id in _ORG_CACHE

    update_org_setup_state(org_id=org_id, setup_step="done", setup_template="mechanical_manufacturing")

    assert org_id not in _ORG_CACHE
    r = get_org(org_id)
    assert r["setup_step"] == "done"
    assert r["setup_template"] == "mechanical_manufacturing"


def test_update_org_dataset_state_invalidates_cache(tmp_path):
    import main  # noqa: F401
    from config import settings
    from org_store import get_org, update_org_dataset_state, _ORG_CACHE

    db_path = str(settings.DB_PATH)
    org_id = "cache-dataset-test"
    _make_org(db_path, org_id)

    get_org(org_id)  # warm cache
    assert org_id in _ORG_CACHE

    update_org_dataset_state(
        org_id=org_id,
        active_import_batch_id="batch-001",
        active_imported_at="2026-05-28T12:00:00",
    )

    assert org_id not in _ORG_CACHE
    r = get_org(org_id)
    assert r["active_import_batch_id"] == "batch-001"


def test_reset_org_dataset_state_invalidates_cache(tmp_path):
    import main  # noqa: F401
    from config import settings
    from org_store import get_org, update_org_dataset_state, reset_org_dataset_state, _ORG_CACHE

    db_path = str(settings.DB_PATH)
    org_id = "cache-reset-test"
    _make_org(db_path, org_id)

    update_org_dataset_state(org_id=org_id, active_import_batch_id="batch-xyz")
    get_org(org_id)  # warm cache
    assert org_id in _ORG_CACHE

    reset_org_dataset_state(org_id=org_id)

    assert org_id not in _ORG_CACHE
    r = get_org(org_id)
    assert r["active_import_batch_id"] is None


def test_update_org_billing_state_invalidates_cache(tmp_path):
    import main  # noqa: F401
    from config import settings
    from org_store import get_org, update_org_billing_state, _ORG_CACHE

    db_path = str(settings.DB_PATH)
    org_id = "cache-billing-test"
    _make_org(db_path, org_id)

    get_org(org_id)  # warm cache
    assert org_id in _ORG_CACHE

    update_org_billing_state(org_id=org_id, plan="active", billing_status="active")

    assert org_id not in _ORG_CACHE
    r = get_org(org_id)
    assert r["plan"] == "active"
