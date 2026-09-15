"""Query pipeline orchestration: deterministic insight fallback, hybrid SQL+RAG,
RAG-only document lookup, postprocess merge.

Used by query.py. Re-exported from `main.py` for backward-compat
(`main._run_pipeline_with_access`).
"""

from __future__ import annotations

import asyncio
import inspect
import hashlib
import json
import logging
import re
import time
import unicodedata
from typing import Any

from config import settings
from confidence import compute_confidence
from document_store import search_documents
from fusion import fuse_responses, run_hybrid_pipelines
import insight as insight_module
import sql_engine
from insight import (
    DEFAULT_CHART_COLORS,
    _apply_drillable,
    _fallback_chart_configs,
    build_deterministic_insight_payload,
)
from number_gate import MIN_GATED_DIGITS, find_fabricated_digit_run
from observability import finalize_trace, record_stage_latency
from rag_reranker import rerank as rag_rerank
from rag_scope import resolve_rag_scope
from request_intent import RequestIntentDecision
from routers._audit import _append_audit_log, _append_query_log
from semantic import field_labels
from units import build_unit_metadata, metric_family_for_column
from workspace_dataset import resolve_workspace_db_path, trial_demo_db_path

from schemas import (
    ActionItem,
    ChartConfig,
    EvidencePackage,
    InsightResponse,
    ObservabilitySummary,
    QueryRequest,
    QueryResponse,
    RagSearchHit,
)

logger = logging.getLogger(__name__)

_RAG_IDENTIFIER_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{3,}")
_RAG_OVERLAP_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{2,}")
_RAG_OVERLAP_STOPWORDS = {
    "bao",
    "gia",
    "bao_gia",
    "quy",
    "dinh",
    "bao_nhieu",
    "cua",
    "the",
    "nao",
    "con",
    "thi",
    "sao",
    "va",
    "voi",
    "cho",
    "theo",
    "doi",
    "chieu",
}


_PMO_DATE_PATTERN = re.compile(r"(?:19|20)\d{2}-\d{2}-\d{2}")
_PMO_SNAPSHOT_CACHE: dict[str, str] = {}


def _pmo_snapshot_from_rows(rows: list[dict[str, Any]], summary: str = "") -> str:
    """Read the already-returned PMO snapshot marker without another query."""
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        for key in ("snapshot_date", "ngay_cap_nhat", "updated_at"):
            match = _PMO_DATE_PATTERN.search(str(row.get(key) or ""))
            if match:
                return match.group(0)
    match = _PMO_DATE_PATTERN.search(str(summary or ""))
    return match.group(0) if match else ""


async def _pmo_snapshot_marker(rows: list[dict[str, Any]], summary: str = "") -> str:
    """dd/mm/yyyy of the PMO snapshot, or "" when it cannot be established.

    A count answer carries no date column, so the marker falls back to one
    MAX(updated_at) per org per process — the snapshot only moves when the
    dataset is reloaded. An unknown date is printed as no date at all: a source
    line that says "kỳ dữ liệu hiện tại" tells the reader nothing they can check.
    """
    iso = _pmo_snapshot_from_rows(rows, summary)
    if not iso:
        from request_context import get_current_org_id

        org = str(get_current_org_id() or "")
        if org not in _PMO_SNAPSHOT_CACHE:
            try:
                from config import settings
                from sql_engine import _execute_sql_query
                from workspace_dataset import resolve_workspace_db_path

                db_path = resolve_workspace_db_path(str(settings.DB_PATH), get_current_org_id())
                result, _columns = await _execute_sql_query(
                    db_path, "SELECT MAX(updated_at) AS snapshot FROM fact_dtl_obt_task"
                )
                found = _PMO_DATE_PATTERN.search(str((result or [{}])[0].get("snapshot") or ""))
                _PMO_SNAPSHOT_CACHE[org] = found.group(0) if found else ""
            except Exception as exc:  # fail-open: a chart without a date still stands
                logger.info("pmo snapshot lookup failed (%s); the chart cites no date", exc)
                _PMO_SNAPSHOT_CACHE[org] = ""
        iso = _PMO_SNAPSHOT_CACHE[org]
    if not iso:
        return ""
    year, month, day = iso.split("-")
    return f"{day}/{month}/{year}"


def _pmo_source_note(snapshot: str, total_text: str) -> str:
    period = f"số liệu đến {snapshot} · " if snapshot else ""
    return f"Nguồn: fact_dtl_obt_task · {period}n = {total_text}"


async def _maybe_empty_table_insight(
    tables_used: list[str],
    db_path: str,
    access_context: dict[str, Any],
    org: dict[str, Any] | None,
) -> InsightResponse | None:
    """D.1 nhánh 2: if SQL returned 0 rows and referenced tables are empty or have
    required columns that are all-NULL, return a 'cần bổ sung dữ liệu' insight.

    Column-level check (Lưu ý #2): a table with rows but all-NULL required columns
    is treated as 'chưa đủ dữ liệu' — we refuse to return numbers rather than silently
    returning wrong/zero values.
    """
    if not tables_used:
        return None
    role = str((access_context or {}).get("role") or "").strip().lower()
    if role == "trial":
        return None

    connector = str(settings.DATA_CONNECTOR or "sqlite").strip().lower()
    org_id = str((access_context or {}).get("org_id") or "").strip()
    industry = str((org or {}).get("industry") or "").strip()

    # Tables that are completely empty (no rows)
    empty_tables: list[str] = []
    # Tables that have rows but required columns are all NULL
    null_col_tables: list[tuple[str, str]] = []  # (table_name, column_name)

    try:
        if connector == "postgres":
            from postgres_pool import acquire
            if not org_id or not str(settings.DATABASE_URL or "").strip():
                return None
            with acquire(settings.DATABASE_URL, org_id=org_id, include_public=False) as conn:
                for tbl in tables_used:
                    try:
                        # Savepoint per probe: tables_used can contain CTE/non-physical
                        # names (extract_tables captures any FROM/JOIN token). On Postgres a
                        # failed probe aborts the whole transaction, which would silently
                        # disable the guardrail for every later table. A savepoint isolates it.
                        with conn.transaction():
                            row = conn.execute(f"SELECT 1 FROM {tbl} LIMIT 1").fetchone()
                        if row is None:
                            empty_tables.append(tbl)
                        else:
                            # Column-level check: any required column all-NULL?
                            null_col = _check_null_required_columns_pg(conn, tbl, industry)
                            if null_col:
                                null_col_tables.append((tbl, null_col))
                    except Exception:
                        pass
        else:
            import aiosqlite
            async with aiosqlite.connect(db_path, uri=db_path.startswith("file:")) as db:
                for tbl in tables_used:
                    try:
                        async with db.execute(f"SELECT 1 FROM {tbl} LIMIT 1") as cursor:
                            row = await cursor.fetchone()
                            if row is None:
                                empty_tables.append(tbl)
                            else:
                                null_col = await _check_null_required_columns_sqlite(db, tbl, industry)
                                if null_col:
                                    null_col_tables.append((tbl, null_col))
                    except Exception:
                        pass
    except Exception:
        return None

    if not empty_tables and not null_col_tables:
        return None

    from sql_engine import _table_label_vi
    parts: list[str] = []
    if empty_tables:
        label = _table_label_vi(industry, empty_tables[0])
        parts.append(f"sheet '{label}' chưa có dữ liệu")
    if null_col_tables:
        tbl_name, col_name = null_col_tables[0]
        tbl_label = _table_label_vi(industry, tbl_name)
        col_label = _column_label_vi(industry, tbl_name, col_name)
        parts.append(f"cột '{col_label}' trong sheet '{tbl_label}' chưa có giá trị hợp lệ")

    problem = " và ".join(parts)
    summary = (
        f"Câu hỏi này cần {problem}. "
        "Vui lòng import thêm dữ liệu trong Setup để ORCA trả lời chính xác."
    )
    return InsightResponse(
        summary=summary,
        trends=[],
        anomalies=[],
        causes=[],
        actions=[],
        confidence=0.0,
        data_sources=[],
    )



CHART_VALUE_KEY = "so_hang_muc_count"


def _pmo_breakdown_total(breakdown: tuple[list[dict[str, Any]], str, str, str]) -> float | None:
    """The population a derived count chart covers — its own rows, which
    pmo_breakdown only returns after reconciling them against the answer."""
    rows, _dim_col, value_col, _label = breakdown
    values = [
        value
        for row in rows
        if isinstance(value := row.get(value_col), (int, float)) and not isinstance(value, bool)
    ]
    return sum(values) if values else None




def _pmo_volume_label(ratio_col: str) -> str:
    """"tỷ lệ nhiệm vụ quá hạn" → "số nhiệm vụ quá hạn".

    The ratio query aliases its numerator `so_thoa_dieu_kien_count`, whose label
    ("số nhiệm vụ thỏa điều kiện") says nothing about WHICH condition. The rate's
    own label does, so the volume chart borrows it.
    """
    label = (field_labels([ratio_col]).get(ratio_col) or "").strip()
    rest = label[len("tỷ lệ "):].strip() if label.startswith("tỷ lệ ") else ""
    if not rest:
        return "Số nhiệm vụ"
    return rest if rest.startswith("số ") else ("số " if rest.startswith("nhiệm vụ") else "số nhiệm vụ ") + rest


