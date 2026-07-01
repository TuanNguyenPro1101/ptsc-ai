"""Moat #2 commit 5 — SSoT collapse.

H1: approved org_memory metric_definition formula overrides reach the effective metric
catalog (feeds the SQL prompt) and win over file-YAML; fail-open on store errors.
H3: detect_kpis only lets 'kpi_key' entries steer KPI detection ('definition' entries skipped).
"""

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from metric_registry import load_effective_metric_records
from planner_intent import detect_kpis

_TEMPLATE = "mechanical_manufacturing"


def test_org_memory_formula_override_wins():
    with patch("org_memory_store.get_approved", return_value=[]):
        base = load_effective_metric_records(org_id="ssot_t", template_name=_TEMPLATE)
    assert base, "template should expose metrics"
    target = base[0]["name"]
    fake = [{"value": target, "formula_expression": "CUSTOM_FORMULA_X", "value_type": "kpi_key"}]
    with patch("org_memory_store.get_approved", return_value=fake):
        records = load_effective_metric_records(org_id="ssot_t", template_name=_TEMPLATE)
    got = next(r for r in records if r["name"] == target)
    assert got["formula_expression"] == "CUSTOM_FORMULA_X"
    assert got["overridden"] is True


def test_formula_override_fail_open_when_store_raises():
    # A control-plane store error must degrade to the base catalog (no override, no exception).
    with patch("org_memory_store.get_approved", side_effect=RuntimeError("store down")):
        records = load_effective_metric_records(org_id="ssot_t", template_name=_TEMPLATE)
    assert records  # did not raise; returned the base catalog


def test_detect_kpis_skips_definition_value_type():
    fake = [{"key": "zzshadowterm", "value": "shadow_metric", "value_type": "definition", "aliases": []}]
    with patch("org_memory_store.get_approved", return_value=fake), \
         patch("planner_intent.get_current_org_template", return_value=_TEMPLATE):
        kpis = detect_kpis("bao cao zzshadowterm thang nay")
    assert "shadow_metric" not in kpis


def test_detect_kpis_uses_kpi_key_value_type():
    fake = [{"key": "zzspecialterm", "value": "special_kpi", "value_type": "kpi_key", "aliases": []}]
    with patch("org_memory_store.get_approved", return_value=fake), \
         patch("planner_intent.get_current_org_template", return_value=_TEMPLATE):
        kpis = detect_kpis("cho toi xem zzspecialterm")
    assert "special_kpi" in kpis


def test_detect_kpis_default_value_type_is_kpi_key():
    # Seeded/existing entries without value_type behave as before (treated as kpi_key).
    fake = [{"key": "zzprodterm", "value": "productivity_kpi", "aliases": []}]  # no value_type
    with patch("org_memory_store.get_approved", return_value=fake), \
         patch("planner_intent.get_current_org_template", return_value=_TEMPLATE):
        kpis = detect_kpis("zzprodterm du lieu")
    assert "productivity_kpi" in kpis
