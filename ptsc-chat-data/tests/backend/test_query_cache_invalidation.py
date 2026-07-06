import asyncio
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import sql_engine
from cache import bump_org_cache_version, cache, get_cache_key
from mock_data import init_db
from request_context import RequestContext, request_context_scope


def _run(coro):
    return asyncio.run(coro)


def test_query_cache_key_changes_when_dataset_version_changes() -> None:
    with request_context_scope(RequestContext(org_id="cache-org")):
        before = get_cache_key("Top khách hàng theo doanh thu", cache_meta={"dataset_version": "batch-a"})
        after = get_cache_key("Top khách hàng theo doanh thu", cache_meta={"dataset_version": "batch-b"})

    assert before != after


def test_query_cache_key_changes_after_org_cache_bump() -> None:
    with request_context_scope(RequestContext(org_id="cache-bump-org")):
        before = get_cache_key("Máy nào downtime nhiều nhất?")
        bump_org_cache_version("cache-bump-org")
        after = get_cache_key("Máy nào downtime nhiều nhất?")

    assert before != after


def test_resolve_dataset_cache_state_distinguishes_no_import_from_get_org_failure(monkeypatch) -> None:
    import org_store

    monkeypatch.setattr(org_store, "get_org", lambda _org_id: {"org_id": "demo-org"})
    readable_meta, readable = sql_engine.resolve_dataset_cache_state({"org_id": "demo-org"})
    assert readable is True
    assert readable_meta["dataset_version"] == ""

    def _raise(_org_id: str):
        raise RuntimeError("boom")

    monkeypatch.setattr(org_store, "get_org", _raise)
    unreadable_meta, readable = sql_engine.resolve_dataset_cache_state({"org_id": "demo-org"})
    assert readable is False
    assert unreadable_meta["dataset_version"] == ""


def test_run_pipeline_skips_cache_only_when_dataset_meta_is_unreadable(tmp_path, monkeypatch) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))
    cache.clear()

    original_demo_mode = sql_engine.settings.DEMO_SCRIPT_MODE
    original_data_connector = sql_engine.settings.DATA_CONNECTOR
    sql_engine.settings.DEMO_SCRIPT_MODE = True
    sql_engine.settings.DATA_CONNECTOR = "sqlite"

    query = "Top 5 dự án theo lợi nhuận"

    try:
        get_calls = {"count": 0}
        set_calls = {"count": 0}

        def _fake_get(*args, **kwargs):
            get_calls["count"] += 1
            return None

        def _fake_set(*args, **kwargs):
            set_calls["count"] += 1

        monkeypatch.setattr(sql_engine, "get_query_cache", _fake_get)
        monkeypatch.setattr(sql_engine, "set_query_cache", _fake_set)

        monkeypatch.setattr(
            sql_engine,
            "resolve_dataset_cache_state",
            lambda _access_context: ({"org_id": "default", "dataset_version": ""}, False),
        )
        uncached = _run(sql_engine.run_pipeline(query, db_path, access_context={"org_id": "default"}))
        assert uncached["rows"]
        assert get_calls["count"] == 0
        assert set_calls["count"] == 0

        get_calls["count"] = 0
        set_calls["count"] = 0
        monkeypatch.setattr(
            sql_engine,
            "resolve_dataset_cache_state",
            lambda _access_context: ({"org_id": "default", "dataset_version": ""}, True),
        )
        cached = _run(sql_engine.run_pipeline(query, db_path, access_context={"org_id": "default"}))
        assert cached["rows"]
        assert get_calls["count"] == 1
        assert set_calls["count"] == 1
    finally:
        sql_engine.settings.DEMO_SCRIPT_MODE = original_demo_mode
        sql_engine.settings.DATA_CONNECTOR = original_data_connector
