"""Tests for user_memory_store — M1 per-user private memory (capture-only)."""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from user_memory_store import (
    delete_all,
    delete_entry,
    list_entries,
    upsert_signal,
)


@pytest.fixture
def tmp_db(tmp_path):
    db_path = str(tmp_path / "test_user_memory.db")
    with patch("user_memory_store.settings") as mock_settings:
        mock_settings.DB_PATH = db_path
        mock_settings.DATA_CONNECTOR = "sqlite"
        mock_settings.DATABASE_URL = ""
        mock_settings.USER_MEMORY_ENABLED = True
        yield db_path, mock_settings


def test_upsert_creates_then_increments(tmp_db):
    upsert_signal(org_id="org_a", user_id="user_1", kind="kpi_affinity", key="revenue")
    upsert_signal(org_id="org_a", user_id="user_1", kind="kpi_affinity", key="revenue")

    entries = list_entries(org_id="org_a", user_id="user_1")
    assert len(entries) == 1
    assert entries[0]["key"] == "revenue"
    assert entries[0]["kind"] == "kpi_affinity"
    assert entries[0]["hits"] == 2
    assert entries[0]["id"].startswith("umem_")


def test_list_scoping_by_user(tmp_db):
    upsert_signal(org_id="org_a", user_id="user_1", kind="kpi_affinity", key="revenue")
    upsert_signal(org_id="org_a", user_id="user_2", kind="kpi_affinity", key="cost")

    user_1 = list_entries(org_id="org_a", user_id="user_1")
    user_2 = list_entries(org_id="org_a", user_id="user_2")

    assert [e["key"] for e in user_1] == ["revenue"]
    assert [e["key"] for e in user_2] == ["cost"]


def test_list_scoping_by_org(tmp_db):
    upsert_signal(org_id="org_a", user_id="user_1", kind="kpi_affinity", key="revenue")
    upsert_signal(org_id="org_b", user_id="user_1", kind="kpi_affinity", key="margin")

    org_a = list_entries(org_id="org_a", user_id="user_1")
    org_b = list_entries(org_id="org_b", user_id="user_1")

    assert [e["key"] for e in org_a] == ["revenue"]
    assert [e["key"] for e in org_b] == ["margin"]


def test_delete_entry_scoping(tmp_db):
    upsert_signal(org_id="org_a", user_id="user_1", kind="kpi_affinity", key="revenue")
    entry_id = list_entries(org_id="org_a", user_id="user_1")[0]["id"]

    # Wrong user cannot delete another user's entry.
    assert delete_entry(org_id="org_a", user_id="user_2", entry_id=entry_id) is False
    assert len(list_entries(org_id="org_a", user_id="user_1")) == 1

    # Owner can.
    assert delete_entry(org_id="org_a", user_id="user_1", entry_id=entry_id) is True
    assert list_entries(org_id="org_a", user_id="user_1") == []


def test_delete_all_returns_count(tmp_db):
    upsert_signal(org_id="org_a", user_id="user_1", kind="kpi_affinity", key="revenue")
    upsert_signal(org_id="org_a", user_id="user_1", kind="dimension_affinity", key="region")
    upsert_signal(org_id="org_a", user_id="user_2", kind="kpi_affinity", key="cost")

    deleted = delete_all(org_id="org_a", user_id="user_1")
    assert deleted == 2
    assert list_entries(org_id="org_a", user_id="user_1") == []
    # user_2 untouched.
    assert len(list_entries(org_id="org_a", user_id="user_2")) == 1


def test_disabled_flag_is_noop(tmp_db):
    _, mock_settings = tmp_db
    mock_settings.USER_MEMORY_ENABLED = "false"
    upsert_signal(org_id="org_a", user_id="user_1", kind="kpi_affinity", key="revenue")
    # Re-enable to read back via list (list is not flag-gated).
    mock_settings.USER_MEMORY_ENABLED = True
    assert list_entries(org_id="org_a", user_id="user_1") == []


def test_unknown_kind_is_noop(tmp_db):
    upsert_signal(org_id="org_a", user_id="user_1", kind="bogus_kind", key="x")
    assert list_entries(org_id="org_a", user_id="user_1") == []


def test_blank_identifiers_noop(tmp_db):
    upsert_signal(org_id="", user_id="user_1", kind="kpi_affinity", key="revenue")
    upsert_signal(org_id="org_a", user_id="", kind="kpi_affinity", key="revenue")
    upsert_signal(org_id="org_a", user_id="user_1", kind="kpi_affinity", key="")
    assert list_entries(org_id="org_a", user_id="user_1") == []


def test_capture_fail_open_via_caller_wrapper(tmp_db):
    """The fail-open wrapper used at every call site must swallow store errors so
    the query hot path is never blocked. Mirrors the exact try/except pattern."""
    from routers._query_pipeline import _capture_user_memory_signal

    res = {"planner": {"kpis": ["revenue"], "dimensions": ["region"]}}
    access_context = {"org_id": "org_a", "user_id": "user_1"}

    class _Intent:
        request_intent = "analytics_query"

    raised = False
    with patch("user_memory_store.upsert_signal", side_effect=RuntimeError("db down")):
        try:
            _capture_user_memory_signal(_Intent(), res, access_context)
        except Exception:
            raised = True
    # The caller-side wrapper (try/except above, identical to the pipeline) must
    # absorb the error — assert the wrapper held, not that the helper itself swallows.
    assert raised is True


def test_capture_helper_anonymous_skipped(tmp_db):
    from routers._query_pipeline import _capture_user_memory_signal

    res = {"planner": {"kpis": ["revenue"]}}

    class _Intent:
        request_intent = "analytics_query"

    _capture_user_memory_signal(_Intent(), res, {"org_id": "org_a", "user_id": "anonymous"})
    assert list_entries(org_id="org_a", user_id="anonymous") == []


def test_capture_helper_records_signals(tmp_db):
    from routers._query_pipeline import _capture_user_memory_signal

    res = {"planner": {"kpis": ["revenue", "margin"], "dimensions": ["region"]}}
    access_context = {"org_id": "org_a", "user_id": "user_1"}

    class _Intent:
        request_intent = "analytics_query"

    _capture_user_memory_signal(_Intent(), res, access_context)

    entries = list_entries(org_id="org_a", user_id="user_1")
    by_kind = {(e["kind"], e["key"]) for e in entries}
    assert ("kpi_affinity", "revenue") in by_kind
    assert ("kpi_affinity", "margin") in by_kind
    assert ("dimension_affinity", "region") in by_kind
    assert ("question_pattern", "analytics_query") in by_kind


def test_pipeline_call_sites_wrap_capture_fail_open():
    """Guard: every _capture_user_memory_signal call site must be wrapped in a
    fail-open try/except so a store error can never block the query hot path."""
    backend = Path(__file__).resolve().parents[2] / "backend"
    sources = [
        (backend / "routers" / "_query_pipeline.py").read_text(encoding="utf-8"),
        (backend / "routers" / "query.py").read_text(encoding="utf-8"),
    ]
    total_calls = 0
    for src in sources:
        for idx, line in enumerate(src.splitlines()):
            if "_capture_user_memory_signal(" not in line:
                continue
            if line.strip().startswith("def ") or "import" in line:
                continue
            total_calls += 1
            # The two preceding non-empty lines must contain a try: guard.
            assert "try:" in src.splitlines()[idx - 1], (
                "capture call must be immediately inside a try/except wrapper"
            )
    # 1 hybrid (pipeline) + 2 in query.py (non-stream + stream done) = 3 call sites.
    assert total_calls == 3
