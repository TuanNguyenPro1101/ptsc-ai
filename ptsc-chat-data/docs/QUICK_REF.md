# Quick Reference

One-page cheat sheet for ORCA. Detailed docs are linked from each section.

## Run

```bash
# Linux/macOS - everything
cd ptsc-chat-data && bash start.sh

# Windows - backend
cd ptsc-chat-data\backend
..\.venv\Scripts\python -m uvicorn main:app --host 127.0.0.1 --port 8010

# Windows - frontend
cd ptsc-chat-data\frontend
npm install
npm run dev -- --host 0.0.0.0 --port 5173
```

URLs: frontend http://localhost:5173 · backend http://127.0.0.1:8010/api/health

## Test

```bash
cd ptsc-chat-data
pytest tests/backend -q                    # backend (~1292 pass + 33 skip baseline; SQLite-only; needs sqlglot)
cd frontend && npm run test:run            # frontend (~109 pass baseline)
python scripts/verify_demo_9q_local.py     # V4 demo (9q)
python scripts/verify_regression_15q.py    # quality gate regression (15q)
python scripts/pre_demo_quality_gate.py --base-url http://127.0.0.1:8010
python scripts/run_demo_15q.py             # legacy demo (15q)
python scripts/production_smoke.py --base-url http://127.0.0.1:8010
python scripts/check_schema_sync.py        # drift: templates ↔ semantic.py SCHEMA_DDL
```

### Postgres SQL-path lane (opt-in)

The default backend suite pins `DATA_CONNECTOR=sqlite`, so Postgres-only SQL
errors (e.g. `round(double precision, integer)`) are invisible. Run the lane
against a real Postgres to catch them:

```bash
cd ptsc-chat-data
docker compose up -d postgres                  # pgvector/pg16 on :5432, init 001–015
DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai \
  .venv/bin/python -m pytest tests/backend -m postgres -q
```

Auto-skips when no reachable `DATABASE_URL` (machines without Docker stay green).
Tests live in `tests/backend/test_postgres_sql_path.py`; they provision a
throwaway `org_*` schema per template and execute briefing/builder SQL through
`PostgreSQLConnector._adapt_sql`.

## Build

```bash
cd ptsc-chat-data/frontend
npm run build      # tsc -b && vite build
npm run preview    # serve the build
```

## Reset Demo DB

```bash
rm ptsc-chat-data/ptsc_demo.db
cd ptsc-chat-data/backend && python -c "import asyncio; from mock_data import init_db; asyncio.run(init_db('../ptsc_demo.db'))"
```

## Bust Query Cache

Bump `CACHE_KEY_VERSION` in [backend/cache.py](../backend/cache.py) (current: `sql-v43-streaming-mechanical-rag-restore`), or delete `ptsc-chat-data/.cache/`. The insight prompt has its own version (`INSIGHT_PROMPT_VERSION` in `backend/insight.py`, currently `insight-v7-persona-hint`) — bump when you change the system prompt.

## Templates, KPIs, VAS, Personas

| Concept | Where it lives |
|---|---|
| Industry templates | `templates/{heavy_industry, commerce_logistics, real_estate_services}/` — each ships `metrics.yml`, `personas.yml`, `schema.sql`, `starter_questions.json`, `few_shot_examples.jsonl`, `eval_golden_set.jsonl` |
| Shared VAS overlay | `templates/_shared/vas_metrics.yml`, `vas_overlay.sql`, `vas_views.sql`, `seed/tt200_accounts.csv`, `seed/dim_date_2020_2030.csv` |
| KPI catalog | 59 total: 21 heavy + 18 commerce + 15 real_estate + 5 shared VAS. Locked list: [template-enrichment/phase-a-kpi-lock.md](template-enrichment/phase-a-kpi-lock.md) |
| Personas | 4 per template (12 total). Loaded by `backend/personas.py`. Endpoint `GET /api/templates/{slug}/personas`. Frontend dropdown writes `localStorage['ptsc_persona_id']` and sends as `persona_id` on `/api/query`/`/api/query/stream` |
| Per-tenant accounting view | Migration 011 creates `v_journal_entry_<industry>` + alias `v_journal_entry_active` based on `orgs.industry` |

## Seed Curated Few-Shots

```bash
cd ptsc-chat-data
python scripts/seed_curated_few_shots.py --all --dry-run        # preview
python scripts/seed_curated_few_shots.py --tenant <org_id>      # seed one tenant
```

## Common Fixes

| Symptom | Fix |
|---|---|
| Backend won't start, `OPENAI_API_KEY is required` | Set it in `ptsc-chat-data/.env` |
| Backend won't start, `OPENAI_API_KEY format appears invalid` | Key must start with `sk-` |
| Frontend can't reach backend | Check `VITE_API_BASE_URL` and `CORS_ORIGINS` |
| Stale answer after planner / KPI / persona change | Bump `CACHE_KEY_VERSION` or delete `.cache/` |
| pytest temp errors on Windows | Already handled via `pytest.ini` `--basetemp=./.tmp/pytest_tmp`; ensure `.tmp/` is writable |
| Mock data changes not visible | Delete `ptsc_demo.db` then restart backend (init_db is a no-op when file exists) |
| `Disallowed table access` on a new template column | Add to `ALLOWED_TABLES` in `backend/semantic.py` AND update `SCHEMA_DDL`; then `python scripts/check_schema_sync.py` |
| Persona dropdown empty in chat header | `templates/<industry>/personas.yml` must have at least one persona entry. Phase 5 ships 4 per template. |

More: [troubleshooting/common-errors.md](troubleshooting/common-errors.md).

## Key Endpoints

`POST /api/query` · `POST /api/query/stream` · `GET /api/templates/catalog` · `GET /api/templates/{slug}/personas` · `GET /api/health`

Internal-only:
`GET /api/internal/logs` · `GET /api/internal/ops/summary` · `POST /api/internal/evals/run`

Full list: [API.md](API.md).

## Env Var Quick List

`OPENAI_API_KEY` · `MODEL` · `DB_PATH` · `CACHE_DIR` · `CORS_ORIGINS` · `BACKEND_PORT` · `FRONTEND_PORT` · `CONVERSATION_STORE` · `REDIS_URL` · `PRODUCTION_MODE` · `RATE_LIMIT_ENABLED` · `ENABLE_VAS_OVERLAY` · `APP_API_KEY` (admin endpoints)

Defaults: [.env.example](../.env.example). Production gating: [DEPLOYMENT.md](DEPLOYMENT.md).
