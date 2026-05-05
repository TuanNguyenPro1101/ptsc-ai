from __future__ import annotations

from typing import Any, Literal

from schemas import MetricUnit


MetricFamily = Literal["currency_vnd", "ratio", "count"]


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
}

RATIO_COLUMNS = {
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


def metric_family_for_column(column: str) -> MetricFamily:
    normalized = str(column or "").strip().lower()
    if normalized in CURRENCY_COLUMNS or any(
        token in normalized for token in ("revenue", "cost", "profit", "value", "billed", "billing_gap", "exposure")
    ):
        return "currency_vnd"
    if normalized in RATIO_COLUMNS or any(
        token in normalized for token in ("margin", "progress", "rate", "ratio", "share", "pct", "percent", "spi")
    ):
        return "ratio"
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

    family = metric_family_for_column(column)
    if numeric is None:
        return MetricUnit(family=family, raw_value=None, display_value=str(value or ""), unit="", scale=1.0)

    if family == "currency_vnd":
        scale, unit, precision = _currency_scale(abs(numeric))
        return MetricUnit(
            family=family,
            raw_value=numeric,
            display_value=f"{_format_number(numeric / scale, precision)} {unit}",
            unit=unit,
            scale=scale,
            precision=precision,
        )

    if family == "ratio":
        percent_value = numeric if abs(numeric) > 1.5 else numeric * 100
        return MetricUnit(
            family=family,
            raw_value=numeric,
            display_value=f"{_format_number(percent_value, 2)}%",
            unit="%",
            scale=0.01 if abs(numeric) <= 1.5 else 1.0,
            precision=2,
        )

    precision = 0 if float(numeric).is_integer() else 2
    return MetricUnit(
        family=family,
        raw_value=numeric,
        display_value=_format_number(numeric, precision),
        unit="",
        scale=1.0,
        precision=precision,
    )


def build_unit_metadata(rows: list[dict[str, Any]], columns: list[str]) -> dict[str, MetricUnit]:
    metadata: dict[str, MetricUnit] = {}
    for column in columns:
        sample = None
        for row in rows:
            value = row.get(column)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                sample = value
                break
        if sample is not None:
            metadata[column] = build_metric_unit(column, sample)
    return metadata


def format_value_for_column(column: str, value: Any) -> str:
    unit = build_metric_unit(column, value)
    if unit.raw_value is None:
        text = str(value or "").strip()
        return text or "N/A"
    return unit.display_value
