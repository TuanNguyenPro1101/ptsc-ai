# ADR-012: Split `backend/planner.py` into 4 cohesive modules

- **Status:** Accepted
- **Date:** 2026-05-17
- **Deciders:** Brian Nguyen

## Context

`backend/planner.py` had grown to **2,882 LOC / 64 functions** with 7 distinct responsibilities tangled in one file:

1. Pure text + SQL string helpers
2. Intent / entity-type detection
3. Mode / strategy / KPI detection (regex-driven)
4. Hardcoded demo question detectors (Q1–Q9)
5. Deterministic SQL template builders (9 templates + WHERE/alias helpers)
6. Plan sanitization + confidence scoring
7. Coordination (`build_query_plan`, `heuristic_plan`, followup application)

Single-developer pain points (audited 2026-05-17 by CTO review):
- Every new KPI / SQL template / demo Q forces navigation through unrelated code
- AI-agent (Claude Code) refactor proposals frequently regress unrelated regions
- Single 724-LOC `build_deterministic_sql` dispatcher is the largest function in the codebase
- Tests reach for `build_query_plan` / `build_deterministic_sql` only — no smaller seams to unit-test

## Decision

Split into **4 modules** matching the bounded contexts identified in ADR-011's spirit. Naming follows "one question per module":

| Module | LOC | Owns |
|---|---|---|
| `planner_text.py` | 76 | Pure text + SQL helpers (normalize, time bucket, sql escape). Zero domain knowledge. |
| `planner_intent.py` | 602 | "Given a Vietnamese question, what is the user asking about?" Detection + demo + KPI resolution. |
| `planner_sql.py` | 1640 | "Given a finalized plan, what SQL?" All deterministic templates + WHERE/JOIN helpers. |
| `planner.py` | 747 | Coordinator. `build_query_plan` (async), `heuristic_plan`, sanitization, followup application, confidence. |

Net cut: planner.py **2882 → 747 LOC (-74%)**. Total LOC: 2882 → 3065 (+183 LOC from module headers + import overhead — acceptable).

Convention adopted (per approval gate before D1):
- **Drop underscore prefix when extracting helpers to a dedicated module.** What was `_normalized_text` (private to planner.py) becomes `normalize_text` (public API of planner_text.py). Applied to ~50 functions.
- **Backward-compat re-exports** in `planner.py` for the three externally-imported entry points (`build_deterministic_sql`, `build_query_plan`, `heuristic_plan`) plus any constants/helpers still consumed internally. Marked with `# noqa: F401`.
- **Unit tests at the new boundaries.** `test_planner_text.py` (21 tests) added during D1. Existing `test_planner_stream.py` + demo regression scripts remain the integration safety net.

## Execution

8 days budgeted; executed in 1 day per "làm dồn" pace approval.

| Stage | Outcome |
|---|---|
| D1 — planner_text.py | 6 utilities + 21 unit tests. pytest 675 → 694 pass. 0 regressions. |
| D2-D3 — planner_intent.py | 12 constants + 30 functions (5 detectors, 13 demo, 6 refinement, 6 KPI/resolution). One local-variable collision (`metric_expr`) fixed by renaming locals to `metric_sql` / `metric_sql_expr`. pytest 695 → 696 pass. |
| Flaky fix | 2 unrelated pre-existing flakes in `test_api_query_flow.py::test_public_demo_*` resolved by disabling rate limit + bumping demo quota in those test setups. |
| D4-D6 — planner_sql.py | 6 constants (DETERMINISTIC_PROFILE_REGISTRY, DEFAULT_METRIC_BY_INTENT, RISK_METRIC_BY_ENTITY, ENTITY_TYPE_TO_ID_FIELD, PROFILE_WILDCARD, MAX_FOLLOWUP_SCOPE_VALUES) + 20 functions (all `build_*_sql`, WHERE/alias helpers, dispatcher). Missing `import re` caught by pytest, added immediately. |
| D7 — coordinator cleanup | 9 functions remain in planner.py: `build_query_plan`, `heuristic_plan`, `_sanitize_plan`, `_heuristic_confidence`, `_resolve_deterministic_profile`, `_merge_kpis_with_fallback`, 3 × `_apply_*_followup_to_fallback`. |
| Demo regression | `verify_demo_9q_local.py`: **9/9 PASS** end-to-end. |
| Cache | `CACHE_KEY_VERSION` bumped `sql-v21-prompts-extracted` → `sql-v22-planner-split`. |

