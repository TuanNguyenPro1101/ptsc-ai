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

## Test

```bash
cd ptsc-chat-data
pytest tests/backend -q                    # backend
cd frontend && npm run test:run            # frontend
python scripts/verify_demo_9q_local.py     # V4 demo (9q)
python scripts/verify_regression_15q.py    # quality gate regression (15q)
python scripts/pre_demo_quality_gate.py --base-url http://127.0.0.1:8010
python scripts/run_demo_15q.py             # legacy demo (15q)
python scripts/production_smoke.py --base-url http://127.0.0.1:8010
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

Bump `CACHE_KEY_VERSION` in [backend/cache.py](../backend/cache.py) (current: `sql-v8-demo9-locked`), or delete `ptsc-chat-data/.cache/`.

## Common Fixes

| Symptom | Fix |
|---|---|
| Backend won't start, `OPENAI_API_KEY is required` | Set it in `ptsc-chat-data/.env` |
| Backend won't start, `OPENAI_API_KEY format appears invalid` | Key must start with `sk-` |
| Frontend can't reach backend | Check `VITE_API_BASE_URL` and `CORS_ORIGINS` |
| Stale answer after planner change | Bump `CACHE_KEY_VERSION` or delete `.cache/` |
| pytest temp errors on Windows | Already handled via `pytest.ini` `--basetemp=./.tmp/pytest_tmp`; ensure `.tmp/` is writable |
| Mock data changes not visible | Delete `ptsc_demo.db` then restart backend (init_db is a no-op when file exists) |

More: [troubleshooting/common-errors.md](troubleshooting/common-errors.md).

## Key Endpoints

`POST /api/query` · `POST /api/query/stream` · `GET /api/logs` · `POST /api/evals/run` · `GET /api/health`

Full list: [API.md](API.md).

## Env Var Quick List

`OPENAI_API_KEY` · `MODEL` · `DB_PATH` · `CACHE_DIR` · `CORS_ORIGINS` · `BACKEND_PORT` · `FRONTEND_PORT` · `CONVERSATION_STORE` · `REDIS_URL` · `PRODUCTION_MODE` · `RATE_LIMIT_ENABLED`

Defaults: [.env.example](../.env.example). Production gating: [DEPLOYMENT.md](DEPLOYMENT.md).
