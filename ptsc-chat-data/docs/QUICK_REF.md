# Quick Reference

One-page cheat sheet. Detailed docs are linked from each section.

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

Notes:
- `start.sh` auto-creates `frontend/.env` from `frontend/.env.example` if missing.
- `start.sh` rejects `OPENAI_API_KEY` values that do not start with `sk-`.
- The frontend now blocks new chat requests until `/api/health` responds.

## Demo Preflight

```bash
cd ptsc-chat-data
python scripts/verify_demo_9q_local.py
python scripts/production_smoke.py --base-url http://127.0.0.1:8010
python scripts/run_demo_readiness_gate.py --base-url http://127.0.0.1:8010
```

If the chat UI shows `Checking` or `Offline`, recover backend connectivity before asking the next live question.
If `verify_demo_9q_local.py` fails after a data or planner change, inspect `docs/demo-checkpoints.json`, `query_log.jsonl`, and `failing_queries.jsonl` before demoing.
If you want one pass/fail signal before a meeting, use `run_demo_readiness_gate.py` and inspect `docs/demo-results/demo-readiness-gate.json`.

## Test

```bash
cd ptsc-chat-data
pytest tests/backend -q                    # backend
cd frontend && npm run test:run            # frontend
python scripts/verify_demo_9q_local.py     # V4 demo (9q)
python scripts/run_demo_15q.py             # legacy demo (15q)
python scripts/production_smoke.py --base-url http://127.0.0.1:8010
python scripts/run_demo_readiness_gate.py --base-url http://127.0.0.1:8010
```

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

Bump `CACHE_KEY_VERSION` in [backend/cache.py](../backend/cache.py) (current: `sql-v9-fc-heuristic-labels`), or delete `ptsc-chat-data/.cache/`.

Health check details:
- `GET /api/health` returns cache/schema trust state.
- `GET /api/health/schema-check` reruns those checks and returns `503` on required schema drift.

## Common Fixes

| Symptom | Fix |
|---|---|
| Backend won't start, `OPENAI_API_KEY is required` | Set it in `ptsc-chat-data/.env` |
| Backend won't start, `OPENAI_API_KEY format appears invalid` | Key must start with `sk-` |
| Chat UI shows `Offline` or `Checking` | Verify `/api/health`, then inspect `frontend/.env` and restart `bash start.sh` |
| `/api/health` returns `warning` or `degraded` | Inspect cache/schema details in the response, then clear `.cache/` or validate the demo DB/schema before continuing |
| Frontend can't reach backend | Check `VITE_API_BASE_URL` and `CORS_ORIGINS` |
| Stale answer after planner change | Bump `CACHE_KEY_VERSION` or delete `.cache/` |
| `verify_demo_9q_local.py` fails on checkpoint mismatch | Treat as demo-data drift: inspect `docs/demo-checkpoints.json`, confirm whether the DB changed, then rerun with `--update-checkpoints` only if the new baseline is intentional |
| pytest temp errors on Windows | Already handled via `pytest.ini` `--basetemp=./.tmp/pytest_tmp`; ensure `.tmp/` is writable |
| Mock data changes not visible | Delete `ptsc_demo.db` then restart backend (init_db is a no-op when file exists) |

More: [troubleshooting/common-errors.md](troubleshooting/common-errors.md).

Demo flow: [demo-day-runbook.md](demo-day-runbook.md).

## Key Endpoints

`POST /api/query` · `POST /api/query/stream` · `GET /api/logs` · `POST /api/evals/run` · `GET /api/health` · `GET /api/health/schema-check`

Full list: [API.md](API.md).

## Env Var Quick List

`OPENAI_API_KEY` · `MODEL` · `DB_PATH` · `CACHE_DIR` · `CORS_ORIGINS` · `BACKEND_PORT` · `FRONTEND_PORT` · `CONVERSATION_STORE` · `REDIS_URL` · `PRODUCTION_MODE` · `RATE_LIMIT_ENABLED`

Defaults: [.env.example](../.env.example). Production gating: [DEPLOYMENT.md](DEPLOYMENT.md).