def _pmo_volume_rows(
    ratio_rows: list[dict[str, Any]],
    *,
    dim_col: str,
    dim_label: str,
    numerator: Any,
) -> tuple[list[dict[str, Any]], int] | None:
    """The per-group counts the ratio breakdown was computed from.

    Kept only when they add up to the numerator the answer states, so the volume
    card and the percentage card are two views of one query, never two answers.
    """
    from pmo_analysis import CHART_DIM_KEY, CHART_VALUE_KEY, chart_rows_with_others

    if not isinstance(numerator, (int, float)) or isinstance(numerator, bool):
        return None
    counts = [
        row
        for row in ratio_rows
        if isinstance(value := row.get("so_thoa_dieu_kien_count"), (int, float))
        and not isinstance(value, bool)
    ]
    if len(counts) < 2:
        return None
    if round(sum(row["so_thoa_dieu_kien_count"] for row in counts), 4) != round(float(numerator), 4):
        return None
    rows = chart_rows_with_others(
        counts,
        value_key="so_thoa_dieu_kien_count",
        dim_key=dim_col,
        dim_label=dim_label,
    )
    rows = [row for row in rows if row["so_thoa_dieu_kien_count"]]
    if len(rows) < 2:
        return None
    groups = len({str(row.get(dim_col)) for row in counts if row["so_thoa_dieu_kien_count"]})
    return (
        [
            {CHART_DIM_KEY: str(row[dim_col]), CHART_VALUE_KEY: row["so_thoa_dieu_kien_count"]}
            for row in rows
        ],
        groups,
    )


def _pmo_derived_chart(
    chart_rows: list[dict[str, Any]],
    *,
    dim_label: str,
    total_groups: int,
    value_key: str,
    value_label: str = "",
    is_ratio: bool = False,
    small_sample_groups: int = 0,
    answer_total: Any = None,
    snapshot: str = "",
) -> ChartConfig | None:
    """One derived PMO chart: deterministic story, honest description, source note."""
    from chart_story import build_story
    from pmo_analysis import CHART_DIM_KEY, is_aggregate_label

    if len(chart_rows) < 2:
        return None
    if not value_label:
        value_label = field_labels([value_key]).get(value_key) or ("Tỷ lệ" if is_ratio else "Số lượng")
    aggregate_labels = [
        str(row.get(CHART_DIM_KEY))
        for row in chart_rows
        if is_aggregate_label(row.get(CHART_DIM_KEY))
    ]
    takeaway, highlight, reference = build_story(
        chart_rows,
        x_key=CHART_DIM_KEY,
        y_key=value_key,
        dim_label=dim_label,
        metric_label=value_label,
        is_ratio=is_ratio,
        is_time_axis=False,
        aggregate_labels=aggregate_labels,
        group_count=total_groups,
    )
    source_note = None
    if isinstance(answer_total, (int, float)) and not isinstance(answer_total, bool):
        total_text = str(int(answer_total)) if float(answer_total).is_integer() else str(answer_total)
        source_note = _pmo_source_note(snapshot, total_text)
    ranked = "tỷ lệ cao nhất" if is_ratio else "nhiều nhất"
    shown = (
        (
            f"{len(chart_rows) - 1} nhóm dẫn đầu + phần còn lại trong {total_groups}"
            if aggregate_labels and not is_ratio
            else f"{len(chart_rows)} nhóm {ranked} trong {total_groups}"
        )
        if total_groups > len(chart_rows)
        else f"{len(chart_rows)} nhóm"
    )
    return ChartConfig(
        type="bar",
        x_key=CHART_DIM_KEY,
        y_keys=[value_key],
        title=(
            "Các chỉ số chính"
            if dim_label == "chỉ số"
            else ("Tỷ lệ theo " if is_ratio else "Phân bổ theo ") + dim_label
        ),
        description=(
            "Các chỉ số tổng hợp của phạm vi đã chọn."
            if dim_label == "chỉ số"
            else f"Cùng phạm vi với câu trả lời, tách theo {dim_label} ({shown})."
            + (
                # A 100% built on two tasks is not a rate. Say so next to the bars
                # rather than letting the reader assume every bar carries the same
                # weight.
                f" Trong đó {small_sample_groups} nhóm có dưới 5 nhiệm vụ"
                " nên tỷ lệ chỉ mang tính tham khảo."
                if small_sample_groups
                else ""
            )
        ),
        colors=DEFAULT_CHART_COLORS,
        data=chart_rows,
        labels={
            CHART_DIM_KEY: dim_label[:1].upper() + dim_label[1:],
            value_key: value_label[:1].upper() + value_label[1:],
        },
        takeaway=takeaway,
        highlight=highlight,
        reference=reference,
        source_note=source_note,
    )


def _required_columns_for_table(industry: str, table_name: str) -> list[str]:
    """Return list of required column names for the table from ImportColumnSpec."""
    try:
        from import_specs import build_import_table_specs
        specs = build_import_table_specs(industry)
        for spec in specs:
            if spec.table_name == table_name:
                return [c.column_name for c in spec.columns if c.required]
    except Exception:
        pass
    return []


def _check_null_required_columns_pg(conn: Any, table_name: str, industry: str) -> str | None:
    """Return the first required column name that is all-NULL, or None if all OK."""
    for col in _required_columns_for_table(industry, table_name):
        try:
            # Savepoint per probe so a missing column/table doesn't abort the outer
            # transaction and poison subsequent probes (Postgres-only failure mode).
            with conn.transaction():
                row = conn.execute(
                    f"SELECT 1 FROM {table_name} WHERE {col} IS NOT NULL LIMIT 1"
                ).fetchone()
            if row is None:
                return col
        except Exception:
            pass
    return None


async def _check_null_required_columns_sqlite(db: Any, table_name: str, industry: str) -> str | None:
    """Async version for SQLite."""
    for col in _required_columns_for_table(industry, table_name):
        try:
            async with db.execute(
                f"SELECT 1 FROM {table_name} WHERE {col} IS NOT NULL LIMIT 1"
            ) as cursor:
                row = await cursor.fetchone()
                if row is None:
                    return col
        except Exception:
            pass
    return None


def _column_label_vi(industry: str, table_name: str, column_name: str) -> str:
    """Return a human-readable Vietnamese label for a column, or the column name."""
    try:
        from import_specs import build_import_table_specs
        specs = build_import_table_specs(industry)
        for spec in specs:
            if spec.table_name == table_name:
                for col in spec.columns:
                    if col.column_name == column_name:
                        return col.label_vi or column_name
    except Exception:
        pass
    return column_name.replace("_", " ")


def _cache_key_version() -> str:
    """Return the current CACHE_KEY_VERSION without creating a circular import."""
    try:
        from cache import CACHE_KEY_VERSION
        return CACHE_KEY_VERSION
    except Exception:
        return ""


_ENTITY_TYPE_VI: dict[str, str] = {
    "project": "nhóm dự án",
    "contract": "nhóm hợp đồng",
    "customer": "nhóm khách hàng",
    "asset": "nhóm tài sản",
    "vendor": "nhà cung cấp",
    "work_package": "gói công việc",
    "employee": "nhân sự",
    "business_unit": "đơn vị kinh doanh",
    "service_type": "loại dịch vụ",
}


def _entity_vi_label(entity_type: str) -> str:
    return _ENTITY_TYPE_VI.get(entity_type.strip().lower(), entity_type)


def _clarification_prompt_from_ambiguity(ambiguity: dict[str, Any]) -> str:
    candidates = ambiguity.get("candidates") or []
    parts: list[str] = []
    for item in candidates[:3]:
        entity_type = str(item.get("entity_type", "")).strip()
        if not entity_type:
            continue
        label = _entity_vi_label(entity_type)
        preview = item.get("preview") or []
        if isinstance(preview, list) and preview:
            preview_text = ", ".join(str(value) for value in preview[:3])
            parts.append(f"{label} ({preview_text})")
        else:
            parts.append(label)
    if parts:
        joined = ", ".join(parts)
        return f"Câu hỏi chưa đủ rõ — hệ thống tìm thấy nhiều nhóm liên quan. Bạn muốn phân tích theo: {joined}?"
    return "Câu hỏi chưa đủ rõ. Bạn muốn xem theo nhóm dự án, khách hàng hay hợp đồng?"


def _clarification_detail_from_ambiguity(ambiguity: dict[str, Any]) -> dict[str, Any]:
    options: list[dict[str, Any]] = []
    for idx, item in enumerate((ambiguity.get("candidates") or [])[:3]):
        entity_type = str(item.get("entity_type", "")).strip()
        vi_label = _entity_vi_label(entity_type) if entity_type else f"Lựa chọn {idx + 1}"
        preview = item.get("preview") or []
        display_label = vi_label
        if isinstance(preview, list) and preview:
            preview_text = ", ".join(str(value) for value in preview[:3])
            display_label = f"{vi_label} ({preview_text})"
        options.append(
            {
                "id": str(item.get("entity_set_id") or entity_type or idx + 1),
                "label": display_label,
                "entity_type": entity_type or None,
                "confidence": float(item.get("confidence", 0.0) or 0.0),
                "preview": [str(value) for value in preview[:5]] if isinstance(preview, list) else [],
            }
        )
    return {"detail": _clarification_prompt_from_ambiguity(ambiguity), "options": options}


