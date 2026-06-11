# ORCA AI

Multi-tenant chat-to-data analytics platform. Vietnamese question → planned intent → guarded SQL on SQLite (or Postgres per tenant) → rows + chart configs + narrative insight. Runtime is in [ptsc-chat-data/](ptsc-chat-data/) (the directory name is legacy from the first demo customer — do not rename without explicit confirmation since deploy/env paths depend on it).

Four industry templates ship today: `heavy_industry` (EPC / oil & gas), `commerce_logistics` (retail / 3PL / fleet), `real_estate_services` (residential dev / hospitality / F&B / services), and `mechanical_manufacturing` (CNC / production + B2B sales). Each carries its own `schema.sql`, `metrics.yml`, `personas.yml`, `starter_questions.json`, `few_shot_examples.jsonl`, `eval_golden_set.jsonl`, and `sample_corpus/`. A shared `templates/_shared/` layer adds VAS TT200 overlay metrics + accounting views applied per tenant.

## Coding Principles

These four rules apply to every task in this repo. They bias toward caution over speed — for trivial one-liners, use judgment.

**1. Think Before Coding — don't assume, surface tradeoffs**
Before implementing anything non-trivial: state assumptions explicitly. If multiple interpretations exist, present them — don't pick silently. If something is unclear, stop and ask. This codebase has many cascade points (prompt versions, SQL allowlist, cache keys, DB schema, migration order) where a wrong assumption buries itself for sessions.

**2. Simplicity First — minimum code that solves the problem**
No features beyond what was asked. No abstractions for single-use code. No error handling for impossible scenarios. If 50 lines suffice, don't write 200. Ask: "would a senior engineer call this overcomplicated?" If yes, simplify.

**3. Surgical Changes — touch only what you must, clean up only your own mess**
Don't improve adjacent code, comments, or formatting. Don't refactor things that aren't broken. Match existing style even if you'd do it differently. If you notice unrelated dead code, mention it — don't delete it. Every changed line should trace directly to the request. This is especially important here: a stray edit to `semantic.py`, `cache.py`, any LLM prompt file, or a `templates/*/metrics.yml` has silent correctness impact.

**4. Goal-Driven Execution — define success criteria, loop until verified**
Transform tasks into verifiable goals: "fix the bug" → "write a test that reproduces it, then make it pass." For multi-step tasks, state a brief plan with a verify step for each. The demo scripts (`verify_demo_9q_local.py`) plus `pytest tests/backend -q` are the gold standard — pass those before calling a task done.

## Tech Stack

FastAPI · Python 3.10+ · aiosqlite · OpenAI SDK · Redis (optional, prod) · React 18 · Vite · TypeScript · Tailwind · Recharts · pytest · vitest · Postgres connector (optional, multi-tenant prod)

## Critical Rules

