"""RBAC row-level scope enforcement tests (P1/A3).

Verify that `_apply_row_level_filters` injects `WHERE field IN (...)` based on
`pilot_user_policy` so two users with disjoint scopes cannot read each other's
data, and that an empty policy denies all rows ("1 = 0" guard) when RBAC is
enabled.
"""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sql_engine import (
    RBAC_SCOPE_FIELDS,
    _apply_row_level_filters,
    _rbac_conditions_for_policy,
)


_BASE_SQL = (
    "SELECT p.project_name AS project_name, ROUND(SUM(f.revenue), 2) AS revenue "
    "FROM fact_project_finance f "
    "JOIN dim_project p ON p.project_id = f.project_id "
    "GROUP BY p.project_name "
    "ORDER BY revenue DESC LIMIT 20"
)


def test_rbac_disabled_returns_sql_unchanged() -> None:
    sql_out, applied = _apply_row_level_filters(_BASE_SQL, {"rbac_enabled": False})
    assert sql_out == _BASE_SQL
    assert applied == []


def test_rbac_enabled_with_empty_policy_denies_all_rows() -> None:
    sql_out, applied = _apply_row_level_filters(
        _BASE_SQL, {"rbac_enabled": True, "policy": {}}
    )
    assert "1 = 0" in sql_out
    assert applied and applied[0]["deny_all"] is True


def test_business_unit_policy_injects_where_business_unit_id_in() -> None:
    sql = (
        "SELECT bu.operation_zone, ROUND(SUM(f.revenue), 2) AS revenue "
        "FROM dim_business_unit bu "
        "JOIN dim_project p ON p.business_unit_id = bu.business_unit_id "
        "JOIN fact_project_finance f ON f.project_id = p.project_id "
        "GROUP BY bu.operation_zone"
    )
    policy = {"business_unit": ["BU-001", "BU-002"]}
    sql_out, applied = _apply_row_level_filters(sql, {"rbac_enabled": True, "policy": policy})
    assert "business_unit_id IN ('BU-001', 'BU-002')" in sql_out
    assert applied[0]["scope_type"] == "business_unit"


def test_customer_and_project_policies_compose_with_distinct_scopes() -> None:
    user_a_policy = {"customer": ["CU-1", "CU-2"]}
    user_b_policy = {"customer": ["CU-3"]}

    sql_a, applied_a = _apply_row_level_filters(
        "SELECT cu.customer_name FROM dim_customer cu",
        {"rbac_enabled": True, "policy": user_a_policy},
    )
    sql_b, applied_b = _apply_row_level_filters(
        "SELECT cu.customer_name FROM dim_customer cu",
        {"rbac_enabled": True, "policy": user_b_policy},
    )

    # Each user's filter contains only their own scope values; they must NOT leak.
    assert "CU-1" in sql_a and "CU-2" in sql_a and "CU-3" not in sql_a
    assert "CU-3" in sql_b and "CU-1" not in sql_b and "CU-2" not in sql_b
    assert applied_a[0]["value_count"] == 2
    assert applied_b[0]["value_count"] == 1


def test_rbac_conditions_only_target_columns_present_in_referenced_tables() -> None:
    # `dim_customer` does not have `project_id`, so a project-scope policy
    # should not inject a `project_id IN (...)` clause when only customers
    # are queried — the conditions list must be empty for that scope.
    policy = {"project": ["PRJ-1"]}
    conditions, applied = _rbac_conditions_for_policy(
        "SELECT customer_name FROM dim_customer",
        policy,
    )
    assert conditions == []
    assert applied == []


def test_rbac_scope_fields_includes_three_pilot_scopes() -> None:
    # Guard against accidental scope removal from RBAC config.
    assert set(RBAC_SCOPE_FIELDS.keys()) == {"business_unit", "customer", "project"}
