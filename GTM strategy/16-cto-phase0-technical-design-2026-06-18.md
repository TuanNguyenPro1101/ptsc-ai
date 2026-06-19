# 16 · CTO Phase 0 Technical Design — Operating-Loop Program (v2, build-ready)

**Date:** 2026-06-18
**Author:** CTO
**In response to:** [15 · PM Product Upgrade Request](15-pm-product-upgrade-request-to-cto-2026-06-18.md) + PM review of v1
**Status:** v2 — PM's 3 conditions folded in. **For Founder/PM final review.** No code starts until approved.

> **Execution model:** CTO authors the design + per-bucket dev-briefs; **coding agents execute** on isolated branches; CTO **reviews & accepts (nghiệm thu)** each bucket independently against its DoD. CTO does not hand-merge code without independent gate re-runs.
> **Production safety:** `v7-fast-track` is prod-only and auto-deploys; nothing here pushes to it. All work is on `sprint/*`/`feature/*` branches, behind flags, on synthetic/throwaway tenants. **Cold-start dry-run + pilot stability stay P0 and pre-empt this program.**

### What changed v1 → v2 (from PM review, all accepted)
1. **Durable cache version** = Postgres source of truth; Redis = fast distribution; **explicit Redis-outage behavior (correct-but-slower, never stale).**
2. **Tenant-scoped endpoints** — `/api/orgs/current/*`, backend resolves template from tenant; never trust a client-supplied template. (Generalized to all new endpoints.)
3. **B split into independently-accepted buckets B0–B3** (each green on its own; no merge-all-then-test).
4. Estimate reframed: internal target 3–4 sprints, **external capacity envelope 4–6**.
5. Governance gate: `enforce_admins`/require-PR (or CI-gated deploy) **must be closed before the program's first prod merge.**

---

## 0. Locked decisions

**Founder (2026-06-18):** full-speed parallel · scoped Tier-2 in Phase 0 · B conservative (append + replace-period + dims-upsert; **no fact-upsert**) · dashboard combined-exec/COO-lean · mechanical-first · retention 30d/N-batches · actions internal-first · connector deferred · auto-suggest low-risk-only.

**PM conditions (2026-06-18, accepted as binding):** durable-cache-version-in-Postgres + Redis-outage behavior · tenant-scoped dashboard/endpoints · B0–B3 bucket gating · 4–6 sprint external envelope · governance gate before first prod merge.

---

## 1. Reuse map (CODE-VERIFIED at HEAD `78e12f0`)

| Initiative | Reuse (exists) | Net-new | Effort |
|---|---|---|---|
| **D · Investigation** | `agents/investigation.py` (period variance, deterministic SQL, per-template metric maps, emits artifacts via `artifact_store.py`) | single-hop decomposition, driver ranking, evidence classes, RAG-evidence, 6-part output | ~50% built |
| **C · Data Health** | `agents/data_quality.py` (PG-aware profiling), `readiness.py`, T0-3 named FK-drops in `data_uploader.py` | one `DataIssue` model, business framing, recheck loop | ~40–50% built |
| **A · Dashboard** | `metric_registry.py` + `semantic.py` + `build_nonheavy_deterministic_sql` (planner_sql_nonheavy.py:1620) | tenant dashboard API + FE cards/charts/freshness | metric layer done; UI net-new |
| **B · Data Ops** | import stack (`import_*.py`), org-scoped staging+status (`import_mapping_plans`), `fna_import_batches` | append/replace-period/dims-upsert + snapshot rollback + idempotency + **durable cache version** | net-new long pole |

**Cache today:** `bump_org_cache_version(org_id)` (cache.py:24) folds a per-org version into the key (`get_cache_key`/`_normalize_cache_meta`) — but the counter is **in-process** (`_org_cache_versions` dict) → multi-instance gap. See §3 B0 for the durable redesign.

---

## 2. Scoped Tier-2 — `profile_for(template)`

**Why in Phase 0:** A/D resolve metrics+dimensions per template at scale; the heavy-first pattern is in the exact code (`investigation.py:117` defaults to heavy `fact_project_finance`). Building on heavy-globals reproduces the #1 incident class per feature.

**Design (bounded — NOT a planner rewrite):** new `backend/template_profile.py`, `profile_for(template) -> TemplateProfile` (frozen dataclass: `dimensions`, `metric_to_table`, `fact_tables`, `kpi_keywords`, `default_grain`), sourced from `templates/<t>/schema.sql` + `metrics.yml` + `TEMPLATE_KPI_KEYWORDS`. In-scope callers: `investigation._resolve_metric_table` (drop heavy default), the dashboard metric resolver (§4), decomposition dimension lookup. **Out of scope:** full `REGISTRY`/`QUERY_COMPILER` consolidation (owner sign-off if a surface needs it). **Gate:** all 4 templates resolve with zero heavy leakage (`detect_heavy_leak` guard) + demo 9/9 + 4 evals unchanged.

