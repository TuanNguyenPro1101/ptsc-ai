# Dev brief B2+B3 — Number-integrity contract (cross-surface abstain-on-edge CI gate)

**Target branch:** `feature/number-integrity-contract-2026-07` off `v7-fast-track` HEAD. Do NOT push to v7; CTO gates + merges.
**Type:** B2 = the contract (design, this doc) · B3 = the CI test that enforces it.
**Timing:** the owner decides when B3 runs (recommended: after the F1–F5 + B1 batches land, and possibly post-pilot). **Write/keep this brief regardless.**

## Why this exists
Every pre-pilot audit round keeps hand-finding the **same bug**: a number-emitting surface **fails OPEN** — emits a plausible number instead of abstaining — on unknown-metric / empty-window / no-baseline / all-NULL. It's been found on chat (over ~6 QA rounds), then investigation/briefing/activation (F1–F5). Root cause: the fail-closed lesson lived only in the chat path and never propagated. This contract is the **fail-CLOSED sibling of the fail-LOUD builder net** (`_warn_if_deterministic_builder_failed`): the net makes a silent *runtime* failure loud; this makes a silent *emit-instead-of-abstain* fail **in CI**, so the class stops being audit-found and becomes gate-found.

## B2 — The contract (the rule every number-emitting surface must obey)
> **A surface that shows a number must ABSTAIN — return an honest no-data/unsupported state, never a fabricated number — when the input is degenerate.**

**The five number-emitting surfaces + what "abstain" means for each:**
| Surface | Entry point | Abstain = |
|---|---|---|
| Chat | `sql_engine.run_pipeline` / `/api/query/stream` | clarification/abstain response (no confident wrong number) |
| Dashboard | `dashboard.build_dashboard` cards/charts | `state="locked"`/`"partial"` + no value, honest note |
| Investigation | `agents/investigation.run_and_create_artifact` | `{"error": …}` → 404, **no artifact** (F1/F2) |
| Briefing | `briefing_engine.build_metric_snapshot` + `detect_anomalies` | `missing_rows` anomaly, not a delta/target number (F5) |
| Data-health artifact | `agents/data_quality.run_and_create_artifact` | no-data/insufficient state, not "0 issues = healthy" (B1) |

**The degenerate-input matrix (each surface × each applicable case):**
1. **Unknown / unsupported metric** (a metric the surface can't correctly compute).
2. **Empty window / no rows** in the requested period.
3. **No prior-period baseline** (current has data, previous is empty) — variance is undefined.
4. **All-NULL value column** (rows present, measurement absent).
5. **Missing/renamed column** for the tenant's template (coverage gap, not a wrong number).

Not every case applies to every surface — the test declares, per surface, which cases apply and why the others don't (documented, not silently skipped).

## B3 — The CI test that enforces it
New module `tests/backend/test_number_integrity_contract.py`. **One shared abstain-assertion helper** + a **per-surface section** that drives the *real* surface function with each applicable degenerate input on a controlled tenant DB and asserts the abstain outcome above. Reuse existing fixtures/harnesses (`test_agents.py` mechanical_db, `test_briefing_engine_anomalies.py` `_seed_sales_revenue_window`, `test_dashboard_api.py`, the chat abstain tests).

Shape:
```python
# For each (surface, case) that applies:
#   arrange a degenerate DB/input → call the REAL surface → assert ABSTAIN (never a number).
# Cases that don't apply to a surface are listed with a one-line reason (explicit, not skipped).
```

Design rules for the test:
- **Drive the real surface**, not a reimplementation — this is a regression gate, so it must exercise production code paths.
- **Assert both directions** per surface: degenerate → abstain, AND a valid input → real number (guard against over-abstaining, like the F2 sibling tests).
- **Hermetic**: no real LLM/network. Where a surface routes through the LLM on an edge (see the `test_current_period_fallback` lesson — a real key masks a CI 401), stub `generate_sql` as an external generator. Verify under `OPENAI_API_KEY=test-key` locally, not just a real key.
- **Discovery is expected**: running B3 the first time may surface NEW fail-open instances on surfaces not yet audited. Each becomes a fix on this branch (or a follow-up), with the contract test as the lock.
- **Extensibility**: structure it so adding a 6th number-emitting surface later is "add a section," and the PR checklist / AGENTS gets a line: *"new number-emitting surface → add it to the number-integrity contract test."*

## DoD (gates — run ALL independently)
- `ruff … --select E,F,W --ignore E501,E402` → 0
- `pytest tests/backend -q` green (the new contract module + any fixes it surfaces)
- **Full suite under `OPENAI_API_KEY=test-key`** (`.env` aside) — mandatory, because this test deliberately drives edge paths that can route to the LLM (the CI-vs-local-key trap).
- **Postgres lane** fresh-vol (surfaces execute SQL on PG): `docker compose down -v && … pytest -m postgres -q`.
- `check_schema_sync.py --all` clean; demo 9/9 (chat path is in scope). FE only if a surface's abstain state needs an FE assertion.
- **Cache bump only if a fix changes query-answer semantics**; the test itself needs none. No Stripe.

## Relationship to the fail-loud net
Together they close the class from both sides:
- **Fail-LOUD** (`_warn_if_deterministic_builder_failed`, `_warn_if_heavy_leak`): a silent *runtime* wrong/degraded path → Sentry, the moment it happens on prod.
- **Fail-CLOSED** (this contract): a surface that *would* emit instead of abstain → red CI, before merge.
See [docs/runbook/sentry-failloud-net.md](../runbook/sentry-failloud-net.md) and the memory note `project_control_plane_number_integrity`.
