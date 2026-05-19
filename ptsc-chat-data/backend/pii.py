"""PII detection and masking.

Two modes:
  - detect: return list of (start, end, type) spans without mutating text
  - mask: replace each PII span with "***" (or type-specific placeholder)

Patterns are regex-first. Vietnamese-specific patterns:
  - CCCD/CMND: 9 or 12 consecutive digits (matches both old 9-digit CMND and new 12-digit CCCD)
  - VN phone: 10 digits starting with 0 or +84, various formats
  - Tax code (mã số thuế): 10 or 13 digits, often hyphenated (0123456789 or 0123456789-001)

Generic patterns: email, credit card (Luhn not checked — pattern only), IP v4, IBAN.

Standards: NĐ13/2023/NĐ-CP Art.16 (processing sensitive data), GDPR principle 5(1)(c).
"""
from __future__ import annotations

import re
from typing import Literal, NamedTuple


class Span(NamedTuple):
    start: int
    end: int
    pii_type: str


# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    # Email — must come before generic digit patterns
    ("EMAIL", re.compile(
        r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"
    )),

    # IBAN — 2 letters + 2 digits + up to 30 alphanumeric chars
    ("IBAN", re.compile(
        r"\b[A-Z]{2}\d{2}[A-Z0-9]{4,30}\b"
    )),

    # IPv4 — before digit-only patterns
    ("IP_ADDRESS", re.compile(
        r"\b(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\b"
    )),

    # VN phone: starts with +84 or 0, total 10–11 significant digits with optional separators.
    # Must come before VN_TAX_CODE and VN_ID so phone numbers aren't swallowed as tax/ID.
    # Pattern: (+84 | 0) then groups summing to ~9 more digits.
    ("VN_PHONE", re.compile(
        r"(?<!\d)(?:\+84[ \-]?|0)(?:\d[ \-]?){8,9}\d(?!\d)"
    )),

    # VN tax code: 10 digits optionally followed by hyphen + 3 digits.
    # Must come before VN_ID (12-digit) so 10-digit runs aren't partially matched by VN_ID.
    ("VN_TAX_CODE", re.compile(
        r"(?<!\d)\d{10}(?:-\d{3})?(?!\d)"
    )),

    # VN CCCD (12 digits) / CMND (9 digits) — standalone digit runs
    ("VN_ID", re.compile(
        r"(?<!\d)(?:\d{12}|\d{9})(?!\d)"
    )),

    # Credit card — 13–19 digits, optionally space/hyphen separated.
    # Listed last because the loose pattern can over-match; earlier patterns get priority.
    ("CREDIT_CARD", re.compile(
        r"\b(?:\d[ \-]?){13,19}\b"
    )),
]

# Replacement placeholders per type (used in mask mode)
_MASK: dict[str, str] = {
    "EMAIL": "[EMAIL]",
    "CREDIT_CARD": "[CARD]",
    "IBAN": "[IBAN]",
    "VN_ID": "[ID]",
    "VN_TAX_CODE": "[TAX]",
    "VN_PHONE": "[PHONE]",
    "IP_ADDRESS": "[IP]",
}


# ---------------------------------------------------------------------------
# Core API
# ---------------------------------------------------------------------------

def detect(text: str) -> list[Span]:
    """Return all PII spans in text, sorted by start position.

    Overlapping spans: later-added patterns don't overwrite earlier matches
    at the same position — first match wins.
    """
    if not text:
        return []

    occupied: set[int] = set()
    spans: list[Span] = []

    for pii_type, pattern in _PATTERNS:
        for m in pattern.finditer(text):
            s, e = m.start(), m.end()
            # Skip if any position in this span is already claimed
            if any(i in occupied for i in range(s, e)):
                continue
            spans.append(Span(s, e, pii_type))
            occupied.update(range(s, e))

    return sorted(spans, key=lambda sp: sp.start)


def mask(text: str, placeholder: str | None = None) -> str:
    """Return text with all PII spans replaced.

    If placeholder is given, every PII span is replaced with that string.
    Otherwise each span is replaced with its type-specific placeholder (e.g. "[EMAIL]").
    """
    if not text:
        return text

    spans = detect(text)
    if not spans:
        return text

    # Rebuild string right-to-left to preserve offsets
    chars = list(text)
    for span in reversed(spans):
        repl = placeholder if placeholder is not None else _MASK.get(span.pii_type, "***")
        chars[span.start:span.end] = list(repl)

    return "".join(chars)


def has_pii(text: str) -> bool:
    """Return True if any PII is detected in text."""
    return bool(detect(text))


# ---------------------------------------------------------------------------
# LLM-based fallback (stub — used only when regex returns no matches)
# ---------------------------------------------------------------------------

def detect_with_llm_fallback(text: str, *, force_llm: bool = False) -> list[Span]:
    """Detect PII using regex first; optionally fall back to LLM for unknowns.

    LLM fallback uses a cheap model (Haiku 4.5) and is on-demand only.
    Only called when force_llm=True or when regex finds nothing suspicious but
    the text contains patterns that look like structured data (digits, @, etc.).

    Note: LLM fallback is approximate — high recall, lower precision.
    Not suitable for compliance-critical masking without human review.
    """
    regex_spans = detect(text)

    should_fallback = force_llm or (
        not regex_spans
        and bool(re.search(r"[\d@]{5,}", text))
    )

    if not should_fallback:
        return regex_spans

    try:
        llm_spans = _llm_detect(text)
    except Exception:
        return regex_spans

    # Merge: LLM spans that don't overlap with regex spans
    occupied = set()
    for sp in regex_spans:
        occupied.update(range(sp.start, sp.end))

    merged = list(regex_spans)
    for sp in llm_spans:
        if not any(i in occupied for i in range(sp.start, sp.end)):
            merged.append(sp)
            occupied.update(range(sp.start, sp.end))

    return sorted(merged, key=lambda s: s.start)


def _llm_detect(text: str) -> list[Span]:
    """Call LLM to identify PII spans. Returns empty list on any error."""
    import json
    try:
        from openai import OpenAI
    except ImportError:
        return []

    from config import settings

    client = OpenAI()
    prompt = (
        "You are a PII detector. Given the following text, return a JSON array of objects "
        'with keys "start" (int), "end" (int), "type" (string). '
        "Types: EMAIL, CREDIT_CARD, VN_ID, VN_PHONE, VN_TAX_CODE, IP_ADDRESS, IBAN, OTHER_PII. "
        "Return only valid JSON, no explanation.\n\nText:\n" + text
    )
    resp = client.chat.completions.create(
        model=settings.SAVING_MODEL,
        messages=[{"role": "user", "content": prompt}],
        extra_body={"max_completion_tokens": 512},
        temperature=0,
    )
    raw = (resp.choices[0].message.content or "").strip()
    try:
        items = json.loads(raw)
    except Exception:
        return []
    spans = []
    for item in items:
        try:
            spans.append(Span(int(item["start"]), int(item["end"]), str(item["type"])))
        except (KeyError, ValueError, TypeError):
            continue
    return spans