---

## 3. Workstream B — Incremental Data Operations (foundation, bucketed)

B gates the trustworthiness of A/C/D, so it ships first as four independently-accepted buckets.

### B0 — contracts, batch lineage, durable cache version *(gate everything else waits on)*
- **Tables** (control-plane, tenant-scoped, PG `public.*` + SQLite mirror, runtime `CREATE TABLE IF NOT EXISTS`):
  `data_batches(batch_id, org_id, template, mode, target_tables[], period_scope, status[staged|committed|rolled_back], row_counts{insert,update,unchanged,reject,dup}, file_hash, parent_batch_id, created_by, created_at, committed_at, seq BIGSERIAL)`; `data_batch_snapshots(...)` for rollback. Fact rows gain `batch_id` (provenance + partitioned rollback).
- **Durable cache version (PM condition #1):** the org's data-version = `MAX(seq)` of its `committed` rows in `data_batches` (Postgres = source of truth). The cache key folds `org_data_version`.
  - **Write:** on commit, the new `seq` is durable in Postgres; then best-effort write to Redis.
  - **Read:** prefer Redis; **on Redis miss/outage, read `MAX(seq)` from Postgres** (one indexed lookup) — slower but correct. **Never serve a cached answer under a stale version.** Redis is a speed layer, not the truth.
  - Replaces the in-process counter for cross-instance correctness.
- **DoD:** tables created on both connectors; version read/write path with a test that **Redis-down still returns the correct (current) version, not stale**; tenant isolation verified.

### B1 — append + idempotency
- Insert fact rows whose business key is absent; report would-be-dups as skipped. `file_hash` rejects exact replay; business-key dedup prevents double-count on overlapping content.
- **Business-key registry** per table (config validated vs `schema.sql`; e.g. `fact_sales_order→order_id`).
- **DoD:** replay identical file → zero duplicate facts; preview insert/skip counts == committed counts; PG lane green.

### B2 — replace-period + snapshot rollback
- Within a declared `period_scope`: snapshot → delete partition → insert; untouched history preserved. Rollback = restore previous committed snapshot for the scope + mark `rolled_back`. No silent fact cascade-delete.
- Transactional commit (PG `BEGIN…COMMIT`, partial-failure → full rollback); **per-tenant advisory lock** serializes batches.
- **DoD:** replace-period touches only the declared partition; failed commit leaves dataset unchanged; rollback restores prior batch exactly; PG lane green.

### B3 — dims-upsert + preview parity + cache-bump wiring
- Insert/update **dimension** rows by business key (**fact-upsert remains out of scope** — UI must not offer it).
- On any successful commit → bump `org_data_version` (B0). Existing-tenant schema convergence (reuse `import_inspector`).
- **DoD:** dim upsert changes the intended row only; **preview counts == committed counts** across all modes; dashboards/chat/readiness/investigations reflect the new batch immediately after commit (cache busts).

---

## 4. Workstream A — Curated dashboard (tenant-scoped)

- **Endpoint (PM condition #2):** `GET /api/orgs/current/dashboard` — backend resolves template from the authenticated tenant. **No client-supplied template** (if a param is ever added it must be validated == the tenant's active template). Same rule for all new endpoints below.
- **Equivalence by construction:** cards resolve via `metric_registry` + execute the **same `build_nonheavy_deterministic_sql` path as chat** — no parallel SQL.
- Card: `{metric_id, value, comparison_period, change_abs, change_pct, unit_metadata, freshness_ts, drill_context, state ∈ {ok,partial,locked}}`. Missing data → honest locked/partial (reuse the T1-1 render-boundary validator), never zero-as-fact. Freshness from `data_batches.committed_at`.
- Mechanical first (combined exec / COO-lean): OEE, output, downtime, defect rate, on-time delivery, revenue/margin, AR/inventory risk — final list confirmed vs `metrics.yml` + partner priority on real data.

## 5. Workstream C — Actionable Data Health (one issue model)

- `GET/POST /api/orgs/current/data-issues` (tenant-scoped). One `DataIssue` contract: `{id, title, severity, scope{table,field,period,entity}, impacted{count,pct}, sample_values(masked), affected_kpis[], business_impact|unknown, likely_cause, remediation_steps[], owner, status, created/resolved, audit, actions[]}`.
- `data_quality.py` + `readiness.py` + import-drops all **emit this one shape**. Severity = f(impact, coverage), not raw count. Monetary impact only when deterministic+traceable, else "unknown". Recheck = re-run the deterministic check after a B correction batch.

## 6. Workstream D — Investigation v1

- `POST /api/orgs/current/investigations` (tenant-scoped). Extend the existing agent: keep period-variance; add **single-hop decomposition** over 2–3 `profile_for(template).dimensions`, rank by contribution share, run **C's checks to exclude defects**, retrieve RAG evidence (reuse SQL+RAG fusion).
- Output artifact: **Observed · Drivers(≤3, %share) · Evidence(SQL lineage + docs + missing) · Confidence(H/M/L+reason) · Actions(≤3: priority, owner-role, next step, success measure) · Unknowns.** Three evidence classes (Observed/Inferred/Unknown); "contributed to/associated with", never correlation-as-cause.
- **Bounds:** ≤3 drivers/hypotheses/actions, query-count cap, timeout, token budget; failure **degrades to the original answer** uncorrupted. All numbers from guarded SQL. **PG-readiness:** `investigation.py` is SQLite-shaped today → new queries go through `_adapt_sql` + the PG lane.

## 7. The loop (anti-"4 islands")
Four shared contracts: **metric** (registry+profile_for) · **batch lineage** (`data_batches`) · **DataIssue** (C) · **artifact** (existing). Dashboard flags drop → Investigate (context preserved) → finds a data defect (C) → user uploads correction (B) → recheck passes + dashboard refreshes (cache bump) → re-run investigation + record action. **Reject any implementation not sharing these four.**

---

## 8. Dependency & risk matrix

| Item | Depends on | Risk | Sev | Mitigation |
|---|---|---|---|---|
| B0 durable cache | Postgres, Redis | stale-across-instances | **HIGH** | Postgres source of truth; Redis-down → PG read, never stale (B0 DoD test) |
| B1–B3 | B0, profile_for | data corruption / double-count / bad rollback | **HIGH** | no fact-upsert; snapshot rollback; advisory locks; idempotency; **PG-lane fresh-volume per bucket** |
| Tier-2 profile_for | schema sync | planner/eval regression | MED | scope to A/D surfaces; demo 9/9 + 4 evals + heavy_leak guard |
| A dashboard | metric contract, B freshness | numeric drift vs chat | MED | reuse `build_nonheavy_deterministic_sql` |
| D investigation | profile_for, C, RAG | hallucinated driver / cost | MED | evidence-only, 3-class, ≤3 bounds, timeout, degrade-to-original |
| C issue model | B lineage | divergent copies | LOW-MED | single `DataIssue` contract |

## 9. Danger-zone files + owner approval (BEFORE coding)
Migrations (PG init + `sqlite_migrations.py`) · `cache.py` (durable version) · `semantic.py` `SCHEMA_DDL`/`ALLOWED_TABLES` (new tables) · `data_uploader.py` + import stack (commit/rollback) · `planner_sql_nonheavy.py` + new `template_profile.py`. **Never:** Stripe, `MCP_GATEWAY_ENABLED`, `CACHE_KEY_VERSION` unless planner/SQL/KPI/prompt semantics change.
**Governance gate (PM):** before the **first prod merge** of any program bucket, the owner must close mục B (`enforce_admins=true`/require-PR) or mục C (CI-gated deploy) — a migration-touching program must not pass the current "admin bypass + auto-deploy" gap.

## 10. End-to-end test (real workflow altitude, synthetic Mechanical tenant, SQLite + PG lane)
initial import → append delta → dashboard reflects → inject defect → C issue w/ business impact → replace-period correction → recheck passes + cache busts + dashboard refreshes → investigation ranks a driver w/ SQL+doc evidence → save artifact + create action → re-run after new data. Reuse the T1-8 cold-start harness pattern.

## 11. Mandatory gates (per bucket, independently)
ruff E,F,W 0 · backend via `scripts/test-backend.sh` · **PG lane fresh-volume** (`docker compose down -v` first) · `check_schema_sync.py --all` · demo 9/9 · 4 template-evals · FE test+build (A) · `gitleaks` (required) · `detect_heavy_leak` guard.

---

## 12. AGENT EXECUTION — operating rules + per-bucket briefs

### 12.1 Standing rules for every coding agent (apply to all briefs)
- **Work dir:** `/Users/zik/ORCA` (NOT iCloud). **Tests:** `bash scripts/test-backend.sh -q` (never raw pytest — the 40-min `.env` trap). Lint: the exact CI command (§11).
- **Branch:** the brief's named `sprint/*`/`feature/*` off **current v7 HEAD**; **never push to `v7-fast-track`**. CTO re-runs gates + decides the merge.
- **Before coding:** any schema/migration/cache/prompt/`CACHE_KEY_VERSION` change → **surface to CTO/owner for approval first** (§9). Do not touch Stripe / `MCP_GATEWAY_ENABLED`.
- **No cache bump** unless the change alters planner/SQL/KPI/prompt semantics (these features are additive; B's data-version is a *separate* mechanism from `CACHE_KEY_VERSION`).
- **Tenant-scoped** every new endpoint (`/api/orgs/current/*`); never trust a client-supplied template/org.
- **Postgres is prod:** any new SQL must pass the PG lane on a fresh volume.
- **Commit discipline:** logical commits, co-author trailer `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`, no `--no-verify`/amend/force-push.
- **Handback (DoD) to CTO per bucket:** branch + per-commit SHAs · exact gate output (ruff/backend/PG/schema/demo/evals/FE) · what changed per file · deviations/uncertainties · any owner-approval items hit. CTO then independently re-gates and accepts.

### 12.2 Bucket order & dependencies
**Wave 1 (start on approval):** `B0` and `Tier-2` in parallel (shared substrate). Dashboard UI may scaffold on read-only data.
**Wave 2 (after B0 accepted):** `B1` → `B2` → `B3` (sequential, each gated); `C` (DataIssue) and `A` (dashboard data-binding) in parallel once their contract dep is in.
**Wave 3:** `D` investigation v1; integration vertical-slice E2E (§10).
Full dev-briefs for B1–B3 / A / C / D are issued **per-bucket at execution time** (each builds on the contracts B0 establishes — writing them all up front would bind to unverified assumptions). B0 + Tier-2 briefs are execution-ready below.

### 12.3 Brief — B0 *(branch `sprint/incremental-data-ops-2026-06`)*
**Goal:** the data-batch + durable-cache substrate everything else consumes.
**Build:** the `data_batches` + `data_batch_snapshots` tables (PG + SQLite, runtime create) per §3-B0; a `data_version` module exposing `current_org_data_version(org_id)` (Redis→Postgres fallback) + `record_committed_batch(...)`; wire `get_cache_key` to fold `org_data_version`.
**Owner-approval-first:** the two new tables + the cache.py version-source change (§9) — surface the exact DDL + the cache-key diff to CTO before coding.
**Acceptance:** tables on both connectors; `current_org_data_version` returns the correct MAX(seq) with Redis up; **with Redis forced-down, returns the same correct value from Postgres (test), never a stale one**; tenant A's version never reflects tenant B's commit.
**Gates:** §11 + a specific Redis-outage correctness test + a tenant-isolation test (PG lane).

### 12.4 Brief — Tier-2 `profile_for` *(branch `feature/template-profile-tier2-2026-06`)*
**Goal:** one template-profile resolver for the A/D surfaces; remove heavy fallback there.
**Build:** `backend/template_profile.py` `profile_for(template)` per §2; migrate `investigation._resolve_metric_table` to use it (drop the `fact_project_finance` default at :117); expose the dimension/metric maps the dashboard + decomposition will call.
**Owner-approval-first:** none expected (no schema/migration) — but if it requires touching `planner_sql_nonheavy.py`/`semantic.py` beyond reads, surface first.
**Acceptance:** all 4 templates resolve metric→table + dimensions correctly; investigation on a non-heavy synthetic tenant shows **zero heavy-table leakage** (`detect_heavy_leak`); demo 9/9 + 4 template-evals unchanged (update the heavy fixture only if the refactor legitimately changes it, with a note).
**Gates:** §11 (no FE).

---

## 13. Estimate
Internal target **3–4 sprints** for the Mechanical vertical slice (uninterrupted). **External commitment: 4–6 sprint capacity envelope** — B touches migration + prod-shaped data, and full-speed-parallel raises pilot-interrupt probability. B0 ~0.5–1 · Tier-2 ~0.5 · B1 ~0.5 · B2 ~1 · B3 ~0.5 · A ~1 · C ~0.5 · D ~1 · integration ~0.5.

## 14. Residual founder decisions (confirm during build, not now)
Mechanical **business keys** per table (CTO proposes from `schema.sql`; owner confirms vs partner's real keys) · the final **6–10 KPI cards** (CTO proposes from `metrics.yml`; owner confirms on real data).

---

**Requested:** Founder/PM approve v2 (architecture + the 3 folded conditions + bucket gating + governance gate). On approval, CTO issues the B0 + Tier-2 briefs to the coding agents (already drafted in §12.3–12.4), reviews each bucket's handback, and accepts independently before any prod-merge proposal.
