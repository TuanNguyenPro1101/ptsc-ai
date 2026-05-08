# PTSC Chat-to-Data

Prototype chat-to-SQL analytics stack for PTSC.

This folder is the canonical source of truth for running and developing the PTSC product.

## Status

| Item | Value |
|------|-------|
| Branch | `v3-production` |
| Last updated | 2026-04-30 |
| Backend tests | 357 passed, 16 skipped (0 failed) |
| Demo suite | 15/15 questions (run `python scripts/run_demo_15q.py`) |
| Demo DB | `backend/ptsc_demo.db` — freeze before demo day (do not overwrite or re-seed) |

## Architecture

- Backend: FastAPI + SQLite + OpenAI-based SQL/insight generation.
- Frontend: React + Vite dashboard and chat UI.
- Entry paths:
	- backend: `ptsc-chat-data/backend`
	- frontend: `ptsc-chat-data/frontend`
## Prerequisites

- Python 3.10+
- Node.js 18+
- OpenAI API key

## Environment Setup

1. Copy `.env.example` to `.env` in `ptsc-chat-data`.
2. Set `OPENAI_API_KEY` in `.env`.
3. Optional: adjust CORS and runtime limits in `.env`.
4. Optional for manual frontend startup: copy `frontend/.env.example` to `frontend/.env` and set `VITE_API_BASE_URL` if you are not using `bash start.sh`.

### Production Runtime Controls

- `PRODUCTION_MODE=true` enables strict startup validation for production safety.
- `RATE_LIMIT_ENABLED=true` turns on per-session/IP request throttling for `/api/query` and `/api/query/stream`.
- Tune with:
	- `RATE_LIMIT_WINDOW_SECONDS`
	- `RATE_LIMIT_MAX_REQUESTS`

## Run (Linux/macOS)

From `ptsc-chat-data`:

```bash
bash start.sh
```

`start.sh` now auto-creates `frontend/.env` from `frontend/.env.example` when missing, validates that `OPENAI_API_KEY` starts with `sk-`, and offers a one-step cache warmup using `scripts/verify_demo_9q_local.py`.

The app starts at `http://localhost:5173` and backend health is at `http://127.0.0.1:8010/api/health`.

## Run (Windows PowerShell)

From `ptsc-chat-data`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Set-Location frontend
npm install
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd ..\\backend; ..\\.venv\\Scripts\\python -m uvicorn main:app --host 127.0.0.1 --port 8010"
npm run dev -- --host 0.0.0.0 --port 5173
```

## Frontend API Base URL

The frontend reads `VITE_API_BASE_URL` from `frontend/.env`.

If you launch via `bash start.sh`, this file is bootstrapped automatically on first run.

Default:

```env
VITE_API_BASE_URL=http://127.0.0.1:8010/api
```

## Quality Gates

Backend tests (Linux/macOS):

```bash
pip install -r requirements-dev.txt
pytest tests/backend -q
```

Backend tests (Windows PowerShell):

```powershell
pip install -r requirements-dev.txt
pytest tests/backend -q
```

Frontend build and tests:

```bash
cd frontend
npm install
npm run build
npm run test:run
```

## Production Readiness

- Full production checklist: `docs/DEPLOYMENT.md`
- Local lead-demo checklist: `docs/demo-day-runbook.md`
- One-shot readiness gate: `python scripts/run_demo_readiness_gate.py --base-url http://127.0.0.1:8010`
- Automated smoke suite:

```bash
python scripts/production_smoke.py --base-url http://127.0.0.1:8010
```

## LLM Interaction Logs

- LLM request/response interactions are written to JSONL at `ptsc-chat-data/llm_interactions.jsonl` by default.
- Configure via `.env`:
	- `LLM_LOG_FILE` (path to log file)
	- `LLM_LOG_MAX_CHARS` (truncate very large prompt/response bodies)
