"""Self-verify loop — T2 (Phase 2).

After a SQL query executes, run cheap sanity checks on the result to catch
the "confidently answers an unanswerable question" failure mode surfaced in
the P1 holdout calibration (over-confident-abstain count: heavy 3, others 1).

Sanity checks (all optional, fail-open):
1. ``empty_on_should_have_data`` — query returned 0 rows on an intent that
   should always have data (non-clarification, non-generic, non-empty db).
2. ``null_or_zero_headline`` — the first numeric column of the first row is
   NULL or 0 when the question clearly expects a positive value.
3. ``kpi_out_of_range`` — a headline KPI value falls outside a loose plausible
   range (e.g. a margin of 3000% or revenue of -1).

On anomaly → ``anomaly_hint`` describes what was wrong.  The caller may then
re-ask the LLM once (capped at 1 retry) with the hint injected, and if the
retry still triggers the same anomaly the pipeline abstains with low confidence.

The module is **fail-open**: any exception in any check returns
``SelfVerifyResult(passed=True)`` so the original answer is used unchanged.

This module never mutates rows, columns, or any answer field.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

# Intents where 0 rows is a legitimate answer (no data for the period).
# Everything else with 0 rows on a data-expecting intent is an anomaly signal.
_ABSTAIN_SAFE_INTENTS = frozenset({"generic", "clarification", "capability_gap", ""})

# Plausible range guards: (min_inclusive, max_inclusive) for headline KPI names.
# These are intentionally loose — we only catch egregious outliers.
_KPI_PLAUSIBLE_RANGES: dict[str, tuple[float, float]] = {
    "margin":           (-2.0,   2.0),    # -200% to 200% (as ratio, not pct)
    "gross_margin_pct": (-200.0, 200.0),  # expressed as percentage points
    "oee":              (0.0,    1.0),    # ratio
    "otd_pct":          (0.0,    100.0),  # percentage points
    "defect_rate_pct":  (0.0,    100.0),
    "spi":              (-5.0,   5.0),
}


@dataclass
class SelfVerifyResult:
    passed: bool
    anomaly_hint: str = ""
    anomaly_types: list[str] = field(default_factory=list)


def _first_numeric_value(rows: list[dict], columns: list[str]) -> tuple[str, Any] | None:
    """Return (col_name, value) for the first numeric column in the first row."""
    if not rows or not columns:
        return None
    first_row = rows[0]
    for col in columns:
        val = first_row.get(col)
        if val is None:
            continue
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return col, val
    return None


def run_self_verify(
    rows: list[dict],
    columns: list[str],
    plan: Any,
    question: str,
) -> SelfVerifyResult:
    """Run cheap post-execute sanity checks.  Never raises; fail-open on any error.

    Args:
        rows:     Executed query result rows (may be empty).
        columns:  Column names from the query result.
        plan:     QueryPlan (or any object with .intent / .kpis / .strategy attrs).
        question: Original user question (for context-aware checks).

    Returns:
        SelfVerifyResult with ``passed=True`` if no anomaly detected.
    """
    try:
        return _run_checks(rows, columns, plan, question)
    except Exception as exc:
        logger.debug("self_verify: unexpected error (fail-open): %s", exc)
        return SelfVerifyResult(passed=True)


def _run_checks(
    rows: list[dict],
    columns: list[str],
    plan: Any,
    question: str,
) -> SelfVerifyResult:
    anomaly_types: list[str] = []
    hints: list[str] = []

    intent = str(getattr(plan, "intent", "") or "").strip().lower()
    strategy = str(getattr(plan, "strategy", "") or "").strip().lower()
    kpis = [str(k).lower() for k in (getattr(plan, "kpis", None) or [])]
    ranking_metric = str(getattr(plan, "ranking_metric", "") or "").lower()
    primary_kpi = ranking_metric or (kpis[0] if kpis else "")

    # ── Check 1: empty result on should-have-data intent ─────────────────────
    if len(rows) == 0 and intent not in _ABSTAIN_SAFE_INTENTS:
        # Only flag as anomaly when the strategy was LLM (deterministic builders
        # returning 0 rows is a legitimate "no data for this period" signal).
        if strategy == "llm":
            anomaly_types.append("empty_on_should_have_data")
            hints.append(
                f"Truy vấn trả về 0 dòng cho câu hỏi có intent '{intent}'. "
                "Có thể SQL lọc sai điều kiện (kỳ thời gian, bảng sai). "
                "Hãy kiểm tra lại điều kiện WHERE và tên bảng/cột."
            )

    # ── Check 2: NULL / zero headline KPI ────────────────────────────────────
    if rows and primary_kpi:
        numeric_pair = _first_numeric_value(rows, columns)
        if numeric_pair is not None:
            col_name, val = numeric_pair
            if val is None or val == 0:
                # Distinguish: some KPIs legitimately can be 0 (e.g. defect_qty
                # when perfect quality).  Only flag for revenue/profit/project_value.
                _zero_suspicious_kpis = frozenset({
                    "revenue", "profit", "project_value", "sales_revenue",
                    "procurement_value", "total_man_days",
                })
                if primary_kpi in _zero_suspicious_kpis:
                    anomaly_types.append("null_or_zero_headline")
                    hints.append(
                        f"Giá trị KPI '{primary_kpi}' (cột '{col_name}') là NULL hoặc 0, "
                        "điều này bất thường. Kiểm tra lại bảng nguồn và điều kiện JOIN."
                    )

    # ── Check 3: KPI out of plausible range ──────────────────────────────────
    if rows and primary_kpi in _KPI_PLAUSIBLE_RANGES:
        rng = _KPI_PLAUSIBLE_RANGES[primary_kpi]
        numeric_pair = _first_numeric_value(rows, columns)
        if numeric_pair is not None:
            _, val = numeric_pair
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                if not (rng[0] <= float(val) <= rng[1]):
                    anomaly_types.append("kpi_out_of_range")
                    hints.append(
                        f"Giá trị KPI '{primary_kpi}' = {val} nằm ngoài ngưỡng hợp lý "
                        f"[{rng[0]}, {rng[1]}]. Có thể phép tính sai (chia cho 0, sai đơn vị)."
                    )

    if not anomaly_types:
        return SelfVerifyResult(passed=True)

    combined_hint = " | ".join(hints)
    logger.warning(
        "self_verify: anomaly detected for intent=%s kpi=%s anomalies=%s",
        intent, primary_kpi, anomaly_types,
    )
    return SelfVerifyResult(passed=False, anomaly_hint=combined_hint, anomaly_types=anomaly_types)
