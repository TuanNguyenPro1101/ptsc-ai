"""Tests for the request-scoped get_org() cache.

The cache lives only for the duration of one HTTP request (a ContextVar that
defaults to None; begin/end wired in main.py's request-context middleware).

Invariants:
(a) Outside a request scope → NO caching (always fresh) — so tests/scripts and
    cross-request reads never see stale org data.
(b) Inside a request scope → the org row is cached (one DB read per request), but
    trial_query_count is ALWAYS fetched fresh (dynamic field, gates trial limits).
(c) org_cache_invalidate() + every mutator drop the entry so a mutation followed
    by a re-read in the SAME request returns fresh data.
(d) A new request scope starts empty (no cross-request staleness).
"""
from __future__ import annotations

import sqlite3

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_org(db_path: str, org_id: str, industry: str = "mechanical_manufacturing") -> None:
    # The test DB file persists across runs, so DELETE first to guarantee a
    # pristine row (an INSERT OR IGNORE would keep stale industry/state from a
    # previous run and make these cache assertions flaky).
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("DELETE FROM orgs WHERE org_id = ?", (org_id,))
        conn.execute("DELETE FROM org_usage_counters WHERE org_id = ?", (org_id,))
        conn.execute(
            """
            INSERT INTO orgs (
                org_id, org_name, industry, plan, billing_status,
                trial_started_at, trial_ends_at, created_at, updated_at
            ) VALUES (?, ?, ?, 'trial', 'trialing', datetime('now'), datetime('now', '+14 days'), datetime('now'), datetime('now'))
            """,
            (org_id, org_id, industry),
        )
        conn.commit()
    finally:
        conn.close()


def _set_industry_direct(db_path: str, org_id: str, industry: str) -> None:
    """Mutate the DB directly, bypassing the org_store mutators (so the cache is
    NOT invalidated) — used to prove caching/staleness behaviour."""
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("UPDATE orgs SET industry = ? WHERE org_id = ?", (industry, org_id))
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
# (a) no caching outside a request scope
# ---------------------------------------------------------------------------

def test_no_caching_outside_request_scope(tmp_path):
    import main  # noqa: F401 — ensures DB_PATH is set
    from config import settings
    from org_store import get_org, _request_org_cache

    assert _request_org_cache.get() is None  # default: off
    db_path = str(settings.DB_PATH)
    org_id = "cache-off-test"
    _make_org(db_path, org_id, industry="heavy_industry")

    assert get_org(org_id)["industry"] == "heavy_industry"
    _set_industry_direct(db_path, org_id, "mechanical_manufacturing")
    # No scope → no cache → fresh read reflects the direct mutation.
    assert get_org(org_id)["industry"] == "mechanical_manufacturing"


# ---------------------------------------------------------------------------
# (b) caches the org row within a scope; trial_query_count stays fresh
# ---------------------------------------------------------------------------

def test_caches_org_row_within_scope(tmp_path):
    import main  # noqa: F401
    from config import settings
    from org_store import get_org, begin_request_org_cache, end_request_org_cache

    db_path = str(settings.DB_PATH)
    org_id = "cache-on-test"
    _make_org(db_path, org_id, industry="heavy_industry")

    token = begin_request_org_cache()
    try:
        assert get_org(org_id)["industry"] == "heavy_industry"  # warms cache
        _set_industry_direct(db_path, org_id, "mechanical_manufacturing")
        # Within the same scope, the cached row is served (direct mutation unseen).
        assert get_org(org_id)["industry"] == "heavy_industry"
    finally:
        end_request_org_cache(token)


def test_trial_query_count_is_fresh_on_cache_hit(tmp_path):
    import main  # noqa: F401
    from config import settings
    from org_store import get_org, begin_request_org_cache, end_request_org_cache

    db_path = str(settings.DB_PATH)
    org_id = "cache-trial-fresh-test"
    _make_org(db_path, org_id)
    _increment_trial_count(db_path, org_id, 3)  # deterministic baseline (DB file persists)

    token = begin_request_org_cache()
    try:
        assert get_org(org_id)["trial_query_count"] == 3  # warms cache
        _increment_trial_count(db_path, org_id, 8)
        result = get_org(org_id)
        # Org row served from cache, but the dynamic count is fetched fresh.
        assert result["trial_query_count"] == 8, result["trial_query_count"]
        assert result["industry"] == "mechanical_manufacturing"
    finally:
        end_request_org_cache(token)


# ---------------------------------------------------------------------------
# (c) invalidate + mutators refresh within the same scope
# ---------------------------------------------------------------------------

def test_invalidate_refreshes_within_scope(tmp_path):
    import main  # noqa: F401
    from config import settings
    from org_store import get_org, org_cache_invalidate, begin_request_org_cache, end_request_org_cache

    db_path = str(settings.DB_PATH)
    org_id = "cache-invalidate-test"
    _make_org(db_path, org_id, industry="heavy_industry")

    token = begin_request_org_cache()
    try:
        get_org(org_id)  # warm
        _set_industry_direct(db_path, org_id, "commerce_logistics")
        org_cache_invalidate(org_id)
        assert get_org(org_id)["industry"] == "commerce_logistics"
    finally:
        end_request_org_cache(token)


def test_mutator_refreshes_within_scope(tmp_path):
    import main  # noqa: F401
    from config import settings
    from org_store import get_org, update_org_profile, begin_request_org_cache, end_request_org_cache

    db_path = str(settings.DB_PATH)
    org_id = "cache-mutator-test"
    _make_org(db_path, org_id, industry="heavy_industry")

    token = begin_request_org_cache()
    try:
        assert get_org(org_id)["industry"] == "heavy_industry"  # warm
        update_org_profile(org_id=org_id, industry="mechanical_manufacturing")
        assert get_org(org_id)["industry"] == "mechanical_manufacturing"
    finally:
        end_request_org_cache(token)


# ---------------------------------------------------------------------------
# (d) a new request scope starts empty
# ---------------------------------------------------------------------------

def test_new_scope_starts_empty(tmp_path):
    import main  # noqa: F401
    from config import settings
    from org_store import get_org, begin_request_org_cache, end_request_org_cache

    db_path = str(settings.DB_PATH)
    org_id = "cache-newscope-test"
    _make_org(db_path, org_id, industry="heavy_industry")

    t1 = begin_request_org_cache()
    try:
        assert get_org(org_id)["industry"] == "heavy_industry"
    finally:
        end_request_org_cache(t1)

    _set_industry_direct(db_path, org_id, "real_estate_services")

    t2 = begin_request_org_cache()
    try:
        # New request scope → empty cache → fresh read.
        assert get_org(org_id)["industry"] == "real_estate_services"
    finally:
        end_request_org_cache(t2)
