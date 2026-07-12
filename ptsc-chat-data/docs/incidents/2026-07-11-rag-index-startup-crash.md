# Incident — RAG HNSW index build crash-looped prod (2026-07-11)

**Severity:** P0 (full backend outage) · **Duration:** ~09:30–12:27 UTC (~16:30–19:27 UTC+7) · **Surface:** all — BE `api.orca.thegeng.com` returned connection-refused; FE static stayed up.
**Detected by:** QA (mid prod-QA session the app went down).

## What happened
`document_store.ensure_document_tables()` runs on **every FastAPI startup** and built the pgvector **HNSW** index (`m=16, ef_construction=64`) inside one large `conn.execute(ddl)` with **no error handling**. During the QA session, RAG documents were ingested → `document_chunks` grew → the HNSW build began requiring **60 MB**, but Supabase's `maintenance_work_mem` is **32 MB** → `psycopg.errors.ProgramLimitExceeded` → `startup_event` raised → **`Application startup failed. Exiting.`** → Railway restarted → the same build failed again → **crash loop**.

## Two compounding failures
1. **The bug (root cause):** a RAG vector-index build could crash app startup. It should never — the app is fully functional without the vector index (RAG degrades to lexical/tsv search). No fail-open, no elevated `maintenance_work_mem`.
2. **Botched recovery (made it worse + longer):** during recovery, an **old deployment was redeployed from the Railway dashboard** — commit `5288696` ("rename PTSC_API_KEY→APP_API_KEY", **2026-05-16**, ~2 months stale but on v7's history). This served pre-chat-trust / pre-`main.py`-split code with the **same** startup bug, so it also crash-looped. **QA was unknowingly testing 2-month-old code** — their bug reports (heavy-leak `dim_asset`/`fact_asset_utilization`, reversed OEE, wrong OTD) are likely OLD-code bugs already fixed on `8d4c0b4`, and must be re-validated on current code.

## Resolution
- Raised `maintenance_work_mem` at the DB level (`ALTER DATABASE postgres SET maintenance_work_mem='128MB'`) — **stopgap** (a managed-PG pooler can reset session GUCs; the durable fix is the code change below).
- Redeployed **correct** code via `railway redeploy --from-source` (pulled v7 HEAD `8d4c0b4`) → new deploy `c399b461` SUCCESS → health 200 / admin 401 / FE 200.
- **Durable fix (this PR):** `ensure_document_tables` splits the HNSW build into `_ensure_hnsw_index_fail_open` — best-effort `SET maintenance_work_mem='256MB'` + swallow-and-log any build failure. Base tables + cheap indexes still create unconditionally. Hermetic regression test asserts a failing HNSW build leaves startup non-raising.

## Prevention / follow-ups
- **Never "redeploy" an OLD deployment from the Railway dashboard to recover.** It silently rolls prod back to that commit (bypassing v7/CI). To restore, use `railway redeploy --from-source` (pulls the configured branch HEAD) or push to `v7-fast-track`. Added to `docs/runbook/prod-deploy.md`.
- The `ALTER DATABASE … maintenance_work_mem=128MB` stopgap stays in place; the code fix means it is no longer load-bearing.
- **QA:** re-run the prod QA plan on `8d4c0b4`+ (current code) — the earlier results were against stale `5288696`.
- Consider: build the HNSW index once, off the startup hot path (a migration / background job) rather than every boot.