def _collect_insight_text(insight: InsightResponse | None) -> str:
    if not isinstance(insight, InsightResponse):
        return ""
    parts: list[str] = [str(insight.summary or "")]
    parts.extend(str(item or "") for item in (insight.trends or []))
    parts.extend(str(item or "") for item in (insight.anomalies or []))
    parts.extend(str(item or "") for item in (insight.causes or []))
    for action in insight.actions or []:
        if getattr(action, "title", None):
            parts.append(str(action.title))
    return " ".join(part for part in parts if part).strip()


def _build_missing_data_insight(data_gap: dict[str, Any] | None) -> InsightResponse:
    gap = data_gap or {}
    gap_kind = str(gap.get("gap_kind") or "").strip()
    requested_metric = str(gap.get("requested_metric") or "").strip()
    missing_fields = [str(item).strip() for item in (gap.get("missing_fields") or []) if str(item).strip()]
    available_metrics = [str(item).strip() for item in (gap.get("available_metrics") or []) if str(item).strip()]
    suggestions = [str(item).strip() for item in (gap.get("suggested_questions") or []) if str(item).strip()]

    labels = field_labels([requested_metric, *available_metrics]) if requested_metric or available_metrics else {}
    requested_label = labels.get(requested_metric, requested_metric or "chỉ số yêu cầu")
    available_labels = [labels.get(metric, metric) for metric in available_metrics]

    if gap_kind == "unsupported_measure" and missing_fields:
        # T2 honest-abstain: lead with the missing topic (ESG/CSAT/…), not an
        # incidental metric the planner latched onto.
        missing_summary = (
            f"Workspace hiện chưa có {', '.join(missing_fields)} nên không thể trả lời "
            "chính xác câu hỏi này."
        )
    else:
        missing_summary = (
            f"Không đủ dữ liệu phù hợp để trả lời chính xác theo chỉ số '{requested_label}'."
            if requested_label
            else "Không đủ dữ liệu phù hợp để trả lời chính xác câu hỏi này."
        )
    detail = (
        f"Thiếu các trường bắt buộc: {', '.join(missing_fields)}."
        if missing_fields
        else "Thiếu một số trường bắt buộc trong payload hiện tại."
    )
    available_text = (
        f"Dữ liệu hiện có gần nhất: {', '.join(available_labels[:5])}."
        if available_labels
        else "Dữ liệu hiện có chưa có chỉ số tương đương rõ ràng."
    )

    actions = [
        ActionItem(
            title=suggestion,
            type="task",
            priority="medium",
        )
        for suggestion in suggestions[:3]
    ]

    return InsightResponse(
        summary=missing_summary,
        trends=[detail, available_text],
        anomalies=[],
        causes=["Hệ thống đã dừng suy diễn proxy để tránh trả lời lệch intent metric."],
        actions=actions,
        confidence=compute_confidence({"data_coverage": "gap", "has_data": False}).score,
        data_sources=[],
    )


def _compute_postprocess_quality(
    *,
    insight: InsightResponse | None,
    charts: list[ChartConfig] | None,
    request_intent: RequestIntentDecision | None,
    data_gap: dict[str, Any] | None = None,
) -> dict[str, Any]:
    text = _collect_insight_text(insight)
    lowered = text.lower()
    is_analytics = not request_intent or request_intent.request_intent == "analytics_query"
    has_placeholder = lowered in {"đang phân tích dữ liệu...", "dang phan tich du lieu..."}
    has_malformed_number = bool(re.search(r"(\d+\.\d+%[,\.]\d)|(%\d{3,})", text))
    has_missing_data_guard = bool(re.search(r"chưa thể|không đủ|không có dữ liệu|không thể trả lời", lowered))

    mixed_unit_single_axis = 0
    for chart in charts or []:
        if chart.type not in {"bar", "line", "area"}:
            continue
        families = {
            ("percent" if metric_family_for_column(key) in {"ratio", "percentage"} else metric_family_for_column(key))
            for key in (chart.y_keys or [])
        }
        if len(families) > 1:
            mixed_unit_single_axis += 1

    critical_failures = []
    if is_analytics and has_placeholder:
        critical_failures.append("insight_placeholder")
    if has_malformed_number:
        critical_failures.append("malformed_number")
    if mixed_unit_single_axis > 0:
        critical_failures.append("mixed_unit_single_axis")
    if data_gap:
        critical_failures.append("missing_data_controlled_fallback")

    return {
        "is_analytics": is_analytics,
        "has_placeholder_insight": has_placeholder,
        "has_malformed_number": has_malformed_number,
        "has_missing_data_guard": has_missing_data_guard,
        "mixed_unit_single_axis_count": mixed_unit_single_axis,
        "has_data_gap": bool(data_gap),
        "requested_metric": (data_gap or {}).get("requested_metric", ""),
        "critical_failures": critical_failures,
    }


def _has_renderable_insight(insight: InsightResponse | None) -> bool:
    if not isinstance(insight, InsightResponse):
        return False
    summary = str(insight.summary or "").strip()
    if not summary:
        return False
    lowered = summary.lower()
    return lowered not in {
        "đang phân tích dữ liệu...",
        "dang phan tich du lieu...",
    }



def _current_template() -> str:
    try:
        from metric_registry import get_current_org_template

        return str(get_current_org_template() or "")
    except Exception:
        return ""


def _insight_narrative_texts(insight: InsightResponse) -> list[str]:
    """Every human-facing text field an insight can carry a fabricated number
    in — mirrors what _lint_insight_text_payload (insight.py) already lints."""
    texts = [str(insight.summary or "")]
    texts.extend(str(item) for item in (insight.trends or []))
    texts.extend(str(item) for item in (insight.anomalies or []))
    texts.extend(str(item) for item in (insight.causes or []))
    texts.extend(str(action.title) for action in (insight.actions or []) if getattr(action, "title", None))
    return texts


def _insight_digit_gate_passes(
    insight: InsightResponse,
    *,
    question: str,
    rows: list[dict[str, Any]],
    columns: list[str],
) -> bool:
    """Fix 1 (chat-trust batch, 2026-07): reject an LLM insight narrative that
    states a >=5-digit number not traceable to the rows/question/computed facts
    it was fed — the same fabrication guard dashboard_summary already has (see
    number_gate.py), extended to the main chat insight. The allowed set is built
    from typed/derived/computed facts (not just raw cells) via
    insight.collect_insight_digit_allowlist, so a correct narrative that states a
    SUM/delta/share computed FROM the rows is never mistaken for a fabrication.

    Fail-open: any error in the gate itself must never block the pipeline (same
    contract as sql_engine._warn_if_heavy_leak).
    """
    try:
        allowed_parts = insight_module.collect_insight_digit_allowlist(question, rows, columns)
        # A PMO snapshot counts tasks in the hundreds, so the money-tuned 5-digit
        # floor never fires here: "chiếm 30,67% tổng khối lượng 326 nhiệm vụ" (no
        # such total — the real one is 389) passed the gate untouched. Three
        # digits is the smallest run that can still be a fabricated TOTAL in this
        # workspace; percentages and years remain shorter than the counts.
        min_digits = 3 if _current_template() == "pmo_task_tracking" else MIN_GATED_DIGITS
        for text in _insight_narrative_texts(insight):
            fabricated = find_fabricated_digit_run(text, allowed_parts, min_digits=min_digits)
            if not fabricated:
                continue
            org_id = "?"
            try:
                from request_context import get_current_org_id
                org_id = get_current_org_id() or "?"
            except Exception:
                pass
            logger.warning(
                "insight_digit_gate_rejected: org=%s fabricated_number=%s (not in rows/facts); using deterministic fallback",
                org_id, fabricated,
            )
            try:
                import sentry_sdk
                # level="warning" (not "error"/page, unlike heavy_leak): the gate
                # already self-healed — fallback_insight is served instead of the
                # fabrication — so this is a trend signal to watch, not a
                # should-never-happen leak. Constant message/no digits in tags so
                # Sentry groups every occurrence into one issue (a counter), not
                # one issue per distinct fabricated number. See
                # docs/runbook/sentry-failloud-net.md.
                sentry_sdk.capture_event(
                    {
                        "level": "warning",
                        "message": "insight_digit_gate_rejected",
                        "tags": {"alert_class": "insight_digit_gate_rejected", "org_id": org_id},
                    }
                )
            except Exception:
                pass
            return False
        return True
    except Exception:
        logger.exception("insight digit gate failed; fail-open (insight kept)")
        return True


