"""PMO answer analysis — the LLM narrates, the pipeline owns the numbers.

``pmo_narrative`` writes the grounded conclusion sentence and deliberately clears
the generic trends/causes/actions (they carried other templates' vocabulary onto
a task table). This module puts that section back for PMO, without handing the
model the raw rows:

    rows → deterministic fact pack → LLM (gpt-5.4-mini) → three gates → trends /
    causes / actions, else the deterministic answer is kept unchanged.

Gates, all applied to every generated line:
  * digit gate — every number must already occur in the fact pack,
  * vocabulary gate — no other template's nouns,
  * shape gate — item counts, length, and the ActionItem contract.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from decimal import Decimal
from typing import Any

from config import settings
from prompts.pmo_analysis import (
    PMO_ANALYSIS_PROMPT_VERSION,
    PMO_ANALYSIS_SYSTEM_PROMPT,
)

logger = logging.getLogger(__name__)

__all__ = [
    "PMO_ANALYSIS_PROMPT_VERSION",
    "analyze",
    "build_fact_pack",
    "chart_from_pack",
    "chart_rows_with_others",
    "is_aggregate_label",
]

_MAX_TRENDS = 3
_MAX_CAUSES = 2
_MAX_ACTIONS = 3
_MAX_WORDS = 30
_TIMEOUT_SECONDS = 9.0
# "dự án" is absent on purpose: PMO task names legitimately contain it
# ("Dự án Nhà máy sản xuất cáp ngầm"). The rest belong to the other templates.
_FOREIGN_TERMS = (
    "doanh thu",
    "lợi nhuận",
    "chi phí",
    "billing",
    "hợp đồng",
    "khách hàng",
    "đơn hàng",
    "tồn kho",
    "sku",
    "oee",
    "biên lợi",
    "dòng tiền",
    "công nợ",
)
_ACTION_TYPES = {"task", "alert", "report"}
_ACTION_PRIORITIES = {"high", "medium", "low"}
# Keys the few-shot examples use, so a derived breakdown reads to the model the
# same way an in-row distribution does.
_PACK_KEYS = {
    "lead_department": "theo_ban",
    "task_group_name": "theo_nhom_cong_viec",
    "task_type_name": "theo_loai",
}


def _num(value: Any) -> float | None:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _pct(part: float, whole: float) -> str:
    return f"{part * 100 / whole:.1f}".replace(".", ",")


def group_counts_full(rows: list[dict[str, Any]], column: str) -> list[dict[str, Any]]:
    """Every group in the answer's rows, largest first. The fact pack keeps only
    the head of this (a prompt has to stay short); a CHART must never be built
    from that slice — five of twelve groups drawn under a title that computes a
    share is a wrong percentage, not a shortened list."""
    counts: dict[str, int] = {}
    for row in rows:
        label = str(row.get(column) or "").strip()
        if label:
            counts[label] = counts.get(label, 0) + 1
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [{"ten": name, "gia_tri": value} for name, value in ordered]


def _group_counts(rows: list[dict[str, Any]], column: str) -> tuple[list[dict[str, Any]], int]:
    ordered = group_counts_full(rows, column)
    return ordered[:5], len(ordered)


def build_fact_pack(
    *,
    question: str,
    summary: str,
    scope: str,
    tags: dict[str, str],
    rows: list[dict[str, Any]],
    columns: list[str],
    breakdown: tuple[list[dict[str, Any]], str, str, str] | None = None,
    ratio_breakdown: tuple[list[dict[str, Any]], str, str, str, str] | None = None,
) -> dict[str, Any] | None:
    """Compute every number the model is allowed to say. Returns None when the
    answer is too thin to analyse."""
    shape = tags.get("pmo_shape") or ""
    if not rows:
        return None

    pack: dict[str, Any] = {
        "cau_hoi": question,
        "dang_ket_qua": shape,
        "pham_vi": scope,
        "ket_luan": summary,
    }

    if shape in ("count_by_dim", "ratio_by_dim"):
        dim_col = next((col for col in columns if isinstance(rows[0].get(col), str)), None)
        val_col = next(
            (col for col in columns if col != dim_col and _num(rows[0].get(col)) is not None), None
        )
        if not dim_col or not val_col:
            return None
        values = [(str(row.get(dim_col) or ""), _num(row.get(val_col))) for row in rows]
        values = [(name, value) for name, value in values if name and value is not None]
        if len(values) < 2:
            return None
        is_ratio = val_col.endswith("_ratio")
        total = sum(value for _name, value in values)
        ranked = sorted(values, key=lambda item: -item[1])
        pack["so_nhom"] = len(values)
        if not is_ratio:
            pack["tong_gia_tri"] = int(total) if float(total).is_integer() else total
            pack["tong_top3"] = int(sum(value for _n, value in ranked[:3]))
        pack["xep_hang_cao"] = [
            {
                "ten": name,
                "gia_tri": f"{value * 100:.1f}".replace(".", ",") + "%" if is_ratio else int(value),
                **({} if is_ratio or not total else {"ty_trong_pct": _pct(value, total)}),
            }
            for name, value in ranked[:3]
        ]
        pack["xep_hang_thap"] = [
            {"ten": name, "gia_tri": f"{value * 100:.1f}".replace(".", ",") + "%" if is_ratio else int(value)}
            for name, value in ranked[-1:]
        ]
    elif shape == "detail":
        pack["tong_hang_muc"] = len(rows)
        task_codes = {row.get("task_code") for row in rows if row.get("task_code")}
        if task_codes:
            pack["tong_nhiem_vu"] = len(task_codes)
        distribution: dict[str, list[dict[str, Any]]] = {}
        group_totals: dict[str, int] = {}
        for key, column in (
            ("theo_ban", "lead_department"),
            ("theo_nhom_cong_viec", "task_group_name"),
            ("theo_loai", "task_type_name"),
            ("theo_trang_thai", "task_status"),
            ("theo_tinh_trang_han", "tinh_trang_han"),
        ):
            if column not in columns:
                continue
            entries, total_groups = _group_counts(rows, column)
            if len(entries) > 1:
                distribution[key] = entries
                group_totals[key] = total_groups
        if not distribution:
            return None
        pack["phan_bo"] = distribution
        pack["so_nhom_moi_cach_chia"] = group_totals
    elif shape == "entity_summary":
        # One entity, several measures — the measures themselves are the material,
        # so this shape needs no derived breakdown.
        from pmo_narrative import _ENTITY_SUMMARY_LABELS as ENTITY_LABELS

        row = rows[0]
        entries = [
            {"ten": ENTITY_LABELS[col], "gia_tri": int(value)}
            for col in columns
            if col in ENTITY_LABELS and (value := _num(row.get(col))) is not None
        ]
        if len(entries) < 2:
            return None
        entity = next((str(row[col]) for col in columns if isinstance(row.get(col), str)), "")
        if entity:
            pack["doi_tuong"] = entity
        pack["phan_bo"] = {"theo_chi_so": entries}
        pack["so_nhom_moi_cach_chia"] = {"theo_chi_so": len(entries)}
    else:
        # scalar_count / ratio / distinct_count — one row of
        # aggregates, so the only material for analysis is the derived breakdown.
        numbers = {
            col: (int(value) if float(value).is_integer() else round(value, 4))
            for col in columns
            if (value := _num(rows[0].get(col))) is not None
        }
        if not numbers:
            return None
        pack["chi_so"] = numbers
        if not breakdown and not ratio_breakdown:
            return None

    if ratio_breakdown:
        ratio_rows, ratio_dim, ratio_col, den_col, ratio_label = ratio_breakdown
        ranked_ratio = sorted(
            (
                {
                    "ten": str(row.get(ratio_dim) or ""),
                    "ty_le": f"{float(row[ratio_col]) * 100:.1f}".replace(".", ",") + "%",
                    "mau_so": int(_num(row.get(den_col)) or 0),
                    "_sort": float(row[ratio_col]),
                }
                for row in ratio_rows
                if _num(row.get(ratio_col)) is not None and str(row.get(ratio_dim) or "")
            ),
            key=lambda item: -item["_sort"],
        )
        entries = [
            {key: value for key, value in item.items() if key != "_sort"} for item in ranked_ratio
        ]
        if len(entries) > 1:
            key = _PACK_KEYS.get(ratio_dim, "theo_ban")
            pack.setdefault("ty_le_theo_nhom", {})[key] = entries[:5]
            pack.setdefault("so_nhom_moi_cach_chia", {})[key] = len(entries)
            # The tail matters on a ratio: a 100% group of 2 tasks is not news.
            pack["nhom_mau_nho"] = [item["ten"] for item in entries if item["mau_so"] < 5][:5]

    if breakdown:
        break_rows, dim_col, value_col, dim_label = breakdown
        entries = [
            {"ten": str(row.get(dim_col) or ""), "gia_tri": int(_num(row.get(value_col)) or 0)}
            for row in break_rows
        ]
        entries = [item for item in entries if item["ten"]]
        if len(entries) > 1:
            key = _PACK_KEYS.get(dim_col, "theo_ban")
            pack.setdefault("phan_bo", {})[key] = entries[:5]
            pack.setdefault("so_nhom_moi_cach_chia", {})[key] = len(entries)

    return pack


def allowed_numbers(pack: dict[str, Any]) -> set[str]:
    """Every numeric token the model may reuse — both as written in the pack and
    without Vietnamese thousand separators."""
    raw = json.dumps(pack, ensure_ascii=False)
    tokens = set(re.findall(r"\d+(?:[.,]\d+)?", raw))
    for token in list(tokens):
        tokens.add(token.replace(".", "").replace(",", "."))
        tokens.add(token.replace(".", ""))
    return tokens


def _digits(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)?", text))


def _line_ok(text: str, allowed: set[str]) -> bool:
    if not text or len(text.split()) > _MAX_WORDS:
        return False
    lowered = text.lower()
    if any(term in lowered for term in _FOREIGN_TERMS):
        logger.warning("pmo_analysis_vocab_rejected")
        return False
    unknown = {
        token
        for token in _digits(text)
        if token not in allowed and token.replace(".", "").replace(",", ".") not in allowed
    }
    if unknown:
        logger.warning("pmo_analysis_digit_rejected tokens=%s", sorted(unknown))
        return False
    return True


async def _call_llm(payload: str) -> str:
    from llm import generate_text_sync

    return await asyncio.to_thread(
        generate_text_sync,
        kind="insight",
        system_prompt=PMO_ANALYSIS_SYSTEM_PROMPT,
        user_prompt=payload,
        temperature=0.2,
        max_output_tokens=900,
    )


async def analyze(pack: dict[str, Any]) -> dict[str, Any] | None:
    """Return {"trends", "causes", "actions"} or None (keep the deterministic answer)."""
    if not getattr(settings, "PMO_ANALYSIS_ENABLED", False) or not pack:
        return None
    # The pack is derived from the rows, so identical facts → identical analysis.
    # Keyed by prompt version + CACHE_KEY_VERSION (inside get_named_cache_key).
    cache_payload = {"prompt": PMO_ANALYSIS_PROMPT_VERSION, "pack": pack}
    try:
        from cache import get_named_cache, set_named_cache

        cached = get_named_cache("pmo_analysis", cache_payload)
        if isinstance(cached, dict):
            return cached or None
    except Exception:
        get_named_cache = set_named_cache = None  # type: ignore[assignment]
    try:
        raw = await asyncio.wait_for(
            _call_llm(json.dumps(pack, ensure_ascii=False)), timeout=_TIMEOUT_SECONDS
        )
        start, end = raw.find("{"), raw.rfind("}")
        parsed = json.loads(raw[start : end + 1])
    except Exception:
        logger.warning("pmo_analysis_failed; deterministic answer kept")
        return None

    allowed = allowed_numbers(pack)
    trends = [
        text
        for item in (parsed.get("trends") or [])[:_MAX_TRENDS]
        if _line_ok(text := str(item or "").strip(), allowed)
    ]
    causes = [
        text
        for item in (parsed.get("causes") or [])[:_MAX_CAUSES]
        if _line_ok(text := str(item or "").strip(), allowed)
    ]
    actions: list[dict[str, Any]] = []
    for item in (parsed.get("actions") or [])[:_MAX_ACTIONS]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        kind = str(item.get("type") or "").strip().lower()
        priority = str(item.get("priority") or "").strip().lower()
        if kind not in _ACTION_TYPES or priority not in _ACTION_PRIORITIES:
            continue
        if not _line_ok(title, allowed):
            continue
        target = item.get("target_id")
        target = str(target).strip() if target not in (None, "") else None
        actions.append({"title": title, "type": kind, "priority": priority, "target_id": target})

    result = (
        {"trends": trends, "causes": causes, "actions": actions} if (trends or actions) else {}
    )
    try:
        if set_named_cache:
            set_named_cache("pmo_analysis", cache_payload, result, int(settings.CACHE_TTL_SECONDS))
    except Exception:
        logger.debug("pmo analysis cache write skipped", exc_info=True)
    return result or None


_DIST_LABELS = {
    "theo_ban": "ban chủ trì",
    "theo_nhom_cong_viec": "nhóm công việc",
    "theo_loai": "loại nhiệm vụ",
    "theo_trang_thai": "trạng thái",
    "theo_tinh_trang_han": "tình trạng hạn",
    "theo_chi_so": "chỉ số",
}
# Which column each distribution key was counted from, so a chart can go back to
# the answer's own rows instead of the five-entry slice kept for the prompt.
_DIST_COLUMNS = {
    "theo_ban": "lead_department",
    "theo_nhom_cong_viec": "task_group_name",
    "theo_loai": "task_type_name",
    "theo_trang_thai": "task_status",
    "theo_tinh_trang_han": "tinh_trang_han",
}
CHART_DIM_KEY = "nhom"
CHART_VALUE_KEY = "so_hang_muc_count"


CHART_RATIO_KEY = "ty_le"


_AGGREGATE_SUFFIX = " còn lại"
# Under this many rows behind it, a percentage is a coincidence, not a rate.
_SMALL_SAMPLE = 5


def is_aggregate_label(label: Any) -> bool:
    """True for the one row that stands for every group the chart did not draw.

    The story layer and the palette both need to recognise it, so the test lives
    next to the function that writes the label rather than as a loose substring
    check at each call site.
    """
    return str(label or "").endswith(_AGGREGATE_SUFFIX)


# A derived chart draws every group it covers and folds only a long tail — the
# card grows to fit the bars, so there is no reason to cut at five. Past
# CHART_VISIBLE + 1 groups the tail becomes one reconciled "còn lại" bar rather
# than disappearing from both the chart and the percentage in its title.
# 30 covers every PMO dimension in full (27 ban is the widest), and the card
# grows to give each bar a 28px band; folding is the safety net for a future
# dimension with more values, not a routine cut.
CHART_VISIBLE = 30
# A ratio chart cannot fold a tail — percentages do not add up — so past this
# many groups it truncates and the description says how many are shown.
CHART_RATIO_MAX = 30


def chart_rows_with_others(
    rows: list[dict[str, Any]],
    *,
    value_key: str,
    dim_key: str,
    dim_label: str,
    top_n: int = CHART_VISIBLE,
    is_ratio: bool = False,
) -> list[dict[str, Any]]:
    """Sort a breakdown and reconcile a count chart with its full population."""
    if top_n < 1:
        return []
    valid: list[tuple[str, float]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        label = str(row.get(dim_key) or "").strip()
        value = _num(row.get(value_key))
        if label and value is not None:
            valid.append((label, value))
    ordered = sorted(valid, key=lambda item: (-item[1], item[0]))
    if not ordered:
        return []

    def _row(label: str, value: float) -> dict[str, Any]:
        rendered = int(value) if value.is_integer() else value
        return {dim_key: label, value_key: rendered}

    if is_ratio or len(ordered) <= top_n + 1:
        return [_row(label, value) for label, value in ordered[: (top_n if is_ratio else len(ordered))]]

    visible = ordered[:top_n]
    remaining = ordered[top_n:]
    remainder = sum(value for _label, value in remaining)
    return [
        *[_row(label, value) for label, value in visible],
        _row(f"{len(remaining)} {dim_label}{_AGGREGATE_SUFFIX}", remainder),
    ]


def ratio_chart_from_pack(
    pack: dict[str, Any],
    rows: list[dict[str, Any]],
    dim_col: str,
    ratio_col: str,
    den_col: str = "",
) -> tuple[list[dict[str, Any]], str, int, int] | None:
    """Rows for a ratio breakdown chart — (rows, dimension label, total groups,
    groups shown on a small sample).

    Plots the raw ratio column so the unit family (…_ratio → %) still applies.
    Ties are broken by the DENOMINATOR, largest first: when nine departments all
    sit at 100%, which eight get drawn should be decided by how much work each
    percentage stands on, not by the alphabet.
    """
    label_key = next(iter(pack.get("ty_le_theo_nhom") or {}), None)
    if not label_key:
        return None
    ordered = sorted(
        (row for row in rows if _num(row.get(ratio_col)) is not None and row.get(dim_col)),
        key=lambda row: (-float(row[ratio_col]), -(_num(row.get(den_col)) or 0), str(row[dim_col])),
    )
    if len(ordered) < 2:
        return None
    visible = ordered[:CHART_RATIO_MAX]
    chart_rows = [
        {CHART_DIM_KEY: str(row[dim_col]), ratio_col: float(row[ratio_col])} for row in visible
    ]
    small_sample = sum(
        1 for row in visible if den_col and (_num(row.get(den_col)) or 0) < _SMALL_SAMPLE
    )
    return chart_rows, _DIST_LABELS.get(label_key, "ban chủ trì"), len(ordered), small_sample


def chart_from_pack(
    pack: dict[str, Any],
    *,
    breakdown: tuple[list[dict[str, Any]], str, str, str] | None = None,
    source_rows: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], str, int] | None:
    """Rows for a chart on an answer that has none — (rows, dimension label, total
    groups). Charts the same dimension the analysis was written from, but counted
    over ``source_rows`` — the answer's own rows — so the bars cover the whole
    population instead of the head the prompt was given."""
    distribution = pack.get("phan_bo") or {}
    totals = pack.get("so_nhom_moi_cach_chia") or {}
    best = max(
        (key for key in distribution if key in _DIST_LABELS),
        key=lambda key: (len(distribution[key]), -list(_DIST_LABELS).index(key)),
        default=None,
    )
    if not best:
        return None
    dim_label = _DIST_LABELS[best]
    if breakdown and _PACK_KEYS.get(breakdown[1]) == best:
        source_rows, dim_col, value_col, breakdown_label = breakdown
        chart_rows = chart_rows_with_others(
            source_rows,
            value_key=value_col,
            dim_key=dim_col,
            dim_label=breakdown_label,
        )
        rows = [
            {CHART_DIM_KEY: str(row[dim_col]), CHART_VALUE_KEY: row[value_col]}
            for row in chart_rows
        ]
        total_groups = len(
            {
                str(row.get(dim_col) or "").strip()
                for row in source_rows
                if str(row.get(dim_col) or "").strip() and _num(row.get(value_col)) is not None
            }
        )
    else:
        column = _DIST_COLUMNS.get(best)
        entries = distribution[best]
        if source_rows and column:
            full = group_counts_full(source_rows, column)
            if len(full) >= len(entries):
                entries = full
        chart_rows = chart_rows_with_others(
            entries,
            value_key="gia_tri",
            dim_key="ten",
            dim_label=dim_label,
        )
        rows = [
            {CHART_DIM_KEY: item["ten"], CHART_VALUE_KEY: item["gia_tri"]} for item in chart_rows
        ]
        total_groups = max(len(entries), int(totals.get(best) or 0))
    if len(rows) < 2:
        return None
    return rows, dim_label, total_groups
