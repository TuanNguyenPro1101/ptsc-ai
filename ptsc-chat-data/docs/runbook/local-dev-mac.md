# Local Dev on this Mac (ORCA AI)

Authoritative guide for running ORCA AI **locally on this machine**. `docs/DEPLOYMENT.md`
covers prod (Railway). **Local does NOT use Supabase** — see the note at the bottom.

> **Canonical local checkout: `/Users/zik/ORCA`** (copied out of iCloud — iCloud's
> sync layer makes file-heavy work like `pytest` pathologically slow). Do all dev/test
> work there. An iCloud copy at `.../[local] ORCA AI/` still exists as a source backup;
> don't run tests from it. The iCloud path has a space + brackets, so **quote** it.

## TL;DR — start everything

```bash
cd "<repo>/ptsc-chat-data"
docker compose up -d postgres     # local Postgres (pgvector); usually already up as `ptsc-postgres`
bash start.sh                     # venv + npm install + uvicorn:8010 + vite:5173 (both backgrounded)
# → frontend http://localhost:5173 · backend health http://localhost:8010/api/health
```

`start.sh` reads `BACKEND_PORT`/`FRONTEND_PORT` from `.env` (8010 / 5173), creates/activates
`.venv`, and launches both servers. It does **not** start Postgres — that container must be running first.

## What runs where

| Piece | How | Port | Notes |
|---|---|---|---|
| Postgres | docker `ptsc-postgres` (pgvector pg16) | 5432 | db `ptsc_ai`, user/pass `ptsc/ptsc`. The **only** dockerized piece. |
| Backend | native `uvicorn` | 8010 | `DATA_CONNECTOR=postgres` → `localhost:5432` |
| Frontend | native `vite` | 5173 | `VITE_API_BASE_URL=http://127.0.0.1:8010/api` |
| Redis | optional, not required | 6379 | local stores are `in_memory` |
| Firecrawl | optional (URL→RAG only) | 3002 | see `firecrawl-selfhost.md` |

## Prod-ops CLIs installed on this Mac (authenticated)

This machine has the prod tooling installed and logged in — an agent can verify/deploy prod directly instead of asking the owner to read dashboards:

| CLI | Invoke | Auth / scope | Use for |
|---|---|---|---|
| Railway | `railway …` | logged in (`railway whoami`) · project `orca_ai` / env `production` / service `orca-ai` | `railway status [--json]` (deploy state + active **commit** in `meta.commitHash`), `railway logs [--build]` |
| GitHub | `gh …` | logged in · repo `TuanNguyenPro1101/ptsc-ai` | PRs/branches/CI status; `git push origin <b>:v7-fast-track` auto-deploys prod |
| Supabase | `supabase …` | logged in · prod project `ucxtibcyfzxmehjkqive` | DB/RLS inspection (prod Postgres is Supabase) |
| Vercel | `vercel …` (on PATH, v54+) | logged in as `tuannguyenpro1101` · FE is linked in `frontend/.vercel/project.json` (project `prj_xSVg89uzJJyPB3q2pArBnEAMyJ7f`, **team** scope `team_tZmBdbmiR9meHt3uUBaGZYt2`) | FE deploy state for `orca.thegeng.com` |

⚠️ Vercel project lives under a **team**, not the personal scope — `vercel projects ls` in a random dir shows "No projects found". **Run vercel commands from `ptsc-chat-data/frontend/`** (the linked dir resolves the team/project automatically): `vercel ls` (recent deploys + Ready state), `vercel inspect <url>` (target/status + Aliases — the production deploy carries the `orca.thegeng.com` alias).

Verifying a prod deploy (after a `v7-fast-track` push): `railway status` → wait `Building`→`Deploying`→`● Online`; `railway status --json` → confirm `meta.commitHash` == your pushed SHA; `curl https://api.orca.thegeng.com/api/health` → 200; FE — `(cd frontend && vercel ls)` top row should be `Production · ● Ready`, and `vercel inspect <that-url>` should list `orca.thegeng.com` under Aliases; `curl -o/dev/null -w '%{http_code}' https://orca.thegeng.com` → 200. **Never print** `SUPABASE_ANON_KEY` / `DATABASE_URL` / service-role values (gitleaks-guarded; mask in any output). RLS spot-check uses the anon key from `.env` → all sensitive tables must return **401**.

## Manual start (when you need control — e.g. restarting just the backend)

`python` is **not** on PATH — use the venv python explicitly (or `source .venv/bin/activate` first).

```bash
# Backend
cd "<repo>/ptsc-chat-data/backend"
../.venv/bin/python -m uvicorn main:app --host 0.0.0.0 --port 8010

# Frontend (separate shell)
cd "<repo>/ptsc-chat-data/frontend" && npm run dev -- --host 0.0.0.0 --port 5173
```

## ⚠️ Gotchas that waste hours (read these)

