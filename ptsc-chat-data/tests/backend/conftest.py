"""conftest.py for tests/backend.

Forces OPERATIONS_STORE + LEARNING_STORE to "sqlite" at session start because
.env in dev/prod sets them to "postgres" and BaseSettings auto-loads .env. Tests
that read audit_log / semantic cache via SQLite directly would otherwise see
empty tables because writes routed to Postgres.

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
def _default_stores_to_sqlite():
    """Reset OPERATIONS_STORE / LEARNING_STORE / DATA_CONNECTOR to sqlite before each
    backend test.

    Restores the original values after the test so a follow-up test that explicitly
    sets them (e.g. to test a Postgres path) still works.

    DATA_CONNECTOR was added 2026-05-20 after activation-key sprint exposed 16
    tests failing because `.env` sets DATA_CONNECTOR=postgres for the live
    deployment, causing the per-tenant SELECT in org_store.get_org to query a
    Postgres `orgs` table that hadn't been migrated for new columns.
    """
    from config import settings

    original_operations_store = settings.OPERATIONS_STORE
    original_learning_store = settings.LEARNING_STORE
    original_data_connector = settings.DATA_CONNECTOR
    settings.OPERATIONS_STORE = "sqlite"
    settings.LEARNING_STORE = "sqlite"
    settings.DATA_CONNECTOR = "sqlite"
    try:
        yield
    finally:
        settings.OPERATIONS_STORE = original_operations_store
        settings.LEARNING_STORE = original_learning_store
        settings.DATA_CONNECTOR = original_data_connector
