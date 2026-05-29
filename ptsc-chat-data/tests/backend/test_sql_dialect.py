"""Tests for sql_dialect.py — dialect-native SQL expression generation.

Verifies that:
1. SQLite helpers produce valid SQLite expressions
2. Postgres helpers produce valid Postgres expressions (no SQLite-only functions)
3. Deterministic SQL using dialect helpers stays valid for both dialects
"""

from __future__ import annotations

import pytest
from unittest.mock import patch


# ---------------------------------------------------------------------------
# SQLite dialect tests
# ---------------------------------------------------------------------------

class TestSQLiteDialect:
    """All helpers should produce SQLite-native expressions."""

    @pytest.fixture(autouse=True)
    def _use_sqlite(self):
        with patch("sql_dialect.settings") as mock_settings:
            mock_settings.DATA_CONNECTOR = "sqlite"
            yield

    def test_month_bucket(self):
        from sql_dialect import month_bucket
        result = month_bucket("f.date")
        assert result == "strftime('%Y-%m', f.date)"

    def test_year_bucket(self):
        from sql_dialect import year_bucket
        result = year_bucket("f.date")
        assert result == "strftime('%Y', f.date)"

    def test_quarter_bucket(self):
        from sql_dialect import quarter_bucket
        result = quarter_bucket("f.date")
        assert "strftime('%Y', f.date)" in result
        assert "strftime('%m', f.date)" in result

    def test_date_cast(self):
        from sql_dialect import date_cast
        result = date_cast("'2024-01-01'")
        assert result == "date('2024-01-01')"

    def test_month_offset(self):
        from sql_dialect import month_offset
        result = month_offset("f.date", 3)
        assert "start of month" in result
        assert "-3 months" in result

    def test_month_offset_sign_safe(self):
        """Negative months must ADD months (next month), not emit '--1 months'.
        Regression: B2 channel-MoM needs start-of-next-month as the upper bound."""
        import sqlite3
        from sql_dialect import month_offset
        assert "+1 months" in month_offset("f.date", -1)
        assert "--" not in month_offset("f.date", -1)
        # And it must actually evaluate in SQLite to the next-month start.
        con = sqlite3.connect(":memory:")
        d = "'2026-05-15'"
        this_start = con.execute("SELECT " + month_offset(d, 0)).fetchone()[0]
        next_start = con.execute("SELECT " + month_offset(d, -1)).fetchone()[0]
        prev_start = con.execute("SELECT " + month_offset(d, 1)).fetchone()[0]
        assert (prev_start, this_start, next_start) == ("2026-04-01", "2026-05-01", "2026-06-01")

    def test_date_diff_days(self):
        from sql_dialect import date_diff_days
        result = date_diff_days("MAX(f.date)", "MIN(f.date)")
        assert "julianday" in result

    def test_string_agg(self):
        from sql_dialect import string_agg
        result = string_agg("p.project_name")
        assert "GROUP_CONCAT" in result

    def test_string_agg_distinct(self):
        from sql_dialect import string_agg
        result = string_agg("p.project_name", distinct=True)
        assert "DISTINCT" in result
        assert "GROUP_CONCAT" in result

    def test_least(self):
        from sql_dialect import least
        result = least("a.revenue", "b.revenue * 0.92")
        assert result == "MIN(a.revenue, b.revenue * 0.92)"

    def test_greatest(self):
        from sql_dialect import greatest
        result = greatest("a.contracts", "b.contracts")
        assert result == "MAX(a.contracts, b.contracts)"

    def test_coalesce(self):
        from sql_dialect import coalesce
        result = coalesce("f.revenue", "0")
        assert result == "COALESCE(f.revenue, 0)"

    def test_ifnull(self):
        from sql_dialect import ifnull
        result = ifnull("f.cost", "0")
        assert result == "COALESCE(f.cost, 0)"
        # Must NOT produce IFNULL (Postgres-incompatible)
        assert "IFNULL" not in result


# ---------------------------------------------------------------------------
# Postgres dialect tests
# ---------------------------------------------------------------------------