async def _resolve_postprocess_results(
    *,
    question: str,
    sql: str,
    rows: list[dict[str, Any]],
    columns: list[str],
    tables_used: list[str],
    planner: dict[str, Any] | None = None,
) -> tuple[InsightResponse, list[ChartConfig]]:
    labels_map = field_labels(columns)
    # C2: mark drillable/brushable here (not only inside generate_chart_configs) —
    # deterministic queries short-circuit to fallback_charts and never call the LLM
    # chart path, so without this the common case (heavy deterministic) is inert.
    # _apply_drillable is a flag-gated no-op when CHART_DRILL_ENABLED is off.
    fallback_charts = _apply_drillable(_fallback_chart_configs(question, rows, columns, labels_map))
    fallback_insight = build_deterministic_insight_payload(question, rows, columns, tables_used)
    timeout = max(float(settings.STREAM_POSTPROCESS_TIMEOUT_SECONDS), 1.0)
    planner_payload = planner if isinstance(planner, dict) else {}
    # PMO's full-dimension breakdowns intentionally return every department/group
    # (≤27 rows — see planner._pmo_breakdown_limit), and a filtered detail list may
    # legitimately contain up to 100 rows. Keep both on the deterministic PMO
    # narrative path rather than sending a normal PMO list to the LLM.
    fast_postprocess_max_rows = int(getattr(settings, "FAST_POSTPROCESS_MAX_ROWS", 25) or 25)
    try:
        from metric_registry import get_current_org_template
        if get_current_org_template() == "pmo_task_tracking":
            fast_postprocess_max_rows = max(fast_postprocess_max_rows, 100)
    except Exception:
        pass
    fast_postprocess = (
        bool(getattr(settings, "ENABLE_FAST_DETERMINISTIC_POSTPROCESS", True))
        and str(planner_payload.get("strategy") or "").strip().lower() == "deterministic"
        and str(planner_payload.get("complexity") or "").strip().lower() != "hard"
        and len(rows or []) <= fast_postprocess_max_rows
    )
    def _patch_strategy_confidence(candidate: InsightResponse) -> InsightResponse:
        # Deterministic-builder answers carry the planner's own high-signal
        # confidence — build_deterministic_insight_payload only sees data-shape
        # features (→ ~0.63, which renders a "Cần kiểm tra" badge on every clean
        # deterministic answer). Patch in the strategy feature the slow path also
        # applies below.
        strat = str(planner_payload.get("strategy") or "").strip().lower() or None
        if not strat:
            return candidate
        patched = compute_confidence({
            "strategy": strat,
            "has_data": bool(rows),
            "has_numeric_cols": bool(rows),
            "row_count": len(rows),
        }).score
        return InsightResponse(**{**candidate.model_dump(), "confidence": patched})

    def _pmo_finalize(candidate: InsightResponse) -> InsightResponse:
        try:
            from metric_registry import get_current_org_template

            if get_current_org_template() != "pmo_task_tracking":
                return candidate
            # An LLM fallthrough must not reintroduce heavy-industry vocabulary
            # into a PMO answer. Deterministic PMO plans carry pmo_shape= and are
            # already grounded by the PMO narrative; only inspect the open LLM path.
            if "pmo_shape=" not in str(planner_payload.get("rationale") or ""):
                visible = " ".join([
                    str(candidate.summary or ""),
                    *(str(value) for value in candidate.trends or []),
                    *(str(value) for value in candidate.causes or []),
                ]).lower()
                if any(term in visible for term in ("billing", "gói công việc", "doanh thu", "hợp đồng", "dự án", "oee")):
                    from request_context import get_current_org_id

                    logger.warning(
                        "pmo_insight_vocab_rejected org_id=%s",
                        get_current_org_id(),
                    )
                    grounded = build_deterministic_insight_payload(question, rows, columns, tables_used)
                    return grounded.model_copy(update={"causes": [], "actions": []})
            from pmo_narrative import pmo_postprocess_insight

            return pmo_postprocess_insight(
                candidate,
                rows=rows,
                columns=columns,
                planner=planner_payload,
            )
        except Exception:
            logger.exception("pmo narrative failed; fail-open (generic insight kept)")
            return candidate

    async def _maybe_pmo_analysis(
        candidate: InsightResponse, charts: list[ChartConfig]
    ) -> tuple[InsightResponse, list[ChartConfig]]:
        """Put trends/causes/actions back on a PMO answer — LLM-written, over a
        fact pack this pipeline computed. Numbers, scope and the conclusion
        sentence stay deterministic; any generated line that invents a number or
        borrows another template's vocabulary is dropped (see pmo_analysis).
        """
        try:
            from metric_registry import get_current_org_template

            if get_current_org_template() != "pmo_task_tracking":
                return candidate, charts
            snapshot_marker = await _pmo_snapshot_marker(rows, candidate.summary)

            def _attach_pmo_source_notes(existing: list[ChartConfig]) -> list[ChartConfig]:
                enriched: list[ChartConfig] = []
                for chart in existing:
                    if chart.source_note or not chart.y_keys:
                        enriched.append(chart)
                        continue
                    chart_rows = chart.data if chart.data else rows
                    primary_key = chart.y_keys[0]
                    values: list[float] = []
                    if primary_key.endswith("_ratio"):
                        denominator_key = next(
                            (column for column in columns if column.endswith("_count")),
                            None,
                        )
                        for row in chart_rows or []:
                            if denominator_key and isinstance(row.get(denominator_key), (int, float)):
                                values.append(float(row[denominator_key]))
                    else:
                        for row in chart_rows or []:
                            if isinstance(row.get(primary_key), (int, float)):
                                values.append(float(row[primary_key]))
                    if not values:
                        enriched.append(chart)
                        continue
                    total = sum(values)
                    total_text = str(int(total)) if total.is_integer() else str(total)
                    enriched.append(
                        chart.model_copy(update={"source_note": _pmo_source_note(snapshot_marker, total_text)})
                    )
                return enriched

            charts = _attach_pmo_source_notes(charts)
            rationale = str(planner_payload.get("rationale") or "")
            from pmo_narrative import pmo_tags, scope_sentence

            tags = pmo_tags(rationale)
            if not tags.get("pmo_shape") or not rows:
                return candidate, charts

            breakdown = None
            ratio_breakdown = None
            if not charts and tags.get("pmo_shape") == "ratio":
                # A ratio answer has no total to add up, so the derived breakdown
                # is reconciled on the population it was divided by.
                import pmo_breakdown

                den_col = next(
                    (col for col in ("so_hang_muc_count", "so_luong_count") if col in columns), None
                )
                ratio_breakdown = await pmo_breakdown.fetch_ratio(
                    rationale=rationale,
                    denominator=rows[0].get(den_col) if den_col else None,
                )
            if not charts and tags.get("pmo_shape") in ("scalar_count", "overview"):
                # A scalar answer has one row: nothing to chart, and nothing for
                # the analysis to work with. Derive the SAME count grouped by
                # department — kept only if it reconciles with the answer's total.
                # Ratio shapes are excluded: their WHERE differs from a plain
                # count, so a derived breakdown could never reconcile anyway —
                # their volume chart comes from the ratio query's own numerator.
                import pmo_breakdown

                total = next(
                    (
                        value
                        for col in columns
                        if col.endswith("_count")
                        and isinstance(value := rows[0].get(col), (int, float))
                        and not isinstance(value, bool)
                    ),
                    None,
                )
                breakdown = await pmo_breakdown.fetch(rationale=rationale, total=total)

            from pmo_analysis import analyze, build_fact_pack

            pack = build_fact_pack(
                question=question,
                summary=str(candidate.summary or ""),
                scope=scope_sentence(tags),
                tags=tags,
                rows=rows,
                columns=columns,
                breakdown=breakdown,
                ratio_breakdown=ratio_breakdown,
            )
            if pack:
                analysis = await analyze(pack)
                if analysis:
                    candidate = candidate.model_copy(update={
                        "trends": [*candidate.trends, *analysis["trends"]],
                        "causes": analysis["causes"],
                        "actions": [ActionItem(**item) for item in analysis["actions"]],
                    })
            if not charts and pack:
                from pmo_analysis import chart_from_pack, ratio_chart_from_pack

                derived_charts: list[ChartConfig] = []
                if ratio_breakdown:
                    ratio_rows, ratio_dim, ratio_col, den_col, _label = ratio_breakdown
                    derived = ratio_chart_from_pack(pack, ratio_rows, ratio_dim, ratio_col, den_col)
                    if derived:
                        chart_rows, dim_label, total_groups, small_samples = derived
                        chart = _pmo_derived_chart(
                            chart_rows,
                            dim_label=dim_label,
                            total_groups=total_groups,
                            value_key=ratio_col,
                            is_ratio=True,
                            small_sample_groups=small_samples,
                            answer_total=rows[0].get(den_col) if rows else None,
                            snapshot=snapshot_marker,
                        )
                        if chart:
                            derived_charts.append(chart)
                    # A percentage answers "how often", never "how many". The
                    # count behind it is the next question every reader asks, and
                    # the ratio query already selected it per group — so the
                    # volume chart is the same rows, not a second query that
                    # could disagree.
                    volume = _pmo_volume_rows(
                        ratio_rows,
                        dim_col=ratio_dim,
                        dim_label=_label,
                        numerator=rows[0].get("so_thoa_dieu_kien_count") if rows else None,
                    )
                    if volume:
                        volume_rows, total_groups = volume
                        chart = _pmo_derived_chart(
                            volume_rows,
                            dim_label=_label,
                            total_groups=total_groups,
                            value_key=CHART_VALUE_KEY,
                            value_label=_pmo_volume_label(ratio_col),
                            answer_total=rows[0].get("so_thoa_dieu_kien_count") if rows else None,
                            snapshot=snapshot_marker,
                        )
                        if chart:
                            derived_charts.append(chart)
                if breakdown:
                    derived = chart_from_pack(
                        pack,
                        breakdown=breakdown,
                        source_rows=None if ratio_breakdown else rows,
                    )
                    if derived:
                        chart_rows, dim_label, total_groups = derived
                        chart = _pmo_derived_chart(
                            chart_rows,
                            dim_label=dim_label,
                            total_groups=total_groups,
                            value_key=CHART_VALUE_KEY,
                            value_label=field_labels([breakdown[2]]).get(breakdown[2]) or "Số lượng",
                            answer_total=_pmo_breakdown_total(breakdown),
                            snapshot=snapshot_marker,
                        )
                        if chart:
                            derived_charts.append(chart)
                elif not ratio_breakdown:
                    derived = chart_from_pack(pack, source_rows=rows)
                    if derived:
                        chart_rows, dim_label, total_groups = derived
                        chart = _pmo_derived_chart(
                            chart_rows,
                            dim_label=dim_label,
                            total_groups=total_groups,
                            value_key=CHART_VALUE_KEY,
                            value_label="Giá trị" if dim_label == "chỉ số" else "Số hạng mục",
                            answer_total=next(
                                (
                                    row.get(column)
                                    for row in rows[:1]
                                    for column in columns
                                    if column.endswith("_count")
                                    and isinstance(row.get(column), (int, float))
                                    and not isinstance(row.get(column), bool)
                                ),
                                None,
                            ),
                            snapshot=snapshot_marker,
                        )
                        if chart:
                            derived_charts.append(chart)
                charts = derived_charts
        except Exception:
            logger.exception("pmo analysis hook failed; deterministic answer kept")
        return candidate, charts

    async def _maybe_pmo_content_summary(candidate: InsightResponse) -> InsightResponse:
        """Run the optional, citation-guarded PMO text digest after narrative.

        ``_pmo_finalize`` intentionally clears generic trends, so this hook must
        run after it. The feature is off by default and never changes numbers.
        """
        try:
            from metric_registry import get_current_org_template

            if get_current_org_template() != "pmo_task_tracking":
                return candidate
            rationale = str(planner_payload.get("rationale") or "")
            if "pmo_shape=detail" not in rationale or "pmo_content=" not in rationale:
                return candidate
            content = next(
                (part.partition("=")[2] for part in rationale.split("|") if part.startswith("pmo_content=")),
                "",
            )
            requested = [item for item in content.split("~") if item in {"reason", "comments", "recommendation", "result"}]
            if not requested:
                return candidate
            column_map = {
                "reason": ("overdue_reason", "execution_summary"),
                "comments": ("task_force_comments",),
                "recommendation": ("proposed_recommendation",),
                "result": ("task_result", "next_plan"),
            }
            columns_for_summary = []
            for item in requested:
                columns_for_summary.extend(column for column in column_map[item] if column not in columns_for_summary)
            from pmo_content_summary import summarize

            points = await summarize(rows, columns_for_summary)
            if points:
                return candidate.model_copy(update={
                    "trends": [*candidate.trends, "✨ Tóm tắt bởi AI (trích từ báo cáo):", *points],
                })
        except Exception:
            logger.exception("pmo content summary hook failed; deterministic answer kept")
        return candidate

    if fast_postprocess:
        record_stage_latency("insight", 0)
        record_stage_latency("charts", 0)
        finalized, fallback_charts = await _maybe_pmo_analysis(
            _pmo_finalize(_patch_strategy_confidence(fallback_insight)), fallback_charts
        )
        return await _maybe_pmo_content_summary(finalized), fallback_charts

    async def _resolve_insight() -> InsightResponse:
        started = time.perf_counter()
        try:
            generated = await asyncio.wait_for(
                insight_module.generate_insight_payload(question, sql, rows, tables_used),
                timeout=timeout,
            )
            if isinstance(generated, InsightResponse):
                candidate = generated
            elif isinstance(generated, dict):
                candidate = InsightResponse(**generated)
            else:
                return fallback_insight
            if not _has_renderable_insight(candidate):
                return fallback_insight
            if not _insight_digit_gate_passes(candidate, question=question, rows=rows, columns=columns):
                return fallback_insight
            return candidate
        except Exception:
            logger.exception("Insight postprocess failed; falling back to deterministic insight")
            return fallback_insight
        finally:
            record_stage_latency("insight", int((time.perf_counter() - started) * 1000))

    async def _resolve_charts() -> list[ChartConfig]:
        started = time.perf_counter()
        try:
            generated = await asyncio.wait_for(
                insight_module.generate_chart_configs(question, sql, rows, columns, tables_used),
                timeout=timeout,
            )
            charts: list[ChartConfig] = []
            for item in generated or []:
                if isinstance(item, ChartConfig):
                    charts.append(item)
                elif isinstance(item, dict):
                    charts.append(ChartConfig(**item))
            return charts or fallback_charts
        except Exception:
            logger.exception("Chart postprocess failed; falling back to deterministic charts")
            return fallback_charts
        finally:
            record_stage_latency("charts", int((time.perf_counter() - started) * 1000))

    insight, charts = await asyncio.gather(_resolve_insight(), _resolve_charts())
    if not _has_renderable_insight(insight):
        insight = fallback_insight

    # Patch confidence with strategy/pipeline features (insight.py only had
    # data-shape features; the planner strategy is the highest signal).
    insight = _patch_strategy_confidence(insight)
    finalized, charts = await _maybe_pmo_analysis(_pmo_finalize(insight), charts)
    return await _maybe_pmo_content_summary(finalized), charts


