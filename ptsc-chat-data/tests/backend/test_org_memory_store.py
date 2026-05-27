"""Tests for org_memory_store — W2 Organization Memory."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from org_memory_store import (
    approve_entry,
    create_entry,
    deprecate_entry,
    get_approved,
    get_entry,
    list_entries,
    suggest_from_feedback,
    _invalidate_cache,
)


@pytest.fixture
def tmp_db(tmp_path):
    db_path = str(tmp_path / "test_org_memory.db")
    with patch("org_memory_store.settings") as mock_settings:
        mock_settings.DB_PATH = db_path
        mock_settings.DATA_CONNECTOR = "sqlite"
        mock_settings.DATABASE_URL = ""
        yield db_path, mock_settings


def test_create_and_get_entry(tmp_db):
    db_path, mock_settings = tmp_db
    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"), \
         patch("org_memory_store.get_current_user_id", return_value="admin1"):
        entry = create_entry(
            category="glossary",
            key="tồn đọng",
            value="backlog value — tổng giá trị hợp đồng chưa thực hiện",
            aliases=["ton dong", "backlog"],
            source="manual",
        )
    assert entry["id"].startswith("mem_")
    assert entry["category"] == "glossary"
    assert entry["key"] == "tồn đọng"
    assert entry["status"] == "proposed"
    assert entry["aliases"] == ["ton dong", "backlog"]

    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"):
        fetched = get_entry(entry["id"])
    assert fetched is not None
    assert fetched["key"] == "tồn đọng"


def test_approve_and_deprecate(tmp_db):
    db_path, mock_settings = tmp_db
    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"), \
         patch("org_memory_store.get_current_user_id", return_value="admin1"):
        entry = create_entry(category="entity_alias", key="bm", value="Dự án Bình Minh")

    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"), \
         patch("org_memory_store.get_current_user_id", return_value="admin1"):
        success = approve_entry(entry["id"])
    assert success is True

    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"):
        fetched = get_entry(entry["id"])
    assert fetched["status"] == "approved"
    assert fetched["approved_by"] == "admin1"

    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"), \
         patch("org_memory_store.get_current_user_id", return_value="admin1"):
        success = deprecate_entry(entry["id"])
    assert success is True

    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"):
        fetched = get_entry(entry["id"])
    assert fetched["status"] == "deprecated"


def test_only_approved_injected(tmp_db):
    db_path, mock_settings = tmp_db
    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"), \
         patch("org_memory_store.get_current_user_id", return_value="admin1"):
        create_entry(category="metric_definition", key="revenue_kpi", value="revenue", status="proposed")
        entry2 = create_entry(category="metric_definition", key="cost_kpi", value="cost", status="proposed")
        approve_entry(entry2["id"])

    _invalidate_cache("tenant_a")
    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"):
        approved = get_approved(category="metric_definition")
    assert len(approved) == 1
    assert approved[0]["key"] == "cost_kpi"


def test_tenant_isolation(tmp_db):
    db_path, mock_settings = tmp_db
    # Create entry for tenant_a
    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"), \
         patch("org_memory_store.get_current_user_id", return_value="admin"):
        entry = create_entry(category="glossary", key="secret_term", value="tenant_a only")
        approve_entry(entry["id"])

    _invalidate_cache("tenant_a")
    _invalidate_cache("tenant_b")

    # Tenant B should not see tenant A's entries
    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_b"):
        entries = list_entries()
        approved = get_approved()
    assert len(entries) == 0
    assert len(approved) == 0


def test_flywheel_suggest_from_feedback(tmp_db):
    db_path, mock_settings = tmp_db
    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"), \
         patch("org_memory_store.get_current_user_id", return_value="system:feedback_flywheel"):
        entry = suggest_from_feedback(term="tồn đọng", tenant_id="tenant_a")
    assert entry["status"] == "proposed"
    assert entry["category"] == "glossary"
    assert entry["source"] == "feedback_dislike"


def test_cache_invalidation_on_approve(tmp_db):
    db_path, mock_settings = tmp_db
    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"), \
         patch("org_memory_store.get_current_user_id", return_value="admin"):
        entry = create_entry(category="glossary", key="test_cache", value="cached")

    _invalidate_cache("tenant_a")
    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"):
        before = get_approved()
    assert len(before) == 0

    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"), \
         patch("org_memory_store.get_current_user_id", return_value="admin"):
        approve_entry(entry["id"])

    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"):
        after = get_approved()
    assert len(after) == 1


def test_get_approved_fail_open_on_db_error():
    """Hot-path resilience: if the control-plane DB read raises, get_approved must
    degrade to [] (never propagate) so the planner pipeline cannot be broken by a
    slow/unreachable org_memory store. Failures are not cached (retries later)."""
    _invalidate_cache("tenant_fail")
    with patch("org_memory_store.get_current_org_id", return_value="tenant_fail"), \
         patch("org_memory_store.list_entries", side_effect=RuntimeError("pool timeout")):
        result = get_approved(category="metric_definition")
    assert result == []
    # not cached → a later healthy call can still populate
    from org_memory_store import _approved_cache
    assert "tenant_fail" not in _approved_cache
