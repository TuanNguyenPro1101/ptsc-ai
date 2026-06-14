"""Prod QA #6/#7 ROOT CAUSE (round 5): heavy detail-coverage leaking into a
non-heavy customer-detail plan.

`build_coverage_profile` / `build_requested_fields` applied the heavy
`DETAIL_COVERAGE_BY_INTENT` (its `customer` entry is project_count /
contract_count / project_value / revenue / cost / profit / margin) to ANY
detail plan whose intent wasn't a COMPILER_FIRST intent — including the heavy
`customer` intent on a mechanical tenant. That heavy coverage made the
plan-validation loop demand those columns → regenerate SQL joining dim_contract /
fact_project_finance, which on a mechanical tenant resolve from the shared
`public` schema (search_path fallback) → heavy "số lượng dự án / giá trị dự án"
labels in the customer drill modal. Non-heavy detail plans must cover the
detected dimension + KPIs instead; heavy_industry behaviour is unchanged.
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from planner_sql import build_coverage_profile, build_requested_fields
from request_context import RequestContext, request_context_scope


def _ctx(industry: str):
    return patch(
        "org_store.get_org",
        return_value={"org_id": "o", "industry": industry, "plan": "growth"},
    ), request_context_scope(RequestContext(org_id="o"))


def test_nonheavy_customer_detail_coverage_excludes_heavy_fields():
    org_patch, ctx = _ctx("mechanical_manufacturing")
    with org_patch, ctx:
        cov = build_coverage_profile("customer", "detail", ["sales_revenue"])
        req = build_requested_fields("customer", "detail", ["sales_revenue"])
    for heavy in ("project_count", "contract_count", "project_value"):
        assert heavy not in cov, f"{heavy} leaked into non-heavy coverage_profile"
        assert heavy not in req, f"{heavy} leaked into non-heavy requested_fields"
    assert "customer_name" in cov and "sales_revenue" in cov


def test_nonheavy_detail_coverage_excludes_heavy_for_all_nonheavy_templates():
    for industry in ("commerce_logistics", "real_estate_services"):
        org_patch, ctx = _ctx(industry)
        with org_patch, ctx:
            cov = build_coverage_profile("customer", "detail", ["revenue"])
        assert "project_value" not in cov and "project_count" not in cov, industry


def test_heavy_customer_detail_coverage_unchanged():
    """Heavy_industry must STILL use the heavy field map (demo 9/9 + the heavy
    customer-detail builder depend on it)."""
    org_patch, ctx = _ctx("heavy_industry")
    with org_patch, ctx:
        cov = build_coverage_profile("customer", "detail", ["revenue"])
        req = build_requested_fields("customer", "detail", ["revenue"])
    assert "project_value" in cov
    assert "project_value" in req
