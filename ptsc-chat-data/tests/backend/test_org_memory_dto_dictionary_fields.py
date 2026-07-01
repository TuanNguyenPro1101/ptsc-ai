"""Moat #2 commit 6 (writer path) — org-memory API DTOs carry the dictionary fields.

Lightweight: constructs the request models directly (no app startup). The store-level
round-trip is covered by test_org_memory_dictionary_columns; here we only assert the
router DTOs expose formula_expression / value_type with correct defaults so an admin can
write a metric formula through the "Từ điển" panel.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from routers.org_memory import CreateEntryRequest, UpdateEntryRequest


def test_create_request_carries_dictionary_fields():
    c = CreateEntryRequest(
        category="metric_definition", key="dso", value="dso",
        formula_expression="SUM(ar) / NULLIF(SUM(rev), 0) * 30", value_type="kpi_key",
    )
    assert c.formula_expression.startswith("SUM(ar)")
    assert c.value_type == "kpi_key"


def test_create_request_defaults():
    c = CreateEntryRequest(category="glossary", key="k")
    assert c.formula_expression == ""
    assert c.value_type == "kpi_key"


def test_update_request_optional_dictionary_fields():
    u = UpdateEntryRequest(formula_expression="AVG(y)", value_type="definition")
    assert u.formula_expression == "AVG(y)"
    assert u.value_type == "definition"

    empty = UpdateEntryRequest()
    assert empty.formula_expression is None
    assert empty.value_type is None
