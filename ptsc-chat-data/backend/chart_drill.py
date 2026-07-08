"""Chart drill-down query engine — C2 (Phase 2).

Turns a chart click (bar/segment) or brush/zoom selection into a new
guarded pipeline query at a finer grain with full lineage.

Design principles (from the brief):
- Every drill goes through the **normal query pipeline** (same allowlist,
  column validator, AST guard, LIMIT clamp).  Client-side row slicing is
  explicitly forbidden.
- Lineage is recorded: drill result is a child of the parent query result,
  with the parent_query_id, drill dimension, and drill value stored in an
  artifact via artifact_store.
- The drill question is synthesised from the parent question + clicked context
  so the intent is concrete and traceable.
- Flag `CHART_DRILL_ENABLED` (default False) gates the feature. Ships flag-off.

The module is kept thin: it just synthesises the drill question and delegates
to `sql_engine.run_pipeline`.  Insight generation reuses the existing pipeline.
"""

from __future__ import annotations

import contextlib
import logging
import re
import time
import uuid
from typing import Any

from config import settings
from request_context import RequestContext, request_context_scope

logger = logging.getLogger(__name__)

# Dimension → Vietnamese phrasing helpers for drill question synthesis
_DIM_VN: dict[str, str] = {
    "business_unit":  "đơn vị kinh doanh",
    "month":          "tháng",
    "quarter":        "quý",
    "year":           "năm",
    "customer":       "khách hàng",
    "project":        "dự án",
    "contract":       "hợp đồng",
    "product":        "sản phẩm",
    "sku":            "SKU",
    "channel":        "kênh bán hàng",
    "machine":        "máy móc",
    "asset":          "thiết bị",
    "line":           "dây chuyền",
    "region":         "vùng",
    "category":       "danh mục",
}


def _dim_label(dimension: str) -> str:
    """Return a Vietnamese label for a dimension name (fallback: raw name).

    Column dimensions arrive as ``customer_name`` / ``product_name`` /
    ``asset_id`` etc.; strip the ``_name``/``_id`` suffix and re-look-up so the
    drill modal shows "khách hàng"/"sản phẩm" instead of the raw field name."""
    key = str(dimension or "").lower().strip()
    if key in _DIM_VN:
        return _DIM_VN[key]
    base = re.sub(r"_(name|id)$", "", key)
    if base in _DIM_VN:
        return _DIM_VN[base]
    return dimension


def _synthesise_drill_question(
    parent_question: str,
    dimension: str,
    value: str | None,
    date_from: str | None,
    date_to: str | None,
    target_grain: str | None,
    parent_metric: str | None = None,
    parent_metric_label: str | None = None,
) -> str:
    """Build a concrete Vietnamese drill question from the drill context.

    Examples:
      parent: "Top 5 dự án theo doanh thu" + dimension=business_unit + value=Offshore
      → "Phân tích chi tiết doanh thu cho đơn vị kinh doanh 'Offshore'"

      parent question + date_from/date_to (brush) + parent_metric=oee
      → "Xu hướng OEE (hiệu suất thiết bị) theo ngày từ 2024-01 đến 2024-03"
    """
    dim_label = _dim_label(dimension)

    if date_from and date_to:
        grain_label = _dim_label(target_grain or "tháng")
        # When the parent chart metric is known, lead with it so the planner
        # gets an unambiguous signal (e.g. oee brush → "Xu hướng OEE theo ngày
        # từ …" rather than the generic "Phân tích chi tiết" prefix which can
        # mis-route to a revenue builder on the mechanical template).
        if parent_metric_label:
            return (
                f"Xu hướng {parent_metric_label} theo {grain_label} "
                f"từ {date_from} đến {date_to}: {parent_question}"
            )
        return (
            f"Phân tích chi tiết theo {grain_label} từ {date_from} đến {date_to}: "
            f"{parent_question}"
        )

    if value:
        # Point-drill: drill into a specific dimension value
        if target_grain:
            grain_label = _dim_label(target_grain)
            return (
                f"Phân tích chi tiết theo {grain_label} cho {dim_label} '{value}': "
                f"{parent_question}"
            )
        return (
            f"Phân tích chi tiết cho {dim_label} '{value}': "
            f"{parent_question}"
        )

    # Fallback: just add detail level
    return f"Phân tích chi tiết theo {dim_label}: {parent_question}"


