"""The Postgres pool must validate liveness + recycle connections.

Regression guard for the Sentry crash: a Supabase server-side-closed pooled
connection was handed out and the first query (set_config app.tenant_id) failed
with 'OperationalError: consuming input failed: SSL error: unexpected eof while
reading'. The pool now passes check=check_connection (+ max_lifetime/max_idle).
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import postgres_pool  # noqa: E402
from config import settings  # noqa: E402


class _FakePool:
    last_kwargs: dict = {}

    @staticmethod
    def check_connection(conn):  # mirrors ConnectionPool.check_connection
        return None

    def __init__(self, **kwargs):
        _FakePool.last_kwargs = kwargs


def _patch(monkeypatch):
    monkeypatch.setattr(postgres_pool, "_import_pool_cls", lambda: _FakePool)
    monkeypatch.setattr(postgres_pool, "_import_dict_row", lambda: object())
    postgres_pool._pools.clear()  # force a fresh pool build
    _FakePool.last_kwargs = {}


def test_pool_enables_check_and_recycling_by_default(monkeypatch):
    _patch(monkeypatch)
    monkeypatch.setattr(settings, "POSTGRES_POOL_CHECK_CONNECTION", True)
    monkeypatch.setattr(settings, "POSTGRES_POOL_MAX_LIFETIME_SECONDS", 600.0)
    monkeypatch.setattr(settings, "POSTGRES_POOL_MAX_IDLE_SECONDS", 120.0)

    postgres_pool.get_pool("postgresql://unit-test-1")

    kw = _FakePool.last_kwargs
    assert kw["check"] is _FakePool.check_connection  # liveness check on acquire
    assert kw["max_lifetime"] == 600.0
    assert kw["max_idle"] == 120.0


def test_check_can_be_disabled_and_zero_knobs_omitted(monkeypatch):
    _patch(monkeypatch)
    monkeypatch.setattr(settings, "POSTGRES_POOL_CHECK_CONNECTION", False)
    monkeypatch.setattr(settings, "POSTGRES_POOL_MAX_LIFETIME_SECONDS", 0)
    monkeypatch.setattr(settings, "POSTGRES_POOL_MAX_IDLE_SECONDS", 0)

    postgres_pool.get_pool("postgresql://unit-test-2")

    kw = _FakePool.last_kwargs
    assert "check" not in kw
    assert "max_lifetime" not in kw  # 0 → omit (use psycopg_pool default)
    assert "max_idle" not in kw
