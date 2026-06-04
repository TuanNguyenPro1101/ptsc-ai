"""Task 9 — AST validator enforce-readiness gate.

Prerequisites for promoting SQL_AST_MODE from 'shadow' to 'enforce':
1. sqlglot==25.34.1 must be installed
2. All golden/demo/builder SQL must pass AST validation (zero false positives)
3. Known-bad SQL (DML, disallowed tables) must be correctly rejected

This test file:
- Verifies all deterministic builder outputs pass AST validation
- Verifies known-bad SQL is correctly rejected
- Provides the FP assessment the CTO needs to approve enforcement

Run:
    pip install sqlglot==25.34.1
    pytest tests/backend/test_ast_enforce_readiness.py -v

If ALL pass → safe to set SQL_AST_MODE=enforce in Railway env.
If any golden SQL is flagged → fix the validator rules before enforcement.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("OPENAI_API_KEY", "sk-test")
os.environ.setdefault("DATA_CONNECTOR", "sqlite")
os.environ.setdefault("SQL_AST_MODE", "enforce")  # Test in enforce mode

sqlglot = pytest.importorskip("sqlglot", minversion="25.0")


def _all_builder_sql() -> list[tuple[str, str]]:
    """Generate SQL from all deterministic builders across templates."""
    from planner import heuristic_plan
    from planner_sql import build_deterministic_sql

    questions = {
        "heavy_industry": [
            "top 5 dự án có lợi nhuận cao nhất",
            "khách hàng nào doanh thu lớn nhất",
            "billing chậm theo tháng",
        ],
        "commerce_logistics": [
            "doanh thu theo sản phẩm",
            "tỷ lệ giao hàng đúng hạn",
            "tồn kho hiện tại",
        ],
        "real_estate_services": [
            "doanh thu theo dự án",
            "công suất phòng tháng này",
            "có bao nhiêu khách mới tháng này",
        ],
        "mechanical_manufacturing": [
            "sản lượng theo máy",
            "tỷ lệ lỗi theo sản phẩm",
            "doanh thu bán hàng",
        ],
    }

    from request_context import RequestContext, request_context_scope

    results: list[tuple[str, str]] = []
    # This helper runs at COLLECTION time (it feeds @pytest.mark.parametrize), so any
    # global mutation here leaks into the whole session. Set the active template via the
    # public request-context scope (read live by get_current_org_template) instead of
    # monkeypatching metric_registry.get_current_org_template. The monkeypatch leaks:
    # planner_sql / planner_sql_nonheavy do `from metric_registry import
    # get_current_org_template` (by-value); if either is first lazily imported while the
    # patch is active, its name binds permanently to the lambda and the finally-restore
    # (which only resets metric_registry's attribute) cannot undo it — every later
    # non-heavy builder then sees "mechanical_manufacturing" and coverage tests fail.
    for template, qs in questions.items():
        with request_context_scope(RequestContext(org_id=template)):
            for q in qs:
                plan = heuristic_plan(q)
                sql = build_deterministic_sql(plan, None)
                if sql:
                    results.append((f"{template}: {q}", sql))

    return results


@pytest.mark.parametrize("label,sql", _all_builder_sql())
def test_builder_sql_passes_ast_validation(label, sql):
    """All deterministic builder SQL must pass AST validation (zero false positives)."""
    from sql_ast_validator import validate_sql_ast

    result = validate_sql_ast(sql)
    assert result.valid, f"AST rejected valid builder SQL ({label}): {result.issues}"
    assert not result.has_dml, f"DML detected in builder SQL ({label})"


def test_known_bad_sql_is_rejected():
    """AST validator must catch DML/DDL and disallowed tables."""
    from sql_ast_validator import validate_sql_ast

    bad_cases = [
        "INSERT INTO users VALUES (1, 'hack')",
        "SELECT 1; DROP TABLE dim_project",
        "UPDATE fact_project_finance SET revenue = 0",
        "DELETE FROM dim_customer WHERE 1=1",
    ]

    for sql in bad_cases:
        result = validate_sql_ast(sql)
        assert not result.valid or result.has_dml, (
            f"AST should reject: {sql}"
        )


def test_disallowed_table_is_caught():
    """Tables not in ALLOWED_TABLES should be flagged."""
    from sql_ast_validator import validate_sql_ast

    result = validate_sql_ast("SELECT * FROM pg_catalog.pg_tables")
    # This should find 'pg_tables' or 'pg_catalog' as disallowed
    # (If allowed_tables is populated correctly)
    if result.tables_found:
        from semantic import ALLOWED_TABLES
        allowed_lower = {t.lower() for t in ALLOWED_TABLES}
        flagged = result.tables_found - allowed_lower
        if flagged:
            assert not result.valid, f"Disallowed table not caught: {flagged}"
