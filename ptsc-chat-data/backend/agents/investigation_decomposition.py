"""Single-hop driver decomposition for "why did this metric change?" investigations.

Given a metric's fact table and a current-vs-previous period, this module decomposes
the metric's change across the members of one or more candidate dimension columns and
ranks the top contributors by absolute change.

Design constraints (deliberate):
- **Pure logic + SQL-string building.** The only way this module touches data is the
  injected ``run_sql`` callback. It never imports a DB driver, opens a connection,
  reads a file, or calls an LLM.
- **Connector-agnostic / Postgres-safe by construction.** The emitted SQL uses only
  ANSI-portable constructs (CASE-based conditional aggregation, double-quoted
  identifiers, quoted ISO-date literals). No ``strftime``, no ``date_trunc``, no
  ``::`` casts — so the same string runs on both SQLite and Postgres.

The table / value / date / group identifiers are expected to come from a trusted
server-side catalog, NOT from end-user input. The period bounds are ISO date strings
the caller controls. Both are embedded as quoted literals.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

# Member label used when a dimension value is NULL.
UNKNOWN_MEMBER = "(không xác định)"

_ALLOWED_AGGREGATES = ("SUM", "AVG", "COUNT")


@dataclass(frozen=True)
class DriverContribution:
    """One ranked contributor to a metric's period-over-period change."""

    dimension: str
    member: str
    current_value: float
    previous_value: float
    contribution: float
    share_pct: float | None
    evidence_sql: str


def _quote_ident(identifier: str) -> str:
    """Double-quote a SQL identifier, escaping embedded double quotes.

    Identifiers come from a trusted catalog; the escape is defence-in-depth so a stray
    quote can never break out of the identifier context.
    """

    return '"' + identifier.replace('"', '""') + '"'


def _quote_literal(value: str) -> str:
    """Single-quote a string literal, escaping embedded single quotes."""

    return "'" + value.replace("'", "''") + "'"


def _normalize_aggregate(aggregate: str) -> str:
    agg = aggregate.strip().upper()
    if agg not in _ALLOWED_AGGREGATES:
        raise ValueError(
            f"Unsupported aggregate {aggregate!r}; expected one of {_ALLOWED_AGGREGATES}"
        )
    return agg


def _conditional_aggregate(
    *, aggregate: str, value_column: str, date_column: str, start: str, end: str
) -> str:
    """Build ``<AGG>(CASE WHEN <date> in [start, end) THEN <value> END)``.

    The half-open window matches the contract filter ``date >= start AND date < end``.
    """

    value_ref = _quote_ident(value_column)
    date_ref = _quote_ident(date_column)
    window = (
        f"{date_ref} >= {_quote_literal(start)} "
        f"AND {date_ref} < {_quote_literal(end)}"
    )
    return f"{aggregate}(CASE WHEN {window} THEN {value_ref} END)"


def _build_breakdown_sql(
    *,
    table: str,
    value_column: str,
    date_column: str,
    group_column: str,
    period_current: tuple[str, str],
    period_previous: tuple[str, str],
    aggregate: str,
) -> str:
    """One per-member breakdown query for a single dimension column."""

    cur = _conditional_aggregate(
        aggregate=aggregate,
        value_column=value_column,
        date_column=date_column,
        start=period_current[0],
        end=period_current[1],
    )
    prev = _conditional_aggregate(
        aggregate=aggregate,
        value_column=value_column,
        date_column=date_column,
        start=period_previous[0],
        end=period_previous[1],
    )
    group_ref = _quote_ident(group_column)
    table_ref = _quote_ident(table)
    return (
        f"SELECT {group_ref} AS member, {cur} AS cur, {prev} AS prev "
        f"FROM {table_ref} GROUP BY {group_ref}"
    )


def _build_total_sql(
    *,
    table: str,
    value_column: str,
    date_column: str,
    period_current: tuple[str, str],
    period_previous: tuple[str, str],
    aggregate: str,
) -> str:
    """Whole-table (no group-by) current/previous aggregate, for total_change."""

    cur = _conditional_aggregate(
        aggregate=aggregate,
        value_column=value_column,
        date_column=date_column,
        start=period_current[0],
        end=period_current[1],
    )
    prev = _conditional_aggregate(
        aggregate=aggregate,
        value_column=value_column,
        date_column=date_column,
        start=period_previous[0],
        end=period_previous[1],
    )
    table_ref = _quote_ident(table)
    return f"SELECT {cur} AS cur, {prev} AS prev FROM {table_ref}"


def _coerce_number(value: Any) -> float:
    """Coerce a SQL aggregate cell to float; NULL/None/empty -> 0.0."""

    if value is None:
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _member_label(value: Any) -> str:
    """Stringify a dimension member; NULL -> UNKNOWN_MEMBER."""

    if value is None:
        return UNKNOWN_MEMBER
    return str(value)


def rank_drivers(
    *,
    table: str,
    value_column: str,
    date_column: str,
    group_columns: tuple[str, ...],
    period_current: tuple[str, str],
    period_previous: tuple[str, str],
    run_sql: Callable[[str], list[dict[str, Any]]],
    aggregate: str = "SUM",
    max_drivers: int = 3,
    max_dimensions: int = 3,
) -> list[DriverContribution]:
    """Rank the top per-member contributors to a metric's change.

    For each of the first ``max_dimensions`` columns in ``group_columns``, runs one
    breakdown query yielding each member's current- and previous-period aggregate, and
    computes ``contribution = current - previous``. One extra whole-table query yields
    ``total_change`` for ``share_pct``. Across every evaluated dimension+member, the
    movers are ranked by absolute contribution descending and the top ``max_drivers``
    are returned.

    Members with ``current == 0 and previous == 0`` (no signal) are dropped. A NULL
    member value is labelled :data:`UNKNOWN_MEMBER`. ``share_pct`` is ``None`` when
    ``total_change == 0``.
    """

    agg = _normalize_aggregate(aggregate)

    # total_change drives share_pct; a single whole-table query.
    total_sql = _build_total_sql(
        table=table,
        value_column=value_column,
        date_column=date_column,
        period_current=period_current,
        period_previous=period_previous,
        aggregate=agg,
    )
    total_rows = run_sql(total_sql)
    total_row = total_rows[0] if total_rows else {}
    total_change = _coerce_number(total_row.get("cur")) - _coerce_number(
        total_row.get("prev")
    )

    contributions: list[DriverContribution] = []
    for group_column in group_columns[:max_dimensions]:
        breakdown_sql = _build_breakdown_sql(
            table=table,
            value_column=value_column,
            date_column=date_column,
            group_column=group_column,
            period_current=period_current,
            period_previous=period_previous,
            aggregate=agg,
        )
        for row in run_sql(breakdown_sql):
            current_value = _coerce_number(row.get("cur"))
            previous_value = _coerce_number(row.get("prev"))
            # No signal in either period -> not a driver.
            if current_value == 0 and previous_value == 0:
                continue
            contribution = current_value - previous_value
            if total_change == 0:
                share_pct: float | None = None
            else:
                share_pct = contribution / total_change * 100.0
            contributions.append(
                DriverContribution(
                    dimension=group_column,
                    member=_member_label(row.get("member")),
                    current_value=current_value,
                    previous_value=previous_value,
                    contribution=contribution,
                    share_pct=share_pct,
                    evidence_sql=breakdown_sql,
                )
            )

    contributions.sort(key=lambda c: abs(c.contribution), reverse=True)
    return contributions[:max_drivers]