def _sse_envelope(event: str, data: dict) -> str:
    payload = {"event": event, "data": data}
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _build_direct_query_response(
    req: QueryRequest,
    decision: RequestIntentDecision,
    message: str,
    latency_ms: int,
    query_id: str,
    access_context: dict[str, Any] | None = None,
) -> QueryResponse:
    insight = InsightResponse(
        summary=message,
        trends=[],
        anomalies=[],
        causes=[],
        actions=[],
        confidence=decision.confidence,
        data_sources=[],
    )
    return QueryResponse(
        query_id=query_id,
        question=req.question,
        sql="",
        columns=[],
        column_labels={},
        rows=[],
        charts=[],
        chart_config=None,
        entity_resolutions=[],
        cached=False,
        latency_ms=latency_ms,
        insight=insight,
        query_mode=decision.request_intent,
        planner=None,
        observability=None,
        debug_metadata=None,
        request_intent=decision,
        direct_response=message,
        unit_metadata={},
        user_id=str((access_context or {}).get("user_id") or ""),
        user_role=str((access_context or {}).get("role") or ""),
        decision={
            "mode": "auto",
            "confidence": decision.confidence,
            "explanation": decision.reason,
            "options": decision.suggested_questions[:3],
        },
        response_type="direct",
        evidence=EvidencePackage.build(
            sql=None,
            question=req.question,
            schema_version="",
            cache_key_version=_cache_key_version(),
            persona_id=getattr(req, "persona_id", None),
            source_tables=[],
            pii_masked=False,
            rbac_role=str((access_context or {}).get("role") or ""),
            cache_layer="skip",
        ),
    )


def _build_rag_query_response(
    req: QueryRequest,
    decision: RequestIntentDecision,
    hits: list[dict[str, Any]],
    latency_ms: int,
    query_id: str,
    access_context: dict[str, Any] | None = None,
    synthesized_answer: str | None = None,
) -> QueryResponse:
    """Build a `document_lookup` response with optional precomputed synthesis."""
    hits = _filter_rag_hits_by_confidence(req.question, hits)

    if hits:
        if synthesized_answer:
            message = synthesized_answer
        else:
            head = hits[0]
            title = head.get("title", "")
            page = head.get("page")
            section = head.get("section") or ""
            loc = f"trang {page}" if page else section
            message = (
                f"Đã tìm thấy {len(hits)} đoạn tài liệu liên quan, dẫn đầu là "
                f"'{title}' ({loc}). Bấm vào trích dẫn bên dưới để mở nguồn."
            )
    else:
        message = (
            "Chưa tìm thấy đoạn tài liệu nào khớp trong kho RAG hiện tại. "
            "Bạn có thể thử lại với từ khóa cụ thể hơn (số hợp đồng, tên quy chế)."
        )
    insight = InsightResponse(
        summary=message,
        trends=[],
        anomalies=[],
        causes=[],
        actions=[],
        confidence=decision.confidence,
        data_sources=[h.get("title", "") for h in hits[:3]],
    )
    rag_hits = [RagSearchHit(**h) for h in hits]
    return QueryResponse(
        query_id=query_id,
        question=req.question,
        sql="",
        columns=[],
        column_labels={},
        rows=[],
        charts=[],
        chart_config=None,
        entity_resolutions=[],
        cached=False,
        latency_ms=latency_ms,
        insight=insight,
        query_mode="document_lookup",
        planner=None,
        observability=None,
        debug_metadata=None,
        request_intent=decision,
        direct_response=message,
        unit_metadata={},
        user_id=str((access_context or {}).get("user_id") or ""),
        user_role=str((access_context or {}).get("role") or ""),
        decision={
            "mode": "auto",
            "confidence": decision.confidence,
            "explanation": "Routed to RAG document store (Phase 2 retrieval-only).",
            "options": [],
        },
        rag_hits=rag_hits,
        response_type="rag",
        evidence=EvidencePackage.build(
            sql=None,
            question=req.question,
            schema_version="",
            cache_key_version=_cache_key_version(),
            persona_id=getattr(req, "persona_id", None),
            source_tables=[],
            rag_chunks=[
                {"doc_id": h.get("doc_id", ""), "score": h.get("score", 0.0), "source_url": h.get("source_url", "")}
                for h in hits[:10]
            ],
            pii_masked=False,
            rbac_role=str((access_context or {}).get("role") or ""),
            cache_layer="skip",
        ),
    )


