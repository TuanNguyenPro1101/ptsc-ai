from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from cache import get_cache_key
from data_batch_store import ensure_data_batch_tables
from data_version import (
    begin_request_data_version_cache,
    current_org_data_version,
    end_request_data_version_cache,
    record_version_event,
)
from request_context import RequestContext, request_context_scope


def _table_exists(db_path: Path, table_name: str) -> bool:
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table_name,),
        ).fetchone()
        return bool(row)
    finally:
        conn.close()


def test_sqlite_runtime_tables_and_monotonic_versions(monkeypatch, tmp_path) -> None:
    db_path = tmp_path / "data_version.sqlite"
    monkeypatch.setattr("config.settings.DB_PATH", str(db_path))
    monkeypatch.setattr("config.settings.DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr("config.settings.DATABASE_URL", "")

    ensure_data_batch_tables()

    assert _table_exists(db_path, "data_batches")
    assert _table_exists(db_path, "data_batch_snapshots")
    assert _table_exists(db_path, "org_data_versions")
    assert current_org_data_version("org-a") == 0

    v1 = record_version_event("org-a", "commit", "batch-a")
    v2 = record_version_event("org-a", "rollback", "batch-b")
    v3 = record_version_event("org-b", "commit", "batch-c")

    assert v1 > 0
    assert v2 > v1
    assert v3 > v2
    assert current_org_data_version("org-a") == v2
    assert current_org_data_version("org-b") == v3


def test_current_org_data_version_is_request_memoized(monkeypatch, tmp_path) -> None:
    db_path = tmp_path / "data_version_request_cache.sqlite"
    monkeypatch.setattr("config.settings.DB_PATH", str(db_path))
    monkeypatch.setattr("config.settings.DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr("config.settings.DATABASE_URL", "")

    record_version_event("memo-org", "commit", "batch-1")
    calls: list[str] = []
    original = current_org_data_version.__globals__["_read_current_org_data_version"]

    def _counting_reader(org_id: str) -> int:
        calls.append(org_id)
        return original(org_id)

    monkeypatch.setitem(current_org_data_version.__globals__, "_read_current_org_data_version", _counting_reader)
    token = begin_request_data_version_cache()
    try:
        assert current_org_data_version("memo-org") == 1
        assert current_org_data_version("memo-org") == 1
    finally:
        end_request_data_version_cache(token)

    assert calls == ["memo-org"]


def test_current_org_data_version_does_not_depend_on_redis(monkeypatch, tmp_path) -> None:
    db_path = tmp_path / "data_version_no_redis.sqlite"
    monkeypatch.setattr("config.settings.DB_PATH", str(db_path))
    monkeypatch.setattr("config.settings.DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr("config.settings.DATABASE_URL", "")
    monkeypatch.setattr("config.settings.REDIS_URL", "redis://127.0.0.1:1/999")

    expected = record_version_event("redis-free-org", "commit", "batch-redis-free")
    assert current_org_data_version("redis-free-org") == expected


def test_cache_key_changes_when_data_version_changes(monkeypatch, tmp_path) -> None:
    db_path = tmp_path / "data_version_cache.sqlite"
    monkeypatch.setattr("config.settings.DB_PATH", str(db_path))
    monkeypatch.setattr("config.settings.DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr("config.settings.DATABASE_URL", "")

    with request_context_scope(RequestContext(org_id="cache-version-org")):
        first = get_cache_key("Top khách hàng theo doanh thu")
        record_version_event("cache-version-org", "commit", "batch-1")
        second = get_cache_key("Top khách hàng theo doanh thu")

    assert first != second


def test_cache_key_forces_cache_miss_when_data_version_read_fails(monkeypatch, tmp_path) -> None:
    db_path = tmp_path / "data_version_cache_miss.sqlite"
    monkeypatch.setattr("config.settings.DB_PATH", str(db_path))
    monkeypatch.setattr("config.settings.DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr("config.settings.DATABASE_URL", "")
    monkeypatch.setattr("data_version.current_org_data_version", lambda org_id=None: (_ for _ in ()).throw(RuntimeError("boom")))

    with request_context_scope(RequestContext(org_id="cache-miss-org")):
        first = get_cache_key("Máy nào downtime nhiều nhất?")
        second = get_cache_key("Máy nào downtime nhiều nhất?")

    assert first != second
