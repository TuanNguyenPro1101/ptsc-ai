"""SQL dialect layer — generate dialect-native SQL expressions.

ORCA supports two SQL dialects:
- sqlite: local/demo/test (default)
- postgres: paid pilot/production tenants

Deterministic SQL builders should use these helpers instead of hardcoding
SQLite-specific functions (strftime, julianday, GROUP_CONCAT, IFNULL, etc.).

Usage:
    from sql_dialect import dialect, month_bucket, year_bucket, coalesce

    sql = f"SELECT {month_bucket('f.date')} AS period, ..."
    # → SQLite: strftime('%Y-%m', f.date)
    # → Postgres: to_char((f.date)::date, 'YYYY-MM')
"""

from __future__ import annotations

from typing import Literal

from config import settings

SqlDialect = Literal["sqlite", "postgres"]


def current_dialect() -> SqlDialect:
    """Return the active SQL dialect based on DATA_CONNECTOR setting."""
    connector = str(settings.DATA_CONNECTOR or "sqlite").strip().lower()
    if connector == "postgres":
        return "postgres"
    return "sqlite"


# ---------------------------------------------------------------------------
# Date / time helpers
# ---------------------------------------------------------------------------

def month_bucket(column: str) -> str:
    """Generate a month-bucket expression (YYYY-MM) for the given column."""
    if current_dialect() == "postgres":
        return f"to_char(({column})::date, 'YYYY-MM')"
    return f"strftime('%Y-%m', {column})"


def day_bucket(column: str) -> str:
    """Generate a day-bucket expression (YYYY-MM-DD) for the given column.

    Used for day-grain trends ("... theo ngày"). The value-shape matches the
    insight._x_is_time_axis YYYY-MM-DD pattern → line chart + brush.
    """
    if current_dialect() == "postgres":
        return f"to_char(({column})::date, 'YYYY-MM-DD')"
    return f"strftime('%Y-%m-%d', {column})"


def year_bucket(column: str) -> str:
    """Generate a year-bucket expression (YYYY) for the given column."""
    if current_dialect() == "postgres":
        return f"to_char(({column})::date, 'YYYY')"
    return f"strftime('%Y', {column})"


def quarter_bucket(column: str) -> str:
    """Generate a quarter-bucket expression (YYYY-QN) for the given column."""
    if current_dialect() == "postgres":
        return (
            f"to_char(({column})::date, 'YYYY') || '-Q' || "
            f"EXTRACT(QUARTER FROM ({column})::date)::text"
        )
    return (
        f"strftime('%Y', {column}) || '-Q' || "
        f"CAST(((CAST(strftime('%m', {column}) AS INTEGER) - 1) / 3 + 1) AS TEXT)"
    )


def date_cast(expr: str) -> str:
    """Cast an expression to date type."""
    if current_dialect() == "postgres":
        return f"({expr})::date"
    return f"date({expr})"


def month_offset(column: str, months: int) -> str:
    """Subtract N months from a date, returning start of that month.

    E.g., month_offset('f.date', 3) → 3 months ago (start of month);
    month_offset('f.date', -1) → next month (start of month).

    Sign-safe on both dialects: a negative ``months`` adds months. The SQLite
    modifier must read ``'-N months'``/``'+N months'`` — building it with
    ``'-{months} months'`` produced the invalid ``'--1 months'`` for months=-1.
    """
    if current_dialect() == "postgres":
        return f"(date_trunc('month', ({column})::date) - interval '{months} months')::date"
    return f"date({column}, 'start of month', '{-months:+d} months')"


def date_diff_days(later: str, earlier: str) -> str:
    """Return the number of days between two date expressions."""
    if current_dialect() == "postgres":
        return f"(({later})::date - ({earlier})::date)"
    return f"(julianday({later}) - julianday({earlier}))"


# ---------------------------------------------------------------------------
# Aggregation helpers
# ---------------------------------------------------------------------------

def string_agg(expr: str, separator: str = ", ", distinct: bool = False) -> str:
    """Aggregate strings with a separator (GROUP_CONCAT / STRING_AGG)."""
    if current_dialect() == "postgres":
        distinct_kw = "DISTINCT " if distinct else ""
        return f"STRING_AGG({distinct_kw}{expr}::text, '{separator}')"
    # SQLite forbids a custom separator when DISTINCT is used
    # ("DISTINCT aggregates must have exactly one argument"), so emit the
    # single-argument form (default ',' separator) in that case.
    if distinct:
        return f"GROUP_CONCAT(DISTINCT {expr})"
    return f"GROUP_CONCAT({expr}, '{separator}')"


