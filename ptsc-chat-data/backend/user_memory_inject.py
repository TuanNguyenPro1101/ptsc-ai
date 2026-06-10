"""M2: user-memory injection (read-path) — personalize suggestions + default lens.

Activates the M1 per-user capture (``user_memory_store``) into light-touch
personalization:

- ``rank_suggestions`` — reorders a list of suggested questions so the KPIs /
  dimensions a user asks about most bubble up.
- ``preferred_persona`` — the user's most-used narrative lens, to seed a default
  persona when none is explicitly selected.

HARD RULE (enforced by construction): injection NEVER touches a number, SQL, or
KPI *selection*. ``rank_suggestions`` only reorders an existing text list (no
add / drop / edit); ``preferred_persona`` only feeds the narrative-tone persona
ContextVar (personas are documented to never alter SQL/numbers). Every function
is gated by ``USER_MEMORY_INJECT`` and fail-open — any store error degrades to
the non-personalized path. Anonymous users are never personalized.
"""

from __future__ import annotations

import logging
from typing import Any

from config import settings

logger = logging.getLogger(__name__)


def injection_enabled() -> bool:
    """USER_MEMORY_INJECT gate. Tolerates bool or string config values."""
    value = settings.USER_MEMORY_INJECT
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _context_ids(access_context: Any) -> tuple[str, str] | None:
    """(org_id, user_id) for a real signed-in user, else None (skip injection)."""
    if not isinstance(access_context, dict):
        return None
    org_id = str(access_context.get("org_id") or "").strip() or "default"
    user_id = str(access_context.get("user_id") or "").strip()
    if not user_id or user_id == "anonymous":
        return None
    return org_id, user_id


def _affinity_keys(org_id: str, user_id: str, kind: str) -> list[str]:
    """Signal keys for one kind, most-used first. Fail-open → []."""
    try:
        from user_memory_store import list_entries

        entries = [
            e for e in list_entries(org_id=org_id, user_id=user_id)
            if e.get("kind") == kind and e.get("key")
        ]
        entries.sort(
            key=lambda e: (int(e.get("hits") or 0), str(e.get("last_seen_at") or "")),
            reverse=True,
        )
        return [str(e["key"]) for e in entries]
    except Exception:
        logger.debug("user_memory_inject: affinity read failed (fail-open)", exc_info=True)
        return []


def _match_terms_for_key(key: str) -> set[str]:
    """Lowercased strings that signal an affinity key in suggestion text: the raw
    key, its humanized form, and its Vietnamese metric/dimension label (so an
    English key like ``profit`` matches a Vietnamese suggestion 'Lợi nhuận …')."""
    raw = str(key or "").strip().lower()
    if not raw:
        return set()
    terms = {raw, raw.replace("_", " ")}
    try:
        from semantic import field_label

        label = str(field_label(key) or "").strip().lower()
        if label:
            terms.add(label)
    except Exception:
        pass
    return {t for t in terms if t}


def rank_suggestions(suggestions: list[str], *, access_context: Any) -> list[str]:
    """Stable re-rank so suggestions naming a high-affinity KPI/dimension rise.

    Pure reorder — number-invariant. Returns the input unchanged when the flag is
    off, there is no user context, or the user has no affinity yet. Never adds,
    drops, or edits an item; ties and unmatched items keep their original order.
    """
    if not injection_enabled() or not suggestions:
        return suggestions
    ids = _context_ids(access_context)
    if not ids:
        return suggestions
    org_id, user_id = ids
    try:
        keys = (
            _affinity_keys(org_id, user_id, "kpi_affinity")
            + _affinity_keys(org_id, user_id, "dimension_affinity")
        )
        if not keys:
            return suggestions
        # One match-term group per affinity key, kept in most-used-first order.
        groups = [_match_terms_for_key(k) for k in keys]
        unmatched_rank = len(groups)

        def _rank(text: str) -> int:
            low = text.lower()
            for idx, terms in enumerate(groups):
                if any(t in low for t in terms):
                    return idx
            return unmatched_rank

        # Stable: sort by (affinity rank, original index). Matched rise by rank;
        # everything else preserves its original relative order.
        indexed = sorted(enumerate(suggestions), key=lambda p: (_rank(p[1]), p[0]))
        return [s for _, s in indexed]
    except Exception:
        logger.debug("user_memory_inject: rank failed (fail-open)", exc_info=True)
        return suggestions


def preferred_persona(*, access_context: Any) -> str:
    """The user's most-used narrative lens key, or '' (no preference).

    Narrative tone only — never SQL/numbers. Flag-gated + fail-open → ''.
    """
    if not injection_enabled():
        return ""
    ids = _context_ids(access_context)
    if not ids:
        return ""
    org_id, user_id = ids
    keys = _affinity_keys(org_id, user_id, "persona_lens")
    return keys[0] if keys else ""


def resolve_persona_id(explicit_persona_id: str | None, *, access_context: Any) -> str:
    """An explicit user selection always wins; otherwise fall back to the learned
    default lens (tone only). Returns '' for the neutral lens."""
    explicit = str(explicit_persona_id or "").strip()
    if explicit:
        return explicit
    return preferred_persona(access_context=access_context)
