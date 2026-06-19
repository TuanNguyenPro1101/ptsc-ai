# 16 · CTO Phase 0 Technical Design — Operating-Loop Program (v2.1, single-agent build-ready)

**Date:** 2026-06-18
**Author:** CTO
**In response to:** [15 · PM Product Upgrade Request](15-pm-product-upgrade-request-to-cto-2026-06-18.md) + PM reviews of v1 and v2
**Status:** v2.1 — PM v2 review folded (2 B0 correctness fixes + 3 execution clarifications). **For Founder/PM final review.** No code until approved; then **one brief at a time** to a single coding agent.

> **Execution model:** CTO authors the design + per-brief dev-briefs; **a single coding agent** executes **one narrowly-scoped brief at a time** (never the whole doc — it would overrun scope); CTO **reviews & accepts (nghiệm thu)** each independently against its DoD, then issues the next brief.
> **Production safety:** `v7-fast-track` is prod-only and auto-deploys; nothing here pushes to it. Work is on `sprint/*`/`feature/*` branches off a program integration branch, behind flags, on synthetic tenants. **Cold-start dry-run + pilot stability stay P0 and pre-empt this program.**

### Changelog
**v1→v2 (PM):** durable cache version · tenant-scoped endpoints · B0–B3 buckets · 4–6 sprint envelope · governance pre-prod gate.
**v2→v2.1 (PM v2, all accepted):**
1. **Postgres is the ONLY version authority** — no dependence on Redis freshness (fixes the Redis-hit-stale bug).
2. **Monotonic version on commit AND rollback** via an append-only event log (fixes the `MAX(seq)`-decreases-on-rollback bug).
3. **Integration-branch strategy** so later waves don't base off a stale v7.
4. **B0 excludes fact-table `batch_id`** — that's a separate owner-approved DDL before B1 (removes the scope ambiguity).
5. **Tier-2 fail-loud** on unknown template + `profile_for()` read-only.
6. **B0 split: preflight (design) → approve → implement.** Single-agent sequential issuance.

---

## 0. Locked decisions

**Founder (2026-06-18):** full-speed parallel · scoped Tier-2 in Phase 0 · B conservative (append + replace-period + dims-upsert; **no fact-upsert**) · dashboard combined-exec/COO-lean · mechanical-first · retention 30d/N-batches · actions internal-first · connector deferred · auto-suggest low-risk-only.

**PM conditions accepted as binding:** durable-version-in-Postgres + Redis-outage behavior · **Postgres-only version authority** · **monotonic version (commit + rollback)** · tenant-scoped endpoints · B0–B3 bucket gating · **integration-branch base** · **B0 excludes fact `batch_id`** · Tier-2 fail-loud + read-only · B0 preflight→approve→implement · single-agent sequential · 4–6 sprint external envelope · governance gate before first prod merge.

---

## 1. Reuse map (CODE-VERIFIED at HEAD `78e12f0`)

| Initiative | Reuse (exists) | Net-new | Effort |
|---|---|---|---|
| **D · Investigation** | `agents/investigation.py` (period variance, deterministic SQL, per-template metric maps, artifacts) | single-hop decomposition, driver ranking, evidence classes, RAG-evidence, 6-part output | ~50% built |
| **C · Data Health** | `agents/data_quality.py` (PG-aware), `readiness.py`, T0-3 named FK-drops | one `DataIssue` model, business framing, recheck | ~40–50% built |
| **A · Dashboard** | `metric_registry.py` + `semantic.py` + `build_nonheavy_deterministic_sql` (planner_sql_nonheavy.py:1620) | tenant dashboard API + FE cards/charts/freshness | metric layer done; UI net-new |
| **B · Data Ops** | import stack (`import_*.py`), org-scoped staging+status (`import_mapping_plans`), `fna_import_batches` | append/replace-period/dims-upsert + snapshot rollback + idempotency + monotonic durable version | net-new long pole |

**Cache today:** `bump_org_cache_version(org_id)` (cache.py:24) folds a per-org version into the key, but the counter is **in-process** → multi-instance gap. B0 (§3) replaces it with a Postgres-authoritative monotonic version.

---

## 2. Scoped Tier-2 — `profile_for(template)`

**Why in Phase 0:** A/D resolve metrics+dimensions per template at scale; the heavy-first pattern is in the exact code (`investigation.py:117` defaults to heavy `fact_project_finance`).