- **Demo DB is treated as frozen.** Don't reseed `ptsc-chat-data/ptsc_demo.db` without explicit confirmation — the demo scripts (`scripts/verify_demo_9q_local.py`, `scripts/run_demo_15q.py`) depend on stable seed values.
- **`mock_data.init_db` is a no-op when the DB file exists.** To pick up changes to `mock_data.py`, delete the file *and* restart the backend.
- **Bump `CACHE_KEY_VERSION`** in [ptsc-chat-data/backend/cache.py](ptsc-chat-data/backend/cache.py) whenever planner/SQL semantics, KPI formulas, or prompt versions change. Otherwise cached answers will hide the change.
- **SQL allowlist is in [ptsc-chat-data/backend/semantic.py](ptsc-chat-data/backend/semantic.py)** (`ALLOWED_TABLES` + `SCHEMA_DDL`). Adding a column to a template `schema.sql` without also updating `SCHEMA_DDL` will trip the validator. Run `python scripts/check_schema_sync.py` to detect drift.
- **`templates/*/schema.sql` is the source of truth.** `mock_data.py` and Excel importers seed data INTO these tables; they no longer declare structure.
- **The default test suite is SQLite-only** (`conftest.py` pins `DATA_CONNECTOR=sqlite`), so Postgres-only SQL bugs slip through. The canonical example: Postgres has no `round(double precision, integer)` (template `REAL` columns become `DOUBLE PRECISION` on provision). `data_connector._adapt_sql` auto-casts via `sql_dialect.postgres_round_to_numeric`, so write plain `ROUND(expr, n)` in builders/briefings — don't hand-roll `::numeric`. **When you touch prod-executed SQL (deterministic builders, `briefing_defaults.py`, the dialect adapter), run the Postgres lane:** `docker compose up -d postgres && DATABASE_URL=...:5432/ptsc_ai pytest tests/backend -m postgres`. See [docs/TESTING.md](ptsc-chat-data/docs/TESTING.md).
- **Pre-aggregate billing per contract/project** before joining `fact_contract_billing` to `dim_contract` — the direct join multiplies `SUM(contract_value)` by the number of installments. See `_build_business_unit_comparison_sql` in [ptsc-chat-data/backend/planner.py](ptsc-chat-data/backend/planner.py) for the canonical pattern.
- **VAS overlay is per-tenant.** Migration 011 inspects `orgs.industry` and creates only the matching `v_journal_entry_<industry>` view + `v_journal_entry_active` alias. UNION ALL across all 3 templates would fail under the single-tenant-per-DB model (missing tables).
- **Personas modulate narrative tone only, never SQL or numbers.** The persona hint flows into the insight prompt via `personas.persona_scope()` ContextVar set in the query handlers.
- **Frontend lives in [ptsc-chat-data/frontend/](ptsc-chat-data/frontend/).** The old root AI Studio scaffold was removed; do not recreate root `/package.json` or `/src/`.
- **Never amend commits, never `--no-verify`, never force-push** without explicit user confirmation.
- **`v7-fast-track` auto-deploys to prod — dev work does NOT push here directly.** Sprints/batches go to a `sprint/*` or `feature/*` branch off v7 HEAD; CTO re-runs full gates (incl. the Postgres lane) on that branch, fixes small gaps, then **CTO decides the merge** into `v7-fast-track`. Only CTO/owner merges to v7. Every dev brief must name the target branch (≠ v7) up front. See AGENTS.md §5b.0. **Full deploy procedure (merge → push → verify Railway BE + Vercel FE, feature flags, CI-bypass caveat, rollback): [docs/runbook/prod-deploy.md](ptsc-chat-data/docs/runbook/prod-deploy.md).**
- **New signups get `role="trial"`, NOT `"admin"`.** `_auto_provision_org_for_principal` in `routers/auth.py` provisions trial role + `heavy_industry` sample data. Trial is gated at 14 days. Promotion to admin requires an activation key (`POST /api/orgs/current/activate`). See [ADR-017](ptsc-chat-data/docs/adr/ADR-017-activation-key-model.md).
- **Do not touch Stripe files** (`billing_webhooks.py`, `stripe_state_machine.py`, `billing.py` Stripe sections) — kept dormant for non-VN markets. Activation key model is Year 1 VN primary path.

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

> **Running locally on the project Mac?** Backend is on **:8010** (not :8000), Postgres is the dockerized `ptsc-postgres`, auth is off (pilot headers), and there are non-obvious gotchas (no hot-reload → kill-by-port to pick up backend edits; the chat UI uses `/api/query/stream`). Read **[docs/runbook/local-dev-mac.md](ptsc-chat-data/docs/runbook/local-dev-mac.md)** before starting servers.

## Test

