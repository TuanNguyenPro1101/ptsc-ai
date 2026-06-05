# Deployment

> **The actual prod deploy flow lives in [runbook/prod-deploy.md](runbook/prod-deploy.md)** —
> push to `v7-fast-track` auto-deploys the backend (Railway `orca-ai` → api.orca.thegeng.com)
> and frontend (Vercel `orca-ai` → orca.thegeng.com) from the same push. That runbook is
> authoritative for the merge→push→verify procedure, the Railway env feature flags
> (`MARKITDOWN_ENABLED`/`AI_EXCEL_IMPORT_ENABLED` ON; web-search/Firecrawl flag-off), the
> ⚠️ **CI-bypass caveat** (v7's `lint`+`backend-tests` checks are chronically red — bypassed;
> the CTO local-gate re-run is the real safety net), and rollback. The Docker-Compose /
> Cloud-Run examples lower in this file are **legacy** (kept for reference / self-host).

> Replaces the previous `production-checklist.md`. Same content, with the smoke-suite expectations and deployment hardening notes pulled in.

## Required Environment Settings

Set these in `.env` before running production:

- `PRODUCTION_MODE=true`
- `CONVERSATION_STORE=redis`
- `REDIS_URL=redis://<host>:6379/0`
- `TRACE_STORE=jsonl`
- `TRACE_LOG_FILE=/var/log/orca/query_traces.jsonl`
- `LOG_FILE=/var/log/orca/query_log.jsonl`
- `DB_PATH=/var/lib/orca/orca_demo.db`
- `CORS_ORIGINS=https://<your-frontend-domain>`

Startup validation (in [backend/config.py](../backend/config.py) `validate_runtime_settings`) rejects launch when `PRODUCTION_MODE=true` and any of the following are still unsafe:

- `CORS_ORIGINS` contains `localhost` or `127.0.0.1`
- `CONVERSATION_STORE` is not `redis`
- `TRACE_STORE` is not `jsonl`
- `DB_PATH` points to in-memory SQLite (`:memory:`)
- Required positive timeouts / TTLs are zero or negative

## Security & Deployment Notes

- Put backend behind a reverse proxy or load balancer with HTTPS termination
- Do not expose the backend directly to the public Internet over plain HTTP
- Mount persistent volumes for the DB and JSONL logs
- Configure external log shipping for alerting and retention
- Keep `OPENAI_API_KEY` in a secret store, not in the repo or images
- FastAPI docs are disabled automatically when `PRODUCTION_MODE=true`; do not re-expose `/docs`, `/redoc`, or `/openapi.json` at the proxy
- Keep `MCP_GATEWAY_ENABLED=false` before launch until tenant scoping is hardened end-to-end
- Do not inject browser-side static auth secrets such as `VITE_APP_KEY` or `VITE_AUTH_TOKEN`; frontend auth should come from the user session only

## Rate Limiting

Per-session/IP throttling for `/api/query` and `/api/query/stream`:

- `RATE_LIMIT_ENABLED=true`
- `RATE_LIMIT_WINDOW_SECONDS` (default 60)
- `RATE_LIMIT_MAX_REQUESTS` (default 30)

## Scheduled Jobs

Email executive briefings use Railway Cron calling the internal backend endpoint.

- Keep `EMAIL_BRIEFINGS_ENABLED=false` until the feature is fully validated
- Set a strong shared secret in `INTERNAL_CRON_SECRET`
- Configure Railway Cron to `POST /api/internal/cron/run-briefings` at `30 0 * * *` UTC
- Send header `X-Cron-Secret: <INTERNAL_CRON_SECRET>`
- Use `?dry_run=true` while validating deployment wiring to avoid live sends

## Internal Operator Surfaces

- `/api/internal/logs`
- `/api/internal/ops/summary`
- `/api/internal/evals/run`
- `/api/internal/briefings/replay`

All of these routes require `X-Cron-Secret` and should stay off the public frontend.

## Smoke Suite

```bash
cd ptsc-chat-data
python scripts/production_smoke.py --base-url http://127.0.0.1:8010
```

Validates:

- 4 core API query scenarios return SQL + non-empty rows
- Stream event order is `table → insight → charts → done`
- Follow-up scope retention in the same session

Manual checks after script:

- Restart Redis and repeat a follow-up query with the same `session_id`
- Run a malformed-data scenario (null/missing values) and confirm safe fallback
- Verify mobile rendering (≤390 px width) for result tabs and chart area

## Database Setup (Production)

SQLite is demo-only; pilots and production should use a managed DB or a controlled read-only replica. The `mock_data.init_db` seed path is a no-op when the DB file already exists, so promoting a real DB simply means pointing `DB_PATH` at it.

## Pilot Infra With Docker

For Phase 2 prep on a local machine with Docker Desktop:

```bash
cd ptsc-chat-data
docker compose up -d redis postgres
docker compose ps
```

This starts:

- Redis on `localhost:6379` for `CONVERSATION_STORE=redis`
- Postgres 16 + pgvector on `localhost:5432` for `LEARNING_STORE=postgres`
- The same Postgres service can also be used to smoke-test `DATA_CONNECTOR=postgres` before the real F&A mart exists.

Pilot learning-store settings:

