# PTSC Chat-to-Data

Prototype chat-to-SQL analytics stack for PTSC.

This folder is the canonical source of truth for running and developing the PTSC product.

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
2. Set `OPENAI_API_KEY` in `.env` for LLM-powered queries (optional if you only need to run FE/BE and basic health checks).
3. Optional: adjust CORS and runtime limits in `.env`.

## Run (Linux/macOS)

From `ptsc-chat-data`:

```bash
bash start.sh
```

The app starts at `http://localhost:5173` and backend at `http://localhost:8000`.

## Run (Windows PowerShell)

From `ptsc-chat-data`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Set-Location frontend
npm install
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd ..\\backend; ..\\.venv\\Scripts\\python -m uvicorn main:app --host 0.0.0.0 --port 8000"
npm run dev -- --host 0.0.0.0 --port 5173
```

## Frontend API Base URL

The frontend reads `VITE_API_BASE_URL` from `frontend/.env`.

Default:

```env
VITE_API_BASE_URL=http://localhost:8000/api
```

## Quality Gates

Backend tests:

```bash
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

## LLM Interaction Logs

- LLM request/response interactions are written to JSONL at `ptsc-chat-data/llm_interactions.jsonl` by default.
- Configure via `.env`:
	- `LLM_LOG_FILE` (path to log file)
	- `LLM_LOG_MAX_CHARS` (truncate very large prompt/response bodies)
