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

Test files include `api.test.ts` and component tests under `src/components/` (`MessageBubble.test.tsx`, `phase2-ui.test.tsx`, `error-boundary.test.tsx`, `table-view.test.tsx`, `HistoryDropdown.test.tsx`, `SessionBar.test.tsx`, `PersonaSelector.test.tsx`).

Baselines: 670 pytest pass + 23 skipped; 60 vitest pass.

## Demo Smoke Scripts

In [ptsc-chat-data/scripts/](../scripts/). All require backend running on the configured port.

| Script | Purpose |
|---|---|
| `run_demo_15q.py` | Original 15-question demo run |
| `verify_demo_9q_local.py` | V4 demo: 9-question local verification (currently passing — see `demo-results/demo-9q-local-verify.json`) |
| `verify_regression_15q.py` | 15-question regression gate for postprocess quality (placeholder insight / malformed percent / mixed-unit chart guard) |
| `pre_demo_quality_gate.py` | Runs backend guardrail tests + demo 9q + regression 15q (+ optional smoke) as a pre-demo gate |
| `production_smoke.py` | 4 core scenarios + stream order + follow-up scope retention |

Example:

```bash
cd ptsc-chat-data
python scripts/verify_demo_9q_local.py
python scripts/verify_regression_15q.py
python scripts/pre_demo_quality_gate.py --base-url http://127.0.0.1:8010
python scripts/production_smoke.py --base-url http://127.0.0.1:8010
```

Latest results live in [demo-results/](demo-results/).

## Eval Suite

Triggered via `POST /api/internal/evals/run` with `X-Cron-Secret`. Returns an `EvalRunResult` with `golden` and `sql_correctness` sub-suites. The public frontend no longer exposes a Logs/Evals tab.

## Frontend Build Check

`npm run build` runs `tsc -b` first — so type errors fail the build. Recharts is split into a `vendor-recharts` chunk via `vite.config.ts`.

## Related

- [QUICK_REF.md](QUICK_REF.md) — most-used test commands
- [troubleshooting/common-errors.md](troubleshooting/common-errors.md) — pytest TEMP, vitest jsdom, etc.