1. **Backend code does NOT hot-reload.** We run uvicorn without `--reload`. A stale process keeps
   serving the **old** code on the port — you "fix" a bug and see no change. After any backend edit,
   kill by port and restart:
   ```bash
   lsof -ti :8010 | xargs kill -9 2>/dev/null
   cd "<repo>/ptsc-chat-data/backend" && ../.venv/bin/python -m uvicorn main:app --host 0.0.0.0 --port 8010
   ```
   Multiple stale PIDs from past sessions can pile up on 8010 — `xargs kill -9` clears them all.
2. **The chat UI calls `/api/query/stream` (SSE), not `/api/query`.** When verifying chat or
   web-search behavior, hit the **stream** endpoint — the two paths can diverge (they did, once).
3. **Hard-refresh the browser** after FE edits. Vite HMR is usually fine, but the bundle cache occasionally isn't.
4. **Tests — use the wrapper, NOT raw pytest.** Run `bash scripts/test-backend.sh -q`
   (pass any pytest args). Raw `pytest tests/backend` is a **40-minute trap**: the
   committed `.env` points config at the live Supabase Postgres + Redis, so pytest
   *collection* hangs ~6.5 min on import-time network calls (0% CPU) and execution
   makes real OpenAI calls. The wrapper moves `.env` aside (restored on any exit) and
   sets `OPENAI_API_KEY=test-key` → CI parity → ~5 min, fully green. (Env-var overrides
   alone aren't enough — subprocess tests like `test_activation_cli` re-read `.env` from
   disk.) Frontend: `cd frontend && npm run test:run`.
5. **Reseed is a no-op when data exists.** Don't reset the local DB unless you know why (see Reset below).

## Local auth (no login screen)

`AUTH_ENABLED=false` (backend) + `VITE_AUTH_ENABLED=false` (FE). The FE auto-sends a pilot identity
(`codex@local`, org `default`, role Admin). For raw API testing, send the pilot headers yourself:

```bash
curl -s http://localhost:8010/api/orgs/current/features \
  -H "X-App-User: you@local" -H "X-App-Role: admin" -H "X-App-Org-Id: default" | python3 -m json.tool
```

Header names come from `AUTH_USER_HEADER` / `AUTH_ROLE_HEADER` / `AUTH_ORG_HEADER`
(defaults `X-App-User` / `X-App-Role` / `X-App-Org-Id`). Local work is almost always against org `default`.

## Testing the paid features locally

### Web search (chat globe toggle)
- Flags: `WEB_SEARCH_AGENT_ENABLED=true`, **`WEB_SEARCH_AGENT_DEFAULT_ON=false`**. Web search is
  *available* but **OFF by default for a new workspace** — an admin must turn it on in
  **Quản lý workspace → Thiết lập**. The `default` org already has it ON (stored setting).
- Effective state = `deployment_enabled AND tier_allowed (growth/business) AND admin_enabled`.
  If the toggle "does nothing", check `/api/orgs/current/features` → `web_search.enabled`.
- Behavior: toggle ON = always search; toggle OFF + a keyword (`tỷ giá`, `tin tức`, `hôm nay`,
  `lãi suất`, …) auto-activates web search and flips the toggle on. Keyword detection is
  diacritic-safe and authoritative on the **backend** (`_question_wants_web_search` in
  `backend/routers/query.py`). Verify end-to-end:
  ```bash
  curl -s -N -X POST http://localhost:8010/api/query/stream \
    -H "Content-Type: application/json" \
    -H "X-App-User: you@local" -H "X-App-Role: admin" -H "X-App-Org-Id: default" \
    -d '{"question":"tỷ giá hôm nay","session_id":"t1","web_search_mode":"off"}'
  ```
  Expect an SSE `web_sources` event + `request_intent=web_company_fusion`.

### AI Excel import
- Flag `AI_EXCEL_IMPORT_ENABLED=true`. Upload via **Workspace Hub → Thiết lập** (Excel dropzone).
  Requires a real `OPENAI_API_KEY` in `.env`.

### Firecrawl URL → RAG (optional)
- `FIRECRAWL_ENABLED=true`, `FIRECRAWL_BASE_URL=http://localhost:3002`. Start the Firecrawl stack per
  `firecrawl-selfhost.md`. Add a URL via **Workspace Hub → Thiết lập** (URL input) → it ingests as a
  `webpage` RAG document that **counts against the tier doc limit**.
- `ENABLE_RAG=false` in local `.env` — RAG retrieval at query time is off, but URL/Excel ingestion
  still stores docs. Flip `ENABLE_RAG=true` and restart to test SQL+RAG fusion.

## Reset / reseed local Postgres
- The backend bootstraps schema on startup (idempotent). To wipe and start clean:
  ```bash
  docker compose down -v && docker compose up -d postgres   # destroys ptsc_postgres_data; re-onboard from scratch
  ```

## Skip note: Supabase is PROD only
This Mac's local stack uses the **docker Postgres at `localhost:5432`**, not Supabase. The
`SUPABASE_*` keys and the prod `DATABASE_URL` are for Railway/prod — **ignore them for local work**
and never point the local backend at Supabase.