def _generate_query_id() -> str:
    return f"drill_{uuid.uuid4().hex[:12]}"


async def execute_drill(
    *,
    parent_query_id: str,
    parent_question: str,
    parent_dataset_version: str | None = None,
    dimension: str,
    value: str | None,
    date_from: str | None,
    date_to: str | None,
    target_grain: str | None,
    db_path: str,
    access_context: dict[str, Any] | None,
    session_id: str,
    parent_metric: str | None = None,
    parent_metric_label: str | None = None,
) -> dict[str, Any]:
    """Run a drill-down query and record its lineage.

    Returns a dict compatible with ChartDrillResponse.  Never raises
    (caller wraps in try/except); on internal errors returns an error dict.
    """
    if not settings.CHART_DRILL_ENABLED:
        return {
            "error": "CHART_DRILL_ENABLED is off",
            "drill_question": "",
            "sql": "",
            "columns": [],
            "column_labels": {},
            "rows": [],
            "charts": [],
            "insight": None,
            "latency_ms": 0,
            "lineage": {
                "parent_query_id": parent_query_id,
                "drill_dimension": dimension,
                "drill_value": value,
                "date_from": date_from,
                "date_to": date_to,
                "target_grain": target_grain,
                "artifact_id": None,
            },
            "abstained": False,
            "abstain_message": None,
            "self_verify_passed": None,
            "ast_enforced": False,
            "cached": False,
            "query_id": _generate_query_id(),
        }

    t_start = time.monotonic()

    from sql_engine import resolve_dataset_cache_state

    current_dataset_meta, dataset_cache_safe = resolve_dataset_cache_state(access_context)
    current_dataset_version = str(current_dataset_meta.get("dataset_version") or "").strip() if dataset_cache_safe else ""
    parent_version = str(parent_dataset_version or "").strip()
    if parent_version and current_dataset_version and parent_version != current_dataset_version:
        return {
            "drill_question": "",
            "sql": "",
            "columns": [],
            "column_labels": {},
            "rows": [],
            "charts": [],
            "insight": None,
            "latency_ms": int((time.monotonic() - t_start) * 1000),
            "lineage": {
                "parent_query_id": parent_query_id,
                "drill_dimension": dimension,
                "drill_value": value,
                "date_from": date_from,
                "date_to": date_to,
                "target_grain": target_grain,
                "artifact_id": None,
            },
            "abstained": True,
            "abstain_message": "Biểu đồ này thuộc phiên dữ liệu cũ. Vui lòng chạy lại truy vấn trên dữ liệu mới nhất trước khi drill.",
            "self_verify_passed": None,
            "ast_enforced": False,
            "cached": False,
            "query_id": _generate_query_id(),
        }

    drill_question = _synthesise_drill_question(
        parent_question=parent_question,
        dimension=dimension,
        value=value,
        date_from=date_from,
        date_to=date_to,
        target_grain=target_grain,
        parent_metric=parent_metric,
        parent_metric_label=parent_metric_label,
    )

    # Build a conversation context that scopes the drill to the clicked value
    conversation_context: dict[str, Any] | None = None
    if value and dimension:
        conversation_context = {
            "previous_question": parent_question,
            "focus_dimension": dimension,
            "focus_values": [value],
            "enforce_scope": True,
            "drill": True,
        }
    elif date_from and date_to:
        conversation_context = {
            "previous_question": parent_question,
            "date_from": date_from,
            "date_to": date_to,
            "enforce_scope": False,  # date range is injected via question, not filter
            "drill": True,
        }

    # Resolve the drill's own org context explicitly. On prod the ambient
    # request_context can be stale/empty by the time the drill's pipeline runs,
    # which makes get_current_org_template() fall back to "heavy_industry" and
    # return heavy customer-detail columns (project_count/contract_count/...) on
    # a non-heavy tenant. Re-asserting the org from the drill's own resolved
    # access_context closes that gap (idempotent: a no-op if already in scope).
    ctx_ac = access_context or {}
    drill_org_id = str(ctx_ac.get("org_id") or "").strip()

    # Delegate to the main pipeline — same guards, allowlist, AST validation
    try:
        from metric_registry import get_current_org_template
        from sql_engine import _warn_if_heavy_leak, run_pipeline

        # Only pin the scope when we actually resolved an org; otherwise run as
        # before (don't force "default" over a legitimately-broader context).
        org_scope = (
            request_context_scope(
                RequestContext(
                    org_id=drill_org_id,
                    user_id=str(ctx_ac.get("user_id") or "anonymous"),
                    role=str(ctx_ac.get("role") or ""),
                    department=str(ctx_ac.get("department") or ""),
                )
            )
            if drill_org_id
            else contextlib.nullcontext()
        )
        with org_scope:
            logger.info(
                "chart_drill: running drill org_id=%s template=%s dimension=%s has_value=%s",
                drill_org_id or "<ambient>",
                get_current_org_template(),
                dimension,
                bool(value),
            )
            pipeline_result = await run_pipeline(
                question=drill_question,
                db_path=db_path,
                conversation_context=conversation_context,
                access_context=access_context,
            )
            _warn_if_heavy_leak(str(pipeline_result.get("sql") or ""))
            logger.info(
                "chart_drill: drill result org_id=%s template=%s columns=%s",
                drill_org_id or "<ambient>",
                get_current_org_template(),
                list(pipeline_result.get("columns") or []),
            )
    except Exception as pipeline_err:
        logger.warning("chart_drill: pipeline error for '%s': %s", drill_question, pipeline_err)
        return {
            "error": str(pipeline_err),
            "drill_question": drill_question,
            "sql": "",
            "columns": [],
            "column_labels": {},
            "rows": [],
            "charts": [],
            "insight": None,
            "latency_ms": int((time.monotonic() - t_start) * 1000),
            "lineage": {
                "parent_query_id": parent_query_id,
                "drill_dimension": dimension,
                "drill_value": value,
                "date_from": date_from,
                "date_to": date_to,
                "target_grain": target_grain,
                "artifact_id": None,
            },
            "abstained": False,
            "abstain_message": None,
            "self_verify_passed": None,
            "ast_enforced": False,
            "cached": False,
            "query_id": _generate_query_id(),
        }

    latency_ms = int((time.monotonic() - t_start) * 1000)
    query_id = _generate_query_id()

    # Record lineage via artifact_store (fail-open)
    artifact_id: str | None = None
    try:
        from artifact_store import create_artifact
        artifact = create_artifact(
            type="investigation",
            title=f"Drill: {dimension}={value or date_from}",
            summary=drill_question[:200],
            content_json={
                "drill_question": drill_question,
                "parent_question": parent_question,
                "dimension": dimension,
                "value": value,
                "date_from": date_from,
                "date_to": date_to,
                "target_grain": target_grain,
                "sql": pipeline_result.get("sql") or "",
                "row_count": len(pipeline_result.get("rows") or []),
            },
            lineage={
                "query_id": parent_query_id,
                "semantic_version": "drill-v1",
                "dataset_version": "",
                "cache_key": "",
                "prompt_version": "drill-synthesis-v1",
            },
            tenant_id=str((access_context or {}).get("org_id") or "default"),
        )
        artifact_id = artifact.id
    except Exception as art_err:
        logger.debug("chart_drill: artifact lineage record failed (fail-open): %s", art_err)

    lineage = {
        "parent_query_id": parent_query_id,
        "drill_dimension": dimension,
        "drill_value": value,
        "date_from": date_from,
        "date_to": date_to,
        "target_grain": target_grain,
        "artifact_id": artifact_id,
    }

    return {
        "query_id": query_id,
        "drill_question": drill_question,
        "sql": pipeline_result.get("sql") or "",
        "columns": pipeline_result.get("columns") or [],
        "column_labels": pipeline_result.get("column_labels") or {},
        "rows": pipeline_result.get("rows") or [],
        "charts": [],   # chart generation happens in the calling router via insight
        "insight": None,  # insight is generated by the calling router
        "latency_ms": latency_ms,
        "lineage": lineage,
        "abstained": bool(pipeline_result.get("abstained", False)),
        "abstain_message": pipeline_result.get("abstain_message"),
        "self_verify_passed": pipeline_result.get("self_verify_passed"),
        "ast_enforced": bool(pipeline_result.get("ast_enforced", False)),
        "cached": bool(pipeline_result.get("cached", False)),
        "_pipeline_result": pipeline_result,  # kept for router to build insight/charts
    }
