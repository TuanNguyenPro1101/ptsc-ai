from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from data_issue import DataIssue, mask_sample_values, severity_for, stable_issue_id  # noqa: E402


def test_severity_for_uses_coverage_bands():
    assert severity_for(0.5, "fact") == "low"
    assert severity_for(1.0, "fact") == "medium"
    assert severity_for(10.0, "fact") == "high"
    assert severity_for(20.0, "fact") == "critical"


def test_severity_for_treats_workspace_blockers_as_critical():
    assert severity_for(0.0, "workspace") == "critical"


def test_stable_issue_id_is_repeatable():
    assert stable_issue_id("dq", "fact_sales_order", "sku") == stable_issue_id("dq", "fact_sales_order", "sku")


def test_mask_sample_values_masks_pii_like_text():
    values = mask_sample_values(["alice@example.com", "SKU-001"])
    assert values[0] != "alice@example.com"
    assert values[1] == "SKU-001"


def test_data_issue_to_dict_serializes_tuples_as_lists():
    issue = DataIssue(
        id="issue_1",
        title="Thiếu dữ liệu",
        severity="high",
        scope={"table": "fact_sales_order"},
        impacted={"count": 5, "pct": 12.5},
        sample_values=("SKU-001",),
        affected_kpis=("sales_revenue",),
        business_impact=None,
        likely_cause="Thiếu master data",
        remediation_steps=("Bổ sung mã", "Recheck"),
        actions=({"type": "recheck"},),
        owner="Sales Team",
        status="open",
        source_batch_id="batch-1",
        created_at="2026-06-19T00:00:00Z",
        resolved_at=None,
        evidence=({"sql": "SELECT 1", "description": "proof"},),
    )

    payload = issue.to_dict()
    assert payload["sample_values"] == ["SKU-001"]
    assert payload["affected_kpis"] == ["sales_revenue"]
    assert payload["remediation_steps"] == ["Bổ sung mã", "Recheck"]
    assert payload["actions"] == [{"type": "recheck"}]
