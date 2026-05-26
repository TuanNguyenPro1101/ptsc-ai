# Security Prelaunch Hardening Report

Date: 2026-05-26

## Scope

This patch closes the pre-launch findings identified in the security review for:

- unauthenticated chat session CRUD
- public observability and eval endpoints
- production route/schema discovery via FastAPI docs
- browser-side auth secret footguns
- internal briefing replay exposure
- pre-launch MCP enablement risk

## Decisions Applied

- Legacy chat sessions were reset instead of backfilled. Existing accounts are test accounts only, so ownership was not inferred from incomplete legacy rows.
- Logs, ops summary, and eval execution were removed from the public app and kept as internal-only routes guarded by `X-Cron-Secret`.
- Browser-side static auth secret support was removed entirely (`VITE_APP_KEY`, `VITE_AUTH_TOKEN`).
- MCP remains disabled for launch, and production startup now rejects `MCP_GATEWAY_ENABLED=true`.

## What Changed

### 1. Session auth and ownership isolation

- `backend/routers/sessions.py`
  - all `/api/sessions*` routes now require an authenticated actor
  - all reads/writes are scoped by `(org_id, user_id, session_id)`
- `backend/routers/_deps.py`
  - added `_require_authenticated_access(...)`
- `backend/semantic.py`
  - `chat_sessions` schema now stores `org_id`, `user_id`, `id`
- `backend/sqlite_migrations.py`
  - added `024_chat_sessions_owner_scope`
  - resets legacy chat session data and recreates owner-scoped storage

### 2. Public observability surfaces removed

- `backend/routers/ops.py`
  - moved public ops endpoints to internal-only:
    - `GET /api/internal/logs`
    - `GET /api/internal/ops/summary`
    - `POST /api/internal/evals/run`
  - all guarded by `X-Cron-Secret`
- `backend/routers/briefings.py`
  - moved replay route to `POST /api/internal/briefings/replay`
  - guarded by `X-Cron-Secret`
- `backend/routers/internal.py`
  - reuses the shared internal-secret guard

### 3. Architecture disclosure reduced in production

- `backend/main.py`
  - disables `docs`, `redoc`, and `openapi.json` when `PRODUCTION_MODE=true`

### 4. Frontend secret and debug surface cleanup

- `frontend/src/api.ts`
  - removed `VITE_APP_KEY` and `VITE_AUTH_TOKEN` handling
- `frontend/src/AppShell.tsx`
  - removed static auth-token based workspace context detection
- `frontend/src/components/ResultPanel.tsx`
  - removed `SQL & Logs` tab from the app
- `frontend/.env.example`
  - removed `VITE_APP_KEY`
  - removed `VITE_AUTH_TOKEN`
- rebuilt `frontend/dist-public/` so public static assets no longer expose the removed tab/paths

### 5. MCP launch guard

- `backend/config.py`
  - production validation now rejects `MCP_GATEWAY_ENABLED=true`
  - this converts the launch decision into a hard runtime guard

## Verification

Executed successfully:

- `./.venv/bin/python scripts/check_schema_sync.py`
- `./.venv/bin/pytest -c ./pytest.ini --import-mode=importlib tests/backend -q`
- `npm run test:run`
- `npm run build`
- `VITE_PUBLIC_DEMO_MODE=true VITE_BUILD_OUT_DIR=dist-public npm run build`
- `./.venv/bin/python scripts/verify_demo_9q_local.py`

Observed results:

- backend: `1135 passed, 31 skipped`
- frontend: `109 passed`
- local demo verification: `9/9 PASS`
- production docs check: `docs_url=None`, `redoc_url=None`, `openapi_url=None`

## Security Invariants After Patch

- Anonymous callers cannot create, list, fetch, rename, or delete chat sessions.
- One user cannot access another user's sessions even inside the same org.
- Public app users cannot hit logs, ops summary, eval execution, or briefing replay routes.
- Production FastAPI route/schema discovery is disabled.
- Public frontend builds do not embed the removed static auth secret flow.
- Production deployments cannot accidentally launch with MCP enabled.

## Remaining Follow-up

- MCP tenant-scoped execution is intentionally deferred. Do not remove the production guard until a separate hardening pass lands for tool call context propagation and scoped tool discovery.
- Historical/audit design docs may still mention legacy public ops paths for chronology, but runtime docs were updated to reflect the secured surface.
