"""Unit tests for backend/planner_text.py utilities.

These were previously private (`_normalized_text`, etc.) tested only indirectly
through demo regression. After extraction (refactor D1), they have their own
module + unit tests.
"""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


from planner_text import (
    match_text,
    normalize_compact,
    normalize_fields,
    normalize_text,
    sql_safe,
    time_bucket,
)


class TestNormalizeText:
    def test_strips_vietnamese_accents(self):
        assert normalize_text("Doanh thu") == "doanh thu"
        assert normalize_text("dự án") == "du an"
        assert normalize_text("Hợp đồng") == "hop dong"

    def test_handles_uppercase(self):
        assert normalize_text("DOANH THU") == "doanh thu"

    def test_handles_empty_and_none(self):
        assert normalize_text("") == ""
        assert normalize_text(None) == ""

    def test_replaces_eth_and_dho(self):
        assert "d" in normalize_text("đại")
        assert "đ" not in normalize_text("đại")


class TestNormalizeCompact:
    def test_collapses_whitespace(self):
        assert normalize_compact("doanh   thu  tháng") == "doanh thu thang"

    def test_strips_question_mark(self):
        assert normalize_compact("Doanh thu?") == "doanh thu"

    def test_handles_empty(self):
        assert normalize_compact("") == ""


class TestMatchText:
    def test_returns_original_when_no_diacritics(self):
        assert match_text("hello") == "hello"

    def test_returns_combined_form_when_diacritics_present(self):
        result = match_text("dự án")
        assert "dự án" in result
        assert "du an" in result
        assert "\n" in result

    def test_handles_empty(self):
        assert match_text("") == ""
        assert match_text(None) == ""


class TestNormalizeFields:
    def test_deduplicates_preserving_order(self):
        assert normalize_fields(["a", "b", "a", "c"]) == ["a", "b", "c"]

    def test_strips_whitespace(self):
        assert normalize_fields([" foo ", "bar  "]) == ["foo", "bar"]

    def test_drops_empty(self):
        assert normalize_fields(["", "  ", "x"]) == ["x"]

    def test_empty_input(self):
        assert normalize_fields([]) == []


class TestSqlSafe:
    def test_escapes_single_quote(self):
        assert sql_safe("O'Brien") == "O''Brien"

    def test_leaves_safe_strings(self):
        assert sql_safe("hello") == "hello"

    def test_handles_multiple_quotes(self):
        assert sql_safe("a'b'c") == "a''b''c"


class TestTimeBucket:
    def test_month_grain(self):
        assert time_bucket("date", "month") == "strftime('%Y-%m', date)"

    def test_year_grain(self):
        assert time_bucket("d.date", "year") == "strftime('%Y', d.date)"

    def test_quarter_grain_contains_year_and_q(self):
        result = time_bucket("date", "quarter")
        assert "strftime('%Y', date)" in result
        assert "'-Q'" in result
        assert "strftime('%m', date)" in result

    def test_unknown_grain_returns_empty(self):
        assert time_bucket("date", "decade") == ""
        assert time_bucket("date", "") == ""