def _extract_query_identifier_tokens(question: str) -> list[str]:
    identifiers: list[str] = []
    for raw in _RAG_IDENTIFIER_TOKEN_PATTERN.findall(str(question or "").upper()):
        has_alpha = any(ch.isalpha() for ch in raw)
        has_digit = any(ch.isdigit() for ch in raw)
        has_delimiter = "-" in raw or "_" in raw
        if (has_delimiter and len(raw) >= 6) or (has_alpha and has_digit and len(raw) >= 5):
            identifiers.append(raw)
    return list(dict.fromkeys(identifiers))


def _rag_hits_cover_query_identifiers(question: str, hits: list[dict[str, Any]]) -> bool:
    identifiers = _extract_query_identifier_tokens(question)
    if not identifiers:
        return True
    haystacks = [
        " ".join(
            [
                str(hit.get("title") or ""),
                str(hit.get("content") or ""),
                str(hit.get("citation") or ""),
                str(hit.get("section") or ""),
                str(hit.get("source_path") or ""),
            ]
        ).upper()
        for hit in hits
    ]
    return all(any(identifier in haystack for haystack in haystacks) for identifier in identifiers)


def _normalize_rag_overlap_text(text: str) -> str:
    raw = unicodedata.normalize("NFKD", str(text or "").strip().lower())
    stripped = "".join(ch for ch in raw if not unicodedata.combining(ch)).replace("đ", "d")
    return re.sub(r"\s+", " ", stripped)


def _query_overlap_tokens(question: str) -> list[str]:
    tokens: list[str] = []
    for token in _RAG_OVERLAP_TOKEN_PATTERN.findall(_normalize_rag_overlap_text(question)):
        if token in _RAG_OVERLAP_STOPWORDS:
            continue
        tokens.append(token)
    return list(dict.fromkeys(tokens))


def _rag_hit_keyword_overlap(question: str, hit: dict[str, Any]) -> int:
    tokens = _query_overlap_tokens(question)
    if not tokens:
        return 0
    haystack = " ".join(
        [
            _normalize_rag_overlap_text(str(hit.get("title") or "")),
            _normalize_rag_overlap_text(str(hit.get("content") or "")),
            _normalize_rag_overlap_text(str(hit.get("citation") or "")),
            _normalize_rag_overlap_text(str(hit.get("section") or "")),
        ]
    )
    return sum(1 for token in tokens if token in haystack)