```env
DATA_CONNECTOR=postgres
DATABASE_URL=postgresql://orca:orca@localhost:5432/orca_ai
CONVERSATION_STORE=redis
REDIS_URL=redis://localhost:6379/0
OPERATIONS_STORE=postgres
OPERATIONS_DATABASE_URL=postgresql://orca:orca@localhost:5432/orca_ai
ENABLE_FEWSHOT_RETRIEVAL=true
ENABLE_SEMANTIC_SQL_CACHE=true
LEARNING_STORE=postgres
LEARNING_DATABASE_URL=postgresql://orca:orca@localhost:5432/orca_ai
```

The pgvector tables are initialized from `infra/postgres/init/001_learning_store.sql`, F&A mart tables from `002_fna_schema.sql`, and pilot operational tables (`feedback`, `pilot_user_policy`, `audit_log`) from `003_audit_extensions.sql`. SQLite is now only the offline demo / isolated unit-test fallback; local pilot testing should use Postgres for data, learning, RAG, audit, feedback, and RBAC policy.

Validate a pilot source before pointing the app at it:

```bash
.venv/bin/python scripts/validate_fna_source.py --connector sqlite --db-path ./ptsc_pilot_fna.db --contract excel
.venv/bin/python scripts/validate_fna_source.py --connector postgres --database-url postgresql://orca:orca@localhost:5432/orca_ai --contract excel
```

Seed local Postgres with mock F&A data:

```bash
.venv/bin/python scripts/seed_postgres_fna.py --database-url postgresql://orca:orca@localhost:5432/orca_ai
.venv/bin/python scripts/validate_fna_source.py --connector postgres --database-url postgresql://orca:orca@localhost:5432/orca_ai --contract mart
```

Ingest sample business documents for RAG:

```bash
.venv/bin/python scripts/ingest_rag_documents.py --source docs/sample-rag --database-url postgresql://orca:orca@localhost:5432/orca_ai
.venv/bin/python scripts/search_rag.py "điều khoản bảo lãnh thực hiện hợp đồng PVN" --database-url postgresql://orca:orca@localhost:5432/orca_ai
```

Enable the API endpoint:

```env
ENABLE_RAG=true
RAG_DATABASE_URL=postgresql://orca:orca@localhost:5432/orca_ai
# Paid-user test canary defaults.
RAG_SYNTHESIS_ENABLED=true
ENABLE_LLM_INTENT_CLASSIFIER=true
RAG_CROSS_ENCODER_RERANKER_ENABLED=true
AUTH_ENABLED=true
APP_API_KEY=<shared-local-secret>
```

Optional RAG upgrades:

- `RAG_SYNTHESIS_ENABLED=true` adds a grounded Vietnamese answer over the retrieved snippets.
- `ENABLE_LLM_INTENT_CLASSIFIER=true` only handles ambiguous routing cases; regex safety and strong analytics/document rules remain authoritative.
- `RAG_CROSS_ENCODER_RERANKER_ENABLED=true` uses a local `sentence-transformers` cross-encoder if that dependency and model are pre-installed. If unavailable, the pipeline falls back to the LLM reranker.
- Startup creates `idx_document_chunks_embedding_hnsw` when ensuring RAG tables. The manual `scripts/rag_hnsw_index.sql` remains useful for creating the index ahead of deploy or recreating it with `CONCURRENTLY`.

## Rollout Roadmap

Phased rollout plan, KPIs, owner gating decisions: [rollout-roadmap.md](rollout-roadmap.md). (Legacy reference: written during the PTSC pilot; still useful for phase-gate templates.)

## Full Stack Docker Deploy (Production)

```bash
# 1. Copy and fill in real secrets
cp .env.production.example .env
# edit .env → set OPENAI_API_KEY, DATABASE_URL, STRIPE_*, SUPABASE_*, SENTRY_DSN

# 2. Run DB migrations against production Postgres
psql $DATABASE_URL < infra/postgres/init/001_learning_store.sql
psql $DATABASE_URL < infra/postgres/init/002_fna_schema.sql
psql $DATABASE_URL < infra/postgres/init/003_audit_extensions.sql
psql $DATABASE_URL < infra/postgres/init/004_rag_documents.sql
psql $DATABASE_URL < infra/postgres/init/005_multi_tenant_columns.sql

# 3. Build and start all services
docker compose up -d --build

# 4. Verify
curl https://api.<domain>/api/health   # → {"status":"ok"}
curl https://app.<domain>/health       # → ok  (nginx)

# 5. Run smoke test
source .venv/bin/activate
python scripts/production_smoke.py --base-url https://api.<domain>
```

### Vercel (frontend alternative to Docker)

```bash
cd frontend
vercel --prod
# Set env vars in Vercel dashboard: VITE_API_BASE_URL, VITE_AUTH_ENABLED,
# VITE_SUPABASE_URL, VITE_SUPABASE_ANON_KEY, VITE_SENTRY_DSN
```

### Rollback procedure

```bash
# Backend (Cloud Run)
gcloud run services update-traffic orca-backend --to-revisions=PREV=100

# Frontend (Vercel)
vercel rollback

# Docker Compose
docker compose up -d --build --no-deps backend  # rebuild only backend
```

### Health check endpoint

`GET /api/health` returns `{"status": "ok"}` — used by load balancers, UptimeRobot, and Docker healthcheck.

## Related

- [API.md](API.md) — endpoint surface to gate at the proxy
- [DATABASE.md](DATABASE.md) — DB requirements
- [runbook/oncall.md](runbook/oncall.md) — on-call rotation + alert playbook
- [troubleshooting/common-errors.md](troubleshooting/common-errors.md) — startup validation failures
