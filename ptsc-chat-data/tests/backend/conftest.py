"""conftest.py for tests/backend.

Forces stateful stores to local fallbacks because .env in dev/prod sets live
Postgres/Redis values and BaseSettings auto-loads .env. Tests that read audit_log
/ semantic cache via SQLite directly would otherwise see empty tables because
writes routed to Postgres, and Stripe idempotency tests would leak duplicate
event IDs through Redis across test runs.

Tests that need Postgres for these stores should explicitly opt-in by overriding
main.settings.OPERATIONS_STORE / LEARNING_STORE inside the test body.

Adds backend/ to sys.path mirroring tests/load/conftest.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


@pytest.fixture(autouse=True)
def _default_stores_to_sqlite(request):
    """Reset OPERATIONS_STORE / LEARNING_STORE / DATA_CONNECTOR to sqlite before each
    backend test.

    Restores the original values after the test so a follow-up test that explicitly
    sets them (e.g. to test a Postgres path) still works.

    DATA_CONNECTOR was added 2026-05-20 after activation-key sprint exposed 16
    tests failing because `.env` sets DATA_CONNECTOR=postgres for the live
    deployment, causing the per-tenant SELECT in org_store.get_org to query a
    Postgres `orgs` table that hadn't been migrated for new columns.

    Tests marked ``@pytest.mark.postgres`` opt OUT of the sqlite pin — they
    drive a real Postgres (see tests/backend/test_postgres_sql_path.py) and manage
    DATA_CONNECTOR/DATABASE_URL themselves.
    """
    if request.node.get_closest_marker("postgres") is not None:
        yield
        return

    from config import settings

    original_operations_store = settings.OPERATIONS_STORE
    original_learning_store = settings.LEARNING_STORE
    original_data_connector = settings.DATA_CONNECTOR
    original_redis_url = settings.REDIS_URL
    settings.OPERATIONS_STORE = "sqlite"
    settings.LEARNING_STORE = "sqlite"
    settings.DATA_CONNECTOR = "sqlite"
    settings.REDIS_URL = ""
    import billing_webhooks
    import rate_limit

    rate_limit._redis_client = None
    rate_limit._redis_init_attempted = False
    rate_limit._fallback_buckets.clear()
    billing_webhooks._processed_event_ids.clear()
    try:
        yield
    finally:
        settings.OPERATIONS_STORE = original_operations_store
        settings.LEARNING_STORE = original_learning_store
        settings.DATA_CONNECTOR = original_data_connector
        settings.REDIS_URL = original_redis_url
        rate_limit._redis_client = None
        rate_limit._redis_init_attempted = False
        rate_limit._fallback_buckets.clear()
        billing_webhooks._processed_event_ids.clear()


@pytest.fixture(autouse=True)
def _reset_request_org_cache():
    """Ensure the request-scoped org cache is OFF during tests.

    The org cache (org_store._request_org_cache) is a ContextVar that defaults to
    None — it only caches inside a real HTTP request (begin/end wired in main.py).
    Tests have no such request scope, so get_org() never caches and can't pollute
    across tests. This fixture resets the var defensively in case a test (or an
    imported app) left it set.
    """
    try:
        from org_store import _request_org_cache
        _request_org_cache.set(None)
    except Exception:
        pass
    yield
    try:
        from org_store import _request_org_cache
        _request_org_cache.set(None)
    except Exception:
        pass
