"""Derived PMO breakdown — one grouped query behind an answer that has none.

A scalar PMO answer ("56 hạng mục quá hạn chưa giải trình") carries a single row,
so there is nothing to chart and nothing for the analysis layer to comment on.
This module re-runs the SAME deterministic builder with the SAME filter tags,
grouped by a dimension, and returns those rows.

The result is only used when it reconciles with the answer's own total — a
breakdown that doesn't add up to the number on screen is dropped rather than
shown, so the chart can never contradict the sentence above it.
"""
from __future__ import annotations

import logging
from typing import Any

from schemas import QueryPlan

logger = logging.getLogger(__name__)

_DIM_LABELS = {
    "lead_department": "ban chủ trì",
    "task_group_name": "nhóm công việc",
    "task_type_name": "loại nhiệm vụ",
}
# High enough to cover every PMO dimension (27 departments is the widest), so the
# reconciliation below compares against the FULL breakdown, not a truncated top-N.
_MAX_GROUPS = 40


def _derived_plan(rationale: str, dim: str, shape: str) -> QueryPlan:
    tags = [
        part
        for part in str(rationale or "").split("|")
        if part.startswith("pmo_")
        and not part.startswith(("pmo_shape=", "pmo_dim=", "pmo_order=", "pmo_limit="))
    ]
    tags.extend([f"pmo_shape={shape}", f"pmo_dim={dim}"])
    return QueryPlan(strategy="deterministic", limit=_MAX_GROUPS, rationale="|".join(tags))


async def _run(rationale: str, dim: str, shape: str) -> tuple[list[dict[str, Any]], list[str]] | None:
    try:
        from config import settings
        from planner_sql_nonheavy import _pmo_task_tracking
        from request_context import get_current_org_id
        from sql_engine import _execute_sql_query
        from workspace_dataset import resolve_workspace_db_path

        sql = _pmo_task_tracking(_derived_plan(rationale, dim, shape), None, _MAX_GROUPS)
        if not sql:
            return None
        db_path = resolve_workspace_db_path(str(settings.DB_PATH), get_current_org_id())
        return await _execute_sql_query(db_path, sql)
    except Exception:
        logger.exception("pmo breakdown query failed; answer keeps its own shape")
        return None


async def fetch(
    *,
    rationale: str,
    total: int | float | None,
    dim: str = "lead_department",
) -> tuple[list[dict[str, Any]], str, str, str] | None:
    """Return (rows, dimension column, value column, dimension label) or None.

    ``total`` is the answer's own count; the breakdown is discarded unless its
    values sum to it (the grouped query re-applies the filters independently, so
    this is a real reconciliation, not a formality).
    """
    if dim not in _DIM_LABELS or total is None:
        return None
    result = await _run(rationale, dim, "count_by_dim")
    if not result:
        return None
    rows, columns = result

    value_col = next((col for col in columns if col.endswith("_count")), None)
    if not rows or not value_col or dim not in columns:
        return None
    values = [row.get(value_col) for row in rows]
    if any(not isinstance(value, (int, float)) or isinstance(value, bool) for value in values):
        return None
    if round(sum(values), 4) != round(float(total), 4):
        # Truncated at _MAX_GROUPS, or the answer applied a follow-up filter this
        # query doesn't see. Either way the two numbers would disagree on screen.
        logger.info("pmo_breakdown_discarded sum=%s total=%s", sum(values), total)
        return None
    return rows, dim, value_col, _DIM_LABELS[dim]


async def fetch_ratio(
    *,
    rationale: str,
    denominator: int | float | None,
    dim: str = "lead_department",
) -> tuple[list[dict[str, Any]], str, str, str, str] | None:
    """Same idea for a ratio answer: (rows, dim column, ratio column, denominator
    column, dimension label).

    A ratio has no total to add up, so the reconciliation is on the POPULATION —
    the per-group denominators must sum to the one the answer divided by. That is
    what proves the breakdown covers the same rows the percentage was taken over.
    """
    if dim not in _DIM_LABELS or denominator is None:
        return None
    result = await _run(rationale, dim, "ratio_by_dim")
    if not result:
        return None
    rows, columns = result

    ratio_col = next((col for col in columns if col.endswith("_ratio")), None)
    den_col = next(
        (col for col in ("so_hang_muc_count", "so_luong_count") if col in columns), None
    )
    if not rows or not ratio_col or not den_col or dim not in columns:
        return None
    dens = [row.get(den_col) for row in rows]
    if any(not isinstance(value, (int, float)) or isinstance(value, bool) for value in dens):
        return None
    if round(sum(dens), 4) != round(float(denominator), 4):
        logger.info("pmo_ratio_breakdown_discarded sum=%s denominator=%s", sum(dens), denominator)
        return None
    return rows, dim, ratio_col, den_col, _DIM_LABELS[dim]
