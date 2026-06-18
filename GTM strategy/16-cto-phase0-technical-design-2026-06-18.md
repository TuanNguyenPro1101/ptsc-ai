# 16 · CTO Phase 0 Technical Design — Operating-Loop Program

**Date:** 2026-06-18
**Author:** CTO
**In response to:** [15 · PM Product Upgrade Request](15-pm-product-upgrade-request-to-cto-2026-06-18.md)
**Status:** Decision-ready plan (NOT code). Framework locked with Founder 2026-06-18; awaiting approval to execute.

> This is a plan. No production code changes. `v7-fast-track` stays prod-only; all work lands on isolated `sprint/*`/`feature/*` branches behind flags, on synthetic/throwaway tenants, gated independently. The cold-start dry-run + pilot stability remain **P0 and pre-empt this program** the moment the partner's Excel arrives.

---

## 0. Locked decisions (Founder, 2026-06-18)

| # | Decision | Choice |
|---|---|---|
| Priority | Program vs pilot | **Full-speed parallel** (CTO note: B-foundation still sequenced first; cold-start is a hard interrupt) |
| Heavy-first | Tier-2 `profile_for(template)` | **Scoped Tier-2 IN Phase 0** |
| B scope | Incremental modes (MVP) | **append + replace-period; upsert dims only** (fact-upsert deferred) |
| A persona | First Mechanical dashboard | **Combined exec, COO/ops-leaning** |
| Defaults | #1 mechanical-first ✓ · #4 retention 30d/N-batches · #5 actions internal-first · #6 connector deferred · #7 auto-suggest low-risk-only | accepted |

---

## 1. Reuse map (CODE-VERIFIED 2026-06-18)

The program is **less greenfield than it reads**. Verified against HEAD `78e12f0`:

| Initiative | Already exists (reuse) | Net-new | Effort |
|---|---|---|---|
| **D · Investigation** | `backend/agents/investigation.py` — period-over-period variance, deterministic SQL, per-template metric maps, emits artifacts (`artifact_store.py`, control-plane v9 live) | single-hop dimension decomposition, driver ranking, evidence classes, RAG-evidence, 6-part output | **~50% built** |
| **C · Data Health** | `backend/agents/data_quality.py` (Postgres-aware profiling), `readiness.py` (Workspace Readiness), T0-3 named FK-drops in `data_uploader.py` | **one unified issue model**, business-language framing, recheck loop | **~40–50% built** |
| **A · Dashboard** | `metric_registry.py` + `semantic.py` + `build_nonheavy_deterministic_sql` (planner_sql_nonheavy.py:1620) = canonical "one truth" | dashboard contract API + FE cards/charts/freshness | metric layer done; **UI net-new (medium)** |
| **B · Data Ops** | import stack (`import_*.py`), org-scoped staging w/ status (`import_mapping_plans`), `fna_import_batches` table (batch concept) | **append / replace-period / dims-upsert + snapshot rollback + idempotency-by-business-key** | **net-new, long pole** |

**Cache invalidation is also half-built:** `bump_org_cache_version(org_id)` (cache.py:24) increments a per-org cache version folded into the key via `_normalize_cache_meta`/`get_cache_key`. B's "invalidate on commit" = call it post-commit. **Caveat:** the counter is **in-process** (`_org_cache_versions` dict) — with ≥2 Railway instances (observed during deploys) the bump only clears the local instance. **Phase-0 design item: move the org cache version to a shared store (Redis) or make the bump propagate.** Do NOT ship B without closing this — stale dashboards across instances would silently show pre-update numbers.

---

## 2. Scoped Tier-2 — `profile_for(template)` (now in Phase 0)

**Why now:** Dashboard + Investigation resolve metrics/dimensions per template at scale. The heavy-first pattern lives in the exact code D extends — `investigation.py:117` defaults to `("fact_project_finance", …)`, a **heavy** table. Building A/D on the heavy-globals reproduces the #1 incident class per feature.

