"""Instance G (heavy-first audit) — the plan-validation *amplifier*.

`_required_columns_for_plan` / `_required_tables_for_plan` derived required
artifacts from the heavy `REGISTRY` for any STRICT_SCHEMA_INTENTS detail plan
*regardless of template*. On a non-heavy tenant that made the validation loop in
`_validate_sql_result_against_plan` demand heavy columns/tables (e.g. dim_employee,
department) → the LLM regenerated heavy SQL → which resolved cross-schema from the
shared `public` schema via search_path → heavy columns leaked into a pilot answer.

Round 5 fixed the coverage_profile path (instance D); this gate closes the
remaining REGISTRY-derived branches (the amplifier itself). Heavy_industry must be
unchanged — its demo + builders depend on the REGISTRY detail fields/tables.
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from request_context import RequestContext, request_context_scope
from schemas import QueryPlan
from sql_engine import (
    _required_columns_for_plan,
    _required_tables_for_plan,
    _validate_sql_result_against_plan,
)

# heavy REGISTRY artifacts for the `employee` strict intent (must never be
# demanded of a non-heavy tenant).
HEAVY_EMPLOYEE_FIELDS = ("employee_id", "title", "department", "hire_date", "skill_band")
HEAVY_EMPLOYEE_TABLE = "dim_employee"


def _ctx(industry: str):
    return patch(
        "org_store.get_org",
        return_value={"org_id": "o", "industry": industry, "plan": "growth"},
    ), request_context_scope(RequestContext(org_id="o"))


def _employee_detail_plan() -> QueryPlan:
    # detail + strict intent + NO recognised metric KPI → the branch that used to
    # fall straight into the heavy REGISTRY.
    return QueryPlan(
        intent="employee",
        query_mode="breakdown",
        strategy="deterministic",
        complexity="low",
        detail_level="detail",
        dimensions=["full_name"],
        kpis=[],
        ranking_metric="",
        requested_fields=["full_name"],
        coverage_profile=[],
        time_grain="none",
        limit=10,
        hard_reasoning=False,
        rationale="test",
    )


def test_nonheavy_strict_intent_columns_exclude_heavy_registry():
    org_patch, ctx = _ctx("mechanical_manufacturing")
    with org_patch, ctx:
        cols = [c.lower() for c in _required_columns_for_plan(_employee_detail_plan())]
    for heavy in HEAVY_EMPLOYEE_FIELDS:
        assert heavy not in cols, f"heavy field {heavy!r} leaked into required columns: {cols}"


def test_nonheavy_strict_intent_tables_exclude_heavy_registry():
    org_patch, ctx = _ctx("mechanical_manufacturing")
    with org_patch, ctx:
        tables = _required_tables_for_plan(_employee_detail_plan())
    assert HEAVY_EMPLOYEE_TABLE not in tables, f"heavy table demanded for non-heavy: {tables}"


def test_nonheavy_strict_detail_validation_demands_no_heavy_artifacts():
    """The amplifier defused end-to-end: a non-heavy strict-intent detail result
    must not produce a violation that names any heavy column/table (which is what
    drove the LLM to regenerate heavy SQL)."""
    plan = _employee_detail_plan()
    sql = "SELECT full_name, sales_revenue FROM mech_team"
    columns = ["full_name", "sales_revenue"]
    org_patch, ctx = _ctx("mechanical_manufacturing")
    with org_patch, ctx:
        violations = _validate_sql_result_against_plan(sql, columns, plan, None)
    joined = " ".join(violations).lower()
    for heavy in (*HEAVY_EMPLOYEE_FIELDS, HEAVY_EMPLOYEE_TABLE):
        assert heavy not in joined, f"heavy artifact {heavy!r} demanded: {violations}"


def test_heavy_strict_intent_columns_unchanged():
    org_patch, ctx = _ctx("heavy_industry")
    with org_patch, ctx:
        cols = [c.lower() for c in _required_columns_for_plan(_employee_detail_plan())]
    assert "department" in cols and "full_name" in cols, cols


def test_heavy_strict_intent_tables_unchanged():
    org_patch, ctx = _ctx("heavy_industry")
    with org_patch, ctx:
        tables = _required_tables_for_plan(_employee_detail_plan())
    assert HEAVY_EMPLOYEE_TABLE in tables, tables
