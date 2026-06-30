"""Moat #2 commit 1 — org_memory dictionary columns (formula_expression, value_type).

Pure storage/plumbing: the columns round-trip through create/get/update and the
SQLite migration adds them to a pre-existing table. No behavior change (the
value_type discriminator is not yet read by detect_kpis — that lands in commit 5).
"""

import sqlite3
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from org_memory_store import create_entry, get_entry, update_entry


@pytest.fixture
def tmp_db(tmp_path):
    db_path = str(tmp_path / "test_org_memory_dict.db")
    with patch("org_memory_store.settings") as mock_settings:
        mock_settings.DB_PATH = db_path
        mock_settings.DATA_CONNECTOR = "sqlite"
        mock_settings.DATABASE_URL = ""
        yield db_path, mock_settings


def test_create_defaults_dictionary_columns(tmp_db):
    _db, mock_settings = tmp_db
    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"), \
         patch("org_memory_store.get_current_user_id", return_value="admin1"):
        entry = create_entry(category="glossary", key="tồn đọng", value="backlog")
        assert entry["formula_expression"] == ""
        assert entry["value_type"] == "kpi_key"
        fetched = get_entry(entry["id"])
    assert fetched is not None
    assert fetched["formula_expression"] == ""
    assert fetched["value_type"] == "kpi_key"


def test_create_with_formula_and_value_type(tmp_db):
    _db, mock_settings = tmp_db
    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"), \
         patch("org_memory_store.get_current_user_id", return_value="admin1"):
        entry = create_entry(
            category="metric_definition",
            key="dso",
            value="dso",
            formula_expression="SUM(ar) / NULLIF(SUM(revenue), 0) * 30",
            value_type="kpi_key",
        )
        fetched = get_entry(entry["id"])
    assert fetched is not None
    assert fetched["formula_expression"].startswith("SUM(ar)")
    assert fetched["value_type"] == "kpi_key"


def test_update_dictionary_columns_and_partial_preserve(tmp_db):
    _db, mock_settings = tmp_db
    with patch("org_memory_store.settings", mock_settings), \
         patch("org_memory_store.get_current_org_id", return_value="tenant_a"), \
         patch("org_memory_store.get_current_user_id", return_value="admin1"):
        entry = create_entry(category="metric_definition", key="m", value="m")
        updated = update_entry(entry["id"], formula_expression="AVG(x)", value_type="definition")
        assert updated is not None
        assert updated["formula_expression"] == "AVG(x)"
        assert updated["value_type"] == "definition"
        # A partial update (touching only `value`) must preserve the dictionary fields.
        again = update_entry(entry["id"], value="m2")
        assert again is not None
        assert again["formula_expression"] == "AVG(x)"
        assert again["value_type"] == "definition"


def test_migration_034_adds_columns_to_existing_table(tmp_path):
    """A pre-existing org_memory table (old schema) gains both columns via migration 034."""
    db = str(tmp_path / "old.db")
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE org_memory (id TEXT PRIMARY KEY, tenant_id TEXT, category TEXT, "
        "key TEXT, value TEXT, status TEXT)"
    )
    conn.commit()
    from sqlite_migrations import _m034_org_memory_dictionary

    _m034_org_memory_dictionary(conn)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(org_memory)")}
    conn.close()
    assert "formula_expression" in cols
    assert "value_type" in cols
