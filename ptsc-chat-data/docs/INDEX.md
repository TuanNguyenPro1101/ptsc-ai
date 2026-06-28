# Documentation Index

Navigation hub for everything in `ptsc-chat-data/docs/`. ORCA is a multi-tenant chat-to-data analytics platform with 4 industry templates (heavy_industry, commerce_logistics, real_estate_services, mechanical_manufacturing) + a shared VAS TT200 accounting overlay.

## I want to start developing

- [QUICK_REF.md](QUICK_REF.md) — one-page cheat sheet (run, test, build, common fixes)
- [../README.md](../README.md) — runtime README (prerequisites, quick start)
- [../../README.md](../../README.md) — top-level project README
- [../../CLAUDE.md](../../CLAUDE.md) — context for Claude Code sessions
- [adr/](adr/) — **Architecture Decision Records.** Read before touching load-bearing modules (cache versioning, metric registry, schema sync, VAS overlay, persona scope, etc.).

## I want to work on the API

- [API.md](API.md) — endpoint surface, request/response shapes, streaming envelope order
- [llm-surface-matrix.md](llm-surface-matrix.md) — **every LLM surface** (when called, model/timeout, data sent, fallback, user status, prod flag) + the **claim ledger** (what may/may-not be said to a partner). Read before touching an LLM surface, flipping an LLM flag, or writing partner-facing claims.
- [DATABASE.md](DATABASE.md) — schema, allowed tables, KPI catalog, reset/reseed
- [../backend/schemas.py](../backend/schemas.py) — Pydantic models (canonical)
- [../backend/main.py](../backend/main.py) — handlers
- [../backend/personas.py](../backend/personas.py) — persona loader + ContextVar-based runtime hint

## I want to extend a template (KPIs, personas, schema, few-shot)

- [template-enrichment/README.md](template-enrichment/README.md) — design hub for the v2 enrichment initiative
- [template-enrichment/phase-a-kpi-lock.md](template-enrichment/phase-a-kpi-lock.md) — 59-KPI catalog locked for production
- [template-enrichment/vas-overlay-spec.md](template-enrichment/vas-overlay-spec.md) — VAS TT200 light overlay (orgs extension + view-based `fact_journal_entry`)
- [template-enrichment/few-shot-corpus.md](template-enrichment/few-shot-corpus.md) — corpus taxonomy + 60 curated examples + persona spec
- [template-enrichment/schema-sync.md](template-enrichment/schema-sync.md) — drift catalog between prod DB and template schemas
- [template-enrichment/migration-plan.md](template-enrichment/migration-plan.md) — 8-phase plan (P-1 → P6)
- [../templates/](../templates/) — per-template YAML + JSONL artifacts (metrics.yml · personas.yml · few_shot_examples.jsonl · eval_golden_set.jsonl · schema.sql)
- [../templates/_shared/](../templates/_shared/) — VAS overlay assets (vas_metrics.yml · vas_overlay.sql · vas_views.sql · TT200 seed CSVs)

## I want to test

- [TESTING.md](TESTING.md) — pytest, vitest, demo scripts, eval suite
- [demo-results/](demo-results/) — captured demo run output (15q, 9q V4)
- `scripts/check_schema_sync.py` — drift guard between `semantic.py` SCHEMA_DDL and `templates/heavy_industry/schema.sql`
- `scripts/seed_curated_few_shots.py --all --dry-run` — preview curated few-shot seeding

## I want to deploy

- **[runbook/prod-deploy.md](runbook/prod-deploy.md) — the real prod deploy flow** (push v7 → Railway BE + Vercel FE; merge procedure; feature flags; CI-bypass caveat; verify via CLI; rollback)
- [DEPLOYMENT.md](DEPLOYMENT.md) — required env vars, production gating, smoke suite (Docker/Cloud-Run examples are legacy)
- [RAG.md](RAG.md) — document ingestion/search for contracts, policies, letters, audit reports
- [rollout-roadmap.md](rollout-roadmap.md) — phased rollout plan + gating decisions (legacy PTSC pilot reference)
- [runbook/](runbook/) — operational runbooks (secret rotation, etc.)
- [sprints/](sprints/) — one-time CTO/dev sprint briefs and review packets

## I need to troubleshoot

- [troubleshooting/common-errors.md](troubleshooting/common-errors.md) — startup, query API, tests, frontend
- [troubleshooting/database.md](troubleshooting/database.md) — seed/schema/SQL guardrail issues
- [troubleshooting/performance.md](troubleshooting/performance.md) — latency, cache, bundle size

## File Map

```
docs/
├── INDEX.md                      ← you are here
├── QUICK_REF.md                  ← one-page cheat sheet
├── API.md                        ← endpoints + schemas
├── DATABASE.md                   ← schema, KPIs, reset
├── TESTING.md                    ← pytest + vitest + demo scripts
├── DEPLOYMENT.md                 ← production checklist + smoke
├── RAG.md                        ← RAG ingest/search
├── PUBLIC_DEMO.md                ← public/marketing demo config
├── fna-data-contract.md          ← F&A Excel/CSV import contract
├── rollout-roadmap.md            ← multi-phase rollout plan (legacy PTSC pilot)
├── adr/                          ← Architecture Decision Records (10 retroactive)
├── sprints/                      ← one-time sprint briefs and review packets
├── template-enrichment/          ← v2 template enrichment design hub
│   ├── README.md                 ← entry point
│   ├── phase-a-kpi-lock.md       ← 59-KPI Phase A lock
│   ├── kpi-catalog.md            ← full superset (Phase A + B)
│   ├── vas-overlay-spec.md       ← VAS TT200 light overlay rev 2
│   ├── few-shot-corpus.md        ← few-shot + persona spec
│   ├── schema-sync.md            ← prod ↔ template drift catalog
│   ├── migration-plan.md         ← 8-phase plan
│   ├── validation-notes.md       ← SQL sanity findings
│   ├── appendix-tt200-seed.csv   ← 54 TT200 accounts
│   ├── appendix-few-shot-*.jsonl ← 60 curated examples (20 per template)
│   └── appendix-seeder-script.py
├── sample-rag/                   ← VN oil & gas / EPC sample contracts (RAG corpus)
├── runbook/                      ← operational runbooks
├── legal/                        ← legal / compliance docs
├── demo-results/
│   ├── demo-9q-local-verify.json       ← V4 demo
│   ├── demo-9q-results.json
│   ├── demo-15q-results.json           ← legacy 15q demo
│   └── demo-15q-scenarios-results.md
└── troubleshooting/
    ├── common-errors.md
    ├── database.md
    └── performance.md
```
