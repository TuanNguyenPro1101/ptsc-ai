# Testing

## Backend (pytest)

Located in [ptsc-chat-data/tests/backend/](../tests/backend/). Configured via [pytest.ini](../pytest.ini) — uses a project-local `.tmp/` for both `--basetemp` and `cache_dir` to avoid Windows TEMP issues.

Install + run:

```bash
cd ptsc-chat-data
pip install -r requirements-dev.txt
pytest tests/backend -q
```

> **The default suite runs on SQLite.** `tests/backend/conftest.py` force-pins
> `DATA_CONNECTOR=sqlite` before every test (prod `.env` sets postgres). This is
> intentional, but it means **Postgres-only SQL bugs are invisible to the default
> suite** — see the Postgres lane below.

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

Baselines (2026-05): ~1292 pytest pass + 33 skipped (default `-m "not load and not postgres"`); ~137 vitest pass.

## Postgres SQL-path lane (opt-in)

Because the default suite is SQLite-only, **Postgres-specific SQL errors do not
fail it** — e.g. `round(double precision, integer) does not exist` (Postgres has
no two-arg ROUND over floats) and unbalanced-paren `value_sql`. Two such bugs
(briefing ROUND casts + a malformed `sss_growth`) shipped before this lane existed.

The lane provisions a throwaway `org_*` schema per template against a **real
Postgres** and runs briefing/builder SQL through the live
`PostgreSQLConnector._adapt_sql` path:

```bash
cd ptsc-chat-data
docker compose down -v                   # FRESH volume — REQUIRED (see note below)
docker compose up -d postgres            # pgvector/pg16 on :5432, runs infra/postgres/init/*.sql
DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai \
  pytest tests/backend -m postgres -q
docker compose down -v                    # stop + drop the volume when done
```

> ⚠️ **Run `docker compose down -v` FIRST.** The init scripts (`infra/postgres/init/*.sql`)
> run **only on a fresh volume** (first-init). A reused volume silently SKIPS them, so a
> cached local volume hides init-script bugs that CI's fresh volume — and every brand-new
> prod tenant — WILL hit. (A cached volume once hid 3 real bootstrap bugs that the old
> CI `psql … || true` apply had also been swallowing.) Fresh volume = CI parity.

- Marked with `@pytest.mark.postgres`; **excluded from the default `-m`** and
  **auto-skips** when no reachable `DATABASE_URL`, so dev/CI without Docker stay green.
- Marked tests opt OUT of the conftest sqlite-pin (they manage DATA_CONNECTOR themselves).
- Lives in `tests/backend/test_postgres_sql_path.py`.

**Run this lane whenever you touch SQL that executes on prod** — deterministic
builders (`planner_sql_nonheavy.py`, `planner_sql.py`), briefing metrics
(`briefing_defaults.py`), or the dialect adapter (`sql_dialect.py`,
`data_connector._adapt_sql`). The dialect rule: Postgres needs `round(numeric, n)`
not `round(double precision, n)`; `_adapt_sql` casts automatically via
`sql_dialect.postgres_round_to_numeric`, so prefer plain `ROUND(expr, n)` in
builders over hand-rolled `::numeric`.

## Demo Smoke Scripts

In [ptsc-chat-data/scripts/](../scripts/). All require backend running on the configured port.

| Script | Purpose |
|---|---|
| `run_demo_15q.py` | Original 15-question demo run |
| `verify_demo_9q_local.py` | V4 demo: 9-question local verification (writes `docs/demo-9q-local-verify-<connector>.json`) |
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

Script output is written to [demo-results/](demo-results/) (regenerated on each run; not committed).

## Eval Suite

Triggered via `POST /api/internal/evals/run` with `X-Cron-Secret`. Returns an `EvalRunResult` with `golden` and `sql_correctness` sub-suites. The public frontend no longer exposes a Logs/Evals tab.

## Frontend Build Check

`npm run build` runs `tsc -b` first — so type errors fail the build. Recharts is split into a `vendor-recharts` chunk via `vite.config.ts`.

## Related

- [QUICK_REF.md](QUICK_REF.md) — most-used test commands
- [troubleshooting/common-errors.md](troubleshooting/common-errors.md) — pytest TEMP, vitest jsdom, etc.
