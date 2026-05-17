# Refactor Plan — Split `backend/planner.py` (2,882 LOC → 4 modules)

- **Status:** Draft (awaiting review)
- **Date:** 2026-05-17
- **Owner:** Brian Nguyen + Claude Code
- **Estimated effort:** 7–9 working days (recommend executing across Week 3–4 of refactor roadmap)
- **Risk level:** Medium — large surface, but well-tested via demo regression scripts
- **Test baseline to preserve:** 675 pytest pass + 23 skipped · `verify_demo_9q_local.py` 9/9 PASS

---

## Why split?

`planner.py` has accumulated 7 distinct responsibilities into a single 2,882-LOC file:

| # | Concern | LOC |
|---|---|---|
| 1 | Intent / entity-type detection (`INTENT_PATTERN`, `_detect_intent`) | ~50 |
| 2 | Mode / strategy / time-grain / KPI detection (regex-driven) | ~150 |
| 3 | Demo question detectors (13 hardcoded `_is_demo_q*`) | ~162 |
| 4 | KPI / metric resolution (`_get_allowed_metrics`, `_metric_expr`) | ~360 |
| 5 | Deterministic SQL builders (9 templates + WHERE/alias helpers) | ~1,400 |
| 6 | Plan sanitization + confidence scoring | ~220 |
| 7 | Coordination (`build_query_plan`, `heuristic_plan`, followup application) | ~540 |

Single-developer pain (confirmed in CTO review): every new KPI / mode / template forces a navigation through unrelated code, increases merge-conflict surface, and makes Claude Code refactor proposals brittle.

Target post-split layout aligns with ADR-008 (Pydantic DTOs cross modules) and ADR-002 (metric registry):

```
backend/
├── planner.py             (~700 LOC) — coordinator: build_query_plan, heuristic_plan
├── planner_text.py        (~50 LOC)  — pure text + SQL helpers
├── planner_intent.py      (~750 LOC) — detection (intent / mode / kpi / demo / refinement)
└── planner_sql.py         (~1,400 LOC) — deterministic SQL templates + WHERE helpers
```

Module ownership clarification — each new module answers exactly one question:

- `planner_text.py`: *"How do I normalize text / safe-quote SQL / bucket time?"*
- `planner_intent.py`: *"Given a Vietnamese question, what is the user asking about?"*
- `planner_sql.py`: *"Given a finalized plan, what SQL should I generate?"*
- `planner.py`: *"How do I build a plan end-to-end and recover when heuristics fail?"*

---

## Module designs

### 1. `backend/planner_text.py` (~50 LOC, **Risk 1/10**, **1 day**)

**Purpose:** Pure utilities. Zero domain knowledge. Importable from anywhere with no cycle risk.

**Functions to move:**
- `_normalized_text(s)` — Vietnamese accent normalize + lowercase
- `_normalized_compact(s)` — same as above + collapse spaces
- `_normalize_fields(items)` — deduplicate field list
- `_sql_safe(value)` — quote SQL literal
- `_match_text(pattern, text)` — re.search wrapper
- `_time_bucket(period, column)` — `strftime('%Y-%m', ...)` etc.
- `_with_rank_direction_rationale(rationale, direction)` — append note

**Naming convention to adopt:** drop the `_` prefix when moving to a dedicated module — these are now legitimate exports (`normalize_text`, `match_text`, `sql_safe`, `time_bucket`, etc.). The leading-underscore was telling readers "this is module-private to planner" — when it moves to `planner_text` they become its public API. Update all 50+ call sites to drop the underscore.

**Exception:** if any test happens to import `_normalized_text` from `planner` directly, re-export the underscored alias with `# noqa: F401` in `planner.py`.

**Dependencies:** stdlib only (`re`, `unicodedata`).

**Tests to add:**
- `tests/backend/test_planner_text.py` — unit tests for each utility (currently tested only indirectly via demo questions). 8–10 cases. Vietnamese accents, edge whitespace, time-bucket SQL output verification.

