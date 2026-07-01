"""Single-hop driver decomposition for investigation artifacts.

Pure helper: builds ANSI-safe SQL and ranks the largest contributors to a
metric's period-over-period change through an injected SQL runner.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

UNKNOWN_MEMBER = "(không xác định)"
_ALLOWED_AGGREGATES = ("SUM", "AVG", "COUNT")


@dataclass(frozen=True)
class DriverContribution:
    dimension: str
    member: str
    current_value: float
    previous_value: float
    contribution: float
    share_pct: float | None
    evidence_sql: str


def _quote_ident(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _quote_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _normalize_aggregate(aggregate: str) -> str:
    agg = str(aggregate or "").strip().upper()
    if agg not in _ALLOWED_AGGREGATES:
        raise ValueError(f"Unsupported aggregate {aggregate!r}; expected one of {_ALLOWED_AGGREGATES}")
    return agg


def _conditional_aggregate(
    *,
    aggregate: str,
    value_column: str,
    date_column: str,
    start: str,
    end: str,
) -> str:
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
    current_expr = _conditional_aggregate(
        aggregate=aggregate,
        value_column=value_column,
        date_column=date_column,
        start=period_current[0],
        end=period_current[1],
    )
    previous_expr = _conditional_aggregate(
        aggregate=aggregate,
        value_column=value_column,
        date_column=date_column,
        start=period_previous[0],
        end=period_previous[1],
    )
    group_ref = _quote_ident(group_column)
    table_ref = _quote_ident(table)
    return (
        f"SELECT {group_ref} AS member, {current_expr} AS cur, {previous_expr} AS prev "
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
    current_expr = _conditional_aggregate(
        aggregate=aggregate,
        value_column=value_column,
        date_column=date_column,
        start=period_current[0],
        end=period_current[1],
    )
    previous_expr = _conditional_aggregate(
        aggregate=aggregate,
        value_column=value_column,
        date_column=date_column,
        start=period_previous[0],
        end=period_previous[1],
    )
    table_ref = _quote_ident(table)
    return f"SELECT {current_expr} AS cur, {previous_expr} AS prev FROM {table_ref}"


def _coerce_number(value: Any) -> float:
    if value is None:
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _member_label(value: Any) -> str:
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
    agg = _normalize_aggregate(aggregate)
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
    total_change = _coerce_number(total_row.get("cur")) - _coerce_number(total_row.get("prev"))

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
            if current_value == 0 and previous_value == 0:
                continue
            contribution = current_value - previous_value
            share_pct = None if total_change == 0 else contribution / total_change * 100.0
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

    contributions.sort(key=lambda item: abs(item.contribution), reverse=True)
    return contributions[:max_drivers]