**Design (bounded — NOT a planner rewrite):**
- New `backend/template_profile.py`: `profile_for(template) -> TemplateProfile` (frozen dataclass): `dimensions`, `metric_to_table` (metric → (fact_table, value_col, date_col)), `fact_tables`, `kpi_keywords`, `default_grain`. Source of truth = each `templates/<t>/schema.sql` + `metrics.yml` + `TEMPLATE_KPI_KEYWORDS`.
- **In-scope surfaces (only what A/D touch):** `investigation.py::_resolve_metric_table` (drop the heavy default), the dashboard metric resolver (§4), and any new decomposition dimension lookup. Heavy stays one profile among four — no implicit fallback.
- **Out of scope:** the full planner `REGISTRY`/`QUERY_COMPILER`/`ENTITY_TYPE_TO_DIMENSION` consolidation (that's the larger deferred Tier-2; touch only if a surface here needs it, with owner sign-off).
- **Gate:** `profile_for` for all 4 templates verified against `check_schema_sync.py`; a guard test that each template's profile resolves with **zero heavy-table leakage** (reuse `detect_heavy_leak`); demo 9/9 + 4 template-evals unchanged (heavy is a fixture — update it if the refactor legitimately changes it).

---

## 3. Workstream B — Incremental Data Operations (long pole, foundation-first)

B gates the trustworthiness of A/C/D (a dashboard on double-counted data is worse than none), so its data contract is designed and built **first**.

### 3.1 Data model (control-plane, tenant-scoped; Postgres `public.*` + SQLite mirror, auto-`CREATE TABLE IF NOT EXISTS`)
- `data_batches(batch_id, org_id, template, mode, target_tables[], period_scope, status[staged|committed|rolled_back], row_counts{insert,update,unchanged,reject,dup}, file_hash, parent_batch_id, created_by, created_at, committed_at)`.
- Fact rows carry `batch_id` (provenance + partitioned rollback). Dimension rows carry `batch_id` of last write.
- `data_batch_snapshots` (or snapshot-by-tag): pre-commit snapshot of rows a batch will replace/update, for rollback. Retention: last N batches / 30 days (locked).

### 3.2 Business keys
- Per-table `business_key` registry (config in each template, validated against `schema.sql`). E.g. `fact_sales_order` → `order_id`; `dim_product` → `sku`.
- **Idempotency:** `file_hash` (reject exact replay) **+** business-key dedup (replaying overlapping content does not double-count).

### 3.3 Modes (locked scope)
- **append** (facts): insert rows whose business key isn't present; report would-be-duplicates as skipped.
- **replace-period** (facts): within a declared partition (`period_scope`), snapshot → delete partition → insert; untouched history preserved.
- **upsert dims only:** insert/update dimension rows by business key. **Fact-upsert is explicitly deferred** (highest corruption risk). The UI must not offer fact-upsert.

### 3.4 Commit / rollback / safety
- Transactional commit per batch (Postgres `BEGIN…COMMIT`; partial-failure → full rollback, never partial state). **Per-tenant advisory lock** to serialize concurrent batches.
- Rollback = restore the previous committed batch's snapshot for the affected scope + mark batch `rolled_back`. No silent cascade delete of facts (CLAUDE.md rule).
- **On successful commit:** `bump_org_cache_version(org_id)` (+ the shared-store fix from §1) → dashboards/chat/readiness/investigations see the new batch immediately.
- Existing-tenant schema convergence before copy/upsert (reuse `import_inspector`).

### 3.5 Preview contract (pre-commit)
Tables/periods affected · rows to insert/update/unchanged/reject/dup · unresolved business keys with sample values (reuse T0-3 named-drops) · schema/mapping delta vs last successful batch · deterministic KPI/dashboard impact where computable · rollback-ability. **Preview counts MUST equal committed counts** (acceptance gate).

### 3.6 Postgres reality
All B SQL (partition delete, upsert, snapshot) **must pass the PG lane on a fresh volume** — transactional + upsert + advisory-lock semantics differ SQLite↔Postgres. This is a hard gate (B is where SQLite-suite-blindness causes data loss).

---

## 4. Workstream A — Curated dashboard per template

- **Equivalence by construction:** dashboard cards resolve through `metric_registry` and execute via **the same `build_nonheavy_deterministic_sql` path as chat** — no parallel SQL. This is a hard constraint; a second SQL path will drift (we've seen chat↔drill divergence).
- `GET /api/dashboard/{template}` → card specs `{metric_id, value, comparison_period, change_abs, change_pct, unit_metadata, freshness_ts, drill_context, state}`. `state ∈ {ok, partial, locked}` — missing data renders an **honest locked/partial** state, never zero-as-fact (reuse the render-boundary validator from T1-1).
- Freshness from `data_batches.committed_at`. "Ask ORCA" / "Investigate" entry points pass `{metric, filters, period, entity}` verbatim into chat/investigation.
- Mechanical first (combined exec, COO/ops lean): OEE, production output, downtime, defect rate, on-time delivery, revenue/margin, AR/inventory risk — KPI list verified against `templates/mechanical_manufacturing/metrics.yml` + partner priority before build.
- **Out of MVP:** drag-drop builder, browser formulas, cross-template, per-persona layouts.

## 5. Workstream C — Actionable Data Health (one issue model)

- One `DataIssue` contract: `{id, title, severity, scope{table,field,period,entity}, impacted{count,pct}, sample_values(masked), affected_kpis[], business_impact|unknown, likely_cause, remediation_steps[], owner, status, created/resolved, audit, actions[]}`.
- `data_quality.py`, `readiness.py`, and import-drop records **all emit this shape** — one model, not diverging copies (PM correctly flagged the current divergence).
- Severity = f(business impact, coverage) — not raw error count. **Monetary impact only when deterministic + traceable**, else "unknown."
- Business framing (report's example): "18 sales orders can't contribute to revenue because 7 SKUs are missing from the product master → download list → add → re-upload → recheck."
- **Recheck loop:** re-run the exact deterministic check after a correction batch (ties to B's batch lineage). Resolved issues retain audit.

## 6. Workstream D — Post-answer Investigation v1

- Extend the existing agent: keep the period-variance core; add **single-hop decomposition** across 2–3 `profile_for(template).dimensions`, rank contributors by magnitude + share, run **C's data-health checks to exclude data defects**, retrieve RAG evidence (reuse SQL+RAG fusion / `document_store`).
- Output (artifact): **Observed · Drivers(≤3, with % share) · Evidence(SQL lineage + docs + missing) · Confidence(H/M/L + reason) · Actions(≤3: priority, owner-role, next step, success measure) · Unknowns.**
- **Causality guardrail:** three evidence classes — Observed / Inferred / Unknown. Language: "contributed to" / "associated with" / "hypothesis to verify." Never correlation-as-root-cause.
- **Bounds:** ≤3 drivers/hypotheses/actions, query-count cap, wall-clock timeout, token budget; on failure **degrade to the original answer** without corrupting it. All headline numbers from guarded SQL.
- **Postgres-readiness:** `investigation.py` is SQLite-shaped today (`import sqlite3`) — every new decomposition query goes through `data_connector`/`_adapt_sql` + the PG lane.
- Entry point "Điều tra nguyên nhân" shows only with a valid baseline (period-change / vs-plan / entity-comparison / anomaly); ambiguous → ask the user to pick.

## 7. The loop (anti-"4 islands")

Shared contracts are what make it one workflow, not four features:
1. **Metric contract** (metric_registry + profile_for) — used by A, D, and chat → equivalence.
2. **Batch lineage** (B's `data_batches`) — A's freshness, C's recheck, D's exclude-defects, all key off it.
3. **DataIssue contract** (C) — surfaced in the dashboard, raised by investigation, resolved by a B correction batch.
4. **Artifact store** (existing) — investigations + data-health findings persist + re-run.

Dashboard flags a drop → Investigate (context preserved) → finds a data defect (C issue) → user uploads correction (B) → recheck passes + dashboard refreshes (cache bump) → re-run investigation + record action. **Reject any implementation that doesn't share these 4 contracts.**

---

## 8. Dependency & risk matrix

| Item | Depends on | Risk | Severity | Mitigation |
|---|---|---|---|---|
| B foundation | profile_for, schema | data corruption / double-count / bad rollback | **HIGH** | conservative scope (no fact-upsert), snapshot rollback, PG-lane fresh-volume gate, advisory locks, idempotency tests |
| Tier-2 profile_for | schema sync | regression in existing planner/eval | MED | scope to A/D surfaces only; demo 9/9 + 4 evals + heavy_leak guard |
| Cache bump multi-instance | Redis | stale dashboards across instances | MED | shared-store org version (§1) — blocker for B ship |
| A dashboard | metric contract, B freshness | numeric drift vs chat | MED | reuse `build_nonheavy_deterministic_sql` (no parallel SQL) |
| D investigation | profile_for, C checks, RAG | hallucinated driver / cost blowup | MED | evidence-only, 3-class guardrail, ≤3 bounds, timeout, degrade-to-original |
| C issue model | B lineage | divergent issue copies | LOW-MED | single `DataIssue` contract, all emitters conform |

## 9. Danger-zone files + required owner approval

Touching these needs explicit owner sign-off **before coding**:
- **Migrations** (Postgres init + `sqlite_migrations.py`) — every new table/column.
- `backend/cache.py` — org cache-version semantics (the multi-instance change).
- `backend/semantic.py` `SCHEMA_DDL` / `ALLOWED_TABLES` — if B adds tables the validator must know.
- `backend/data_uploader.py` + import stack — the commit/rollback path (where the 5 prior import incidents live).
- `backend/planner_sql_nonheavy.py` / new `template_profile.py` — metric resolution used by chat + dashboard.
- **Never:** Stripe files, `MCP_GATEWAY_ENABLED`, `CACHE_KEY_VERSION` bump unless planner/SQL/KPI/prompt semantics actually change.

## 10. End-to-end test (real workflow altitude)

One gate, not four: **initial import → incremental delta (append) → dashboard reflects it → inject a defect → C issue with business impact → correction batch (replace-period) → recheck passes + cache busts + dashboard refreshes → investigation ranks a driver with SQL+doc evidence → save artifact + create action → re-run after new data.** On a synthetic Mechanical tenant, SQLite **and** the Postgres lane. Reuse the cold-start harness pattern (T1-8).

## 11. Mandatory gates (every branch, independently — merge-all-green is insufficient)
ruff E,F,W 0 · backend suite (via `scripts/test-backend.sh`) · **PG lane fresh-volume** (`docker compose down -v` first) · `check_schema_sync.py --all` · demo 9/9 · 4 template-evals · FE test+build · `gitleaks` (now a required check) · `detect_heavy_leak` guard green for non-heavy.

## 12. Branch / sprint breakdown (full-speed parallel)

| Order | Branch | Scope | Gate-critical |
|---|---|---|---|
| **1 (first)** | `sprint/incremental-data-ops-2026-06` | B foundation: `data_batches` model + business-key registry + migration + preview + append/replace-period/dims-upsert + snapshot rollback + cache-bump(shared) | PG lane, idempotency, rollback, preview==commit |
| **1 (parallel)** | `feature/template-profile-tier2-2026-06` | `profile_for(template)` + migrate investigation/dashboard resolution | demo+evals+heavy_leak guard |
| 2 | `feature/template-dashboards-2026-06` | Mechanical dashboard on the metric contract (can start UI on read-only data, prod-accept depends on B) | equivalence test |
| 2 | `feature/actionable-intelligence-2026-06` | `DataIssue` model (C) + Investigation v1 (D) | issue recheck, investigation bounds, PG lane |
| 3 | integration | Mechanical vertical slice E2E (§10) → design-partner validation | full E2E gate |

**Sequencing rationale:** B-foundation + Tier-2 are the shared substrate (cache, lineage, metric resolution) every other workstream consumes, so they start first even under "full-speed." Dashboard UI may progress in parallel on read-only data. CTO integrates + runs full gates + recommends the merge per workstream; **no auto-deploy, owner decides each merge.**

## 13. Estimate (rough, single small team, parallel-to-pilot)
B foundation ~2 sprints (the long pole) · Tier-2 ~0.5 sprint · A Mechanical ~1 sprint · C issue model ~0.5 sprint · D v1 ~1 sprint · integration+E2E ~0.5 sprint. **Phase 1 (Mechanical vertical slice) ≈ 3–4 sprints** with parallelism, **assuming pilot does not pre-empt.** Cold-start/pilot interrupts extend this — that's the accepted cost of "full-speed parallel."

## 14. Residual founder decisions
All program-shaping decisions are locked (§0). Two will surface during Phase-1 build and should be confirmed when concrete, not in code:
- **Business-key definitions per Mechanical table** (B) — CTO proposes from `schema.sql`; owner confirms against the partner's real keys.
- **The exact 6–10 Mechanical KPI cards** (A) — CTO proposes from `metrics.yml`; owner confirms against partner priority once a real dataset exists.

---

**Requested approval:** the architecture (shared 4 contracts), the scoped Tier-2, B's conservative scope + the multi-instance cache fix as a B blocker, and the branch/sequencing. On approval, execution begins on the branches above — isolated, flagged, gated, pilot-preemptable.
