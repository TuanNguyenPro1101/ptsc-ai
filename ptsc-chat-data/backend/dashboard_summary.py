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
_CAUSAL_CLAIM = re.compile(r"\b(do|bởi|nguyên nhân(?: là)?|vì)\b", re.IGNORECASE)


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
        entity = ((card.get("drill_context") or {}).get("entity") or {}) if isinstance(card.get("drill_context"), dict) else {}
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
        entity_value = str(entity.get("value") or "").strip()
        entity_label = str(entity.get("label") or "").strip()
        if entity_value or entity_label:
            entry["entity"] = {"value": entity_value or None, "label": entity_label or None}
        payload.append(entry)
    return payload


def _fallback_summary(cards: list[dict[str, Any]]) -> str:
    valued = [c for c in cards if c.get("value") is not None]
    if not valued:
        return "Chưa đủ dữ liệu để tạo tóm tắt tổng quan. Hãy nhập dữ liệu để ORCA phân tích."
    partial = [c for c in valued if str(c.get("state")) == "partial"]
    locked = [c for c in cards if str(c.get("state")) == "locked"]
    top_attention = partial[:2] or locked[:2]
    attention_text = ", ".join(
        f"{c.get('label')} {_um_display(c)}".strip()
        for c in top_attention
        if _um_display(c)
    )
    highlights = ", ".join(
        f"{c.get('label')} {_um_display(c)}".strip()
        for c in valued[:2]
        if _um_display(c)
    )
    if attention_text:
        return (
            f"Cần ưu tiên rà soát {attention_text} vì dashboard đang ghi nhận trạng thái dữ liệu chưa trọn vẹn. "
            f"Các chỉ số còn lại vẫn đang bám theo metric path xác định, nổi bật gồm {highlights}. "
            "Bước tiếp theo là kiểm tra các batch import hoặc dòng dữ liệu liên quan trước khi chốt quyết định vận hành."
        )
    return (
        f"Bảng điều khiển hiện đã tính được {len(valued)} chỉ số chính, nổi bật gồm {highlights}. "
        "Bước tiếp theo là rà lại các KPI biến động mạnh nhất để xác nhận nguyên nhân trước khi hành động."
    )


def _has_entity_support(cards: list[dict[str, Any]]) -> bool:
    for card in cards:
        drill_context = card.get("drill_context") or {}
        if not isinstance(drill_context, dict):
            continue
        entity = drill_context.get("entity") or {}
        if not isinstance(entity, dict):
            continue
        if str(entity.get("value") or "").strip() or str(entity.get("label") or "").strip():
            return True
    return False


def _has_unsupported_causal_claim(summary: str, *, cards: list[dict[str, Any]]) -> bool:
    if _has_entity_support(cards):
        return False
    return bool(_CAUSAL_CLAIM.search(summary))


def generate_summary_text(cards: list[dict[str, Any]], *, template: str) -> str:
    return generate_summary_payload(cards, template=template)["summary"]


def generate_summary_payload(cards: list[dict[str, Any]], *, template: str) -> dict[str, str]:
    valued = [c for c in cards if c.get("value") is not None]
    if not valued:
        return {"summary": _fallback_summary(cards), "source": "deterministic"}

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
        return {"summary": _fallback_summary(cards), "source": "deterministic"}

    cleaned = _clean(raw)
    if not cleaned:
        return {"summary": _fallback_summary(cards), "source": "deterministic"}
    fabricated = _fabricated_number(cleaned, _allowed_digit_parts(cards))
    if fabricated:
        logger.warning(
            "dashboard_summary rejected (fabricated number %s not in card values); using fallback",
            fabricated,
        )
        return {"summary": _fallback_summary(cards), "source": "deterministic"}
    if _has_unsupported_causal_claim(cleaned, cards=cards):
        logger.warning("dashboard_summary rejected (unsupported causal claim without entity support); using fallback")
        return {"summary": _fallback_summary(cards), "source": "deterministic"}
    return {"summary": cleaned, "source": "ai"}


def resolve_dashboard_summary(
    *,
    org_id: str,
    import_key: str | None,
    cards: list[dict[str, Any]],
    template: str,
) -> tuple[str, str]:
    # Fold the prompt version into the cache key so a prompt change regenerates.
    cache_key = f"{DASHBOARD_SUMMARY_PROMPT_VERSION}|{str(import_key or 'no-import')}"
    try:
        cached = dashboard_summary_store.get_cached_summary(org_id)
    except Exception as exc:
        logger.warning("dashboard_summary cache read failed: %s", exc)
        cached = None
    if cached and cached.get("import_key") == cache_key and str(cached.get("summary") or "").strip():
        return str(cached["summary"]), "ai"

    payload = generate_summary_payload(cards, template=template)
    summary = str(payload.get("summary") or "")
    source = str(payload.get("source") or "deterministic")
    if source == "ai":
        try:
            dashboard_summary_store.upsert_summary(org_id, import_key=cache_key, summary=summary)
        except Exception as exc:
            logger.warning("dashboard_summary cache write failed: %s", exc)
    return summary, source
