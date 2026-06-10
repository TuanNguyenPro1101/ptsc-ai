# Phase 2 completion smoke — T2 honest-abstain + M2 memory-injection (2026-06-10)

**Branch:** `sprint/p2-chart-drill` (Phase 2 stack: integrate-p1 → T2 trust-enforce → C2 chart-drill → **this**)
**Author:** CTO · **Scope:** close the T2 north-star AC + ship M2 (the two Phase 2 gaps after C2 point-drill landed).

## What shipped

### T2 — honest-abstain on out-of-schema measures (closes the north-star AC)
The P1 finding was "the planner confidently answers unanswerable questions." Root cause: for a question whose **measure** has no backing schema (emissions, payroll, CSAT, safety incidents, attendance, marketing spend), the planner latched onto an incidental **dimension** keyword — `"CSAT theo dự án"` → a customer-revenue listing — and answered with full confidence. This is **strategy-agnostic** (a deterministic-builder path), so T2's LLM-only self-verify never touched it.

- `detect_unsupported_measure()` ([planner_intent.py](../../backend/planner_intent.py)) — 6 categories, **accent-sensitive** matching against `question.lower()` (folding collapses `lương`/`lượng` and `tai nạn`/`tài năng`, which would mis-abstain `"số lượng nhân viên"` / `"tài năng"`). Precision-biased: a missed abstain is no worse than today; a false abstain harms a valid question.
- `QueryPlan.abstain` / `abstain_reason` (additive, default-off → backward-compatible). `heuristic_plan` emits an abstain plan; `build_query_plan` short-circuits the LLM; `build_deterministic_sql` emits no SQL; `run_pipeline` routes to the existing low-confidence **capability-gap** response (all templates).
- Eval gate: `MAX_OVER_CONFIDENT_ABSTAIN = 1` strict-mode calibration guard in [eval_sql_accuracy.py](../../scripts/eval_sql_accuracy.py).

**Detector safety:** verified **zero false positives** across 240 answerable golden/holdout/few-shot/starter questions + an adversarial set (`số lượng nhân viên`, `khối lượng`, `sản lượng`, `lưu lượng`, `trữ lượng`, `tài năng`, `chi phí lương khoán`, `đo lường thường xuyên`).

### M2 — user-memory injection (never numbers)
Activates the M1 capture into personalization, flag-gated (`USER_MEMORY_INJECT`, default **off**) + fail-open:
- `rank_suggestions` ([user_memory_inject.py](../../backend/user_memory_inject.py)) reorders `suggested_questions` so a user's most-asked KPIs/dimensions rise — matched via the **Vietnamese label** (`semantic.field_label`), so internal key `profit` surfaces `"Lợi nhuận theo dự án"`. Applied on both `/api/query` + `/api/query/stream`. Pure reorder.
- `resolve_persona_id` seeds a default narrative lens from the `persona_lens` signal when none is picked (explicit pick always wins). Tone-only; insight cache key derives persona from the same ContextVar → cache-consistent.
- **Number-invariance (critical AC):** the planner/SQL path has **zero** dependency on user memory — test asserts byte-identical SQL with injection off vs on with strong affinities.

## Gate results (CTO-run, local)

| Gate | Result |
|---|---|
| `ruff E,F,W` (backend/tests/scripts) | **0** |
| `pytest tests/backend` | **1574 passed / 0 failed / 33 skipped** (1517 baseline + 57 new) |
| PG lane (`-m postgres`) | **62 passed** |
| FE `npm run test:run` + `build` | **171 passed** + build OK |
| `verify_demo_9q_local` | **9/9** |
| `check_schema_sync --all` | clean (39 tables / 4 templates) |
| `eval_sql_accuracy --strict` | **ALL PASS** |
| mojibake / gitleaks (pre-commit) | passed |

## North-star calibration: before → after

| template | over-confident-abstain (before) | (after) | held-out accuracy (unchanged) |
|---|---|---|---|
| heavy_industry | **3** | **0** | 100% (14/14) |
| commerce_logistics | 1 | **0** | 86% (12/14) |
| real_estate_services | 1 | **0** | 93% (13/14) |
| mechanical_manufacturing | 1 | **0** | 93% (13/14) |

Heavy bands: the 4 abstain questions moved high → **low** (was high=18/low=0, now high=14/low=4) — abstains no longer read as confident. AC target was heavy 3→≤1; **achieved 0 on every template** with no accuracy regression.

## New tests
- `tests/backend/test_unsupported_measure_abstain.py` (46) — detector category map + zero-false-positive guard + plan abstain + builder None + no-LLM short-circuit + capability-gap shape.
- `tests/backend/test_user_memory_inject.py` (11) — flag/context gating, ranking effect, hits-ordering, fail-open, default-lens, **number-invariance**.

## Cache
`CACHE_KEY_VERSION` → `sql-v66-abstain-measure` (T2 abstain changes answer behavior). M2 needs no bump (no cached-narrative change while flag off).

## Deferred (not blocking)
- **C2 brush/zoom** — point-drill is complete + wired; time-series brush re-query (backend `_synthesise_drill_question` already supports `date_from/date_to`) is the one remaining C2 sub-item.
- Flags ship **off**: `USER_MEMORY_INJECT`, `SQL_AST_MODE=shadow`, `SELF_VERIFY_ENABLED=False`, `CHART_DRILL_ENABLED` — flip on after staged verify.
