<div align="center">
<img width="1200" height="475" alt="GHBanner" src="https://github.com/user-attachments/assets/0aa67016-6eaf-458a-adb2-6e31a0763ed6" />
</div>

# ORCA AI

Multi-tenant chat-to-data analytics for Vietnamese businesses. Users ask questions in Vietnamese; ORCA plans an intent, generates guarded SQL against tenant data, and returns rows + chart configs + a narrative insight. Runtime source of truth is the [ptsc-chat-data/](ptsc-chat-data/) folder; the directory name is retained for deployment compatibility.

## Tech Stack

- **Backend:** FastAPI, Python 3.10+, aiosqlite, OpenAI Python SDK, Redis (optional, for production session store)
- **Frontend:** React 18, Vite, TypeScript, Tailwind, Recharts, react-markdown
- **Database:** SQLite (`ptsc_demo.db`) — demo/local only
- **Tests:** pytest (backend), vitest + @testing-library/react (frontend)

## Prerequisites

- Python 3.10+
- Node.js 18+
- An OpenAI-compatible API key (set as `OPENAI_API_KEY`)

## Installation & Quick Start

### Linux / macOS

```bash
cd ptsc-chat-data
cp .env.example .env       # then set OPENAI_API_KEY
bash start.sh
```

### Windows (PowerShell)

```powershell
Set-Location ptsc-chat-data
Copy-Item .env.example .env
# Edit .env and set OPENAI_API_KEY
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Terminal 1 - Backend
Set-Location backend
..\.venv\Scripts\python -m uvicorn main:app --host 0.0.0.0 --port 8000

# Terminal 2 - Frontend
Set-Location ..\frontend
npm install
npm run dev -- --host 0.0.0.0 --port 5173
```

Then open:
- Frontend: http://localhost:5173
- Backend health: http://localhost:8000/api/health

## Available Commands

Frontend ([ptsc-chat-data/frontend/package.json](ptsc-chat-data/frontend/package.json)):

| Command | Action |
|---|---|
| `npm run dev` | Start Vite dev server |
| `npm run build` | Type-check (`tsc -b`) and build production bundle |
| `npm run preview` | Preview the built bundle |
| `npm run test` | Run vitest in watch mode |
| `npm run test:run` | Run vitest once (CI-friendly) |

Backend (from `ptsc-chat-data/`):

| Command | Action |
|---|---|
| `python -m uvicorn main:app --host 0.0.0.0 --port 8000` (in `backend/`) | Run API server |
| `pytest tests/backend -q` | Run backend test suite |
| `python scripts/run_demo_15q.py` | 15-question demo smoke test |
| `python scripts/verify_demo_9q_local.py` | 9-question V4 demo verification |
| `python scripts/production_smoke.py --base-url http://localhost:8000` | Production smoke checks |

## Project Structure

```
ptsc-ai/
├── ptsc-chat-data/         # Runtime app (backend + frontend + tests + scripts)
│   ├── backend/            # FastAPI app, planner, sql_engine, insight, mock data
│   ├── frontend/           # React + Vite UI
│   ├── tests/              # pytest suite
│   ├── scripts/            # Demo + smoke runners
│   ├── docs/               # Architecture, API, demo results, rollout roadmap
│   ├── requirements.txt    # Backend runtime deps
│   ├── requirements-dev.txt
│   └── start.sh            # One-shot dev launcher (Linux/macOS)
├── README.md               # This file
├── CLAUDE.md               # Project context for Claude Code sessions
└── .github/                # CI workflows
```

## API Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Health probe |
| GET | `/api/suggestions` | Suggested follow-up questions |
| GET | `/api/logs` | Query log + observability summary |
| POST | `/api/query` | Ask a question (single response) |
| POST | `/api/query/stream` | Ask a question (streaming `table → insight → charts → done`) |
| POST | `/api/evals/run` | Run the eval suite |
| POST | `/api/tasks` | Create a follow-up task from an insight action |
| GET / POST / DELETE | `/api/sessions[/{session_id}]` | Chat session CRUD |

## Environment Variables

Set these in `ptsc-chat-data/.env` (see [ptsc-chat-data/.env.example](ptsc-chat-data/.env.example)). Keys only — refer to that file for defaults.

**LLM**

- `OPENAI_API_KEY`
- `MODEL`
- `SAVING_MODEL`
- `LLM_LOG_FILE`
- `LLM_LOG_MAX_CHARS`

**Storage & cache**

- `CACHE_DIR`
- `CACHE_TTL_SECONDS`
- `DB_PATH`
- `DATA_CONNECTOR` (`sqlite` | `duckdb` | `postgres`)
- `DATABASE_URL`
- `LOG_FILE`
- `TRACE_LOG_FILE`
- `LEARNING_STORE` (`sqlite` | `postgres`)
- `LEARNING_DATABASE_URL`

**Server**

- `BACKEND_PORT`
- `FRONTEND_PORT`
- `CORS_ORIGINS`
- `MAX_RESULT_ROWS`
- `SQL_TIMEOUT_SECONDS`
- `SQL_PIPELINE_TIMEOUT_SECONDS`
- `STREAM_POSTPROCESS_TIMEOUT_SECONDS`
- `SQL_PROGRESS_HANDLER_STEPS`

**Sessions & traces**

- `CONVERSATION_STORE` (`in_memory` | `redis`)
- `REDIS_URL`
- `TRACE_STORE` (`in_memory` | `jsonl`)
- `SESSION_TTL_SECONDS`

**Production & rate limiting**

- `PRODUCTION_MODE`
- `ENABLE_PRODUCTION_UPGRADES`
- `ENABLE_INSIGHT_FALLBACK_FORCE_MODE`
- `ENABLE_FLEXIBLE_MODEL_PRICING`
- `ENABLE_ATOMIC_SEED_ENRICHMENT`
- `DEMO_SCRIPT_MODE`
- `RATE_LIMIT_ENABLED`
- `RATE_LIMIT_WINDOW_SECONDS`
- `RATE_LIMIT_MAX_REQUESTS`

**Ambiguity**

- `AMBIGUITY_CLARIFY_CONFIDENCE_THRESHOLD`
- `AMBIGUITY_CONFIDENCE_GAP_THRESHOLD`

**Frontend** (in `ptsc-chat-data/frontend/.env`)

- `VITE_API_BASE_URL`

## Verification

Backend tests:

```bash
cd ptsc-chat-data
pip install -r requirements-dev.txt
pytest tests/backend -q
```

Frontend build + tests:

```bash
cd ptsc-chat-data/frontend
npm install
npm run build
npm run test:run
```

Production deployment checklist: [ptsc-chat-data/docs/DEPLOYMENT.md](ptsc-chat-data/docs/DEPLOYMENT.md).

## More Documentation

- [ptsc-chat-data/README.md](ptsc-chat-data/README.md) — runtime-specific README
- [ptsc-chat-data/docs/INDEX.md](ptsc-chat-data/docs/INDEX.md) — documentation hub
- [CLAUDE.md](CLAUDE.md) — context for Claude Code sessions
