"""Deterministic, row-grounded stories for chart presentation."""
from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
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


def _reference(values: list[float], *, is_time_axis: bool) -> dict[str, Any] | None:
    if is_time_axis or len(values) < 4:
        return None
    average = sum(values) / len(values)
    return {"value": average, "label": f"Trung bình {_format_vi(average, 1)}"}


def build_story(
    rows: list[dict[str, Any]],
    *,
    x_key: str,
    y_key: str,
    dim_label: str,
    metric_label: str,
    is_ratio: bool = False,
    is_time_axis: bool = False,
) -> tuple[str | None, list[str], dict[str, Any] | None]:
    """Return ``(takeaway, highlight, reference)`` from chart rows only.

    The function deliberately has no access to request state or an LLM. Any
    malformed input is treated as insufficient evidence rather than a reason
    to invent a conclusion.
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
        reference = _reference(values, is_time_axis=is_time_axis)
        ranked = sorted(points, key=lambda item: (-item[1], item[0]))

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
            if total > 0 and len(ranked) >= 2:
                (first_label, first_value), (second_label, second_value) = ranked[:2]
                share = (first_value + second_value) / total
                if share >= 0.40:
                    return (
                        f"{first_label} và {second_label} chiếm {_format_vi(share * 100, 0)}% "
                        f"{metric_label} ({_format_value(first_value)}+{_format_value(second_value)}/{_format_value(total)}).",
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
