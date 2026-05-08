# Documentation Index

Navigation hub for everything in `ptsc-chat-data/docs/`.

## I want to start developing

- [QUICK_REF.md](QUICK_REF.md) — one-page cheat sheet (run, test, build, common fixes)
- [demo-day-runbook.md](demo-day-runbook.md) — local demo checklist and fast recovery steps
- [../README.md](../README.md) — runtime README (prerequisites, quick start)
- [../../README.md](../../README.md) — top-level project README
- [../../CLAUDE.md](../../CLAUDE.md) — context for Claude Code sessions

## I want to work on the API

- [API.md](API.md) — endpoint surface, request/response shapes, streaming envelope order
- [DATABASE.md](DATABASE.md) — schema, allowed tables, KPI catalog, reset/reseed
- [../backend/schemas.py](../backend/schemas.py) — Pydantic models (canonical)
- [../backend/main.py](../backend/main.py) — handlers

## I want to test

- [TESTING.md](TESTING.md) — pytest, vitest, demo scripts, eval suite
- [demo-checkpoints.json](demo-checkpoints.json) — frozen baseline for the 9-question local demo verifier
- [demo-results/demo-readiness-gate.json](demo-results/demo-readiness-gate.json) — latest readiness gate artifact after running the one-shot demo check
- [demo-results/](demo-results/) — captured demo run output (15q, 9q V4)

## I want to deploy

- [DEPLOYMENT.md](DEPLOYMENT.md) — required env vars, production gating, smoke suite
- [ptsc-rollout-roadmap.md](ptsc-rollout-roadmap.md) — Phase 0 → Phase 3 plan + gating decisions

## I need to troubleshoot

- [troubleshooting/common-errors.md](troubleshooting/common-errors.md) — startup, query API, tests, frontend
- [troubleshooting/database.md](troubleshooting/database.md) — seed/schema/SQL guardrail issues
- [troubleshooting/performance.md](troubleshooting/performance.md) — latency, cache, bundle size

## File Map

```
docs/
├── INDEX.md                      ← you are here
├── QUICK_REF.md                  ← one-page cheat sheet
├── demo-day-runbook.md           ← local lead-demo preflight + recovery
├── demo-checkpoints.json         ← frozen baseline for verify_demo_9q_local.py
├── API.md                        ← endpoints + schemas
├── DATABASE.md                   ← schema, KPIs, reset
├── TESTING.md                    ← pytest + vitest + demo scripts
├── DEPLOYMENT.md                 ← production checklist + smoke
├── ptsc-rollout-roadmap.md       ← multi-phase rollout plan
├── demo-results/
│   ├── demo-9q-local-verify.json     ← V4 demo (current)
│   ├── demo-9q-results.json
│   ├── demo-15q-results.json         ← legacy 15q demo
│   └── demo-15q-scenarios-results.md
└── troubleshooting/
    ├── common-errors.md
    ├── database.md
    └── performance.md
```
