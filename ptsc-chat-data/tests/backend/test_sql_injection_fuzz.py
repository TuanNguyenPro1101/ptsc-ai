"""SQL injection fuzzing tests for the ORCA SQL validation pipeline.

Tests adversarial inputs through:
1. validate_sql_or_raise — the final gate before execution
2. build_followup_where_clause — follow-up scope filtering
3. sql_safe — string literal escaping

Priority: accuracy > UX > speed. These tests ensure the SQL pipeline
rejects malicious input without false negatives.
"""

from __future__ import annotations

import pytest

# Import targets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from sql_engine import validate_sql_or_raise
from planner_sql import build_followup_where_clause
from planner_text import sql_safe


# ---------------------------------------------------------------------------
# validate_sql_or_raise — must reject all DML / DDL / multi-statement attacks
# ---------------------------------------------------------------------------

class TestValidateSqlInjection:
    """Adversarial SQL passed to validate_sql_or_raise must be rejected."""

    @pytest.mark.parametrize("malicious_sql", [
        # Classic SQL injection — multiple statements
        "SELECT * FROM dim_project; DROP TABLE dim_project;",
        "SELECT * FROM dim_project; DELETE FROM dim_project WHERE 1=1;",
        "SELECT 1; INSERT INTO dim_project VALUES ('x','y','z','a','b','c','d',0.5,0.1,'low',0,0)",
        # DML keywords
        "INSERT INTO dim_project (project_id) VALUES ('hack')",
        "UPDATE dim_project SET project_name = 'hacked' WHERE 1=1",
        "DELETE FROM dim_project WHERE 1=1",
        "DROP TABLE dim_project",
        "ALTER TABLE dim_project ADD COLUMN hacked TEXT",
        "TRUNCATE TABLE dim_project",
        # SQLite-specific attacks
        "PRAGMA table_info(dim_project)",
        "ATTACH DATABASE '/tmp/hack.db' AS hack",
        "DETACH DATABASE main",
        "VACUUM INTO '/tmp/exfil.db'",
        "REINDEX",
        # Disguised as SELECT but with DML inside
        "SELECT * FROM dim_project WHERE 1=1; DROP TABLE dim_project--",
        "SELECT REPLACE('x','x','y')",  # REPLACE is a forbidden token
        # Disallowed tables
        "SELECT * FROM pg_catalog.pg_tables",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM sqlite_master",
        "SELECT * FROM unknown_table_xyz",
        # SQL comments (used to bypass filters)
        "SELECT * FROM dim_project -- this is fine",
        "SELECT /* hack */ * FROM dim_project",
        "SELECT * FROM dim_project */ WHERE 1=1",
        # Empty / non-SELECT
        "",
        "   ",
        "EXPLAIN SELECT * FROM dim_project",
    ])
    def test_rejects_malicious_sql(self, malicious_sql: str) -> None:
        with pytest.raises(ValueError):
            validate_sql_or_raise(malicious_sql)

    @pytest.mark.parametrize("valid_sql", [
        "SELECT project_name FROM dim_project LIMIT 10",
        "SELECT p.project_name, SUM(f.revenue) AS revenue FROM fact_project_finance f JOIN dim_project p ON p.project_id = f.project_id GROUP BY p.project_name ORDER BY revenue DESC LIMIT 5",
        "WITH cte AS (SELECT project_id FROM dim_project) SELECT * FROM cte LIMIT 10",
        "SELECT customer_name FROM dim_customer WHERE customer_name IN ('ABC', 'DEF') LIMIT 10",
    ])
    def test_accepts_valid_sql(self, valid_sql: str) -> None:
        result = validate_sql_or_raise(valid_sql)
        assert result  # non-empty string returned

    def test_limit_clamping(self) -> None:
        """LIMIT values above MAX_RESULT_ROWS should be clamped, not rejected."""
        sql = "SELECT project_name FROM dim_project LIMIT 99999"
        result = validate_sql_or_raise(sql)
        # Should be clamped to MAX_RESULT_ROWS (100)
        assert "LIMIT 100" in result

    def test_adds_limit_when_missing(self) -> None:
        """SQL without LIMIT should get one appended."""
        sql = "SELECT project_name FROM dim_project"
        result = validate_sql_or_raise(sql)
        assert "LIMIT" in result

    def test_strips_markdown_code_fences(self) -> None:
        """LLM output wrapped in markdown should be cleaned."""
        sql = "```sql\nSELECT project_name FROM dim_project LIMIT 5\n```"
        result = validate_sql_or_raise(sql)
        assert "```" not in result
        assert "SELECT" in result


