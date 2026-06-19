# 20 · Dev Brief 4 — A: Curated dashboard (tenant-scoped, Mechanical-first)

**Date:** 2026-06-18 · **Author:** CTO · **For:** the coding agent · **Design:** [16 · Phase 0 v2.2](16-cto-phase0-technical-design-2026-06-18.md) §4 · **Sequence:** Brief 4 of {C, A, D} — execute **after Brief 3 (C)** is accepted (the dashboard surfaces `DataIssue`s).
**Model:** one large scope → ordered commits → CTO nghiệm thu once. IMPLEMENT, do not redesign.
**This brief has FRONTEND** (the cards UI) → FE gates apply.

## Branch / base
Base = **`feature/operating-loop-integration-2026-06`** HEAD at start (has Tier-2 + B + C). Work branch `feature/brief4-dashboard-2026-06`. **Never push `v7-fast-track`.**

## Standing rules (Brief 1/2/3 lessons)
- Backend tests: `bash scripts/test-backend.sh -q` (NEVER raw pytest). **Frontend: `cd frontend && npm run test:run && npm run build`** (build = `tsc -b` first, so type errors fail it). PG lane if any new backend SQL.
- **Equivalence is a hard constraint:** dashboard numbers MUST come from the SAME path as chat (`metric_registry` + `build_nonheavy_deterministic_sql`). **No parallel/hand-written SQL for cards** — a second SQL path WILL drift (we've hit chat↔drill divergence before).
- **Do NOT change existing contracts** (chat/query path, metric_registry, render-boundary validator). Add a dashboard layer on top.
- Work dir `/Users/zik/ORCA`. No Stripe/`MCP_GATEWAY_ENABLED`. **No `CACHE_KEY_VERSION` bump.** Tenant-scope `/api/orgs/current/*`; never trust client template. Co-author trailer; no `--no-verify`/amend/force-push.

## Commit plan
1. `feat(a): dashboard metric-resolver + GET /api/orgs/current/dashboard`
2. `feat(a): Mechanical dashboard card/chart spec + freshness + honest states`
3. `feat(a-fe): dashboard UI (cards, charts, Ask ORCA / Investigate entry points)`

---

## Commit 1 — backend resolver + endpoint
- **New `backend/dashboard.py`** `build_dashboard(org_id) -> dict`: resolve template from the tenant (NOT a client param); for each configured metric, resolve via `metric_registry.get_metric_spec` + execute through **`build_nonheavy_deterministic_sql`** (the chat path). Compare current vs prior period for the change.
- **Endpoint `GET /api/orgs/current/dashboard`** (admin/member-gated): backend resolves template from `org.industry`. **No client-supplied template** (if a param is ever added, validate `== org.industry`).
- Card payload (per design §4): `{metric_id, label, value, unit_metadata, comparison_period, change_abs, change_pct, freshness_ts, drill_context, state}` where `state ∈ {ok, partial, locked}`.

## Commit 2 — Mechanical card spec, freshness, honest states
- **Config-driven card list per template** (start: `mechanical_manufacturing`, combined-exec/COO lens): OEE, production output, downtime, defect_rate, on-time-delivery, revenue, margin, AR-risk, inventory-risk. **Verify each metric_id exists in `templates/mechanical_manufacturing/metrics.yml`** — do not invent metrics.
- **Freshness:** `freshness_ts` = the tenant's latest committed batch (`data_batches.committed_at`, from B0/`data_batch_store`).
- **Honest states (reuse the T1-1 render-boundary validator):** a metric with no resolvable data → `state="locked"` or `"partial"` with an honest note; **never render 0 as a fact**. A chart whose y_key lacks `unit_metadata` → degrade to a number/table (the existing validator).
- **Entry points:** each card carries `drill_context = {metric, filters, period, entity}`; "Hỏi ORCA" opens chat and "Điều tra" opens investigation (Brief 5) with that context **verbatim** (Investigate may be a stub until D ships — wire the handoff, gate the button on D's availability).

## Commit 3 — frontend
- A `Dashboard` view (cards grid + the 3–5 decision charts) consuming `GET /api/orgs/current/dashboard`. Reuse existing `ChartView`/`unitMetadata` rendering. Responsive desktop/tablet; mobile = simplified stacked.
- **Out of MVP:** drag-drop builder, browser-side formulas, cross-template, multiple persona layouts.

## ACs
- One dashboard for `mechanical_manufacturing`, every KPI resolving through the canonical metric/semantic layer.
- **Dashboard and chat return numerically equivalent values** for the same metric/period/filters (add a test that asserts a card value == the chat/`build_nonheavy_deterministic_sql` value).
- Every card shows freshness + comparison scope.
- Missing data → honest locked/partial, never zero-as-fact.
- Clicking a metric opens chat or investigation with the exact context preserved.
- Tenant-scoped: a client cannot request another workspace's template.

## Gates (§11) + DoD
ruff 0 · `scripts/test-backend.sh` full suite · PG lane (if new SQL) · schema-sync · **`cd frontend && npm run test:run && npm run build`** · `detect_heavy_leak` guard. New tests: dashboard==chat equivalence, honest-state on missing data, tenant-scope rejects foreign template. **Handback:** branch + SHAs + backend wrapper output + **FE test+build output** + confirmation cards reuse the chat SQL path (no parallel SQL). No new migration expected.
