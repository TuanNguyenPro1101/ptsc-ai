# ADR-001: Cache key versioning protocol

- **Status:** Accepted
- **Date:** 2026-05-17 (codified retroactively; protocol in force since v1)
- **Deciders:** Brian Nguyen

## Context

ORCA caches expensive results at three layers:

1. **Query SQL/result cache** — keyed by question + session context (`backend/cache.py`, `diskcache`)
2. **LLM insight payload cache** — keyed by question + sql + rows + prompt version (`backend/insight.py`, `get_named_cache("insight", ...)`)
3. **Few-shot retrieval / semantic SQL cache** — vector similarity (`backend/learning_store.py`)

Any change to a prompt, KPI formula, SQL builder template, persona injection logic, or scoring heuristic risks **silently serving stale cached output** to a user who legitimately re-asks an old question. This was a real bug repeatedly during early development (cached "old" answer hides a new fix).

We need a protocol that makes cache-busting **explicit and auditable**, without resorting to "delete `.cache/` on every deploy" (which throws away genuinely useful cached entries).

## Decision

Maintain **module-level version constants** that are part of the cache key, and bump them **every time semantics change**:

1. **`CACHE_KEY_VERSION`** in `backend/cache.py` — bumped when planner / SQL semantics / KPI formulas change. Current value: `sql-v21-prompts-extracted`.
2. **Per-prompt version constants** in the `backend/prompts/` package (one per prompt file, see ADR-011) — bumped when the prompt text changes:
   - `PLANNER_PROMPT_VERSION` (`backend/prompts/planner.py`)
   - `INSIGHT_PROMPT_VERSION` (`backend/prompts/insight.py`)
   - `CHART_PROMPT_VERSION` (`backend/prompts/charts.py`)
   - `SQL_PROMPT_VERSION` (`backend/prompts/sql.py`)
   - `RAG_RERANK_PROMPT_VERSION` (`backend/prompts/rag.py`)

Naming convention: `<layer>-v<int>-<short-tag>`. The short tag is a slug describing the most recent change ("phase5-personas", "vas-overlay-phase2", etc.). This makes `git log -p backend/cache.py` self-documenting.

Bumping is a deliberate code change committed alongside the semantic change it invalidates — never a runtime config knob.

The persona id is also folded into the insight cache key via `_build_generation_cache_key(persona_id=...)` so that switching persona returns a fresh narrative without flushing all entries.

## Consequences

**Positive:**
- Cache misses become explicit decisions, not accidents
- A reviewer of a PR that changes prompt/SQL semantics can grep for a matching cache version bump
- Stale answers cannot survive a planner change that ships through the normal review path
- The version slug history in git log doubles as a changelog for semantic changes

**Negative / cost:**
- Easy to **forget** the bump when the change is subtle (e.g., changing a formula default in `metric_registry.py`). Mitigation: CLAUDE.md and QUICK_REF.md both list "bump CACHE_KEY_VERSION" as a critical rule.
- Bumping invalidates *all* entries in that layer, including ones unaffected by the change. Cache miss storm is small (single-tenant, low traffic) and re-warms in minutes.

**Neutral / future work:**
- Per-metric or per-template cache key dimensions would allow finer-grained invalidation but add complexity not yet justified.
- A pre-commit hook that detects edits to planner / insight / metric_registry without a matching version bump would close the "forget to bump" loophole. Deferred.

## Alternatives considered

1. **TTL-only invalidation** — let cache entries expire naturally. Rejected: TTLs long enough to be useful (hours) are too long for "user asks again right after we fixed it" cases.
2. **Hash the entire prompt/SQL builder source code into the cache key** — automatic, but hashes change on whitespace / comment edits, causing spurious cache misses.
3. **Delete `.cache/` on every backend restart** — too aggressive; throws away cross-session value of the cache.
4. **Single global cache version** — simpler but loses granularity; a planner change would invalidate all insight cache entries unnecessarily.

## References

- `backend/cache.py:9` — `CACHE_KEY_VERSION`
- `backend/prompts/{planner,insight,charts,sql,rag}.py` — per-prompt version constants
- `backend/insight.py` — `_build_generation_cache_key` (consumes `INSIGHT_PROMPT_VERSION` + `persona_id`)
- CLAUDE.md "Critical Rules" — bump rule documented
- docs/QUICK_REF.md "Bust Query Cache" section
- Related: ADR-006 (persona id is part of the cache key), ADR-011 (prompts package layout)
