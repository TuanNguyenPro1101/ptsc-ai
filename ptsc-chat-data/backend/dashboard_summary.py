"""AI overview summary for the org dashboard.

Narrates the dashboard's already-computed card values in one short Vietnamese
paragraph. Runs the LLM at most once per import (durable cache keyed on the
org's ``active_imported_at``); regenerates only on re-import. Fail-open on the
hot path — any LLM/cache error falls back to a deterministic summary built from
real card values, never blocking ``build_dashboard``.

Numbers safety: the LLM is fed pre-formatted ``display_value`` strings and told
never to invent a number. A digit gate is the safety net — if the output carries
a long numeric run absent from the card values, the LLM result is discarded and
the deterministic fallback is used instead (fail-loud-safe).
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import dashboard_summary_store
from config import settings
from llm import generate_text_sync
from prompts.dashboard_summary import (
    DASHBOARD_SUMMARY_PROMPT_VERSION,
    DASHBOARD_SUMMARY_SYSTEM_PROMPT,
)

logger = logging.getLogger(__name__)

# A run of digits, allowing thousand/decimal separators between them.
_DIGIT_RUN = re.compile(r"\d[\d.,\s ]*\d|\d")
# Only gate "large" numbers (money / big counts). Years (2026) and percentages
# (87, 21.5) stay under this threshold, so the gate never over-rejects a legit
# reformat — it only catches fabricated figures like an invented revenue.
_MIN_GATED_DIGITS = 5
_MAX_SUMMARY_CHARS = 700


def _digits(text: str) -> str:
    return re.sub(r"\D", "", str(text or ""))


def _um_display(card: dict[str, Any]) -> str:
    unit = card.get("unit_metadata") or {}
    display = str(unit.get("display_value") or "").strip()
    if display:
        return display
    value = card.get("value")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return ""


def _allowed_digit_parts(cards: list[dict[str, Any]]) -> list[str]:
    parts: list[str] = []
    for card in cards:
        unit = card.get("unit_metadata") or {}
        for key in ("display_value", "raw_display_value"):
            digits = _digits(unit.get(key))
            if digits:
                parts.append(digits)
        for key in ("value", "change_abs"):
            value = card.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                parts.append(str(int(abs(value))))
    return [p for p in parts if p]


def _fabricated_number(summary: str, allowed_parts: list[str]) -> str | None:
    for match in _DIGIT_RUN.finditer(summary):
        digits = _digits(match.group())
        if len(digits) >= _MIN_GATED_DIGITS and not any(digits in part for part in allowed_parts):
            return digits
    return None


def _clean(text: str) -> str:
    cleaned = str(text or "").strip()
    if not cleaned:
        return ""
    # Strip code fences / leading bullet or heading markers the model may add.
    cleaned = cleaned.replace("```", " ")
    cleaned = re.sub(r"(?m)^\s*[-*#>]+\s*", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:_MAX_SUMMARY_CHARS].strip()


def _card_payload(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    payload: list[dict[str, Any]] = []
    for card in cards:
        display = _um_display(card)
        entry: dict[str, Any] = {
            "label": str(card.get("label") or ""),
            "display": display,
            "state": str(card.get("state") or ""),
        }
        change_abs = card.get("change_abs")
        if isinstance(change_abs, (int, float)) and not isinstance(change_abs, bool):
            entry["xu_huong"] = "tăng" if change_abs > 0 else ("giảm" if change_abs < 0 else "đi ngang")
            if card.get("comparison_period"):
                entry["so_voi"] = str(card.get("comparison_period"))
        note = str(card.get("state_note") or "").strip()
        if note:
            entry["luu_y"] = note
        payload.append(entry)
    return payload


def _fallback_summary(cards: list[dict[str, Any]]) -> str:
    valued = [c for c in cards if c.get("value") is not None]
    if not valued:
        return "Chưa đủ dữ liệu để tạo tóm tắt tổng quan. Hãy nhập dữ liệu để ORCA phân tích."
    parts = [f"Bảng điều khiển đang theo dõi {len(valued)} chỉ số chính."]
    highlights = ", ".join(
        f"{c.get('label')} {_um_display(c)}".strip()
        for c in valued[:2]
        if _um_display(c)
    )
    if highlights:
        parts.append(f"Một số chỉ số nổi bật: {highlights}.")
    attention = [str(c.get("label")) for c in valued if str(c.get("state")) == "partial"]
    if attention:
        parts.append(f"Cần chú ý: {', '.join(attention[:2])}.")
    return " ".join(parts)


def generate_summary_text(cards: list[dict[str, Any]], *, template: str) -> str:
    valued = [c for c in cards if c.get("value") is not None]
    if not valued:
        return _fallback_summary(cards)

    user_prompt = json.dumps({"template": template, "cards": _card_payload(cards)}, ensure_ascii=False)
    try:
        raw = generate_text_sync(
            kind="dashboard_summary",
            system_prompt=DASHBOARD_SUMMARY_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=0.3,
            max_output_tokens=400,
            timeout=settings.SQL_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # fail-open: never block the dashboard
        logger.warning("dashboard_summary LLM failed; using deterministic fallback: %s", exc)
        return _fallback_summary(cards)

    cleaned = _clean(raw)
    if not cleaned:
        return _fallback_summary(cards)
    fabricated = _fabricated_number(cleaned, _allowed_digit_parts(cards))
    if fabricated:
        logger.warning(
            "dashboard_summary rejected (fabricated number %s not in card values); using fallback",
            fabricated,
        )
        return _fallback_summary(cards)
    return cleaned


def resolve_dashboard_summary(
    *,
    org_id: str,
    import_key: str | None,
    cards: list[dict[str, Any]],
    template: str,
) -> str:
    # Fold the prompt version into the cache key so a prompt change regenerates.
    cache_key = f"{DASHBOARD_SUMMARY_PROMPT_VERSION}|{str(import_key or 'no-import')}"
    try:
        cached = dashboard_summary_store.get_cached_summary(org_id)
    except Exception as exc:
        logger.warning("dashboard_summary cache read failed: %s", exc)
        cached = None
    if cached and cached.get("import_key") == cache_key and str(cached.get("summary") or "").strip():
        return str(cached["summary"])

    summary = generate_summary_text(cards, template=template)
    try:
        dashboard_summary_store.upsert_summary(org_id, import_key=cache_key, summary=summary)
    except Exception as exc:
        logger.warning("dashboard_summary cache write failed: %s", exc)
    return summary
