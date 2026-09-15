"""Shared digit-fabrication gate.

A safety net for any surface where an LLM narrates over already-computed
numbers: if the LLM's text contains a long digit run that cannot be traced to
any of the real values it was given, the text is treated as fabricated and the
caller should fall back to a deterministic alternative (fail-loud-safe).

Only "large" numbers (money / big counts) are gated — short digit runs (years,
percentages, small counts) stay under the threshold, so the gate never
over-rejects a legit reformat; it only catches fabricated figures like an
invented revenue. Matching is substring-based (not exact-equality) so a
legitimate re-format of an allowed value (a trailing ".00", a different
thousands separator) is never mistaken for a fabrication.

Extracted from dashboard_summary.py so other narrative surfaces (insight.py)
can reuse the identical gate instead of re-implementing it.
"""

from __future__ import annotations

import re
from typing import Any

# A run of digits, allowing thousand/decimal separators between them.
DIGIT_RUN = re.compile(r"\d[\d.,\s ]*\d|\d")
# Only gate "large" numbers (money / big counts). Years (2026) and percentages
# (87, 21.5) stay under this threshold, so the gate never over-rejects a legit
# reformat — it only catches fabricated figures like an invented revenue.
MIN_GATED_DIGITS = 5


def digits(text: Any) -> str:
    """Digit-only form of already-formatted text (strip everything but 0-9)."""
    return re.sub(r"\D", "", str(text or ""))


def digits_from_number(value: Any) -> str:
    """Digit-only form of a raw int/float, truncated to its integer part.

    Avoids a subtle trap: str(300000.0) == "300000.0", so naively stripping
    non-digits from the stringified float would splice the ".0" into the run
    and produce "3000000" (wrong) instead of "300000".
    """
    if isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)):
        return str(int(abs(value)))
    return ""


def find_fabricated_digit_run(
    text: str, allowed_parts: list[str], *, min_digits: int = MIN_GATED_DIGITS
) -> str | None:
    """Return the first >=min_digits-digit run in `text` that is not a substring
    of any allowed part, or None if `text` is clean.

    ``min_digits`` lets a workspace whose numbers are all small (a task tracker
    counts in the hundreds, not in millions) gate harder than the default, which
    is tuned for money."""
    for match in DIGIT_RUN.finditer(str(text or "")):
        run = digits(match.group())
        if len(run) >= min_digits and not any(run in part for part in allowed_parts):
            return run
    return None
