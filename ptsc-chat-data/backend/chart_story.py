"""Deterministic, row-grounded stories for chart presentation."""
from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from collections.abc import Sequence
from typing import Any


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _format_vi(value: float, decimals: int = 0) -> str:
    """Format a finite number with Vietnamese separators and half-up rounding."""
    try:
        quantum = Decimal("1") if decimals == 0 else Decimal(f"1.{'0' * decimals}")
        rounded = Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP)
        text = f"{rounded:,.{decimals}f}"
        return text.replace(",", "_").replace(".", ",").replace("_", ".")
    except (InvalidOperation, ValueError, TypeError):
        return ""


def _format_value(value: float) -> str:
    return _format_vi(value, 0 if value.is_integer() else 1)


def _ratio_percent(value: float) -> float:
    return value * 100 if abs(value) <= 1.5 else value


def _lower_first(text: str) -> str:
    """"Số hạng mục" is a column label; mid-sentence it is just a noun."""
    return text[:1].lower() + text[1:] if text else text


def _reference(values: list[float], *, is_time_axis: bool, is_ratio: bool = False) -> dict[str, Any] | None:
    if is_time_axis or len(values) < 4:
        return None
    # Every group on the same value (eight departments all at 100%) — an average
    # line through them tells the reader nothing and crowds the bars.
    if max(values) == min(values):
        return None
    average = sum(values) / len(values)
    # The line sits on the data's own scale, but its LABEL is read by a person:
    # a ratio axis reads as %, so "Trung bình 1,0" would be nonsense next to bars
    # the eye sees as 100%.
    label = (
        f"Trung bình {_format_vi(_ratio_percent(average), 0)}%"
        if is_ratio
        else f"Trung bình {_format_vi(average, 1)}"
    )
    return {"value": average, "label": label}


def build_story(
    rows: list[dict[str, Any]],
    *,
    x_key: str,
    y_key: str,
    dim_label: str,
    metric_label: str,
    is_ratio: bool = False,
    is_time_axis: bool = False,
    aggregate_labels: Sequence[str] = (),
    group_count: int | None = None,
) -> tuple[str | None, list[str], dict[str, Any] | None]:
    """Return ``(takeaway, highlight, reference)`` from chart rows only.

    The function deliberately has no access to request state or an LLM. Any
    malformed input is treated as insufficient evidence rather than a reason
    to invent a conclusion.

    ``aggregate_labels`` names rows that stand for many groups at once (the
    "19 ban chủ trì còn lại" bar). They still count towards the total — a share
    has to be taken over the whole population — but they can never be a leader,
    be highlighted, or move the average line: "19 ban còn lại dẫn đầu" is not a
    finding, it is an artefact of where the chart was cut.

    ``group_count`` is how many groups the chart COVERS, which is more than it
    draws once a tail was folded away. Concentration is judged against it: two
    of 19 departments holding 26% is news; two of four holding 26% is not.
    """
    del dim_label  # Reserved for future wording; rules currently name the metric only.
    try:
        points: list[tuple[str, float]] = []
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            raw_label = row.get(x_key)
            value = _number(row.get(y_key))
            if raw_label is None or value is None:
                continue
            label = str(raw_label).strip()
            if label:
                points.append((label, value))

        if len(points) < 2:
            return None, [], None

        values = [value for _label, value in points]
        aggregates = {str(label) for label in aggregate_labels}
        named = [(label, value) for label, value in points if label not in aggregates]
        # A truncated chart cannot state an average: the mean of the drawn bars is
        # the mean of the leaders, not of the population, and the label says
        # "Trung bình". Draw no line rather than a flattering one.
        reference = (
            None
            if aggregates
            else _reference(
                [value for _label, value in named], is_time_axis=is_time_axis, is_ratio=is_ratio
            )
        )
        ranked = sorted(named, key=lambda item: (-item[1], item[0]))
        if len(ranked) < 2:
            return None, [], reference

        # R1: time-series movement has priority over categorical stories.
        if is_time_axis and len(points) >= 3:
            first_label, first_value = points[0]
            last_label, last_value = points[-1]
            if first_value != 0:
                change = (last_value - first_value) / abs(first_value)
                if abs(change) >= 0.10 and last_value != first_value:
                    direction = "Tăng" if last_value > first_value else "Giảm"
                    connector = "lên" if last_value > first_value else "xuống"
                    return (
                        f"{direction} từ {_format_value(first_value)} {connector} "
                        f"{_format_value(last_value)} qua {len(points)} kỳ.",
                        [],
                        reference,
                    )

        # R2: ratios are compared on their native scale but displayed as %.
        if is_ratio:
            average = sum(values) / len(values)
            maximum_label, maximum = ranked[0]
            if average > 0 and maximum >= 1.5 * average:
                multiple = maximum / average
                return (
                    f"{maximum_label} cao nhất {_format_vi(_ratio_percent(maximum), 0)}%, "
                    f"gấp {_format_vi(multiple, 1)} lần trung bình {_format_vi(_ratio_percent(average), 0)}%.",
                    [maximum_label],
                    reference,
                )

        # R3: a concentrated count distribution names both leading groups.
        if not is_ratio:
            total = sum(values)
            groups = max(int(group_count or 0), len(points))
            if total > 0 and len(ranked) >= 2:
                (first_label, first_value), (second_label, second_value) = ranked[:2]
                share = (first_value + second_value) / total
                # Either two groups hold most of the work, or they hold at least
                # twice what an even split would give them. The second test is
                # what makes a wide distribution readable: across 19 departments,
                # an even pair is 21%, so a pair at 26% is a real concentration.
                even_pair_share = 2 / groups if groups else 1.0
                if share >= 0.40 or (groups >= 6 and share >= 2 * even_pair_share):
                    return (
                        f"{first_label} và {second_label} chiếm {_format_vi(share * 100, 0)}% "
                        f"{_lower_first(metric_label)} ({_format_value(first_value)}+{_format_value(second_value)} "
                        f"trong tổng {_format_value(total)}).",
                        [first_label, second_label],
                        reference,
                    )

        # R4: a single clear leader, after concentration was ruled out.
        if not is_ratio and len(ranked) >= 2:
            leader_label, leader_value = ranked[0]
            runner_label, runner_value = ranked[1]
            if runner_value > 0 and leader_value >= 1.5 * runner_value:
                return (
                    f"{leader_label} dẫn đầu với {_format_value(leader_value)}, "
                    f"gấp {_format_vi(leader_value / runner_value, 1)} lần {runner_label}.",
                    [leader_label],
                    reference,
                )

        # R5: no material story — the caller keeps its descriptive title.
        return None, [], reference
    except Exception:
        return None, [], None
