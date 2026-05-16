# PTSC AI

Chat-to-data analytics for PTSC (oil & gas). Vietnamese question → planned intent → guarded SQL on SQLite → rows + chart configs + narrative insight. Runtime is in [ptsc-chat-data/](ptsc-chat-data/).

## Coding Principles

These four rules apply to every task in this repo. They bias toward caution over speed — for trivial one-liners, use judgment.

**1. Think Before Coding — don't assume, surface tradeoffs**
Before implementing anything non-trivial: state assumptions explicitly. If multiple interpretations exist, present them — don't pick silently. If something is unclear, stop and ask. This codebase has many cascade points (prompt versions, SQL allowlist, cache keys, DB schema) where a wrong assumption buries itself for sessions.

**2. Simplicity First — minimum code that solves the problem**
No features beyond what was asked. No abstractions for single-use code. No error handling for impossible scenarios. If 50 lines suffice, don't write 200. Ask: "would a senior engineer call this overcomplicated?" If yes, simplify.

**3. Surgical Changes — touch only what you must, clean up only your own mess**
Don't improve adjacent code, comments, or formatting. Don't refactor things that aren't broken. Match existing style even if you'd do it differently. If you notice unrelated dead code, mention it — don't delete it. Every changed line should trace directly to the request. This is especially important here: a stray edit to `semantic.py`, `cache.py`, or any LLM prompt file has silent correctness impact.

**4. Goal-Driven Execution — define success criteria, loop until verified**
Transform tasks into verifiable goals: "fix the bug" → "write a test that reproduces it, then make it pass." For multi-step tasks, state a brief plan with a verify step for each. The demo scripts (`verify_demo_9q_local.py`) are the gold standard — pass those before calling a task done.

## Tech Stack

FastAPI · Python 3.10+ · aiosqlite · OpenAI SDK · Redis (optional, prod) · React 18 · Vite · TypeScript · Tailwind · Recharts · pytest · vitest

## Critical Rules

- **Demo DB is treated as frozen.** Don't reseed `ptsc-chat-data/ptsc_demo.db` without explicit confirmation — the demo scripts (`scripts/verify_demo_9q_local.py`, `scripts/run_demo_15q.py`) depend on stable seed values.
- **`mock_data.init_db` is a no-op when the DB file exists.** To pick up changes to `mock_data.py`, delete the file *and* restart the backend.
- **Bump `CACHE_KEY_VERSION`** in [ptsc-chat-data/backend/cache.py](ptsc-chat-data/backend/cache.py) whenever planner/SQL semantics change. Otherwise cached answers will hide the change.
- **SQL allowlist is in [ptsc-chat-data/backend/semantic.py](ptsc-chat-data/backend/semantic.py)** (`ALLOWED_TABLES` + `SCHEMA_DDL`). Adding a column to `mock_data.py` without also updating `SCHEMA_DDL` will trip the validator.
- **Pre-aggregate billing per contract/project** before joining `fact_contract_billing` to `dim_contract` — the direct join multiplies `SUM(contract_value)` by the number of installments. See `_build_business_unit_comparison_sql` in [ptsc-chat-data/backend/planner.py](ptsc-chat-data/backend/planner.py) for the canonical pattern.
- **Frontend lives in [ptsc-chat-data/frontend/](ptsc-chat-data/frontend/).** The root `/package.json` and `/src/` are an unrelated AI Studio scaffold — don't edit them.
- **Never amend commits, never `--no-verify`, never force-push** without explicit user confirmation.

## Quick Start

```bash
# Linux/macOS
cd ptsc-chat-data && bash start.sh

# Windows PowerShell - backend
cd ptsc-chat-data\backend
..\.venv\Scripts\python -m uvicorn main:app --host 0.0.0.0 --port 8000

# Windows PowerShell - frontend
cd ptsc-chat-data\frontend && npm install && npm run dev -- --host 0.0.0.0 --port 5173
```

URLs: frontend http://localhost:5173 · backend health http://localhost:8000/api/health

## Test

```bash
cd ptsc-chat-data
pytest tests/backend -q                    # backend
cd frontend && npm run test:run            # frontend
python scripts/verify_demo_9q_local.py     # V4 demo (current)
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| Backend won't start, `OPENAI_API_KEY is required` / `format appears invalid` | Set a real `sk-...` key in `ptsc-chat-data/.env` |
| Mock data change not visible | Delete `ptsc-chat-data/ptsc_demo.db` then restart backend (init_db is no-op when file exists) |
| Stale answer after planner/SQL change | Bump `CACHE_KEY_VERSION` in `backend/cache.py` or delete `ptsc-chat-data/.cache/` |
| Frontend can't reach backend | Check `VITE_API_BASE_URL` in `frontend/.env` and `CORS_ORIGINS` in backend `.env` |
| `Disallowed table access` from validator | Either add to `ALLOWED_TABLES` in `semantic.py`, or fix the CTE name extraction regex in `validate_sql_or_raise` |

More: [ptsc-chat-data/docs/troubleshooting/common-errors.md](ptsc-chat-data/docs/troubleshooting/common-errors.md).

## Documentation Map

Detailed docs are split out — do not duplicate their content here.

- [docs/INDEX.md](ptsc-chat-data/docs/INDEX.md) — navigation hub
- [docs/QUICK_REF.md](ptsc-chat-data/docs/QUICK_REF.md) — one-page cheat sheet
- [docs/API.md](ptsc-chat-data/docs/API.md) — endpoint surface, schemas, streaming envelope
- [docs/DATABASE.md](ptsc-chat-data/docs/DATABASE.md) — schema, KPI catalog, reset/reseed
- [docs/TESTING.md](ptsc-chat-data/docs/TESTING.md) — pytest, vitest, demo scripts, eval suite
- [docs/DEPLOYMENT.md](ptsc-chat-data/docs/DEPLOYMENT.md) — production env, gating, smoke
- [docs/ptsc-rollout-roadmap.md](ptsc-chat-data/docs/ptsc-rollout-roadmap.md) — Phase 0 → Phase 3 plan + open decisions
- [docs/demo-results/](ptsc-chat-data/docs/demo-results/) — captured demo run output

## Current State

- Branch: `V4-demo` — V4 demo work (9-question script) is the active demo path
- Latest verified demo run: `docs/demo-results/demo-9q-local-verify.json` (9/9 PASS)
- Cache key version: `sql-v8-demo9-locked` ([backend/cache.py](ptsc-chat-data/backend/cache.py))

For multi-phase rollout context (Phase 0 demo → Phase 1 F&A pilot → Phase 2 domain expansion → Phase 3 enterprise), see [docs/ptsc-rollout-roadmap.md](ptsc-chat-data/docs/ptsc-rollout-roadmap.md).
