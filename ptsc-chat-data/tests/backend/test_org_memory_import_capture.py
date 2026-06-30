"""Moat #2 commit 2 — capture admin-confirmed import header mappings as proposed glossary terms.

Only 'confirmed' renames are captured (NOT 'suggested'/'unresolved', NOT identity maps),
as glossary (never entity_alias — that would corrupt mdm entity resolution). Deduped, capped,
fail-open.
"""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from org_memory_store import list_entries, suggest_glossary_from_import


def _plan(mappings):
    return {"sales.xlsx": {"sheets": [{"column_mappings": mappings}]}}


@pytest.fixture
def tmp_db(tmp_path):
    db_path = str(tmp_path / "test_import_capture.db")
    with patch("org_memory_store.settings") as mock_settings:
        mock_settings.DB_PATH = db_path
        mock_settings.DATA_CONNECTOR = "sqlite"
        mock_settings.DATABASE_URL = ""
        yield db_path, mock_settings


def test_only_confirmed_real_renames_captured(tmp_db):
    _db, mock_settings = tmp_db
    plan = _plan([
        {"source_column": "Doanh thu thuần", "target_column": "net_revenue", "decision_status": "confirmed"},
        {"source_column": "Ngày", "target_column": "order_date", "decision_status": "suggested"},      # not confirmed
        {"source_column": "customer_id", "target_column": "customer_id", "decision_status": "confirmed"},  # identity
        {"source_column": "Mã lạ", "target_column": None, "decision_status": "unresolved"},             # no target
    ])
    with patch("org_memory_store.settings", mock_settings):
        created = suggest_glossary_from_import(mapping_plan=plan, tenant_id="tenant_a")
        entries = list_entries(category="glossary", tenant_id="tenant_a")
    assert created == 1
    assert len(entries) == 1
    e = entries[0]
    assert e["key"] == "Doanh thu thuần"
    assert e["category"] == "glossary"
    assert e["status"] == "proposed"
    assert e["source"] == "import_mapping_confirmed"
    assert "net_revenue" in e["value"]


def test_dedupe_on_repeat_import(tmp_db):
    _db, mock_settings = tmp_db
    plan = _plan([
        {"source_column": "Doanh thu thuần", "target_column": "net_revenue", "decision_status": "confirmed"},
    ])
    with patch("org_memory_store.settings", mock_settings):
        first = suggest_glossary_from_import(mapping_plan=plan, tenant_id="tenant_a")
        second = suggest_glossary_from_import(mapping_plan=plan, tenant_id="tenant_a")
        entries = list_entries(category="glossary", tenant_id="tenant_a")
    assert first == 1
    assert second == 0  # already captured
    assert len(entries) == 1


def test_per_import_cap(tmp_db):
    _db, mock_settings = tmp_db
    plan = _plan([
        {"source_column": "A", "target_column": "col_a", "decision_status": "confirmed"},
        {"source_column": "B", "target_column": "col_b", "decision_status": "confirmed"},
        {"source_column": "C", "target_column": "col_c", "decision_status": "confirmed"},
    ])
    with patch("org_memory_store.settings", mock_settings):
        created = suggest_glossary_from_import(mapping_plan=plan, tenant_id="tenant_a", max_terms=2)
    assert created == 2


def test_non_dict_plan_is_noop(tmp_db):
    _db, mock_settings = tmp_db
    with patch("org_memory_store.settings", mock_settings):
        assert suggest_glossary_from_import(mapping_plan=None, tenant_id="tenant_a") == 0
        assert suggest_glossary_from_import(mapping_plan=[], tenant_id="tenant_a") == 0  # type: ignore[arg-type]


def test_tenant_scoped(tmp_db):
    _db, mock_settings = tmp_db
    plan = _plan([
        {"source_column": "Doanh thu thuần", "target_column": "net_revenue", "decision_status": "confirmed"},
    ])
    with patch("org_memory_store.settings", mock_settings):
        suggest_glossary_from_import(mapping_plan=plan, tenant_id="tenant_a")
        other = list_entries(category="glossary", tenant_id="tenant_b")
    assert other == []  # tenant_b sees nothing from tenant_a's import
