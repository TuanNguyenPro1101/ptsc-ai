<div align="center">
<img width="1200" height="475" alt="GHBanner" src="https://github.com/user-attachments/assets/0aa67016-6eaf-458a-adb2-6e31a0763ed6" />
</div>
<!--  -->
# PTSC AI

PTSC AI is a chat-to-data analytics application for PTSC, with a FastAPI backend and React/Vite frontend.

The runtime source of truth is the `ptsc-chat-data` folder.

## Current Project Status

- Branch: `main`
- Product state: active and deployable in local environment
- Backend test suite: passing (`72 passed`, last run on 2026-04-27)
- Primary runtime endpoints:
	- Frontend: `http://localhost:5173`
	- Backend health: `http://localhost:8000/api/health`

## Recent Updates (V2 Memory Upgrade)

- Conversation memory upgraded to dual-scope model:
	- `root_anchor` for original cohort context
	- `current_focus` for latest explicitly referenced entity scope
- Follow-up resolved reference now includes both `source_scope` and `anchor_scope`.
- Follow-up SQL guardrails now validate scope filters with stronger value coverage checks.
- Ambiguity clarification policy now uses both confidence threshold and confidence-gap threshold.
- Frontend Logs tab now displays follow-up scope debug (`source_scope`, `anchor_scope`, `filters_applied`) in real time.

## What Is Implemented

### Backend Capabilities

- Chat query API with both standard and streaming flows:
	- `POST /api/query`
	- `POST /api/query/stream`
- Follow-up context memory and scoped reference resolution for multi-turn questions.
- Query planner/router with deterministic and LLM-assisted planning paths.
- SQL generation pipeline with guardrails and correction attempts.
- Insight generation and chart configuration output for dashboard rendering.
- Observability tracking:
	- per-stage latency
	- token usage
	- estimated LLM cost
- Logs and evaluation APIs:
	- `GET /api/logs`
	- `POST /api/evals/run`

### Frontend Capabilities

- Chat experience with streaming response support.
- Result rendering for table, chart, and insight payloads.
- Logs and observability view for stage metrics, cost/tokens, and evaluation results.
- Follow-up scope debug visualization for source/anchor scopes and applied filters.

## Repository Layout

- Product documentation: `ptsc-chat-data/README.md`
- Backend app: `ptsc-chat-data/backend`
- Frontend app: `ptsc-chat-data/frontend`
- Backend tests: `ptsc-chat-data/tests/backend`

## Local Run Guide

### Windows (PowerShell)

```powershell
Set-Location ptsc-chat-data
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

### Linux/macOS

```bash
cd ptsc-chat-data
bash start.sh
```

## Environment Setup

1. Copy `ptsc-chat-data/.env.example` to `ptsc-chat-data/.env`.
2. Set `OPENAI_API_KEY` in `.env`.
3. Optionally set frontend API base URL in `ptsc-chat-data/frontend/.env`:

```env
VITE_API_BASE_URL=http://localhost:8000/api
```

Production deployment checklist and smoke validation:

- Checklist: `ptsc-chat-data/docs/production-checklist.md`
- Smoke script: `ptsc-chat-data/scripts/production_smoke.py`

## Verification Commands

Backend tests:

```bash
cd ptsc-chat-data
pip install -r requirements-dev.txt
mkdir -p .tmp
TMPDIR=$(pwd)/.tmp pytest tests/backend -q
```

Frontend build:

```bash
cd ptsc-chat-data/frontend
npm run build
```
