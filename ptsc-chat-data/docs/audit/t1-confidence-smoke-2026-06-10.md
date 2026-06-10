# T1 Smoke — 2026-06-10

Workstream: **T1 — Calibrated confidence + benchmark expansion** (Phase 1 SOTA foundations).
Branch: `sprint/p1-trust-confidence` (off `c8d19cd`).

## Tests
- `tests/backend/test_confidence.py`: **12 passed** (ordering, band mapping + boundaries,
  degraded-reason surfacing, input-dict non-mutation, [0,1] clamping, confidence-as-pure-metadata).
- `tests/backend/test_nonheavy_core_coverage.py`: 22 passed (unchanged — regression guard).
- `tests/backend/{test_api_query_flow,test_insight_labels,test_query_cache_invalidation}.py`:
  32 passed, 1 known flake. The flake (`test_api_query_returns_non_empty_rows_with_db_seed`)
  is a pre-existing cross-file order-dependent DB-seed issue documented in CLAUDE.md/MEMORY —
  it passes when `test_api_query_flow.py` runs standalone (20/20) and is unrelated to T1
  (the test mocks insight entirely; it asserts on `rows`, not confidence).

## Eval
- `python scripts/eval_sql_accuracy.py --strict`: **exit code 0** (ALL PASS).
- Holdout accuracy: **heavy=100%, commerce=86%, real_estate=93%, mechanical=93%** (threshold 60%).
- Confidence band distribution (holdout, 18 q/template):
  - heavy: high=18 medium=0 low=0 — abstain 4 total, 3 potentially over-confident
  - commerce: high=14 medium=0 low=4 — abstain 4 total, 1 potentially over-confident
  - real_estate: high=14 medium=0 low=4 — abstain 4 total, 1 potentially over-confident
  - mechanical: high=15 medium=0 low=3 — abstain 4 total, 1 potentially over-confident
- `python scripts/verify_demo_9q_local.py`: **9/9 PASS** (`all_ok: true`) — answers unchanged
  (confidence is metadata-only).

## Lint
- `ruff check ... --select E,F,W --ignore E501,E402` (the CI gate's exact flags) on
  `confidence.py`, `insight.py`, `_query_pipeline.py`, `eval_sql_accuracy.py`,
  `test_confidence.py`: **All checks passed.**

## Cache bump
- `sql-v63-rag-numeric-guardrails` → `sql-v64-calibrated-confidence` (dedicated commit).

## What changed
- `backend/confidence.py` (new): `compute_confidence(features) -> ConfidenceResult`
  (feature-based, deterministic, input-immutable).
- `backend/insight.py`: replaced hardcoded `0.55` / `0.6` / `0.78` with `compute_confidence(...)`;
  added inert `_strategy_from_context()` helper (pipeline patches strategy afterward).
- `backend/routers/_query_pipeline.py`: replaced `0.8` in `_build_missing_data_insight`;
  added strategy-aware confidence patch in `_resolve_postprocess_results`.
- `templates/*/eval_holdout_set.jsonl` (4 new): 18 q/template (14 answerable + 4 abstain),
  distinct from `eval_golden_set.jsonl`; `.gitignore` negation added.
- `scripts/eval_sql_accuracy.py`: `run_holdout_eval` + `calibration_summary`, wired into `--strict`.

## Issues / NOT-READY flags
- **Heavy-industry abstain over-confidence (calibration debt, not a blocker):** the heuristic
  planner is permissive and routes nearly everything to a deterministic builder, so abstain
  questions outside the schema (carbon/HR/CSAT/safety) still get a `high` band. The holdout
  readout surfaces this as "potentially over-confident" (3/4 on heavy, 1/4 elsewhere) but does
  not fail the gate. True abstain detection needs a schema-grounded metric-existence check in
  the planner — out of scope for T1, recommend as a follow-up.
- Holdout `expected_columns`/`expected_metric` are descriptive (used for human review); the
  structural eval validates the planner→deterministic-SQL→validator path, not exact column match.
