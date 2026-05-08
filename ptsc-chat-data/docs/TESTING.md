# Testing

## Backend (pytest)

Located in [ptsc-chat-data/tests/backend/](../tests/backend/). Configured via [pytest.ini](../pytest.ini) — uses a project-local `.tmp/` for both `--basetemp` and `cache_dir` to avoid Windows TEMP issues.

Install + run:

```bash
cd ptsc-chat-data
pip install -r requirements-dev.txt
pytest tests/backend -q
```

Test files (current):

- `test_api_query_flow.py` — end-to-end query API
- `test_planner_stream.py` — planner + streaming envelope order
- `test_sql_guardrails.py` — validator allowlist / DDL rejection
- `test_sql_matrix.py`, `test_sql_smoke_new_schema.py` — SQL coverage matrix
- `test_metadata_graph_v2.py` — entity graph + KPI resolution
- `test_memory_v2_scope_store.py`, `test_phase2_state_stores.py` — conversation memory + Redis store
- `test_observability_logs.py` — logs API + observability summary
- `test_insight_labels.py` — insight column labels
- `test_llm_mode_router.py` — deterministic vs LLM strategy routing
- `test_phase2_fixes.py`, `test_v2_suite.py` — regression bundles

## Frontend (vitest)

Located in [ptsc-chat-data/frontend/src/](../frontend/src/). Runs in jsdom via vitest.

```bash
cd ptsc-chat-data/frontend
npm install
npm run test         # watch mode
npm run test:run     # CI / one-shot
```

Test files include `api.test.ts` and component tests under `src/components/` (`MessageBubble.test.tsx`, `phase2-ui.test.tsx`, `error-boundary.test.tsx`, `table-view.test.tsx`, `HistoryDropdown.test.tsx`, `SessionBar.test.tsx`).

## Demo Smoke Scripts

In [ptsc-chat-data/scripts/](../scripts/). All require backend running on the configured port.

| Script | Purpose |
|---|---|
| `run_demo_15q.py` | Original 15-question demo run |
| `verify_demo_9q_local.py` | V4 demo: 9-question local verification + checkpoint drift gate against `docs/demo-checkpoints.json` |
| `production_smoke.py` | 4 core scenarios + stream order + follow-up scope retention |
| `run_demo_readiness_gate.py` | One-shot readiness gate: backend tests + frontend tests + 9q verify + smoke, writes `docs/demo-results/demo-readiness-gate.json` |

Example:

```bash
cd ptsc-chat-data
python scripts/verify_demo_9q_local.py
python scripts/production_smoke.py --base-url http://127.0.0.1:8010
python scripts/run_demo_readiness_gate.py --base-url http://127.0.0.1:8010
```

To intentionally refresh the frozen baseline after an approved demo-data change:

```bash
python scripts/verify_demo_9q_local.py --update-checkpoints
```

Latest results live in [demo-results/](demo-results/).

Phase 2 backend regression coverage now also includes:

- health payload and schema-check endpoint trust state
- failure logging with `sql_attempted`, `error_type`, and `correction_steps`
- checkpoint validation for the 9-question demo path

## Eval Suite

Triggered via `POST /api/evals/run` (also visible in the frontend Logs tab). Returns a `EvalRunResult` with `golden` and `sql_correctness` sub-suites.

## Frontend Build Check

`npm run build` runs `tsc -b` first — so type errors fail the build. Recharts is split into a `vendor-recharts` chunk via `vite.config.ts`.

## Related

- [QUICK_REF.md](QUICK_REF.md) — most-used test commands
- [troubleshooting/common-errors.md](troubleshooting/common-errors.md) — pytest TEMP, vitest jsdom, etc.