**Execution checklist:**
- [ ] Create `backend/planner_text.py`
- [ ] Move 7 functions, drop underscore prefix on exports
- [ ] Update all call sites in `planner.py` (`grep -n "_normalized_text\|_normalized_compact\|_normalize_fields\|_sql_safe\|_match_text\|_time_bucket"`)
- [ ] Add backward-compat re-exports in `planner.py` if any tests import the underscored names
- [ ] Run full pytest — must stay at 675 pass
- [ ] Run `verify_demo_9q_local.py` — must stay 9/9
- [ ] Write `test_planner_text.py` with 8–10 unit tests
- [ ] Commit: `refactor(planner): extract planner_text.py utilities`

---

### 2. `backend/planner_intent.py` (~750 LOC, **Risk 3/10**, **2 days**)

**Purpose:** Given a question (and optional conversation context), classify it. Returns plain data (intent name, mode, detected KPIs, etc.). Does NOT build SQL.

**Constants to move (all top-level regex / dicts):**
- `INTENT_PATTERN` (9 entity types)
- `MODE_PATTERN` (5 modes)
- `HARD_PATTERN`, `REFINEMENT_ONLY_PATTERN`, `TEMPORAL_REFINEMENT_PATTERN`
- `KPI_KEYWORDS`, `KPI_PRIORITY`, `DEFAULT_KPI_BY_INTENT`, `DETAIL_COVERAGE_BY_INTENT`, `COMPILER_FIRST_INTENTS`, `ENTITY_TYPE_TO_DIMENSION`

**Functions to move:**

*Detection (5):*
- `detect_intent(question, primary_intent=None)`
- `detect_mode(question)`
- `detect_time_grain(question)`
- `detect_detail_level(question, mode)`
- `detect_limit(question)`
- `detect_kpis(question, intent)`

*Demo detectors (13):*
- All `_is_demo_q*` functions (Q1–Q9 + strict variants)
- `_should_use_demo_script_plan`

*Refinement detection (5):*
- `is_refinement_candidate`
- `is_refinement_compatible_with_previous`
- `is_refinement_only_followup`
- `is_temporal_refinement_candidate`
- `is_ascending_rank_question`
- `is_contract_type_count_question`

*KPI resolution (5):*
- `allowed_metrics_for_org(org_id)` — LRU-cached
- `get_allowed_metrics(...)` (267 LOC — largest function in this module; consider further internal split but defer)
- `default_kpi_for_intent(intent)`
- `dimension_for_intent(intent)`
- `metric_expr(kpi)`

**Dependencies:**
- `planner_text` (utilities)
- `metric_registry.allowed_metric_names`
- `request_context.get_current_org_id` (wrapped, optional)
- `metadata_registry.REGISTRY` (read-only)

**No dependency on:** `planner_sql`, `schemas.QueryPlan` (this module returns primitives + dicts; QueryPlan is assembled in the coordinator)

**Tests to add:**
- `tests/backend/test_planner_intent.py` — table-driven tests for each detector
  - 20+ Vietnamese sample questions × expected detection output
  - Each demo Q1–Q9 detector with at least 1 positive + 1 negative case
- Reuse fixtures from `tests/backend/test_planner_stream.py` if they cover intent detection

**Risk hotspots:**
- `_get_allowed_metrics` (267 LOC) — heaviest function; depends on org context. Cache invalidation via `register_lru_clear_hook` (already wired). Move as-is; refactor in a follow-up.
- Demo detectors are pattern-matching → low risk if move is mechanical.

