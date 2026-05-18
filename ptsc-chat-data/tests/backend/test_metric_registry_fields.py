"""Tests for F-SEM.2 — approved metric registry fields in metrics.yml + registry."""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "templates"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


# ---------------------------------------------------------------------------
# YAML content checks (no backend imports needed)
# ---------------------------------------------------------------------------

import pytest

_TEMPLATE_METRICS_FILES = [
    TEMPLATES_DIR / "heavy_industry" / "metrics.yml",
    TEMPLATES_DIR / "commerce_logistics" / "metrics.yml",
    TEMPLATES_DIR / "real_estate_services" / "metrics.yml",
    TEMPLATES_DIR / "_shared" / "vas_metrics.yml",
]

_EXPECTED_COUNTS = {
    "heavy_industry": 21,
    "commerce_logistics": 18,
    "real_estate_services": 15,
    "vas_metrics": 5,  # _shared
}


@pytest.fixture(scope="module")
def all_metrics_by_file():
    try:
        import yaml
    except ImportError:
        pytest.skip("pyyaml not installed")
    result = {}
    for fpath in _TEMPLATE_METRICS_FILES:
        data = yaml.safe_load(fpath.read_text(encoding="utf-8"))
        result[fpath.stem] = data.get("metrics", [])
    return result


def test_all_metrics_have_approval_status(all_metrics_by_file):
    for fname, metrics in all_metrics_by_file.items():
        for m in metrics:
            assert "approval_status" in m, f"{fname}/{m.get('name')}: missing approval_status"
            assert m["approval_status"] == "approved", f"{fname}/{m.get('name')}: expected 'approved'"


def test_all_metrics_have_version(all_metrics_by_file):
    for fname, metrics in all_metrics_by_file.items():
        for m in metrics:
            assert "version" in m, f"{fname}/{m.get('name')}: missing version"
            assert str(m["version"]) == "1.0", f"{fname}/{m.get('name')}: expected '1.0'"


def test_all_metrics_have_last_reviewed(all_metrics_by_file):
    for fname, metrics in all_metrics_by_file.items():
        for m in metrics:
            assert "last_reviewed" in m, f"{fname}/{m.get('name')}: missing last_reviewed"
            assert m["last_reviewed"] == "2026-05-18", f"{fname}/{m.get('name')}: wrong date"


def test_all_metrics_have_approved_by(all_metrics_by_file):
    for fname, metrics in all_metrics_by_file.items():
        for m in metrics:
            assert "approved_by" in m, f"{fname}/{m.get('name')}: missing approved_by"
            assert m["approved_by"] == "brian.nguyen@thegeng.com"


def test_metric_counts():
    try:
        import yaml
    except ImportError:
        pytest.skip("pyyaml not installed")
    counts = {}
    for fpath in _TEMPLATE_METRICS_FILES:
        data = yaml.safe_load(fpath.read_text())
        counts[fpath.parent.name] = len(data.get("metrics", []))
    assert counts.get("heavy_industry") == 21
    assert counts.get("commerce_logistics") == 18
    assert counts.get("real_estate_services") == 15
    assert counts.get("_shared") == 5


# ---------------------------------------------------------------------------
# metric_registry.py pass-through checks
# ---------------------------------------------------------------------------

def test_load_template_metric_records_includes_approval_fields():
    from metric_registry import load_template_metric_records
    load_template_metric_records.cache_clear()
    records = load_template_metric_records("heavy_industry")
    assert len(records) == 21
    for rec in records:
        assert "approval_status" in rec, f"{rec['name']}: approval_status missing from record"
        assert rec["approval_status"] == "approved"
        assert rec["approved_by"] == "brian.nguyen@thegeng.com"
        assert rec["last_reviewed"] == "2026-05-18"
        assert rec["version"] == "1.0"


def test_load_shared_vas_records_includes_approval_fields():
    from metric_registry import _load_shared_vas_records
    _load_shared_vas_records.cache_clear()
    records = _load_shared_vas_records()
    assert len(records) == 5
    for rec in records:
        assert rec.get("approval_status") == "approved", f"{rec['name']}: missing approval_status"


def test_load_effective_metric_records_passes_approval_through():
    from metric_registry import load_template_metric_records, load_effective_metric_records
    load_template_metric_records.cache_clear()
    records = load_effective_metric_records(org_id="test-org-hi", template_name="heavy_industry")
    # At least 21 from template (+ 5 shared VAS = 26 total)
    assert len(records) >= 21
    for rec in records:
        assert "approval_status" in rec


def test_effective_records_override_preserves_approval():
    """When a metric is overridden by tenant, approval fields from template still flow through."""
    from metric_registry import load_template_metric_records, load_effective_metric_records
    from unittest.mock import patch
    load_template_metric_records.cache_clear()

    fake_override = {"revenue_recognized": {"label": "Custom Revenue", "formula_expression": "SELECT 1"}}
    with patch("metric_registry.load_override_payload", return_value={"metrics": fake_override}):
        records = load_effective_metric_records(org_id="overridden-org", template_name="heavy_industry")

    rev_rec = next((r for r in records if r["name"] == "revenue_recognized"), None)
    assert rev_rec is not None
    assert rev_rec["label"] == "Custom Revenue"
    assert rev_rec["overridden"] is True
    # Approval fields from template still present
    assert rev_rec.get("approval_status") == "approved"
    assert rev_rec.get("approved_by") == "brian.nguyen@thegeng.com"


# ---------------------------------------------------------------------------
# definitions_store approved_by / approved_at write path
# ---------------------------------------------------------------------------

def test_update_org_definitions_persists_approved_by(tmp_path, monkeypatch):
    import definitions_store
    import tenant_overrides as to_mod
    from config import settings as cfg

    override_dir = tmp_path / "tenant_overrides"
    override_dir.mkdir()
    monkeypatch.setattr(cfg, "TENANT_OVERRIDE_DIR", str(override_dir))

    from metric_registry import load_template_metric_records
    load_template_metric_records.cache_clear()

    definitions_store.update_org_definitions(
        org_id="test-sem2-org",
        template_slug="heavy_industry",
        metric_updates=[
            {
                "name": "revenue_recognized",
                "approved_by": "cto@orca.ai",
                "approved_at": "2026-05-18T09:00:00",
            }
        ],
    )

    # Load the saved override and confirm fields are persisted
    payload = to_mod.load_override_payload("test-sem2-org")
    entry = payload.get("metrics", {}).get("revenue_recognized", {})
    assert entry.get("approved_by") == "cto@orca.ai"
    assert entry.get("approved_at") == "2026-05-18T09:00:00"
