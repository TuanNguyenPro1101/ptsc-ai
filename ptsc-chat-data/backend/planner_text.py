"""Pure text + SQL helpers used by the planner pipeline.

No domain knowledge; no DB / LLM / cache dependencies. Importable from any
planner-* module without cycle risk. See `docs/refactor/planner-split-plan.md`.
"""

from __future__ import annotations

import re
import unicodedata


def normalize_text(text: str) -> str:
    """Lowercase + Vietnamese-accent stripped form for keyword matching."""
    lowered = (text or "").lower()
    decomposed = unicodedata.normalize("NFKD", lowered)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.replace("đ", "d").replace("ð", "d")


def normalize_compact(text: str) -> str:
    """`normalize_text` + drop `?` + collapse whitespace."""
    compact = normalize_text(text).replace("?", "")
    compact = re.sub(r"\s+", " ", compact).strip()
    return compact


def match_text(text: str) -> str:
    """Return the original text plus its accent-stripped form (newline-joined).

    Used by demo detectors / pattern matchers so that one ``re.search`` covers
    both accented and unaccented user input variants.
    """
    normalized = normalize_text(text)
    if normalized == (text or "").lower():
        return text or ""
    return f"{text or ''}\n{normalized}"


def normalize_fields(fields: list[str]) -> list[str]:
    """Strip + dedupe a list of field names preserving first-seen order."""
    cleaned: list[str] = []
    for field in fields:
        value = str(field).strip()
        if value and value not in cleaned:
            cleaned.append(value)
    return cleaned


def sql_safe(value: str) -> str:
    """Escape single quotes for embedding into SQL string literals."""
    return value.replace("'", "''")


def time_bucket(date_expr: str, grain: str) -> str:
    """SQL fragment that buckets ``date_expr`` to month / quarter / year.

    Returns an empty string for unknown grains so callers can guard with ``if``.
    Uses the dialect layer to produce native SQL for both SQLite and Postgres.
    """
    from sql_dialect import month_bucket, quarter_bucket, year_bucket

    if grain == "month":
        return month_bucket(date_expr)
    if grain == "quarter":
        return quarter_bucket(date_expr)
    if grain == "year":
        return year_bucket(date_expr)
    return ""


__all__ = [
    "match_text",
    "normalize_compact",
    "normalize_fields",
    "normalize_text",
    "sql_safe",
    "time_bucket",
]