**Design (bounded):** new `backend/template_profile.py`, `profile_for(template) -> TemplateProfile` (frozen dataclass: `dimensions`, `metric_to_table`, `fact_tables`, `kpi_keywords`, `default_grain`), sourced from `templates/<t>/schema.sql` + `metrics.yml` + `TEMPLATE_KPI_KEYWORDS`. In-scope callers: `investigation._resolve_metric_table` (drop heavy default), the dashboard metric resolver, decomposition. **Out of scope:** full `REGISTRY`/`QUERY_COMPILER` consolidation (owner sign-off if needed).

---

## 3. Workstream B — Incremental Data Operations (foundation, bucketed)

### B0 — contracts, batch lineage, **monotonic durable version** *(gate everything else waits on)*
- **Tables** (control-plane, tenant-scoped, PG `public.*` + SQLite mirror, runtime create):
  `data_batches(batch_id, org_id, template, mode, target_tables[], period_scope, status[staged|committed|rolled_back], row_counts{insert,update,unchanged,reject,dup}, file_hash, parent_batch_id, created_by, created_at, committed_at)` · `data_batch_snapshots(...)` (rollback) · **`org_data_versions(org_id, version BIGSERIAL, event[commit|rollback], batch_id, created_at)`** — append-only version event log.
- **B0 does NOT touch fact tables.** Fact-row `batch_id` provenance is a **separate owner-approved migration (Mechanical-first), proposed as exact DDL before B1.**
- **Monotonic durable version (PM fixes #1+#2):**
  - Org data-version = **latest `version` in `org_data_versions`** (strictly increasing). **Both commit AND rollback append a new event** → version only goes up. Rollback restores old *data* but carries *new* freshness/lineage, so **no previously-used cache key is ever reused**. (Fixes `MAX(seq)`-decreases.)
  - **Postgres is the ONLY version authority** — every read is an indexed lookup, **memoized per-request** (one query/request). **Redis is NOT the version authority** — a failed best-effort Redis write leaves a present-but-stale value a Redis *hit* would serve (the exact bug). Redis stays for answer/result caching only. (Fixes Redis-hit-stale.)
- **DoD:** 3 tables on both connectors · version strictly increases on commit *and* rollback (test) · **Redis fully down → every query still uses the current version** (test) · tenant A's version never reflects tenant B (PG-lane isolation test).

### B1 — append + idempotency
Insert facts whose business key is absent; report would-be-dups as skipped. `file_hash` rejects exact replay; business-key dedup prevents double-count. **Business-key registry** per table (config validated vs `schema.sql`). Requires the fact-`batch_id` migration (approved pre-B1). **DoD:** replay identical file → zero duplicate facts; preview counts == committed; PG lane green.

### B2 — replace-period + snapshot rollback
Within a declared `period_scope`: snapshot → delete partition → insert; untouched history preserved. Rollback = restore previous snapshot + append a `rollback` version event. Transactional commit (PG `BEGIN…COMMIT`, partial-failure → full rollback); **per-tenant advisory lock**. No silent fact cascade-delete. **DoD:** replace-period touches only the declared partition; failed commit leaves dataset unchanged; rollback restores prior batch exactly + version increments; PG lane green.

### B3 — dims-upsert + preview parity + cache-bump wiring
Insert/update **dimension** rows by business key (**fact-upsert out of scope** — UI must not offer it). On any successful commit/rollback → append a version event (B0). Schema convergence (reuse `import_inspector`). **DoD:** dim upsert changes the intended row only; **preview counts == committed counts** across modes; dashboards/chat/readiness/investigations reflect the new batch immediately (version bumps).

---

## 4. Workstream A — Curated dashboard (tenant-scoped)
- **Endpoint:** `GET /api/orgs/current/dashboard` — backend resolves template from the authenticated tenant; **no client-supplied template** (any param must be validated == active template). Same for all new endpoints.
- **Equivalence by construction:** cards resolve via `metric_registry` + execute the **same `build_nonheavy_deterministic_sql` path as chat** — no parallel SQL.
- Card: `{metric_id, value, comparison_period, change_abs, change_pct, unit_metadata, freshness_ts, drill_context, state ∈ {ok,partial,locked}}`. Missing data → honest locked/partial (reuse T1-1 render-boundary), never zero-as-fact. Freshness from `data_batches.committed_at`.
- Mechanical first (combined exec / COO-lean): OEE, output, downtime, defect rate, on-time delivery, revenue/margin, AR/inventory risk — final list confirmed vs `metrics.yml` + partner priority.

## 5. Workstream C — Actionable Data Health (one issue model)
`GET/POST /api/orgs/current/data-issues`. One `DataIssue` contract: `{id, title, severity, scope{table,field,period,entity}, impacted{count,pct}, sample_values(masked), affected_kpis[], business_impact|unknown, likely_cause, remediation_steps[], owner, status, created/resolved, audit, actions[]}`. `data_quality.py` + `readiness.py` + import-drops all emit this one shape. Severity = f(impact, coverage). Monetary impact only when deterministic+traceable, else "unknown". Recheck = re-run the check after a B correction batch.

## 6. Workstream D — Investigation v1
`POST /api/orgs/current/investigations`. Extend the agent: keep period-variance; add **single-hop decomposition** over 2–3 `profile_for(template).dimensions`, rank by contribution share, run **C's checks to exclude defects**, retrieve RAG evidence. Output artifact: **Observed · Drivers(≤3,%share) · Evidence(SQL lineage+docs+missing) · Confidence(H/M/L+reason) · Actions(≤3) · Unknowns**. Three evidence classes; "contributed to/associated with", never correlation-as-cause. **Bounds:** ≤3 each, query-count cap, timeout, token budget; failure **degrades to the original answer**. **PG-readiness:** new queries via `_adapt_sql` + PG lane.

## 7. The loop (anti-"4 islands")
Four shared contracts: **metric** (registry+profile_for) · **batch lineage + version** (`data_batches`/`org_data_versions`) · **DataIssue** (C) · **artifact** (existing). Dashboard flags drop → Investigate (context preserved) → finds defect (C) → user uploads correction (B) → recheck passes + dashboard refreshes (version bump) → re-run investigation + record action. **Reject anything not sharing these four.**

---

## 8. Dependency & risk matrix

| Item | Depends on | Risk | Sev | Mitigation |
|---|---|---|---|---|
| B0 version | Postgres | stale (Redis-hit) / non-monotonic (rollback) | **HIGH** | Postgres-only authority (per-request memoized read); append-only monotonic event log (commit+rollback both increment); DoD tests for both |
| B1–B3 | B0, profile_for, fact-`batch_id` DDL | data corruption / double-count / bad rollback | **HIGH** | no fact-upsert; snapshot rollback; advisory locks; idempotency; **PG-lane fresh-volume per bucket** |
| Tier-2 | schema sync | planner/eval regression | MED | scope to A/D surfaces; fail-loud on unknown; demo 9/9 + 4 evals + heavy_leak guard |
| A dashboard | metric contract, B freshness | numeric drift vs chat | MED | reuse `build_nonheavy_deterministic_sql` |
| D investigation | profile_for, C, RAG | hallucinated driver / cost | MED | evidence-only, 3-class, ≤3 bounds, timeout, degrade-to-original |
| C issue model | B lineage | divergent copies | LOW-MED | single `DataIssue` contract |

## 9. Danger-zone files + owner approval (BEFORE coding)
Migrations (PG init + `sqlite_migrations.py`) · `cache.py` (version source) · `semantic.py` `SCHEMA_DDL`/`ALLOWED_TABLES` · `data_uploader.py` + import stack · `planner_sql_nonheavy.py` + new `template_profile.py`. **Never:** Stripe, `MCP_GATEWAY_ENABLED`, `CACHE_KEY_VERSION` unless planner/SQL/KPI/prompt semantics change.
**Governance gate:** before the **first prod merge** of any program bucket, the owner must close mục B (`enforce_admins=true`/require-PR) or mục C (CI-gated deploy).

## 10. End-to-end test (real workflow altitude, synthetic Mechanical tenant, SQLite + PG lane)
initial import → append delta → dashboard reflects → inject defect → C issue w/ business impact → replace-period correction → recheck passes + version bumps + dashboard refreshes → investigation ranks a driver w/ SQL+doc evidence → save artifact + create action → re-run. Reuse the T1-8 cold-start harness.

## 11. Mandatory gates (per bucket, independently)
ruff E,F,W 0 · backend via `scripts/test-backend.sh` · **PG lane fresh-volume** · `check_schema_sync.py --all` · demo 9/9 · 4 template-evals · FE test+build (A) · `gitleaks` (required) · `detect_heavy_leak` guard.

---

## 12. AGENT EXECUTION — single agent, one brief at a time

### 12.1 Standing rules (every brief)
- **Work dir** `/Users/zik/ORCA`; **tests** `bash scripts/test-backend.sh -q` (never raw pytest); lint = CI command (§11).
- **Branch** = the brief's named branch off the stated base; **never push `v7-fast-track`**. CTO re-runs gates + decides the merge.
- **Before coding:** any schema/migration/cache/prompt/`CACHE_KEY_VERSION` change → **surface to CTO/owner first** (§9). No Stripe / `MCP_GATEWAY_ENABLED`.
- **No cache bump** unless planner/SQL/KPI/prompt semantics change (B's version is a *separate* mechanism from `CACHE_KEY_VERSION`).
- **Tenant-scope** every endpoint (`/api/orgs/current/*`); never trust client template/org. **Postgres is prod** — new SQL passes the PG lane fresh-volume.
- **Commit discipline:** logical commits, co-author trailer `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`, no `--no-verify`/amend/force-push.
- **Handback (DoD):** branch + per-commit SHAs · exact gate output · per-file changes · deviations/uncertainties · owner-approval items hit. **Do only the brief's scope — stop and ask if blocked; do not expand.**

### 12.2 Strict issuance order (single agent) + branch strategy
1. **Tier-2** (§12.4) → implement → CTO nghiệm thu.
2. **B0 preflight** (§12.3a) → design only, **NO code** → CTO/owner approve.
3. **B0 implementation** (§12.3b) → only after approval → CTO nghiệm thu.
4. Then CTO writes & issues **B1**; then B2, B3, A, C, D — each brief written just-in-time on accepted prior contracts. **Never hand the agent the whole doc.**

**Integration-branch strategy (PM):** the program doesn't merge to prod `v7-fast-track` during dev, so later waves must not base off a stale v7.
- Program staging branch **`feature/operating-loop-integration-2026-06`** off current v7 HEAD.
- CTO merges each **accepted** bucket into integration.
- **B1/B2/B3/A/C/D branch from integration HEAD** (never stale v7).
- Integration is periodically reconciled with v7; final prod-merge(s) per the §9 governance gate.

### 12.3a Brief — B0 **PREFLIGHT (design only, NO code)** *(branch `sprint/incremental-data-ops-2026-06` off integration)*
**Deliverable = a short design doc, then STOP:** (1) exact DDL for `data_batches`, `data_batch_snapshots`, `org_data_versions` (PG + SQLite); (2) the `cache.py` `get_cache_key` diff folding the **monotonic, Postgres-authoritative, per-request-memoized** version (Redis NOT the version authority); (3) a written proof the version is **monotonic across commit AND rollback** and **Redis-down never yields a stale version**; (4) the explicit B0-vs-B1 scope line (B0 = control-plane/version only, **no fact-table changes**). **No migration/cache code.** Hand to CTO/owner for approval.

### 12.3b Brief — B0 **IMPLEMENTATION** *(same branch, only after 12.3a approved)*
Build exactly the approved DDL + a `data_version` module (`current_org_data_version(org_id)` = Postgres indexed read, per-request memoized; `record_version_event(org_id, event, batch_id)`) + wire `get_cache_key`. **DoD/gates:** §3-B0 DoD (monotonic-on-rollback test, Redis-down-not-stale test, tenant isolation) + §11.

### 12.4 Brief — Tier-2 `profile_for` *(branch `feature/template-profile-tier2-2026-06` off integration)* — READY
**Build:** `backend/template_profile.py` `profile_for(template)` per §2; migrate `investigation._resolve_metric_table` to it (drop the `fact_project_finance` default at :117); expose metric/dimension maps for dashboard + decomposition.
**Acceptance:** all 4 templates resolve metric→table + dimensions correctly; **unknown/unsupported template RAISES (fail-loud) — NEVER heavy fallback**; `profile_for()` is **read-only (must not mutate/write schema/metrics)**; non-heavy synthetic tenant shows **zero heavy-table leakage** (`detect_heavy_leak`); demo 9/9 + 4 template-evals unchanged (update the heavy fixture only if legitimately changed, with a note).
**Owner-approval-first:** none expected (no schema/migration); if it needs to touch `planner_sql_nonheavy.py`/`semantic.py` beyond reads, surface first. **Gates:** §11 (no FE).

---

## 13. Estimate
Internal target **3–4 sprints** for the Mechanical vertical slice (uninterrupted). **External commitment: 4–6 sprint capacity envelope.** B0 ~0.5–1 (incl. preflight) · Tier-2 ~0.5 · B1 ~0.5 · B2 ~1 · B3 ~0.5 · A ~1 · C ~0.5 · D ~1 · integration ~0.5.

## 14. Residual founder decisions (confirm during build, not now)
Mechanical **business keys** per table (CTO proposes from `schema.sql`; owner confirms vs partner keys) · the final **6–10 KPI cards** (CTO proposes from `metrics.yml`; owner confirms on real data) · the **fact-`batch_id` migration DDL** (CTO proposes Mechanical-first before B1; owner approves).

---

**Requested:** Founder/PM approve v2.1. On approval, CTO issues **only the Tier-2 brief** to the agent first; on its nghiệm thu, the **B0 preflight** brief; then approve B0 design; then B0 implementation; then B1 — one brief at a time, accepted independently.
