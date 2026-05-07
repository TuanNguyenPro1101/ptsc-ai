<div align="center">
<img width="1200" height="475" alt="GHBanner" src="https://github.com/user-attachments/assets/0aa67016-6eaf-458a-adb2-6e31a0763ed6" />
</div>

# PTSC AI

PTSC AI is a chat-to-data analytics project.

The active product lives in `ptsc-chat-data`.

## Current Status

- Repository is active and synced on `main`.
- Backend and frontend implementation are maintained under `ptsc-chat-data`.
- Root-level scaffold files are kept for compatibility only and are not the runtime source of truth.

## Product Location

- Main project docs: `ptsc-chat-data/README.md`
- Backend: `ptsc-chat-data/backend`
- Frontend: `ptsc-chat-data/frontend`
- Backend tests: `ptsc-chat-data/tests/backend`

## Quick Start

### Windows (PowerShell)

```powershell
Set-Location ptsc-chat-data
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Set-Location frontend
npm install
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd ..\\backend; ..\\.venv\\Scripts\\python -m uvicorn main:app --host 0.0.0.0 --port 8000"
npm run dev -- --host 0.0.0.0 --port 5173
```

### Linux/macOS

```bash
cd ptsc-chat-data
bash start.sh
```

App URL: `http://localhost:5173`  
API URL: `http://localhost:8000`

## Environment

1. Copy `ptsc-chat-data/.env.example` to `ptsc-chat-data/.env`.
2. Set `OPENAI_API_KEY` for LLM-powered queries (optional if you only need to run FE/BE and basic health checks).
3. (Frontend) set `ptsc-chat-data/frontend/.env` if you need a custom API base URL.

## Testing

```bash
cd ptsc-chat-data
pip install -r requirements-dev.txt
pytest tests/backend -q
```