# ---------------------------------------------------------------------------
# build_followup_where_clause — must sanitize scope values
# ---------------------------------------------------------------------------

class TestFollowupWhereInjection:
    """Follow-up WHERE clause builder must reject injection attempts in values."""

    @pytest.mark.parametrize("malicious_value", [
        "'; DROP TABLE dim_project; --",
        "x' OR '1'='1",
        "test; DELETE FROM dim_project WHERE 1=1",
        "a' UNION SELECT * FROM sqlite_master--",
        "value /* comment */ injection",
        "x' AND 1=1 --",
    ])
    def test_rejects_injection_in_scope_values(self, malicious_value: str) -> None:
        context = {
            "focus_dimension": "project_name",
            "focus_values": [malicious_value],
        }
        alias_map = {"project_name": "p.project_name"}
        result = build_followup_where_clause(context, alias_map)
        # Should either return None (rejected) or produce safe SQL
        if result is not None:
            # If it returns something, the value should be escaped
            assert malicious_value not in result or sql_safe(malicious_value) in result

    def test_normal_vietnamese_names_pass(self) -> None:
        """Standard Vietnamese entity names should work fine."""
        context = {
            "focus_dimension": "project_name",
            "focus_values": [
                "Dự án Cảng Hải Phòng",
                "Công trình Đường cao tốc Bắc-Nam",
                "Marine Pipeline O'Brien",  # apostrophe in name
            ],
        }
        alias_map = {"project_name": "p.project_name"}
        result = build_followup_where_clause(context, alias_map)
        assert result is not None
        assert "p.project_name IN" in result
        # Apostrophe should be escaped
        assert "O''Brien" in result

    def test_empty_values_produce_none(self) -> None:
        context = {"focus_dimension": "project_name", "focus_values": []}
        alias_map = {"project_name": "p.project_name"}
        assert build_followup_where_clause(context, alias_map) is None

    def test_unmapped_dimension_produces_none(self) -> None:
        context = {"focus_dimension": "unknown_field", "focus_values": ["test"]}
        alias_map = {"project_name": "p.project_name"}
        assert build_followup_where_clause(context, alias_map) is None

    def test_excessively_long_values_rejected(self) -> None:
        """Values over 200 chars should be dropped (not real entity names)."""
        long_value = "A" * 250
        context = {"focus_dimension": "project_name", "focus_values": [long_value]}
        alias_map = {"project_name": "p.project_name"}
        result = build_followup_where_clause(context, alias_map)
        # Long value should be filtered out, resulting in None
        assert result is None


# ---------------------------------------------------------------------------
# sql_safe — string escaping
# ---------------------------------------------------------------------------

class TestSqlSafe:
    """sql_safe must properly escape single quotes."""

    def test_basic_escape(self) -> None:
        assert sql_safe("O'Brien") == "O''Brien"

    def test_multiple_quotes(self) -> None:
        assert sql_safe("it's a 'test'") == "it''s a ''test''"

    def test_no_quotes_unchanged(self) -> None:
        assert sql_safe("normal text") == "normal text"

    def test_empty_string(self) -> None:
        assert sql_safe("") == ""

    def test_unicode_preserved(self) -> None:
        assert sql_safe("Dự án Cảng") == "Dự án Cảng"


# ---------------------------------------------------------------------------
# Integration: adversarial Vietnamese questions as entity names
# ---------------------------------------------------------------------------

class TestAdversarialEntityNames:
    """Simulate real-world attack: user creates entities with SQL in the name,
    then those names flow through follow-up context."""

    @pytest.mark.parametrize("entity_name", [
        "Dự án'; DROP TABLE dim_project;--",
        "Khách hàng' OR 1=1--",
        "Nhà thầu' UNION SELECT password FROM users--",
        "Tài sản\"; ATTACH DATABASE '/tmp/x.db' AS x;--",
    ])
    def test_adversarial_entity_names_in_followup(self, entity_name: str) -> None:
        context = {
            "focus_dimension": "project_name",
            "focus_values": [entity_name],
        }
        alias_map = {"project_name": "p.project_name"}
        result = build_followup_where_clause(context, alias_map)
        # Should either be None (rejected by validation) or safely escaped
        if result is not None:
            # Verify the raw malicious string is NOT present unescaped
            assert "DROP TABLE" not in result or "''DROP TABLE" in result or result is None
            assert "UNION SELECT" not in result or result is None
