# Prod E2E Blockers Smoke - 2026-06-12

Branch: `sprint/prod-e2e-blockers-2026-06-12`
Base: `v7-fast-track`
Scope: `docs/sprints/prod-e2e-blockers-brief-2026-06-12.md`

## Verdict

Implemented the P0/P1 blockers from the prod E2E brief with focused backend planner/SQL/chart/fusion fixes plus scoped frontend UX polish. The branch is ready for CTO review after full local gates, including PostgreSQL lane.

## Changes Covered

- WS1: PostgreSQL SQL adapter now handles SQLite `date(..., 'start of month', '+/-N month(s)')` modifiers without leaking SQLite syntax to Postgres. `'now'` maps to `CURRENT_DATE`.
- WS2: Mechanical total revenue questions route to an aggregate SUM query instead of product ranking. Mechanical downtime questions with explicit month text keep machine grain and add the month filter.
- WS3: Chart fallback prefers the metric implied by the question, so revenue ranking uses revenue/sales_revenue instead of order_count. Day-grain results render a brushable line chart. OEE label duplication is suppressed.
- WS4: Fusion synthesis is guarded so SQL ranked rows remain the authority for the leading entity, RAG evidence is secondary context, and markdown quote/rule artifacts are stripped.
- WS5: Removed raw `_decision_metadata` leakage from chat copy. Drill modal now uses human labels instead of raw `dimension = value`. RAG document count copy uses the max of usage and listed docs, and upload copy includes PPTX/XLSX support.
- Cache version bumped separately to `sql-v69-prod-e2e-blockers`.

## Verification

| Gate | Result |
| --- | --- |
| Targeted backend regressions | `11 passed` |
| Affected backend suites | `121 passed` |
| Full backend | `1728 passed, 33 skipped, 64 deselected` |
| PostgreSQL lane | `64 passed, 1761 deselected` |
| Frontend tests | `30 files passed, 176 tests passed` |
| Frontend build | Passed |
| Demo 9Q local | `9/9 PASS` |
| Schema sync | Clean |
| SQL accuracy strict | All templates PASS; mechanical `40/40` |
| Gitleaks | No leaks found |
| Mojibake scan | No mojibake detected |

## Notes

- `ruff check backend tests/backend scripts --select E,F,W` is not a clean signal yet because the repo has pre-existing E501 line-length debt. A focused `ruff --select F` check on touched backend/test files passed.
- Running `verify_demo_9q_local.py` regenerated `docs/demo-9q-local-verify*.json`; those generated changes were intentionally left unstaged.
- The workspace still contains untracked iCloud duplicate files (`* 2.py`, `* 2.md`, etc.). They were not staged.
