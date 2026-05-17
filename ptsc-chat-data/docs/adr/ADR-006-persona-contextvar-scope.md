# ADR-006: Persona modulation via narrow ContextVar, insight-only

- **Status:** Accepted
- **Date:** 2026-05-17 (decided during Phase 5 of template enrichment v2)
- **Deciders:** Brian Nguyen

## Context

Each industry template ships 4 personas (CFO, COO, PMO, Sales-equivalent — see `templates/<industry>/personas.yml`). When a user selects a persona in the chat header, the same question should produce a narrative tuned to that role's concerns and vocabulary — CFO gets VAS account references, COO gets operational levers, PMO gets EVM terminology.

Implementation forced three design choices:

1. **Should persona affect SQL?** Different persona, same question → different SQL? E.g., CFO asks "doanh thu tháng này" → returns VAS-flavored breakdown; COO asks the same → returns project-level breakdown.

2. **How is the active persona passed from HTTP handler to the deep insight prompt builder?** Options: thread through every function signature (`generate_insight_payload(..., persona_id=None)`), inject via existing `RequestContext` dataclass (currently `frozen=True`), or use a narrow ContextVar.

3. **How to handle persona in the insight cache?** Different persona → different narrative → different cache entry, or cache the raw insight payload and post-process per persona?

## Decision

1. **Persona affects narrative tone only, never SQL or numbers.** The persona hint is added to the insight LLM user payload; the prompt explicitly forbids changing facts: *"Persona chỉ là hint phong cách — KHÔNG đổi sự kiện hay con số"*. SQL stays driven by deterministic templates + metric registry (ADR-002).

2. **Use a narrow ContextVar** in `backend/personas.py`:
   - `_CURRENT_PERSONA_ID: ContextVar[str]` — module-private state
   - `set_current_persona_id(id) -> Token` / `reset_current_persona_id(token)` — explicit set/reset
   - `persona_scope(id)` — `@contextmanager` for try/finally usage
   - `get_current_persona_hint(template_slug)` — resolution helper that returns `{id, label, narrative_style, focus}` or `None`
   
   In `backend/main.py`, both `/api/query` and `/api/query/stream` set the scope from `req.persona_id` in a try/finally that wraps the entire request handling. ContextVar propagates through `await`s and into the SSE async generator.

3. **Cache key includes `persona_id`** via `_build_generation_cache_key(persona_id=...)` in `insight.py`. CFO and COO answers to the same question coexist as distinct cache entries.

The `INSIGHT_PROMPT_VERSION` was bumped `insight-v6-derived-facts-linter` → `insight-v7-persona-hint` (per ADR-001).

## Consequences

**Positive:**
- Persona is opt-in: when no persona set, insight runs in neutral executive mode — backward compatible
- Insight generator stays oblivious to HTTP / Pydantic / request boundaries; reads ContextVar via `_resolve_persona_hint_for_request()` helper wrapped in try/except (testable in isolation)
- SQL determinism preserved → exact same rows for CFO and COO, only the narrative differs → easy auditability
- Cache key separation means switching persona returns a fresh narrative without flushing existing entries
- Zero touch to the existing `RequestContext` dataclass; no breaking change to any handler

**Negative / cost:**
- ContextVar is invisible in function signatures → less obvious to a new reader than explicit param passing. Mitigated by docs in `personas.py` and the helper `get_current_persona_hint(template_slug)` being the single read site
- Persona id only goes through the insight pipeline today; if we ever want persona-aware chart formatting or persona-aware SQL filters, more wiring is needed
- The "persona never changes SQL" rule depends on prompt discipline — a future prompt edit could violate it. Mitigation: the system prompt explicitly forbids it, and the cache key including persona_id wouldn't *prevent* a persona-divergent SQL, just cache it separately

**Neutral / future work:**
- Server-side persona preference per user (`org_members.preferred_persona_id`) would survive across browsers. Currently lives in `localStorage['ptsc_persona_id']`.
- Persona-aware default time period (`personas.yml` already declares `default_period`) is loaded but not yet used by the planner. Easy follow-up.
- A frontend prompt-preview mode showing "this is what the CFO would say" — nice-to-have.

## Alternatives considered

1. **Add `persona_id` field to `RequestContext` dataclass** — would require unfreezing the dataclass + updating all `RequestContext()` construction sites. Higher blast radius.
2. **Thread `persona_id` through every function signature** — clean but touches ~10 functions in the insight pipeline. Bloats signatures for an optional, mostly-unused param.
3. **Persona changes SQL** — e.g., COO sees ops-relevant filters auto-applied. Rejected for v1: confuses "what did I ask for" vs "what did the system decide to filter". Could be added later via persona-aware default dimensions in the planner.
4. **Post-process the cached insight per persona** — would let one cache entry serve all personas. Rejected: the LLM is much better at integrating persona context up-front than at re-styling post-hoc.

## References

- `backend/personas.py` — loader + ContextVar + scope helpers
- `backend/insight.py` — `_resolve_persona_hint_for_request`, `_build_generation_cache_key(persona_id=...)`, `INSIGHT_PROMPT_VERSION = "insight-v7-persona-hint"`
- `backend/main.py` — `persona_scope` wired in `/api/query` and `/api/query/stream`
- `templates/<industry>/personas.yml` — 4 personas per template (12 total)
- `frontend/src/components/PersonaSelector.tsx` — dropdown writes `localStorage['ptsc_persona_id']`
- `tests/backend/test_personas.py`
- Related: ADR-001 (cache key includes persona_id), ADR-002 (metric registry stays the canonical SQL source)