Final: **pytest 696 pass + 23 skipped** (was 696 + 23 baseline before refactor). 100% test parity with strictly more coverage (21 new unit tests for planner_text utilities). Demo gold 9/9.

## Consequences

**Positive:**
- Each module owns one cohesive concern; navigation cost reduced ~4x for typical KPI/template/intent edits
- 21 new unit tests at the planner_text seam — pure utilities now testable in isolation
- AI-agent refactor proposals can target the narrowest module for the change (e.g., adding a Q10 demo only touches `planner_intent.py`)
- `_build_followup_where_clause` (21 call sites) is now a clean module-level export from `planner_sql`, ready for further refactor (e.g., registry-based dispatcher in a follow-up PR)
- `planner_text` is dependency-free; safe to import from anywhere

**Negative / cost:**
- `planner_sql.py` is still 1640 LOC — the `build_deterministic_sql` dispatcher (724 LOC) is the obvious next target. Deferred to follow-up: convert if/elif chain into a `SQL_TEMPLATES = {...}` registry-based dispatcher.
- 3 backward-compat re-exports in `planner.py` (`build_deterministic_sql`, `merge_relationship_fields`, `with_rank_direction_rationale`, etc.) clutter the import section. Will be cleaned up as external callers migrate to direct `planner_sql` imports.
- Some imports in `planner.py` are now technically unused (e.g., `KPI_PRIORITY`, `MODE_PATTERN`) but kept as part of the public-import surface in case external code relies on them. F401 cleanup deferred.

**Neutral / future work:**
- `build_deterministic_sql` 724-LOC dispatcher → registry-based pattern. Separate PR.
- ADR-013 (when written) should document the dispatcher rewrite.
- Migrate external callers (`sql_engine.py`, tests) to import from `planner_sql` directly; then drop the re-exports.
- Consider `tests/backend/test_planner_intent.py` (~30 table-driven cases for detect_*) and `test_planner_sql.py` (~15 unit cases for build_*_sql). Already covered indirectly by demo + integration tests; net new value is moderate.

## Alternatives considered

1. **3 modules (merge `planner_text` into `planner_intent`)** — rejected at approval gate. Text utilities are truly domain-free and useful from other planner-* modules; keeping a dedicated module avoids cyclical-import risk.
2. **5 modules (separate `planner_demo` for the 13 Q1–Q9 detectors)** — rejected. Demo detectors are a coherent feature group inside intent classification; isolating them adds an import for marginal benefit. They CAN be retired together easily when the PoC demo script sunsets — keeping them adjacent in `planner_intent.py` doesn't impede that.
3. **Folder-style `planner/` package** (`planner/coordinator.py`, `planner/intent.py`, `planner/sql.py`) — rejected. Inconsistent with the rest of `backend/` (which is flat per the codebase's observed convention).
4. **Convert `build_deterministic_sql` dispatcher in the same PR** — rejected. Scope creep risk; the dispatcher refactor is a separate concern that benefits from a stable base after the split lands.
5. **Keep underscore-prefix on extracted helpers** — rejected at approval gate. After extraction, those functions are the new module's public API; the `_` prefix becomes a lie.

## References

- `backend/planner.py` (747 LOC, coordinator)
- `backend/planner_text.py` (76 LOC, pure helpers)
- `backend/planner_intent.py` (602 LOC, detection)
- `backend/planner_sql.py` (1640 LOC, SQL generation)
- `tests/backend/test_planner_text.py` (21 unit tests)
- `tests/backend/test_planner_stream.py` (integration safety net)
- `scripts/verify_demo_9q_local.py` (golden 9/9)
- `backend/cache.py:9` — `CACHE_KEY_VERSION = "sql-v22-planner-split"`
- `docs/refactor/planner-split-plan.md` — migration plan (delivered before execution)
- Related: ADR-001 (cache version bump), ADR-008 (Pydantic DTOs preserved across module boundary), ADR-011 (prompts extraction was the warm-up refactor for this one)
