# ADR-011: Centralized `backend/prompts/` package, one prompt per file

- **Status:** Accepted
- **Date:** 2026-05-17
- **Deciders:** Brian Nguyen

## Context

LLM prompts had grown inline across 4 backend modules:

- `planner.py` — `PLANNER_SYSTEM_PROMPT` (~10 lines)
- `insight.py` — `INSIGHT_SYSTEM_PROMPT` (~40 lines), `CHART_SYSTEM_PROMPT` (~30 lines), `INSIGHT_EVIDENCE_APPEND` (~25 lines)
- `sql_engine.py` — `SQL_SYSTEM_PROMPT` (~55 lines with placeholders)
- `rag_reranker.py` — `_SYSTEM_PROMPT` + `_RERANK_PROMPT`

This created several problems:

1. **Hidden coupling**: editing `planner.py` for a planner logic change required reading 10 lines of unrelated prompt text first
2. **Version invisibility**: only insight.py had `INSIGHT_PROMPT_VERSION` / `CHART_PROMPT_VERSION`; planner, sql, rag prompts had no version → cache-busting (ADR-001) could not target them
3. **Cross-module diff noise**: a single prompt-only PR touched a 1700-LOC `insight.py` instead of a small dedicated file
4. **Brand leakage**: prompts contained the legacy `PTSC` customer brand inline, hard to find and replace consistently (later confirmed: 5 inline mentions across 4 files)
5. **No contract test**: nothing verified that all advertised prompts were actually importable + non-empty

The consultant CTO review (May 2026) explicitly flagged this as item #3 in the refactor priority list.

## Decision

Centralize all LLM prompts into a `backend/prompts/` package, **one prompt concern per file**, each file owning its own `*_PROMPT_VERSION` constant:

```
backend/prompts/
├── __init__.py     # re-exports all constants
├── planner.py      # PLANNER_SYSTEM_PROMPT + PLANNER_PROMPT_VERSION
├── insight.py      # INSIGHT_SYSTEM_PROMPT + INSIGHT_EVIDENCE_APPEND + INSIGHT_PROMPT_VERSION
├── charts.py       # CHART_SYSTEM_PROMPT + CHART_PROMPT_VERSION
├── sql.py          # SQL_SYSTEM_PROMPT + SQL_PROMPT_VERSION
└── rag.py          # RAG_RERANK_SYSTEM_PROMPT + RAG_RERANK_USER_PROMPT + RAG_RERANK_PROMPT_VERSION
```

Rules:

1. **Prompts are pure strings.** No `import`s in prompt files (other than `__future__` if needed). They cannot have side effects.
2. **Version constant co-located.** Editing a prompt is editing its version in the same file — the diff makes the bump obligation visible to the reviewer.
3. **Domain modules import from `backend.prompts`.** No new inline prompts in domain code. Existing call sites use `from prompts.X import Y` at the top.
4. **Backward-compat re-exports** are allowed when removing the original symbol would break tests — kept with `# noqa: F401` comments. To be cleaned up incrementally.
5. **Contract test** (`tests/backend/test_prompts_package.py`) asserts every advertised prompt/version pair is importable, non-empty, contains required placeholders, and has no legacy brand mentions.
6. **Generic branding inside prompts.** Legacy customer names (PTSC) must not appear in prompt text shipped with the platform (per `feedback_generic_branding` user preference).

## Consequences

**Positive:**
- A prompt change is a 1-file PR. Easy to review, low blast radius.
- Every prompt has a version constant — ADR-001 cache versioning protocol is now uniformly enforceable.
- Search for "prompt" in code returns one folder, not 4 file-grep results.
- Future "extract to YAML" or "load from filesystem" migrations become a one-file-at-a-time refactor — boundary is clean.
- Contract test catches "I forgot to update the re-export" or "I introduced PTSC into a prompt" before merge.
- Pairs naturally with future A/B prompt experiments — version constants can be flag-driven.

**Negative / cost:**
- One extra layer of indirection: reading code in `planner.py` requires opening `prompts/planner.py` to see the actual prompt. Mitigated by `__init__.py` aggregating the API + IDE jump-to-definition.
- Re-exports (`# noqa: F401`) clutter import sections of legacy modules during transition. Should be cleaned up when the next planner.py / insight.py refactor lands.
- Prompts that depend on dynamic context (e.g., persona hint, schema DDL) still need composition logic in the domain module. `prompts/` only owns the **base text**; composition (`f"{base}\n{append}"`, `.format(...)`) stays in the consumer.

**Neutral / future work:**
- Move prompts to YAML / Markdown files loaded by the package, enabling non-engineers to author prompts. Defer — Python strings are fine while engineering owns prompt edits.
- Per-prompt A/B testing harness with `PROMPT_VARIANT_*` env vars. Speculative.
- Prompt unit tests (run a golden question through each prompt, assert structured output shape). Possible add-on to the contract test.

## Alternatives considered

1. **Status quo (inline in domain modules)** — what we had. Caused the issues above.
2. **One big `backend/prompts.py` file** — simpler to find, but reproduces the "god file" anti-pattern at smaller scale, and makes per-prompt versioning awkward.
3. **`prompts/` folder of `.txt` files** — too pure; loses Python interpolation + IDE syntax help; harder to grep for placeholders.
4. **`prompts/` folder of YAML files** — same downsides as `.txt`; adds a parse step at import time. Reconsider when non-engineers need to author.
5. **Versioned subfolders (`prompts/v1/`, `prompts/v2/`)** — premature; we don't run multiple prompt versions in parallel today. Versioning lives in constants, not paths.

## References

- `backend/prompts/` — implementation (6 files: 1 `__init__.py` + 5 prompt modules)
- `backend/{planner, insight, sql_engine, rag_reranker}.py` — import sites + backward-compat re-exports
- `tests/backend/test_prompts_package.py` — contract test (5 tests)
- `backend/cache.py:9` — `CACHE_KEY_VERSION = "sql-v21-prompts-extracted"` (bumped on extraction)
- `memory/feedback_generic_branding.md` — drives the "no PTSC in prompts" rule
- Related: ADR-001 (cache key versioning; per-prompt version constants live here), ADR-006 (persona append is in `prompts/insight.py`), ADR-009 (RAG rerank prompts in `prompts/rag.py`)