```bash
cd ptsc-chat-data
pytest tests/backend -q                    # backend (~1292 pass + 33 skip baseline; SQLite-only)
docker compose up -d postgres && DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai \
  pytest tests/backend -m postgres -q      # Postgres SQL-path lane (opt-in; auto-skips w/o Docker) — see docs/TESTING.md
cd frontend && npm run test:run            # frontend (~137 pass baseline)
python scripts/verify_demo_9q_local.py     # 9-question heavy demo regression (9/9)
python scripts/check_schema_sync.py --all  # template vs SCHEMA_DDL drift guard (4 templates)
python scripts/eval_sql_accuracy.py --strict   # SQL accuracy + non-heavy deterministic_rate
python scripts/seed_curated_few_shots.py --all --dry-run   # preview few-shot seeding
# requires `sqlglot==25.34.1` (AST validator, shadow mode) — `pip install -r requirements.txt`
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| Backend won't start, `OPENAI_API_KEY is required` / `format appears invalid` | Set a real `sk-...` key in `ptsc-chat-data/.env` |
| Mock data change not visible | Delete `ptsc-chat-data/ptsc_demo.db` then restart backend (init_db is no-op when file exists) |
| Stale answer after planner/SQL/persona change | Bump `CACHE_KEY_VERSION` in `backend/cache.py` or delete `ptsc-chat-data/.cache/` |
| Frontend can't reach backend | Check `VITE_API_BASE_URL` in `frontend/.env` and `CORS_ORIGINS` in backend `.env` |
| `Disallowed table access` from validator | Either add to `ALLOWED_TABLES` in `semantic.py`, or fix the CTE name extraction regex in `validate_sql_or_raise` |
| Schema drift between template and runtime | Run `python scripts/check_schema_sync.py`; reconcile `semantic.py` SCHEMA_DDL with `templates/heavy_industry/schema.sql` |
| `function round(double precision, integer) does not exist` (Postgres only; works on SQLite) | Two-arg `ROUND` over a float column. `data_connector._adapt_sql` auto-casts via `sql_dialect.postgres_round_to_numeric`; if it slips through, write plain `ROUND(expr, n)` (not `::numeric`) and run `pytest tests/backend -m postgres`. See [docs/TESTING.md](ptsc-chat-data/docs/TESTING.md). |
| Persona dropdown empty in chat header | `/api/templates/{industry}/personas` returns `[]` only when `templates/<industry>/personas.yml` has `personas: []`. Persona selection is narrative-only; neutral mode is represented by an empty `persona_id`. |

More: [ptsc-chat-data/docs/troubleshooting/common-errors.md](ptsc-chat-data/docs/troubleshooting/common-errors.md).

## Documentation Map

Detailed docs are split out — do not duplicate their content here.

- [MEMORY.md](MEMORY.md) — **collective engineering memory** (gotchas, known failure patterns, locked decisions, recent learnings). Read this early; it captures tribal knowledge agents repeatedly forget.
- [AGENTS.md](AGENTS.md) — universal agent rules + commit discipline.
- [docs/INDEX.md](ptsc-chat-data/docs/INDEX.md) — navigation hub
- [docs/QUICK_REF.md](ptsc-chat-data/docs/QUICK_REF.md) — one-page cheat sheet
- [docs/API.md](ptsc-chat-data/docs/API.md) — endpoint surface, schemas, streaming envelope
- [docs/DATABASE.md](ptsc-chat-data/docs/DATABASE.md) — schema, KPI catalog, reset/reseed
- [docs/TESTING.md](ptsc-chat-data/docs/TESTING.md) — pytest, vitest, demo scripts, eval suite
- [docs/DEPLOYMENT.md](ptsc-chat-data/docs/DEPLOYMENT.md) — production env, gating, smoke
- [docs/rollout-roadmap.md](ptsc-chat-data/docs/rollout-roadmap.md) — phased rollout plan + open decisions
- [docs/template-enrichment/](ptsc-chat-data/docs/template-enrichment/) — VAS TT200 overlay, KPI lock, persona spec, few-shot corpus
- [docs/adr/](ptsc-chat-data/docs/adr/) — **Architecture Decision Records** (ADR-001..017). Read these BEFORE proposing changes that touch cache versioning, metric registry, schema sync, VAS overlay, tenant isolation, personas, few-shot pipeline, Pydantic DTOs, RAG routing, the decision layer, prompt centralization, planner module split, main.py router split, agent capability registry, MCP gateway, connector interface, or the activation-key model.
- [docs/demo-results/](ptsc-chat-data/docs/demo-results/) — captured demo run output

## Current State

- Branch: `v7-fast-track` — production work: template-enrichment v2 (VAS + KPI + personas) **plus the paid self-serve flow** (activation key → tier limits → Excel onboarding → RAG). The `v6` branch holds a locked demo; do not touch it. Prod = Railway service `orca-ai` (api.orca.thegeng.com), auto-deploys on push; `DATA_CONNECTOR=postgres`, `ENABLE_RAG=true`.
- Cache key version: `sql-v68-abstain-copy-drill-labels` ([backend/cache.py](ptsc-chat-data/backend/cache.py:9))
- **SOTA Phase 1 + Phase 2 + 2 prod fixes merged to v7 + LIVE (2026-06-11, v7 head `575bcf4`, cache=`sql-v68-abstain-copy-drill-labels`, CTO-verified, deploy commit confirmed on Railway):** the "activate the moat to SOTA" stack (trust + interactive charts + memory) plus two prod-incident fixes. **P1 (T1/C1/M1):** calibrated confidence ([confidence.py](ptsc-chat-data/backend/confidence.py)), sleek interactive ChartView, capture-only user-memory ([user_memory_store.py](ptsc-chat-data/backend/user_memory_store.py)). **P2 (T2/C2/M2):** **T2 honest-abstain** (`detect_unsupported_measure` in [planner_intent.py](ptsc-chat-data/backend/planner_intent.py) → `QueryPlan.abstain` → capability-gap; over-confident-abstain 3→0 on all templates) + AST-enforce/self-verify; **C2** pipeline-backed point-drill ([chart_drill.py](ptsc-chat-data/backend/chart_drill.py), `/api/query/drill`, DrillResultModal) + time-series brush→range re-query; **M2** suggestion-ranking + default lens ([user_memory_inject.py](ptsc-chat-data/backend/user_memory_inject.py)), **number-invariant**. **2 prod fixes:** (1) Postgres pool resilience — `psycopg_pool` `check=check_connection` + max_lifetime/max_idle ([postgres_pool.py](ptsc-chat-data/backend/postgres_pool.py)), closes the Sentry `run-briefings` SSL-EOF on Supabase-closed idle conns; (2) Supabase RLS enforcement — `rls_guard.enforce_public_rls()` startup hook enables RLS + revokes anon/authenticated grants on all `public` tables ([rls_guard.py](ptsc-chat-data/backend/rls_guard.py), `infra/postgres/init/023`), durable fix for the anon-key PII exposure (already closed manually 2026-06-11; hook makes it self-healing). **CTO nghiệm-thu fixes this round:** day-grain `strftime('%Y-%m-%d'/'%d', col)` leaked past `_adapt_sql` → live Postgres 400 on "…theo ngày" (LLM-nondeterministic, SQLite-suite-blind) — **fixed adapter + PG-lane test**; trend charts rendered `bar` (so brush never showed) because `_x_is_time_axis` only checked column NAME while builders alias the bucket `period` — now name+value-shape detect → `line`+brushable; abstain copy names the missing topic (`gap_kind`); VN labels in the drill modal (`_dim_label` suffix-strip). **Flags on prod:** `ENFORCE_PUBLIC_RLS`+pool-check default ON (active); **`CHART_DRILL_ENABLED` + `USER_MEMORY_INJECT` default OFF → C2 brush/drill + M2 injection ship DARK** until Railway env flips them. **Always-on & live:** T2 abstain (+copy), strftime fix, line-chart trends, pool+RLS. Integrated gates on the merged tree: lint 0, backend 1588, PG lane 63, FE 176+build, demo 9/9, schema clean. Prod verified: Railway SUCCESS=`575bcf4`, Vercel 200, health 200, anon-RLS still 401. See MEMORY.md §6/§10.
- **Green-the-gate + RAG numeric guardrails + repo housekeeping merged to v7 + LIVE (2026-06-09, cache=`sql-v63-rag-numeric-guardrails`, CTO-verified A→B→C):** **A (ci-green-gate)** — cleared the chronic lint debt (ruff `E,F,W`=0; `pyproject.toml` per-file-ignores shield the dormant Stripe `backend/billing.py` from the sweep), fixed 2 latent bugs it was masking (`semantic.py` duplicate `downtime_hours` key dropped one mapping; `sql_engine.py` undefined `logger` in the decomposition fallback → would `NameError` once `ENABLE_QUERY_DECOMPOSITION` is turned on), stabilized the order-dependent `test_api_query_flow` flake (manual global-mutation → `monkeypatch`), + closed the R2-4 PG e2e gap — whose new test **caught a real `provision_tenant` ordering bug** (`CREATE INDEX` ran before columns converged on existing tenants → fixed to tables→converge→indexes). **B (rag-numeric-guardrails)** — Excel-into-RAG accuracy/moat guardrails: non-blocking **structured-xlsx nudge** (funnels tabular uploads to the importer, not RAG), `source_kind` provenance ("Tham khảo từ tài liệu" vs computed SQL), **SQL-authority** prepend-guard so KPI headline numbers come from SQL, never document text. **C** — archived 7 sprint briefs to `docs/sprints/`, removed the dead root AI-Studio scaffold (incl 10.9MB logo), pruned MEMORY §6. **Merge order A→B→C** (A clears the lint debt B/C inherited). CTO re-ran integrated gates: lint 0, backend 1459, PG lane 62, FE 148+build, demo 9/9, schema clean. See MEMORY.md §6/§10.
- **Import + Fusion hardening (R1+R2) merged to v7 + LIVE (2026-06-09, v7 head `91b2acb`, cache=`sql-v62`, CTO-verified over 2 nghiệm thu rounds):** closed every prod-smoke finding on mechanical import + SQL/RAG fusion. **R1:** multipart multi-file (422 fix via `_multipart_uploads` getlist), revenue grain **fan-out** fix (pre-agg CTEs — any revenue routed through a `fact_production_run` join was inflated ~N×), Postgres **CASCADE data-loss** (`DELETE` in FK-safe order, no cascade), fusion routing (removed the stale pre-C5 `mixed_sql_rag_unsupported`/PVN block, added SMB doc vocab SOP/bảo trì, **tier-gated the fused both-sides narrative to growth/business** — single-modality SQL-or-RAG stays free for starter/trial). **R2:** **stale-cache-after-import** (`active_import_batch_id`+`org_id` now in `cache_meta` so the key rotates per commit), **schema-convergence** (existing PG tenants auto-`ALTER ADD COLUMN` *generated from `schema.sql`* on import → no more raw 500; structured **409** on real drift), downtime **README/note-sheet exclusion** (was shadowing the real fact sheet), fusion **RAG-evidence guard** (can't claim a fact missing when RAG retrieved it), **web `off` = hard-off** (⚠️ reverses task #30 keyword-auto-promote), runtime-column data-coverage, mechanical KPI cards + collapsible warnings, RAG accepts `.pptx`/`.xlsx`. **No new Railway flags** (`ENABLE_SQL_RAG_FUSION` defaults on; markitdown already on; web flags still off on prod). Verified live: Railway SUCCESS=`91b2acb`, Vercel Ready, health 200. See MEMORY.md §6/§10.
- **Mechanical-pilot stack merged to v7 + LIVE on prod (2026-06-05, v7 head `142e87f`):** the ~52-commit stack — subagents-mechanical (web-search/fusion + Firecrawl URL→RAG + MarkItDown + premium AI Excel import), partial-import (commit-by-committable-table + column answer-time guardrail + capability card), mechanical-pilot-prep (data model + deterministic KPIs MTBF/MTTR/OTD/defect-Pareto + editable glossary + deepened personas), import-mapping R2 (VN alias coverage + anti-collision + computed sales fields + free-text defect) + the **stale-deterministic-mapping-plan cache fix** (matcher version gate; was replaying pre-R2 mis-maps as forced edits — see MEMORY.md §10). **Prod runtime flags (Railway env, not code):** `MARKITDOWN_ENABLED=true` + `AI_EXCEL_IMPORT_ENABLED=true` (tier-gated growth/business; **starter excluded**); **web-search/fusion/Firecrawl ship FLAG-OFF** (deferred). Deploy/verify procedure: [docs/runbook/prod-deploy.md](ptsc-chat-data/docs/runbook/prod-deploy.md). ⚠️ v7 CI (`lint` + `backend-tests`) is chronically red + bypassed — cleanup pending (MEMORY.md §7); CTO local-gate re-run is the real safety net.
- **Pre-pilot hardening landed (2026-05-28, v7 head `c3b7fb1`):** briefing `ROUND()` Postgres-safety (`::numeric`) + an opt-in **Postgres SQL-path lane** + **numeric-parity harness** (`pytest -m postgres`, see TESTING.md); mechanical_manufacturing template routing + builder fixes (investigation multi-tenant template, OEE/channel/inventory builders, correct table names); the incomplete VAS metric `doanh_thu_vas_vs_dieu_hanh` **hidden on all templates** until its ops binding is built; per-query cost readout **admin-only** (+ hidden in PDF); **request-scoped `get_org()` cache** (ContextVar tied to the request middleware — collapses ~8 reads/request to 1, zero cross-request staleness) + skipping the redundant `trial_query_count` read on `get_current_org_template`. Dominant request latency is LLM (planner + insight), not DB.
- Prompt package: [backend/prompts/](ptsc-chat-data/backend/prompts/) (one prompt per file, each with its own `*_PROMPT_VERSION` — see ADR-011)
- Planner: cohesive modules — [planner.py](ptsc-chat-data/backend/planner.py) (coordinator) · [planner_text.py](ptsc-chat-data/backend/planner_text.py) (pure utils) · [planner_intent.py](ptsc-chat-data/backend/planner_intent.py) (detection + `TEMPLATE_KPI_KEYWORDS`) · [planner_sql.py](ptsc-chat-data/backend/planner_sql.py) (heavy SQL gen) · [planner_sql_nonheavy.py](ptsc-chat-data/backend/planner_sql_nonheavy.py) (deterministic builders for commerce/mechanical/real_estate common questions). Was 2882 LOC monolith. See ADR-012.
- SQL portability/safety (v8): [sql_dialect.py](ptsc-chat-data/backend/sql_dialect.py) (SQLite⇄Postgres helpers) · [sql_ast_validator.py](ptsc-chat-data/backend/sql_ast_validator.py) (`sqlglot` AST check, `SQL_AST_MODE=shadow`) · injection-pattern + LIMIT clamp in `validate_sql_or_raise` · template-aware column validator (`_validate_sql_column_references` scopes to the current template's schema). Query decomposition + semantic SQL cache exist but are **flag-OFF for pilot** (`ENABLE_QUERY_DECOMPOSITION=False`, `ENABLE_SEMANTIC_SQL_CACHE=False`).
- HTTP surface: [main.py](ptsc-chat-data/backend/main.py) is now a 322-LOC composition root (was 3230 LOC). Routes live in [backend/routers/](ptsc-chat-data/backend/routers/): 9 domain routers (health, auth, billing, templates, orgs, privacy, ops, feedback, query, sessions) + 4 shared helper modules (`_deps`, `_audit`, `_public`, `_query_pipeline`). See ADR-013.
- KPI catalog: heavy_industry 21 + commerce_logistics 18 + real_estate_services 15 + mechanical_manufacturing 12 + shared VAS 5. See [docs/template-enrichment/phase-a-kpi-lock.md](ptsc-chat-data/docs/template-enrichment/phase-a-kpi-lock.md). **The planner was built heavy-first** — heavy-only paths (heavy `REGISTRY` catalog, SQL prompt entity hints, `planner_sql.py` builders, QUERY_COMPILER) are template-scoped to heavy_industry. **Non-heavy now routes common SMB questions through deterministic builders** in `planner_sql_nonheavy.py` (planner detects template dimension/KPI → strategy=deterministic → builder); unmatched/advanced questions fall through to the template-aware LLM path. Coverage on a role-played common-question bank: commerce 100% / real_estate 90% / mechanical 100% of data-answerable. Gate: `tests/backend/test_nonheavy_core_coverage.py`. See MEMORY.md §3.
- RAG: tenant-scoped document store + SQL+RAG fusion (ADR-009). Upload/list/delete via admin-only `/api/orgs/current/documents`. Trial auto-seeds 2 showcase docs; paid uploads own docs; **activation purges sample docs**.
- **Control plane (v9, live on prod):** the "enterprise intelligence" layer on top of chat. **Artifacts** ([backend/artifact_store.py](ptsc-chat-data/backend/artifact_store.py)) — persistent, evidenced, lineage-tracked outputs (`investigation` / `data_health`) with HTML/PDF export. **Organization Memory** ([backend/org_memory_store.py](ptsc-chat-data/backend/org_memory_store.py)) — tenant glossary/alias/metric-definition; **approved** entries inject into `planner_intent.detect_kpis` + `mdm` + insight (**fail-open** on the hot path — never blocks the planner). **Agents** ([backend/agents/](ptsc-chat-data/backend/agents/)) — Data Quality (deterministic SQL profiling) + Investigation (period-variance + RAG evidence, **no multi-hop**), both emit artifacts. All control-plane tables are control-plane/`public`, tenant-scoped (mirror `document_store`), auto-`CREATE TABLE IF NOT EXISTS` on the Postgres path. Routers: `/api/artifacts`, `/api/org-memory` (admin CRUD), `/api/agents/{data-quality,investigation}/run` — all gated by `_require_authenticated_access`. Frontend: **Workspace Hub** modal ([frontend/src/components/WorkspaceHub.tsx](ptsc-chat-data/frontend/src/components/WorkspaceHub.tsx)) opened from the status-bar "Quản lý workspace" button — tabs Thiết lập/Thành viên/Báo cáo/Từ điển/Briefings (role-gated). Control-plane is the **fundraising narrative** but built user-first; positioning only — do NOT build a capability-registry runtime / multi-agent orchestration yet.
- Personas: common CEO/CFO/COO/CTO/Consultant lens plus domain-specific roles per template (30 total). Loader at [backend/personas.py](ptsc-chat-data/backend/personas.py); endpoint `GET /api/templates/{slug}/personas`.
- Migrations: two tracks. Postgres control-plane bootstrap [infra/postgres/init/](ptsc-chat-data/infra/postgres/init/) → 001–015 (012 activation, 013 onboarding setup state, **014 artifacts, 015 org_memory**). SQLite [backend/sqlite_migrations.py](ptsc-chat-data/backend/sqlite_migrations.py) → through 026 (018 activation_keys, 019 org_activation, 020 trial_role, 021 email_briefing, 022 onboarding_setup_state, 024 session-scope reset, **025 artifacts, 026 org_memory**). VAS overlay was 008–011. **Note:** Postgres init scripts run only on a fresh DB — control-plane stores (documents/artifacts/org_memory) also `CREATE TABLE IF NOT EXISTS` at runtime so existing prod tenants get new tables without a manual migration.

For phased rollout context (Phase 0 demo → Phase 1 F&A pilot → Phase 2 domain expansion → Phase 3 enterprise), see [docs/rollout-roadmap.md](ptsc-chat-data/docs/rollout-roadmap.md).
