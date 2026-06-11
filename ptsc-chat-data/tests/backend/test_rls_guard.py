"""Tests for the public-schema RLS enforcement (Supabase exposure fix)."""

from __future__ import annotations

import sys
from contextlib import contextmanager
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import rls_guard  # noqa: E402
from config import settings  # noqa: E402


class _FakeConn:
    def __init__(self, sink: list[str]):
        self._sink = sink

    def execute(self, sql, *args, **kwargs):
        self._sink.append(sql)


def _fake_acquire_factory(sink: list[str]):
    @contextmanager
    def _acquire(database_url, org_id=None, **kwargs):
        yield _FakeConn(sink)
    return _acquire


def test_noop_when_not_postgres(monkeypatch):
    monkeypatch.setattr(settings, "DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr(settings, "OPERATIONS_STORE", "sqlite")
    called = []
    monkeypatch.setattr("postgres_pool.acquire", _fake_acquire_factory(called))
    rls_guard.enforce_public_rls()
    assert called == []  # never touched the DB


def test_noop_when_flag_off(monkeypatch):
    monkeypatch.setattr(settings, "ENFORCE_PUBLIC_RLS", False)
    monkeypatch.setattr(settings, "DATA_CONNECTOR", "postgres")
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql://x")
    called = []
    monkeypatch.setattr("postgres_pool.acquire", _fake_acquire_factory(called))
    rls_guard.enforce_public_rls()
    assert called == []


def test_runs_enable_rls_and_revoke_on_postgres(monkeypatch):
    monkeypatch.setattr(settings, "ENFORCE_PUBLIC_RLS", True)
    monkeypatch.setattr(settings, "DATA_CONNECTOR", "postgres")
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql://x")
    executed: list[str] = []
    monkeypatch.setattr("postgres_pool.acquire", _fake_acquire_factory(executed))

    rls_guard.enforce_public_rls()

    joined = "\n".join(executed)
    assert "ENABLE ROW LEVEL SECURITY" in joined
    assert "schemaname = 'public'" in joined
    assert "REVOKE ALL ON ALL TABLES IN SCHEMA public" in joined
    assert "rolname = 'anon'" in joined  # revoke guarded to Supabase roles only


def test_fail_open_on_db_error(monkeypatch):
    monkeypatch.setattr(settings, "ENFORCE_PUBLIC_RLS", True)
    monkeypatch.setattr(settings, "DATA_CONNECTOR", "postgres")
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql://x")

    @contextmanager
    def _boom(*args, **kwargs):
        raise RuntimeError("db down")
        yield  # pragma: no cover

    monkeypatch.setattr("postgres_pool.acquire", _boom)
    # Must never raise — a startup security step that crashes the app is worse.
    rls_guard.enforce_public_rls()


def test_noop_when_no_database_url(monkeypatch):
    monkeypatch.setattr(settings, "ENFORCE_PUBLIC_RLS", True)
    monkeypatch.setattr(settings, "DATA_CONNECTOR", "postgres")
    monkeypatch.setattr(settings, "DATABASE_URL", "")
    called = []
    monkeypatch.setattr("postgres_pool.acquire", _fake_acquire_factory(called))
    rls_guard.enforce_public_rls()
    assert called == []