class TestPostgresDialect:
    """All helpers should produce Postgres-native expressions."""

    @pytest.fixture(autouse=True)
    def _use_postgres(self):
        with patch("sql_dialect.settings") as mock_settings:
            mock_settings.DATA_CONNECTOR = "postgres"
            yield

    def test_month_bucket(self):
        from sql_dialect import month_bucket
        result = month_bucket("f.date")
        assert "to_char" in result
        assert "YYYY-MM" in result
        assert "strftime" not in result

    def test_year_bucket(self):
        from sql_dialect import year_bucket
        result = year_bucket("f.date")
        assert "to_char" in result
        assert "YYYY" in result
        assert "strftime" not in result

    def test_quarter_bucket(self):
        from sql_dialect import quarter_bucket
        result = quarter_bucket("f.date")
        assert "EXTRACT(QUARTER" in result
        assert "strftime" not in result

    def test_date_cast(self):
        from sql_dialect import date_cast
        result = date_cast("'2024-01-01'")
        assert "::date" in result
        # Must NOT produce SQLite date() function
        assert not result.startswith("date(")

    def test_month_offset(self):
        from sql_dialect import month_offset
        result = month_offset("f.date", 3)
        assert "date_trunc" in result
        assert "interval" in result
        assert "start of month" not in result

    def test_date_diff_days(self):
        from sql_dialect import date_diff_days
        result = date_diff_days("MAX(f.date)", "MIN(f.date)")
        assert "::date" in result
        assert "julianday" not in result

    def test_string_agg(self):
        from sql_dialect import string_agg
        result = string_agg("p.project_name")
        assert "STRING_AGG" in result
        assert "::text" in result
        assert "GROUP_CONCAT" not in result

    def test_string_agg_distinct(self):
        from sql_dialect import string_agg
        result = string_agg("p.project_name", distinct=True)
        assert "DISTINCT" in result
        assert "STRING_AGG" in result

    def test_least(self):
        from sql_dialect import least
        result = least("a.revenue", "b.revenue * 0.92")
        assert "LEAST" in result
        assert not result.startswith("MIN(")

    def test_greatest(self):
        from sql_dialect import greatest
        result = greatest("a.contracts", "b.contracts")
        assert "GREATEST" in result
        assert not result.startswith("MAX(")

    def test_coalesce(self):
        from sql_dialect import coalesce
        result = coalesce("f.revenue", "0")
        assert result == "COALESCE(f.revenue, 0)"

    def test_no_sqlite_functions_in_postgres_output(self):
        """Meta-test: verify NO helper produces SQLite-only functions for Postgres."""
        from sql_dialect import (
            month_bucket, year_bucket, quarter_bucket,
            date_cast, month_offset, date_diff_days,
            string_agg, least, greatest, coalesce, ifnull,
        )

        sqlite_only_patterns = ["strftime", "julianday", "GROUP_CONCAT", "IFNULL"]
        all_outputs = [
            month_bucket("f.date"),
            year_bucket("f.date"),
            quarter_bucket("f.date"),
            date_cast("f.date"),
            month_offset("f.date", 1),
            date_diff_days("MAX(f.date)", "MIN(f.date)"),
            string_agg("col"),
            least("a", "b"),
            greatest("a", "b"),
            coalesce("a", "0"),
            ifnull("a", "0"),
        ]

        for output in all_outputs:
            for pattern in sqlite_only_patterns:
                assert pattern not in output, (
                    f"Postgres output contains SQLite-only '{pattern}': {output}"
                )



# ---------------------------------------------------------------------------
# Deterministic SQL output validation against dialect
# ---------------------------------------------------------------------------

