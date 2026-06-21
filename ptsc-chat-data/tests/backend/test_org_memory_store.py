"""Tests for org_memory_store — W2 Organization Memory."""

import asyncio
from pathlib import Path
from unittest.mock import patch

import pytest

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from org_memory_store import (
    approve_entry,
    create_entry,
    delete_entry,
    deprecate_entry,
    ensure_template_seed,
    get_approved,
    get_entry,
    list_entries,
    suggest_from_feedback,
    _invalidate_cache,
    update_entry,
)
from request_context import RequestContext, request_context_scope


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


def test_mechanical_template_seed_is_editable_deleteable_and_not_reseeded(tmp_db):
    _, mock_settings = tmp_db

    with patch("org_memory_store.settings", mock_settings):
        created = ensure_template_seed(
            tenant_id="tenant_mech",
            template_slug="mechanical_manufacturing",
        )
        assert created, "mechanical template seed should create initial org-memory entries"

        seeded_entries = list_entries(tenant_id="tenant_mech")
        target = next(
            entry
            for entry in seeded_entries
            if entry["key"] == "đúng hẹn" and entry["category"] == "glossary"
        )
        assert target["source"] == "template_seed"
        assert target["status"] == "approved"

        updated = update_entry(
            target["id"],
            tenant_id="tenant_mech",
            key="giao đúng hẹn",
            value="OTD đã chốt với khách hàng trong cam kết giao hàng.",
            aliases=["otd", "dung hen"],
        )
        assert updated is not None
        assert updated["key"] == "giao đúng hẹn"
        assert updated["aliases"] == ["otd", "dung hen"]
        target_category = updated["category"]

        assert delete_entry(updated["id"], tenant_id="tenant_mech") is True
        remaining_entries = list_entries(tenant_id="tenant_mech")
        assert not any(
            entry["category"] == target_category and entry["key"] in {"giao đúng hẹn", "đúng hẹn"}
            for entry in remaining_entries
        )

        reseeded = ensure_template_seed(
            tenant_id="tenant_mech",
            template_slug="mechanical_manufacturing",
        )
        assert reseeded == []
        remaining_entries_after = list_entries(tenant_id="tenant_mech")
        assert not any(
            entry["category"] == target_category and entry["key"] in {"giao đúng hẹn", "đúng hẹn"}
            for entry in remaining_entries_after
        )


def test_seeded_metric_definition_flows_into_detect_kpis(tmp_db):
    _, mock_settings = tmp_db
    import org_store
    from planner_intent import detect_kpis

    with patch("org_memory_store.settings", mock_settings), request_context_scope(
        RequestContext(org_id="tenant_mech", user_id="admin1", role="admin")
    ), patch.object(
        org_store,
        "get_org",
        return_value={"org_id": "tenant_mech", "industry": "mechanical_manufacturing"},
    ):
        ensure_template_seed(tenant_id="tenant_mech", template_slug="mechanical_manufacturing")
        assert detect_kpis("Tỷ lệ đúng hạn giao hàng tuần này là bao nhiêu") == ["otd_pct"]
        assert detect_kpis("Tổng AR phải thu") == ["ar_days_outstanding"]


def test_org_memory_entries_flow_into_mdm_and_insight_payload(tmp_db):
    _, mock_settings = tmp_db
    from insight import _build_insight_user_payload
    from mdm import mdm_resolver

    with patch("org_memory_store.settings", mock_settings), request_context_scope(
        RequestContext(org_id="tenant_flow", user_id="admin1", role="admin")
    ):
        glossary = create_entry(
            category="glossary",
            key="ca / kíp",
            value="Nhóm ca sản xuất dùng để so sánh day và night trong dashboard.",
        )
        approve_entry(glossary["id"], approved_by="admin1")

        alias = create_entry(
            category="entity_alias",
            key="line a",
            value="LINE-A",
            aliases=["chuyen a"],
        )
        approve_entry(alias["id"], approved_by="admin1")

        payload = _build_insight_user_payload(
            question="ca nào có sản lượng thấp nhất",
            sql="SELECT shift, actual_qty FROM fact_production_run",
            rows=[{"shift": "day", "actual_qty": 100}],
            tables=["fact_production_run"],
            labels_map={"shift": "ca", "actual_qty": "sản lượng thực tế"},
            force_mode="analysis",
            computed_metrics={},
            evidence_facts=[],
            typed_facts=[],
            derived_facts=[],
        )

        assert any(item["term"] == "ca / kíp" for item in payload.get("org_glossary", []))
        with patch("request_context.get_current_org_id", return_value="tenant_flow"):
            resolved = asyncio.run(mdm_resolver.resolve_entity("line a"))
        assert resolved is not None
        assert resolved.canonical == "LINE-A"
        assert resolved.resolution_method == "org_memory_alias"
