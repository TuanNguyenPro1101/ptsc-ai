from __future__ import annotations

import re
from typing import Any, Literal

from schemas import MetricUnit


MetricFamily = Literal["currency_vnd", "ratio", "percentage", "count", "identifier", "text"]


CURRENCY_COLUMNS = {
    "revenue",
    "cost",
    "profit",
    "project_value",
    "contract_value",
    "billed_value",
    "billing_gap",
    "total_contract_value",
    "total_billed",
    "procurement_value",
    "po_value",
    "earned_value",
    "planned_value_to_date",
    "currency_usd_exposure",
    "fx_impact_5pct",
    "revpar",
    "adr",
    "asp",
}

RATIO_COLUMNS = {
    "oee",  # 0–1 ratio; no token match (not "_rate"/"margin"/…) so it fell to "count" → rendered as a bare number instead of a %
    "otd_pct",  # percentage-family via the "_pct" suffix (0–100 points as of sql-v88); this RATIO_COLUMNS entry is now a redundant no-op, kept as a superset guard.
    "margin",
    "contract_progress",
    "project_progress",
    "actual_progress_avg",
    "planned_progress",
    "progress_gap",
    "billing_progress",
    "unpaid_pct",
    "revenue_share_pct",
    "asset_utilization_rate",
    "contract_payment_performance",
    "revenue_loss_probability",
    "spi",
    "percent_complete",
}

PERCENTAGE_COLUMNS = {
    "revenue_share_pct",
    "unpaid_pct",
    "percent_complete",
}

IDENTIFIER_COLUMN_TOKENS = ("_id", "_code")
IDENTIFIER_VALUE_PATTERN = re.compile(r"^(?:[A-Z]{2,}(?:[-_/][A-Z0-9]+)*\d{1,}|[A-Z]{2,}\s+\d{3,})$")


def _trim_trailing_zeroes(text: str) -> str:
    if "." not in text:
        return text
    return text.rstrip("0").rstrip(".")


def _format_raw_number(value: float, precision: int) -> str:
    if precision <= 0:
        return f"{int(round(value)):,}"
    return _trim_trailing_zeroes(f"{value:,.{precision}f}")


def _looks_like_identifier(column: str, value: Any) -> bool:
    normalized = str(column or "").strip().lower()
    if normalized.endswith(IDENTIFIER_COLUMN_TOKENS):
        return True
    if not isinstance(value, str):
        return False
    sample = value.strip()
    if not sample:
        return False
    return bool(IDENTIFIER_VALUE_PATTERN.fullmatch(sample))


def metric_family_for_column(column: str, sample: Any = None) -> MetricFamily:
    normalized = str(column or "").strip().lower()
    if _looks_like_identifier(normalized, sample):
        return "identifier"
    if normalized in PERCENTAGE_COLUMNS or normalized.endswith("_pct") or normalized.endswith("_percent"):
        return "percentage"
    if normalized in CURRENCY_COLUMNS or any(
        token in normalized
        for token in ("revenue", "cost", "profit", "value", "billed", "billing_gap",
                      "exposure", "amount", "cogs", "commission")
    ):
        return "currency_vnd"
    if normalized in RATIO_COLUMNS or any(
        token in normalized for token in ("margin", "progress", "rate", "ratio", "share", "spi")
    ):
        return "ratio"
    if isinstance(sample, str):
        return "text"
    return "count"


def _format_number(value: float, precision: int) -> str:
    if float(value).is_integer() and precision == 0:
        return f"{int(value):,}".replace(",", ".")
    formatted = f"{value:,.{precision}f}"
    return formatted.replace(",", "_").replace(".", ",").replace("_", ".")


def _currency_scale(abs_value: float) -> tuple[float, str, int]:
    if abs_value >= 1_000_000_000:
        return 1_000_000_000.0, "tỷ đồng", 2
    if abs_value >= 1_000_000:
        return 1_000_000.0, "triệu đồng", 2
    if abs_value >= 1_000:
        return 1_000.0, "nghìn đồng", 1
    return 1.0, "đồng", 0


def build_metric_unit(column: str, value: Any) -> MetricUnit:
    numeric: float | None
    if isinstance(value, bool):
        numeric = None
    elif isinstance(value, (int, float)):
        numeric = float(value)
    else:
        numeric = None

    family = metric_family_for_column(column, value)
    if numeric is None:
        text = str(value or "").strip()
        return MetricUnit(
            family=family,
            raw_value=None,
            raw_text=text or None,
            display_value=text,
            raw_display_value=text,
            unit="",
            scale=1.0,
            precision=0,
            already_scaled=family == "percentage",
        )

    if family == "currency_vnd":
        scale, unit, precision = _currency_scale(abs(numeric))
        return MetricUnit(
            family=family,
            raw_value=numeric,
            raw_text=None,
            display_value=f"{_format_number(numeric / scale, precision)} {unit}",
            raw_display_value=_format_raw_number(numeric, 2),
            unit=unit,
            scale=scale,
            precision=precision,
            already_scaled=False,
        )

    if family in {"ratio", "percentage"}:
        already_scaled = family == "percentage" or abs(numeric) > 1.5
        percent_value = numeric if already_scaled else numeric * 100
        raw_display = f"{_format_raw_number(percent_value, 2)}%"
        return MetricUnit(
            family=family,
            raw_value=numeric,
            raw_text=None,
            display_value=f"{_format_number(percent_value, 2)}%",
            raw_display_value=raw_display,
            unit="%",
            scale=1.0 if already_scaled else 0.01,
            precision=2,
            already_scaled=already_scaled,
        )

    precision = 0 if float(numeric).is_integer() else 2
    return MetricUnit(
        family=family,
        raw_value=numeric,
        raw_text=None,
        display_value=_format_number(numeric, precision),
        raw_display_value=_format_raw_number(numeric, precision),
        unit="",
        scale=1.0,
        precision=precision,
        already_scaled=False,
    )


def build_unit_metadata(rows: list[dict[str, Any]], columns: list[str]) -> dict[str, MetricUnit]:
    metadata: dict[str, MetricUnit] = {}
    for column in columns:
        sample = None
        for row in rows:
            value = row.get(column)
            if value is None or isinstance(value, bool):
                continue
            if isinstance(value, str) and not value.strip():
                continue
            if isinstance(value, (int, float, str)) and not isinstance(value, bool):
                sample = value
                break
        if sample is not None:
            metadata[column] = build_metric_unit(column, sample)
    return metadata


def format_percent_vi(value: float, precision: int = 1) -> str:
    """A share already expressed in percent, in Vietnamese decimal notation.

    Narrative text is read next to values formatted by `format_value_for_column`,
    which uses a comma. An f-string "%.1f" here printed "53.7%" beside "1.234"
    in the same sentence.
    """
    return f"{_format_number(float(value), precision)}%"


def format_value_for_column(column: str, value: Any) -> str:
    unit = build_metric_unit(column, value)
    if unit.raw_value is None:
        text = str(value or "").strip()
        return text or "N/A"
    return unit.display_value