**Execution checklist:**
- [ ] Create `backend/planner_intent.py` with all listed constants + functions
- [ ] Drop `_` prefix on public exports (detectors stay underscored where they're demo-specific implementation, e.g., `_is_demo_q1_top_profit` may stay private)
- [ ] Update call sites in `planner.py` to import from `planner_intent`
- [ ] Run full pytest + demo verify
- [ ] Write `test_planner_intent.py` with 30+ table-driven cases
- [ ] Update ADR-002 reference to new file location (metric registry callers)
- [ ] Commit: `refactor(planner): extract planner_intent.py detection`

---

### 3. `backend/planner_sql.py` (~1,400 LOC, **Risk 5/10**, **3–4 days**)

**Purpose:** Given a QueryPlan + conversation context, produce SQL. Contains all hardcoded deterministic templates + cross-cutting WHERE/JOIN helpers.

**Functions to move:**

*Public entry (1):*
- `build_deterministic_sql(plan, context)` — 724 LOC dispatcher

*Template builders (9):*
- `build_q2_customer_share_sql` · `build_q5_progress_billing_sql` · `build_q6_causal_month_compare_sql` · `build_q8_board_report_sql` · `build_q9_meta_oracle_sql`
- `build_business_unit_comparison_sql` (Q7) · `build_project_ranking_sql` (Q1, largest at 83 LOC) · `build_entity_detail_sql` · `build_cost_spike_sql` (Q4)

*WHERE / scope helpers (3):*
- `build_followup_where_clause` — **most called (21 calls)**
- `apply_where_clause`
- `apply_resolved_reference_to_fallback` (also referenced by coordinator — may need to live in planner.py with a hook here)

*Join / alias helpers (4):*
- `alias_map_for_finance_dimension`
- `base_finance_from`
- `merge_relationship_fields`
- `build_requested_fields`, `build_coverage_profile`

*Rank direction (3):*
- `rank_direction_for_plan`
- `apply_rank_direction_to_order`
- (uses `is_ascending_rank_question` from planner_intent)

**Dependencies:**
- `planner_text` (utilities)
- `planner_intent` (KPI helpers, dimension lookup)
- `schemas.QueryPlan` (consumes)
- `metadata_registry.QUERY_COMPILER` (compiler path for COMPILER_FIRST_INTENTS)

**Decomposition strategy for `build_deterministic_sql` (724 LOC):** the dispatcher is a long if/elif chain routing to template builders. Don't split it mid-extraction — leave intact as the public entry. After the extraction lands, a follow-up PR can convert it to a registry-based dispatcher (`SQL_TEMPLATES = {"q1_ranking": build_project_ranking_sql, ...}`), but that's a separate refactor.

**Tests to add / verify:**
- Existing `tests/eval/*_eval.py` covers `build_deterministic_sql` end-to-end via demo questions — these are the safety net
- `tests/backend/test_planner_stream.py` exercises the SQL output through API — also safety net
- New: `tests/backend/test_planner_sql.py` with at least 1 unit test per `build_q*_sql` function (input plan → expected SQL fragment). 12 tests minimum.
- Each WHERE / alias helper gets 2–3 unit tests

**Risk hotspots:**
- `build_followup_where_clause` is called 21 times — extract carefully, do not modify behavior
- Cross-module circular risk: `apply_resolved_reference_to_fallback` modifies `QueryPlan` (used by coordinator) AND is called by SQL builders. **Resolution:** keep this function in `planner.py` (coordinator), have `planner_sql` only consume the resolved plan
- `_alias_map_for_finance_dimension` hardcodes table aliases; verify against `templates/heavy_industry/schema.sql` post-extract

**Execution checklist:**
- [ ] Create `backend/planner_sql.py` with all listed functions
- [ ] Carefully extract `build_followup_where_clause` first (most-called) and verify all 21 call sites still resolve
- [ ] Move template builders one at a time; run demo verify after each (9/9 PASS)
- [ ] Update `planner.py` imports + remove moved code
- [ ] **Bump `CACHE_KEY_VERSION` once** at the end of this module's extraction (one bump for the whole planner_sql split)
- [ ] Write `test_planner_sql.py` with 15+ unit tests
- [ ] Run full pytest + demo verify
- [ ] Commit: `refactor(planner): extract planner_sql.py templates`

---

### 4. `backend/planner.py` (~700 LOC after extraction, **Risk 2/10**, **1 day**)

**Purpose:** Public coordinator. Only contains plan-building logic that crosses concerns.

**Remaining functions:**
- `build_query_plan(question, ...)` — async; calls heuristic_plan, then LLM if confidence < 0.9
- `heuristic_plan(question, ...)` — orchestration (278 LOC)
- `sanitize_plan(plan)` — guardrails (96 LOC)
- `heuristic_confidence(plan, question)` — scoring (120 LOC)
- `apply_metric_followup_to_fallback`
- `apply_refinement_followup_to_fallback`
- `apply_resolved_reference_to_fallback`
- `resolve_deterministic_profile`
- `merge_kpis_with_fallback`

**Imports (after split):**
```python
from planner_text import normalize_text, normalize_compact, sql_safe, time_bucket, match_text, normalize_fields
from planner_intent import (
    detect_intent, detect_mode, detect_kpis, detect_limit, detect_detail_level, detect_time_grain,
    allowed_metrics_for_org, default_kpi_for_intent, dimension_for_intent, metric_expr,
    is_refinement_candidate, is_refinement_only_followup,
    is_ascending_rank_question, is_contract_type_count_question,
    # demo detectors used only by coordinator:
    should_use_demo_script_plan,
)
from planner_sql import (
    build_deterministic_sql, build_followup_where_clause, apply_where_clause,
)
from prompts.planner import PLANNER_PROMPT_VERSION, PLANNER_SYSTEM_PROMPT
from schemas import QueryPlan
```

**Execution checklist:**
- [ ] Delete moved code from `planner.py`
- [ ] Update import block to pull from new modules
- [ ] Run full pytest + demo verify (final integration check)
- [ ] Verify `planner.py` LOC is ~700, no orphan helpers
- [ ] Update ADR-001 references (cache version + prompt locations are accurate)
- [ ] Commit: `refactor(planner): leave coordinator only; split complete`

---

## Execution order + checkpoints

| Day | Step | Verify |
|---|---|---|
| **D1** | Extract `planner_text.py` + write unit tests | pytest 675 pass · demo 9/9 |
| **D2** | Extract `planner_intent.py` part 1 (constants + detect_* functions) | pytest 675 pass |
| **D3** | Extract `planner_intent.py` part 2 (demo detectors + KPI resolution) + tests | pytest 685+ pass · demo 9/9 |
| **D4** | Extract `planner_sql.py` part 1 (WHERE/alias helpers, smallest first) | pytest 685+ pass |
| **D5** | Extract `planner_sql.py` part 2 (template builders one at a time) | pytest 685+ pass · demo 9/9 after each builder |
| **D6** | Extract `planner_sql.py` part 3 (build_deterministic_sql dispatcher last) | pytest 685+ pass · demo 9/9 |
| **D7** | Cleanup `planner.py` to coordinator-only + write `test_planner_sql.py` | pytest 695+ pass · demo 9/9 |
| **D8** | Buffer day: regressions, follow-up refactors, ADR-012 documenting the split | pytest 695+ pass · demo 9/9 |
| **D9** | Final commit + ADR-012 + update CLAUDE.md "Current State" | All green |

**Stop-and-revert criteria** at any checkpoint:
- pytest drops below baseline (675 pass + 23 skipped) and root cause isn't an unrelated flake
- `verify_demo_9q_local.py` drops below 9/9
- Any LLM cost regression (e.g., heuristic_plan now hits LLM where it didn't before)
- Cache hit rate observably degraded (would require telemetry; ignore for now)

---

## Open design questions (need decision before D1)

1. **Drop `_` prefix on exports?** Recommended — see naming section in planner_text. Trade-off: forces 50+ call-site renames but produces a cleaner public API per module.
2. **Move `apply_resolved_reference_to_fallback`?** Recommend keeping in `planner.py` (coordinator) because it mutates QueryPlan. SQL builders consume the already-resolved plan.
3. **Write a new ADR-012 documenting the split?** Recommended after completion, to lock the split rationale (in the spirit of ADR-011 for prompts/).
4. **Convert `build_deterministic_sql` dispatcher to registry-based pattern?** Defer to a follow-up PR. Out of scope here.
5. **Add `__init__.py` to make `planner` a package** (`planner/coordinator.py`, `planner/intent.py`, ...) instead of flat modules? **No** — flat modules match the rest of `backend/` (which is also flat per ADR-008 observations). Stays consistent with codebase conventions.

---

## Out of scope (deferred)

- Refactor of `main.py` (2,883 LOC) into APIRouter modules — separate plan, executed after planner.py succeeds (Week 4)
- Replace remaining `dict[str, Any]` returns in helper functions — incremental, do as touched
- Test folder restructure (`tests/backend/unit/`, `tests/backend/integration/`) — separate refactor
- ADR-012 (post-split documentation) — write after split lands

---

## Approval gate

Before D1 execution, anh review and approve:
- [ ] Module boundaries (4 modules: text / intent / sql / coordinator)
- [ ] Drop-underscore-prefix naming choice
- [ ] Effort estimate (7–9 days)
- [ ] Open question decisions above
- [ ] Stop-and-revert criteria