# ---------------------------------------------------------------------------
# Scalar function helpers
# ---------------------------------------------------------------------------

def coalesce(expr: str, default: str = "0") -> str:
    """COALESCE / IFNULL — works the same in both dialects (use COALESCE always)."""
    return f"COALESCE({expr}, {default})"


def least(*exprs: str) -> str:
    """Return the minimum of N expressions (scalar MIN in SQLite, LEAST in Postgres)."""
    joined = ", ".join(exprs)
    if current_dialect() == "postgres":
        return f"LEAST({joined})"
    # SQLite MIN() with multiple args acts as LEAST
    return f"MIN({joined})"


def greatest(*exprs: str) -> str:
    """Return the maximum of N expressions (scalar MAX in SQLite, GREATEST in Postgres)."""
    joined = ", ".join(exprs)
    if current_dialect() == "postgres":
        return f"GREATEST({joined})"
    # SQLite MAX() with multiple args acts as GREATEST
    return f"MAX({joined})"


# ---------------------------------------------------------------------------
# Null handling
# ---------------------------------------------------------------------------

def ifnull(expr: str, default: str) -> str:
    """Null coalescing — always emits COALESCE (valid in both dialects)."""
    return f"COALESCE({expr}, {default})"


# ---------------------------------------------------------------------------
# Individual date part extraction
# ---------------------------------------------------------------------------

def extract_year(column: str) -> str:
    """Extract the year as a 4-digit string from a date column."""
    if current_dialect() == "postgres":
        return f"to_char(({column})::date, 'YYYY')"
    return f"strftime('%Y', {column})"


def extract_month(column: str) -> str:
    """Extract the month as a 2-digit string (01-12) from a date column."""
    if current_dialect() == "postgres":
        return f"to_char(({column})::date, 'MM')"
    return f"strftime('%m', {column})"


def extract_month_int(column: str) -> str:
    """Extract the month as an integer (1-12) from a date column."""
    if current_dialect() == "postgres":
        return f"EXTRACT(MONTH FROM ({column})::date)::int"
    return f"cast(strftime('%m', {column}) as integer)"


def extract_quarter_int(column: str) -> str:
    """Extract the quarter as an integer (1-4) from a date column."""
    if current_dialect() == "postgres":
        return f"EXTRACT(QUARTER FROM ({column})::date)::int"
    return f"((cast(strftime('%m', {column}) as integer) - 1) / 3 + 1)"


# ---------------------------------------------------------------------------
# Postgres SQL string adaptation (applied to fully-rendered SQL before exec)
# ---------------------------------------------------------------------------

def postgres_round_to_numeric(sql: str) -> str:
    """Cast the first arg of every two-arg ``ROUND(expr, n)`` to ``::numeric``.

    Postgres has no ``round(double precision, integer)`` — only
    ``round(numeric, integer)``. Our deterministic builders and briefing metrics
    emit ``ROUND(<float expr>, n)`` over REAL columns, which raises
    "function round(double precision, integer) does not exist" on Postgres.

    Paren-aware (commas inside nested calls are ignored), idempotent (skips args
    already cast to ``::numeric``), recurses into nested ROUND and the remainder,
    and leaves single-arg ``ROUND(x)`` untouched (that form is valid on Postgres).
    Intended to run only on the Postgres execution path.
    """
    if not sql:
        return sql
    lower = sql.lower()
    idx = lower.find("round(")
    if idx == -1:
        return sql
    # Skip if "round" is part of a larger identifier (e.g. my_round()).
    if idx > 0 and (sql[idx - 1].isalnum() or sql[idx - 1] == "_"):
        return sql[: idx + 6] + postgres_round_to_numeric(sql[idx + 6:])

    depth = 1
    j = idx + 6
    commas: list[int] = []
    while j < len(sql) and depth > 0:
        ch = sql[j]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                break
        elif ch == "," and depth == 1:
            commas.append(j)
        j += 1
    if depth != 0:
        return sql  # unbalanced parens — bail rather than corrupt

    prefix = sql[: idx + 6]
    inner = sql[idx + 6: j]
    after = sql[j + 1:]
    if commas:
        cut = commas[-1] - (idx + 6)  # last top-level comma = precision separator
        first_arg = postgres_round_to_numeric(inner[:cut])
        precision = inner[cut:]  # includes leading comma
        if first_arg.rstrip().endswith("::numeric"):
            new_inner = first_arg + precision
        else:
            new_inner = f"({first_arg})::numeric{precision}"
    else:
        new_inner = postgres_round_to_numeric(inner)  # single-arg: recurse into body
    return prefix + new_inner + ")" + postgres_round_to_numeric(after)