class TestDeterministicSQLDialectCompliance:
    """Verify that deterministic builders using dialect helpers produce valid output.

    When dialect=postgres, output must NOT contain SQLite-only functions.
    When dialect=sqlite, output must NOT contain Postgres-only functions.
    """

    SQLITE_ONLY = ["julianday(", "GROUP_CONCAT(", "IFNULL("]
    # Note: strftime is partially migrated — Q6/Q8/Q9 demo queries still use it
    # and are gated by _is_heavy_industry + covered by _adapt_sql fallback.
    # This test checks the MIGRATED paths only.

    @pytest.fixture
    def _postgres_dialect(self):
        with patch("sql_dialect.settings") as mock_settings:
            mock_settings.DATA_CONNECTOR = "postgres"
            yield

    def test_time_bucket_month_postgres(self, _postgres_dialect):
        from planner_text import time_bucket
        result = time_bucket("f.date", "month")
        for pattern in self.SQLITE_ONLY:
            assert pattern not in result, f"time_bucket month contains '{pattern}': {result}"
        assert "strftime" not in result

    def test_time_bucket_quarter_postgres(self, _postgres_dialect):
        from planner_text import time_bucket
        result = time_bucket("f.date", "quarter")
        for pattern in self.SQLITE_ONLY:
            assert pattern not in result, f"time_bucket quarter contains '{pattern}': {result}"
        assert "strftime" not in result

    def test_time_bucket_year_postgres(self, _postgres_dialect):
        from planner_text import time_bucket
        result = time_bucket("f.date", "year")
        for pattern in self.SQLITE_ONLY:
            assert pattern not in result, f"time_bucket year contains '{pattern}': {result}"
        assert "strftime" not in result

    def test_time_bucket_none_returns_empty(self, _postgres_dialect):
        from planner_text import time_bucket
        result = time_bucket("f.date", "none")
        assert result == ""

    def test_date_diff_days_postgres(self, _postgres_dialect):
        from sql_dialect import date_diff_days
        result = date_diff_days("MAX(f.date)", "MIN(f.date)")
        assert "julianday" not in result
        assert "::date" in result

    def test_quarter_bucket_postgres(self, _postgres_dialect):
        from sql_dialect import quarter_bucket
        result = quarter_bucket("f.date")
        assert "strftime" not in result
        assert "EXTRACT" in result

    def test_sqlite_output_no_postgres_functions(self):
        """SQLite output must not contain Postgres-only syntax."""
        with patch("sql_dialect.settings") as mock_settings:
            mock_settings.DATA_CONNECTOR = "sqlite"
            from planner_text import time_bucket
            from sql_dialect import date_diff_days, month_bucket, year_bucket

            postgres_only = ["::date", "to_char(", "EXTRACT(", "date_trunc(", "STRING_AGG(", "LEAST(", "GREATEST("]
            outputs = [
                time_bucket("f.date", "month"),
                time_bucket("f.date", "quarter"),
                time_bucket("f.date", "year"),
                date_diff_days("MAX(f.date)", "MIN(f.date)"),
                month_bucket("f.date"),
                year_bucket("f.date"),
            ]
            for output in outputs:
                if not output:
                    continue
                for pattern in postgres_only:
                    assert pattern not in output, (
                        f"SQLite output contains Postgres-only '{pattern}': {output}"
                    )


# ---------------------------------------------------------------------------
# Postgres ROUND(...)::numeric rewrite
# ---------------------------------------------------------------------------

class TestPostgresRoundToNumeric:
    """Postgres has no round(double precision, integer); the rewrite must cast
    every two-arg ROUND's first arg to ::numeric. Regression for briefing +
    deterministic-builder ROUND(real, n) over REAL columns."""

    def test_simple_two_arg_round_cast(self):
        from sql_dialect import postgres_round_to_numeric
        assert postgres_round_to_numeric("ROUND(SUM(s.revenue), 0)") == \
            "ROUND((SUM(s.revenue))::numeric, 0)"

    def test_paren_aware_ignores_inner_commas(self):
        from sql_dialect import postgres_round_to_numeric
        out = postgres_round_to_numeric(
            "ROUND(SUM(s.revenue) / NULLIF(COUNT(DISTINCT s.order_id), 0), 0)"
        )
        assert out == "ROUND((SUM(s.revenue) / NULLIF(COUNT(DISTINCT s.order_id), 0))::numeric, 0)"

    def test_single_arg_round_untouched(self):
        from sql_dialect import postgres_round_to_numeric
        assert postgres_round_to_numeric("ROUND(x)") == "ROUND(x)"

    def test_idempotent_when_already_cast(self):
        from sql_dialect import postgres_round_to_numeric
        already = "ROUND((COALESCE(SUM(a),0))::numeric, 4)"
        assert postgres_round_to_numeric(already) == already

    def test_multiple_rounds_in_one_statement(self):
        from sql_dialect import postgres_round_to_numeric
        out = postgres_round_to_numeric(
            "SELECT ROUND(SUM(a),0) AS x, ROUND(SUM(b)/NULLIF(c,0),2) AS y FROM t"
        )
        assert out == "SELECT ROUND((SUM(a))::numeric,0) AS x, ROUND((SUM(b)/NULLIF(c,0))::numeric,2) AS y FROM t"

    def test_nested_round_both_cast(self):
        from sql_dialect import postgres_round_to_numeric
        out = postgres_round_to_numeric("ROUND(ROUND(x/y, 2) * 100, 1)")
        assert out == "ROUND((ROUND((x/y)::numeric, 2) * 100)::numeric, 1)"

    def test_does_not_match_other_identifiers(self):
        from sql_dialect import postgres_round_to_numeric
        assert postgres_round_to_numeric("lower_round(a, b)") == "lower_round(a, b)"

    def test_adapt_sql_invokes_rewrite(self):
        from data_connector import PostgreSQLConnector
        out = PostgreSQLConnector._adapt_sql("SELECT ROUND(SUM(s.revenue), 0) AS revenue FROM fact_sales s")
        assert "::numeric" in out
        assert "ROUND((SUM(s.revenue))::numeric, 0)" in out
