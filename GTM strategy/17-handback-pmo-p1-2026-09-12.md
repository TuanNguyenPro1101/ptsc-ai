# Handback — PMO task-tracking P1

Date: 2026-09-12  
Branch: `feature/pmo-task-tracking`  
HEAD before handback: `76142eb`

## Decision and snapshot receipt

- D1 is locked: `nhiệm vụ` = distinct `task_code` (389); `nhiệm vụ thành phần` = rows/subtasks (461), based on Ban KHĐT's `Metrics list-NVTT` sheet.
- Loader receipt: 461 rows / 389 tasks / 536 dated deadline parts; 197 rows without a dated part; 61 flagged overdue.
- Origin receipt: C 381, KHAC 1, M 40, PS 39.
- Task 0 files were committed unchanged with the CTO-provided MD5 values.

## Eval

- Baseline on `c3bbf17`: P0 37/37; P1 4/33.
- Final `--strict-all`: **not claimed**. The live HTTP eval was blocked by the safety gate because its PMO questions/results may cross the external LLM planner/insight path; the tool requires a separate explicit external-payload confirmation. No synthetic or offline result is substituted for 70/70.

## Gates completed

- Full backend: 1994 passed, 26 skipped, 116 deselected.
- Ruff CI scope: clean.
- Schema sync: clean; `ALLOWED_TABLES` covers 41 tables across 5 templates, including the two PMO tables.
- Demo regression: 9/9.
- Frontend: 196 tests passed; production build passed (only existing chunk-size warning).
- PMO P1 unit/surface tests: 118 passed, 6 warnings.
- Real TCKT smoke: 22 tasks / 27 subtasks / 10 focus / 5 overdue / 5 overdue-unexplained / 19 no-status / 0 stalled / 9 carried-over.
- Fresh Postgres lane: 116 passed, 2020 deselected.

## Shared-change guard receipts

- `test_pmo_shared_changes.py::test_primary_dimension_detection_keeps_mechanical_behavior`
- `test_pmo_shared_changes.py::test_fast_deterministic_postprocess_patches_confidence_for_mechanical`
- `test_pmo_shared_changes.py::test_chart_description_uses_categorical_ranking_wording_for_heavy_and_mechanical`
- `test_pmo_shared_changes.py::test_mechanical_rank_phrase_with_measure_between_it_and_nhat_is_ascending`
- `test_pmo_shared_changes.py::test_mechanical_heuristic_does_not_call_pmo_catalog`
- `test_pmo_p1.py` covers the PMO planner/SQL/narrative/artifact/report-review paths and the flag-off behavior of the two LLM surfaces.

## Golden-set adjudication and deferrals

- No golden item was found to be wrong; the user-confirmed D1 ruling is reflected in the loader, metrics, SQL, and eval references.
- Deferred by scope: production import/dashboard wiring, multi-snapshot trend questions, Mục tiêu TCT linkage, and enabling content-summary/report-review LLM surfaces (both remain flag-off).
- Part B was deliberately kept separate from this PMO branch. It is on `fix/shared-narrative-from-pmo`, commit `7a23b51`, PR #37 into `v7-fast-track`; merge remains CTO-owned.