def _stabilize_rag_hit_order(
    question: str,
    hits: list[dict[str, Any]],
    *,
    prior_doc_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Break near-ties with exact keyword overlap and follow-up continuity."""
    if len(hits) < 2:
        return hits
    top_score = float(hits[0].get("score") or 0.0)
    near_tied: list[tuple[int, dict[str, Any]]] = []
    remainder: list[dict[str, Any]] = []
    for index, hit in enumerate(hits):
        if top_score - float(hit.get("score") or 0.0) <= 0.001:
            near_tied.append((index, hit))
        else:
            remainder.append(hit)
    if len(near_tied) < 2:
        return hits
    prior_ids = {str(doc_id or "") for doc_id in (prior_doc_ids or [])}
    near_tied.sort(
        key=lambda item: (
            -int(str(item[1].get("doc_id") or "") in prior_ids),
            -_rag_hit_keyword_overlap(question, item[1]),
            -float(item[1].get("text_score") or 0.0),
            -float(item[1].get("vector_score") or 0.0),
            item[0],
        )
    )
    return [hit for _, hit in near_tied] + remainder


def _filter_rag_hits_by_confidence(question: str, hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Suppress low-confidence RAG hits after retrieval/rerank calibration gate."""
    if not hits:
        return []
    if not _rag_hits_cover_query_identifiers(question, hits):
        return []
    if all(float(h.get("score") or 0.0) < settings.RAG_CONFIDENCE_GATE for h in hits):
        return []
    return hits


def _deduplicate_rag_hits(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse repeated chunks without merging evidence across documents."""
    if not hits:
        return []
    seen_keys: set[tuple[str, str, str, str]] = set()
    deduped: list[dict[str, Any]] = []
    for h in hits:
        normalized_content = re.sub(r"\s+", " ", str(h.get("content") or "").strip().lower())
        content_hash = hashlib.sha1(normalized_content.encode("utf-8")).hexdigest()[:16]
        key = (
            str(h.get("doc_id") or ""),
            str(h.get("page") or ""),
            str(h.get("section") or ""),
            content_hash,
        )
        if key in seen_keys:
            continue
        seen_keys.add(key)
        deduped.append(h)
    return deduped


def _apply_display_score_gate(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Filter hits below the display score gate for user-facing output."""
    raw_gate = getattr(settings, "RAG_DISPLAY_SCORE_GATE", 0.25)
    gate = 0.25 if raw_gate is None else float(raw_gate)
    if gate <= 0:
        return hits
    return [h for h in hits if _display_gate_score(h) >= gate]


def _display_gate_score(hit: dict[str, Any]) -> float:
    """Use calibrated 0-1 scores for display gating instead of raw RRF output."""
    if bool(hit.get("reranker_applied")) and hit.get("reranker_score") is not None:
        return float(hit.get("reranker_score") or 0.0)
    return float(hit.get("vector_score") or 0.0)


def _allow_display_gate_safety_floor(hit: dict[str, Any], gate: float) -> bool:
    """Keep one near-threshold source so the UI does not collapse to zero evidence."""
    safety_floor = max(float(getattr(settings, "RAG_CONFIDENCE_GATE", 0.0) or 0.0), gate - 0.03)
    return _display_gate_score(hit) >= safety_floor


def _select_rag_hits_for_answer(question: str, hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Soft-gate sources while keeping synthesis and citations aligned."""
    confident_hits = _filter_rag_hits_by_confidence(question, _deduplicate_rag_hits(hits))
    if not confident_hits:
        return []

    raw_max_sources = getattr(settings, "RAG_MAX_DISPLAY_SOURCES", 3)
    max_sources = max(1, int(3 if raw_max_sources is None else raw_max_sources))
    gated = _apply_display_score_gate(confident_hits)
    raw_gate = getattr(settings, "RAG_DISPLAY_SCORE_GATE", 0.25)
    gate = 0.25 if raw_gate is None else float(raw_gate)
    top_hit = confident_hits[0]
    if gated:
        if top_hit not in gated and _allow_display_gate_safety_floor(top_hit, gate):
            return [top_hit, *gated[: max_sources - 1]]
        return gated[:max_sources]

    if gate <= 0:
        return confident_hits[:max_sources]

    if _allow_display_gate_safety_floor(top_hit, gate):
        return [top_hit]
    return []


def _strip_markdown_artifacts(text: str) -> str:
    """Remove wrapper artifacts while preserving lightweight answer markup."""
    if not text:
        return text
    result = re.sub(r"```(?:markdown|md)?\s*", "", text, flags=re.IGNORECASE)
    result = result.replace("```", "")
    result = re.sub(r"^\s{0,3}#{1,6}\s+", "", result, flags=re.MULTILINE)
    return result


def _synthesize_rag_answer(question: str, hits: list[dict[str, Any]]) -> str | None:
    if not settings.RAG_SYNTHESIS_ENABLED or not hits:
        return None
    try:
        from rag_synthesis import synthesize_answer
        return synthesize_answer(question, hits)
    except Exception:
        logger.exception("RAG synthesis failed")
        return None


def _capture_user_memory_signal(
    request_intent: Any,
    res: dict[str, Any],
    access_context: dict[str, Any] | None,
) -> None:
    """Capture private per-user query signals (Phase 1 M1, capture-only).

    Records KPI/dimension affinity and question pattern after a successful
    query. The caller wraps this fail-open — a store error must never affect
    the response. No signal is injected back into answers in this phase.
    """
    from user_memory_store import upsert_signal

    if not access_context:
        return
    org_id = str(access_context.get("org_id") or "").strip() or "default"
    user_id = str(access_context.get("user_id") or "").strip()
    if not user_id or user_id == "anonymous":
        return

    planner = res.get("planner") or {} if isinstance(res, dict) else {}

    for kpi in (planner.get("kpis") or [])[:5]:
        if kpi:
            upsert_signal(org_id=org_id, user_id=user_id, kind="kpi_affinity", key=str(kpi))

    for dim in (planner.get("dimensions") or [])[:5]:
        if dim:
            upsert_signal(org_id=org_id, user_id=user_id, kind="dimension_affinity", key=str(dim))

    intent = str(getattr(request_intent, "request_intent", "") or "").strip()
    if intent:
        upsert_signal(org_id=org_id, user_id=user_id, kind="question_pattern", key=intent)


def _build_debug_metadata(followup_context: dict[str, Any] | None, sql: str) -> dict[str, Any]:
    resolved = (followup_context or {}).get("resolved_reference") or {}
    ambiguity = (followup_context or {}).get("ambiguity") or None
    focus_dimension = str((followup_context or {}).get("focus_dimension", "")).strip()
    focus_values = (followup_context or {}).get("focus_values") or []
    preview_values = (followup_context or {}).get("preview_focus_values") or focus_values[:8]
    source_scope_payload = resolved.get("source_scope") if isinstance(resolved, dict) else {}
    anchor_scope_payload = resolved.get("anchor_scope") if isinstance(resolved, dict) else {}

    def _scope_snapshot(payload: dict[str, Any] | None) -> dict[str, Any]:
        scope = payload if isinstance(payload, dict) else {}
        scope_ids = scope.get("scope_ids") or []
        scope_values = scope.get("scope_values") or []
        preview = scope.get("preview") or []
        if not isinstance(preview, list):
            preview = []
        if not preview:
            base_preview = scope_ids if isinstance(scope_ids, list) and scope_ids else scope_values
            preview = [str(v) for v in base_preview[:8]] if isinstance(base_preview, list) else []

        count = len(scope_ids) if isinstance(scope_ids, list) and scope_ids else (len(scope_values) if isinstance(scope_values, list) else 0)
        return {
            "entity_type": str(scope.get("entity_type", "")).strip() or None,
            "entity_set_id": str(scope.get("entity_set_id", "")).strip() or None,
            "key_field": str(scope.get("key_field", "")).strip() or None,
            "value_field": str(scope.get("value_field", "")).strip() or None,
            "count": int(count),
            "preview": [str(v) for v in preview[:8]],
        }

    answer_scope = {
        "source_entity_type": str(resolved.get("source_entity_type", "")).strip() or None,
        "source_entity_set_id": str(resolved.get("source_entity_set_id", "")).strip() or None,
        "source_key_field": str(resolved.get("source_key_field", "")).strip() or (focus_dimension or None),
        "source_values_count": len(focus_values) if isinstance(focus_values, list) else 0,
        "source_values_preview": [str(v) for v in preview_values[:8]] if isinstance(preview_values, list) else [],
        "target_entity_type": str(resolved.get("target_entity_type", "")).strip() or None,
        "operation": str(resolved.get("operation", "")).strip() or None,
    }

    lineage = {
        "source_turn_id": str(resolved.get("source_turn_id", "")).strip() or None,
        "relationship_path": resolved.get("relationship_path") or [],
        "must_preserve_source_columns": resolved.get("must_preserve_source_columns") or [],
    }

    filter_field = answer_scope.get("source_key_field")
    sql_lower = (sql or "").lower()
    filter_applied = {
        "applied": bool(filter_field and filter_field.lower() in sql_lower),
        "filter_field": filter_field,
        "value_count": answer_scope.get("source_values_count", 0),
        "sql_contains_filter_field": bool(filter_field and filter_field.lower() in sql_lower),
    }

    source_scope = _scope_snapshot(source_scope_payload if source_scope_payload else (followup_context or {}).get("current_focus"))
    anchor_scope = _scope_snapshot(anchor_scope_payload if anchor_scope_payload else (followup_context or {}).get("root_anchor"))

    filters_applied: list[dict[str, Any]] = []
    for scope_role, scope in (("source_scope", source_scope), ("anchor_scope", anchor_scope)):
        field = str(scope.get("key_field", "") or "").strip()
        count = int(scope.get("count", 0) or 0)
        if not field and count <= 0:
            continue
        contains_field = bool(field and field.lower() in sql_lower)
        filters_applied.append(
            {
                "scope_role": scope_role,
                "filter_field": field or None,
                "value_count": count,
                "sql_contains_filter_field": contains_field,
                "applied": contains_field,
            }
        )

    return {
        "answer_scope": answer_scope,
        "source_scope": source_scope,
        "anchor_scope": anchor_scope,
        "lineage": lineage,
        "filter_applied": filter_applied,
        "filters_applied": filters_applied,
        "ambiguity": ambiguity,
    }


def _rag_hits_payload(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    payload: list[dict[str, Any]] = []
    for hit in hits:
        try:
            payload.append(RagSearchHit(**hit).model_dump())
        except Exception:
            continue
    return payload


def _rag_stream_message(hits: list[dict[str, Any]]) -> str:
    if hits:
        return f"Đã tìm thấy {len(hits)} nguồn tài liệu liên quan, đang tổng hợp câu trả lời."
    return "Chưa tìm thấy tài liệu phù hợp trong kho hiện tại."


def _build_rag_sources_payload(
    *,
    req: QueryRequest,
    request_intent: RequestIntentDecision,
    query_id: str,
    hits: list[dict[str, Any]],
    latency_ms: int,
    access_context: dict[str, Any] | None,
) -> dict[str, Any]:
    message = _rag_stream_message(hits)
    return {
        "query_id": query_id,
        "question": req.question,
        "sql": "",
        "columns": [],
        "column_labels": {},
        "rows": [],
        "charts": [],
        "chart_config": None,
        "entity_resolutions": [],
        "cached": False,
        "latency_ms": latency_ms,
        "insight": InsightResponse(
            summary=message,
            trends=[],
            anomalies=[],
            causes=[],
            actions=[],
            confidence=request_intent.confidence,
            data_sources=[str(h.get("title") or "") for h in hits[:3]],
        ).model_dump(),
        "query_mode": "document_lookup",
        "request_intent": request_intent.model_dump(),
        "direct_response": message,
        "unit_metadata": {},
        "user_id": str((access_context or {}).get("user_id") or ""),
        "user_role": str((access_context or {}).get("role") or ""),
        "rag_hits": _rag_hits_payload(hits),
        "response_type": "rag",
    }


async def _search_rag_hits(
    *,
    req: QueryRequest,
    access_context: dict[str, Any] | None,
    session_context_store: Any,
) -> list[dict[str, Any]]:
    scope = resolve_rag_scope(access_context)
    if scope.blocked:
        return []

    last_rag_ids: list[str] = []
    try:
        last_rag_ids = list(session_context_store.get_last_rag_doc_ids(req.session_id) or [])
    except Exception:
        last_rag_ids = []

    search_started = time.perf_counter()
    hits = await asyncio.to_thread(
        search_documents,
        req.question,
        top_k=settings.RAG_TOP_K,
        doc_types=[],
        department=scope.department,
        project_ids=list(scope.project_ids),
    )
    if last_rag_ids and not any(h.get("doc_id") in last_rag_ids for h in hits):
        prior = await asyncio.to_thread(
            search_documents,
            req.question,
            top_k=settings.RAG_TOP_K,
            doc_types=[],
            department=scope.department,
            project_ids=list(scope.project_ids),
            threshold=0.0,
        )
        hits = [h for h in prior if h.get("doc_id") in last_rag_ids][: settings.RAG_TOP_K] or hits
    record_stage_latency("rag_search", int((time.perf_counter() - search_started) * 1000))

    rerank_started = time.perf_counter()
    if hits:
        hits = await asyncio.to_thread(rag_rerank, req.question, hits)
    record_stage_latency("rag_rerank", int((time.perf_counter() - rerank_started) * 1000))

    hits = _stabilize_rag_hit_order(req.question, hits, prior_doc_ids=last_rag_ids)
    return _select_rag_hits_for_answer(req.question, hits)


async def _finalize_document_lookup_from_hits(
    *,
    req: QueryRequest,
    request_intent: RequestIntentDecision,
    start: float,
    trace_id: str,
    query_id: str,
    access_context: dict[str, Any] | None,
    session_context_store: Any,
    hits: list[dict[str, Any]],
) -> QueryResponse:
    synthesis_started = time.perf_counter()
    synthesized_answer = await asyncio.to_thread(_synthesize_rag_answer, req.question, hits)
    record_stage_latency("rag_synthesis", int((time.perf_counter() - synthesis_started) * 1000))

    if synthesized_answer:
        synthesized_answer = _strip_markdown_artifacts(synthesized_answer)

    latency = int((time.time() - start) * 1000)
    record_stage_latency("time_to_final_answer", latency)
    observability = finalize_trace(trace_id, total_latency_ms=latency)
    response = _build_rag_query_response(
        req,
        request_intent,
        hits,
        latency,
        query_id,
        access_context,
        synthesized_answer=synthesized_answer,
    )
    response.observability = ObservabilitySummary(**observability) if isinstance(observability, dict) else observability

    try:
        session_context_store.record_rag_turn(
            session_id=req.session_id,
            question=req.question,
            doc_ids=[h.get("doc_id", "") for h in hits if h.get("doc_id")],
            chunk_ids=[h.get("chunk_id", "") for h in hits if h.get("chunk_id")],
        )
    except Exception:
        logger.exception("Failed to record RAG turn in conversation store")

    _append_query_log(
        req,
        [],
        latency,
        False,
        query_id=query_id,
        query_mode="document_lookup",
        observability=observability,
        request_intent=request_intent,
    )
    _append_audit_log(
        query_id=query_id,
        access_context=access_context,
        session_id=req.session_id,
        question=req.question,
        sql="",
        tables_used=[h.get("doc_id", "") for h in hits[:5]],
        row_count=len(hits),
        duration_ms=latency,
        status="success",
    )
    return response


async def _handle_document_lookup(
    *,
    req: QueryRequest,
    request_intent: RequestIntentDecision,
    start: float,
    trace_id: str,
    query_id: str,
    access_context: dict[str, Any] | None,
    session_context_store: Any,
) -> QueryResponse:
    """Phase 2 RAG branch — retrieval + rerank + synthesis with timing."""
    hits = await _search_rag_hits(
        req=req,
        access_context=access_context,
        session_context_store=session_context_store,
    )
    return await _finalize_document_lookup_from_hits(
        req=req,
        request_intent=request_intent,
        start=start,
        trace_id=trace_id,
        query_id=query_id,
        access_context=access_context,
        session_context_store=session_context_store,
        hits=hits,
    )


async def _run_pipeline_with_access(
    question: str,
    db_path: str,
    followup_context: dict[str, Any] | None,
    access_context: dict[str, Any],
) -> dict[str, Any]:
    signature = inspect.signature(sql_engine.run_pipeline)
    if "access_context" in signature.parameters:
        return await sql_engine.run_pipeline(
            question,
            db_path,
            conversation_context=followup_context,
            access_context=access_context,
        )
    return await sql_engine.run_pipeline(question, db_path, conversation_context=followup_context)


def _resolve_query_db_path(access_context: dict[str, Any]) -> str:
    # Trial orgs query the shared read-only demo dataset (they have no
    # per-tenant data, especially on the Postgres platform). _execute_sql_query
    # forces the SQLite connector for trial so this path is honored even when
    # DATA_CONNECTOR=postgres.
    if str(access_context.get("role") or "").strip().lower() == "trial":
        return trial_demo_db_path()
    return resolve_workspace_db_path(settings.DB_PATH, str(access_context.get("org_id") or "default"))


async def _handle_hybrid_query(
    *,
    req: Any,
    request_intent: Any,
    start: float,
    trace_id: str,
    query_id: str,
    access_context: dict[str, Any],
    followup_context: dict[str, Any] | None,
    query_db_path: str,
    session_context_store: Any,
) -> Any:
    """C5.2 — Parallel SQL+RAG executor with C5.3 fusion narrative and timing."""
    import time as _time
    sql_timeout = max(float(settings.SQL_PIPELINE_TIMEOUT_SECONDS), 1.0)

    async def sql_runner(_q: str) -> dict[str, Any]:
        sql_started = _time.perf_counter()
        try:
            result = await _run_pipeline_with_access(_q, query_db_path, followup_context, access_context)
            return result
        finally:
            record_stage_latency("fusion_sql", int((_time.perf_counter() - sql_started) * 1000))

    async def rag_runner(_q: str) -> dict[str, Any]:
        rag_started = _time.perf_counter()
        try:
            hits = await _search_rag_hits(
                req=req,
                access_context=access_context,
                session_context_store=session_context_store,
            )
            return {
                "hits": hits,
                "passages": [
                    {
                        "source": h.get("citation", h.get("title", "")),
                        "source_kind": h.get("source_kind", "document"),
                        "content": h.get("content", ""),
                        "doc_id": h.get("doc_id", ""),
                    }
                    for h in hits
                ],
            }
        finally:
            record_stage_latency("fusion_rag", int((_time.perf_counter() - rag_started) * 1000))

    fusion = await run_hybrid_pipelines(
        req.question, sql_runner=sql_runner, rag_runner=rag_runner,
        sql_timeout=sql_timeout, rag_timeout=15.0,
    )

    # Fusion synthesis with timing
    if fusion.sql_answer and fusion.rag_answer:
        synthesis_started = _time.perf_counter()
        fusion = await asyncio.to_thread(fuse_responses, req.question, fusion)
        record_stage_latency("fusion_synthesis", int((_time.perf_counter() - synthesis_started) * 1000))

    # Strip markdown artifacts from fusion narrative
    if fusion.narrative:
        fusion.narrative = _strip_markdown_artifacts(fusion.narrative)

    # Degrade: SQL failed → RAG-only
    if not fusion.sql_answer:
        rag_hits_raw = (fusion.rag_answer or {}).get("hits", [])
        rag_hits_raw = _select_rag_hits_for_answer(req.question, rag_hits_raw)
        synthesized_answer = await asyncio.to_thread(_synthesize_rag_answer, req.question, rag_hits_raw)
        latency = int((time.time() - start) * 1000)
        record_stage_latency("time_to_final_answer", latency)
        observability = finalize_trace(trace_id, total_latency_ms=latency)
        response = _build_rag_query_response(
            req,
            request_intent,
            rag_hits_raw,
            latency,
            query_id,
            access_context,
            synthesized_answer=synthesized_answer,
        )
        response.observability = ObservabilitySummary(**observability) if isinstance(observability, dict) else observability
        _append_query_log(req, [], latency, False, query_id=query_id, query_mode="hybrid_sql_rag_degraded",
                          observability=observability, request_intent=request_intent)
        _append_audit_log(query_id=query_id, access_context=access_context, session_id=req.session_id,
                          question=req.question, sql="", tables_used=[], row_count=0, duration_ms=latency, status="degraded")
        return response

    res = fusion.sql_answer

    # D.1 nhánh 2: 0 rows + tables exist but empty → tell user to add data
    if not res.get("rows") and not res.get("data_gap"):
        _org_for_gap: dict[str, Any] | None = None
        try:
            from org_store import get_org as _get_org_gap
            _org_for_gap = _get_org_gap(str((access_context or {}).get("org_id") or ""))
        except Exception:
            pass
        _empty_insight = await _maybe_empty_table_insight(
            res.get("tables_used", []),
            query_db_path,
            access_context,
            _org_for_gap,
        )
        if _empty_insight:
            insight, charts = _empty_insight, []
            data_gap = None
        else:
            insight, charts = await _resolve_postprocess_results(
                question=req.question, sql=res["sql"], rows=res["rows"],
                columns=res["columns"], tables_used=res.get("tables_used", []),
                planner=res.get("planner"),
            )
            data_gap = res.get("data_gap") if isinstance(res.get("data_gap"), dict) else None
    else:
        insight, charts = await _resolve_postprocess_results(
            question=req.question, sql=res["sql"], rows=res["rows"],
            columns=res["columns"], tables_used=res.get("tables_used", []),
            planner=res.get("planner"),
        )
        data_gap = res.get("data_gap") if isinstance(res.get("data_gap"), dict) else None
    if data_gap:
        insight = _build_missing_data_insight(data_gap)
        charts = []

    if fusion.narrative and insight:
        rag_sources = [h.get("citation", "") for h in (fusion.rag_answer or {}).get("hits", [])[:3] if h.get("citation")]
        insight = InsightResponse(
            summary=fusion.narrative,
            trends=insight.trends,
            anomalies=insight.anomalies,
            causes=insight.causes,
            actions=insight.actions,
            confidence=insight.confidence,
            data_sources=list(insight.data_sources) + rag_sources,
        )

    latency = int((time.time() - start) * 1000)
    record_stage_latency("time_to_final_answer", latency)
    observability = finalize_trace(trace_id, total_latency_ms=latency)

    rag_hits_raw = (fusion.rag_answer or {}).get("hits", []) if fusion.rag_answer else []
    rag_hits = [RagSearchHit(**h) for h in rag_hits_raw]

    response = QueryResponse(
        query_id=query_id,
        question=res["question"],
        sql=res["sql"],
        columns=res["columns"],
        column_labels=res.get("column_labels") or field_labels(res["columns"]),
        rows=res["rows"],
        charts=charts,
        chart_config=charts[0] if charts else None,
        entity_resolutions=res.get("entity_resolutions", []),
        cached=res.get("cached", False),
        latency_ms=latency,
        insight=insight,
        query_mode="hybrid_sql_rag",
        planner=res.get("planner"),
        observability=None,
        debug_metadata=_build_debug_metadata(followup_context, res["sql"]),
        request_intent=request_intent,
        unit_metadata=build_unit_metadata(res["rows"], res["columns"]),
        user_id=str((access_context or {}).get("user_id") or ""),
        user_role=str((access_context or {}).get("role") or ""),
        decision=res.get("decision"),
        rag_hits=rag_hits,
        response_type="analytics",
        evidence=EvidencePackage.build(
            sql=res["sql"],
            question=res["question"],
            schema_version=str(settings.SCHEMA_VERSION) if hasattr(settings, "SCHEMA_VERSION") else "",
            cache_key_version=_cache_key_version(),
            persona_id=getattr(req, "persona_id", None),
            source_tables=res.get("tables_used") or [],
            pii_masked=bool((access_context or {}).get("pii_masked")),
            rbac_role=str((access_context or {}).get("role") or ""),
            cache_layer="hit" if res.get("cached") else "miss",
        ),
    )
    response.observability = ObservabilitySummary(**observability) if isinstance(observability, dict) else observability
    response.data_period_notice = res.get("data_period_notice")

    # Fail-open user memory capture — must not affect response
    try:
        _capture_user_memory_signal(request_intent, res, access_context)
    except Exception:
        logger.debug("user_memory capture skipped", exc_info=True)

    dataset_meta, _dataset_cache_safe = sql_engine.resolve_dataset_cache_state(access_context)
    session_context_store.record_turn(
        session_id=req.session_id, question=res["question"], sql=res["sql"],
        columns=res["columns"], rows=res["rows"],
        resolved_reference=(followup_context or {}).get("resolved_reference") if followup_context else None,
        planner=res.get("planner") or {},
        dataset_version=dataset_meta.get("dataset_version", "") if _dataset_cache_safe else "",
    )
    _append_query_log(req, res.get("tables_used", []), latency, res.get("cached", False),
                      query_id=query_id, sql=res.get("sql", ""), query_mode="hybrid_sql_rag",
                      observability=observability, request_intent=request_intent,
                      postprocess_quality=_compute_postprocess_quality(insight=insight, charts=charts,
                                                                       request_intent=request_intent, data_gap=data_gap))
    _append_audit_log(query_id=query_id, access_context=access_context, session_id=req.session_id,
                      question=req.question, sql=res.get("sql", ""), tables_used=res.get("tables_used", []),
                      row_count=len(res.get("rows", []) or []), duration_ms=latency, status="success",
                      observability=observability, decision=getattr(response, "decision", None),
                      evidence_token=response.evidence.reproducibility_token if response.evidence else "")
    return response
