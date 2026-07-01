# Moat Stack #2 + #3 — Implementation Spec (re-grounded)

**Branch:** `feature/moat-stack-2026-06` off **real v7 HEAD `e1b1dc6`** (NOT the stale iCloud `c4075da`).
**Date:** 2026-06-30 · **Owner:** CTO · **Status:** implemented + nghiệm-thu ✅; governed by the
[branch charter](branch-charter-moat-stack-2026-06.md) — **post-pilot moat R&D, NOT merged to v7
before cold-start pilot signal** (promotion is signal-gated per milestone M1/M2/M3).
**Scope this session:** moat **#2 (semantic layer)** + **#3 (briefing/artifact cadence)**.
**Deferred:** #1 peer benchmark; `template_profile.py` harvest (serves #1); PR#2 data-ops.
**Source:** design workflow `moat-stack-2-3-design` (drafts) + inline re-grounding against real v7.

> ⚠️ The design drafts were grounded against a **stale checkout** (iCloud `c4075da`, pre-control-plane).
> This spec supersedes them with the corrections below. Re-anchor any file:line at implementation time.

---

## Re-grounding corrections (stale → real v7)

| # | Stale design said | Real v7 (e1b1dc6) | Action |
|---|---|---|---|
| C1 | bump cache → `sql-v86` | `CACHE_KEY_VERSION = "sql-v87-otd-ratio-unit"` | #2 commit 5 bumps → **`sql-v88-org-memory-formula-unify`** |
| C2 | ADR-019 guard "absent → ship unguarded" | `control_plane_tables.py` + `control_plane_guard.py` **PRESENT** | #3 new tables MUST register in `CONTROL_PLANE_TABLES` + `acquire_public` + `public.`-qualified |
| C3 | investigation.py "SQLite-hardcoded" | **dual-dialect already** (`_connect_postgres:36`, `_connect_tenant_db:25`, `run_and_create_artifact:458`) | #3 pillar (b) line-rewire re-anchored at impl; run_sql closure easier than feared |
| C4 | `semantic_overrides` dead | live caller `routers/orgs.py:1327` (`/semantic` GET); `metric_registry.py:347` is inside the dead `get_effective_metrics` | retire must handle `routers/orgs.py:1327` |
| C5 | sqlite migration `027`, PG init `016`/`015` | sqlite through **033**, PG init through **023** | new sqlite = **034**, new PG init = **024** (024 free) |
| C6 | — | `get_effective_metrics` (metric_registry:282) genuinely **0 callers** | safe to delete (confirms design H2) |

Confirmed unchanged: `org_memory_store` + `artifact_store` already use `acquire_public` + `public.`;
`detect_kpis` (planner_intent:714) is the one correctness-bearing org-memory hook; `load_effective_metric_records`
(metric_registry:229, file-YAML merge at :244) is the H1 anchor; PR#2 harvest modules absent (unmerged).

---

## MOAT #2 — Semantic layer as institutional memory (switching cost)

**SSoT decision:** `org_memory` (Postgres `public` / SQLite) is the single source of truth. Collapse the
three "definition" substrates into it: `metric_definition` term→KPI stays; file-YAML `formula_expression`
(`tenant_overrides/*.yml`, ephemeral FS) migrates IN; dead `get_effective_metrics`/`tenant_semantic_overrides`
retire. No new tables — extend `org_memory` with two columns.

**Data model:** `org_memory` += `formula_expression TEXT NOT NULL DEFAULT ''`,
`value_type TEXT NOT NULL DEFAULT 'kpi_key'` (`'kpi_key'` = `value` is a canonical KPI key →
steers `detect_kpis`; `'definition'` = human definition → skipped in `detect_kpis`).

**Capture surfaces (all `status='proposed'`, admin approves, fail-open, off-thread on hot path):**
import-mapping confirm (highest signal, ship first) · abstain dead-ends · RAG doc extraction (flag-OFF, ship last).

**Asset:** export endpoint + `curated_counts` stat surfaced in #3 briefing (deterministic, digit-gated).

### Commit plan #2
1. **DDL + dual-dialect plumbing** (this commit) — 2 columns; runtime ensure (`_PG_TABLES_SQL` ALTER),
   `_ensure_org_memory_table_sqlite` (via `_add_column_if_missing`), sqlite migration **034**, PG init **024**;
   `create_entry`/`update_entry`/`_row_to_dict` carry the fields. **No behavior change. No cache bump.**
2. Capture: import-mapping (`suggest_aliases_from_import` + hook in `routers/orgs.py`, pass `org_id` explicit).
3. Capture: abstain (`suggest_from_abstain` + hook in `sql_engine.py` abstain site, off-thread/swallowed).
4. Capture: RAG (`suggest_glossary_from_document`, PII-redact, `ENABLE_RAG_GLOSSARY_CAPTURE=False`).
5. **SSoT collapse** — H1 read `formula_expression` from org_memory in `load_effective_metric_records:244`
   (precedence over file-YAML); H3 `value_type!='kpi_key' → skip` in `detect_kpis`; re-point `PATCH /definitions`
   writer; delete dead `get_effective_metrics`. **Cache bump → `sql-v88`.**
6. Migration script `migrate_tenant_overrides_to_org_memory.py` (idempotent, dry-run default).
7. Asset: export endpoint + `curated_counts` + briefing stat + FE review-queue/formula-field/export.
8. Retire `semantic_overrides` (handle `routers/orgs.py:1327` `/semantic` endpoint).

---

## MOAT #3 — Recurring briefing/artifact cadence (workflow lock-in)

**Substrate:** one-shot `artifact_store` + recurring-ephemeral `briefing_engine` → one recurring-artifact spine.
New control-plane tables `artifact_series` + `artifact_series_run` (period-idempotency), **registered in
`CONTROL_PLANE_TABLES`** (C2), `acquire_public` + `public.`-qualified. Enum extend `ARTIFACT_TYPES` +=
`board_pack`/`monthly_close`, `ARTIFACT_STATUSES` += `degraded` (CHECK-rewrite DO-block auto-propagates on
next process boot).

**Reconciliation — why new tables, NOT extend `briefing_*` (decided at commit-1 impl):** the live
`briefing_schedule/run/delivery` subsystem is *email digest delivery* — daily/weekly, idempotency keyed on
`scheduled_at` (a wall-clock slot), tracked by `provider_message_id`, in the **operational** store. A series
differs on three decisive axes: **output** (a durable evidenced artifact vs a fire-and-forget email),
**idempotency key** (`period_key` = business period "2026-06" vs a timestamp), and **store boundary**
(control-plane `acquire_public`, artifact-linked FK vs operational email). Grafting period semantics onto the
live email tables would risk a working pilot feature for no reuse gain; a clean sibling next to `artifacts`
(shared `_ensure`/DO-block plumbing) is the surgical choice. `series_run.status` carries its own inline CHECK
(`pending/saved/failed/degraded`) — new table, no DO-block needed.

**Fail-loud finalize gate:** elevate `detect_anomalies` from annotate→BLOCK. `degraded` (missing_rows /
stale / no as-of) → persist a **held** artifact (`status='degraded'` + reason), **NEVER send**. Clean → `saved`.
Numbers only from `briefing_defaults.METRIC_SPECS` (digit-gate inherited). Lineage = `data_as_of` (min across
sources) + `fna_import_batches.batch_id` (guard table-existence → soft gap, not degrade).

**Investigation harvest (pillar b):** rewire PR#2 `investigation_decomposition` + `investigation_evidence`
onto v7's `investigation.py` — **single-hop, deterministic, re-anchor line numbers at impl (C3: dual-dialect
already present, reuse its `_connect_postgres`/`run_sql`)**; wrap enrichment in try/except → `degraded=True`,
variance baseline intact, no `error`. Preserve existing artifact content keys (tests assert them).

**Pilot-safety:** `ARTIFACT_SERIES_ENABLED=False`; no scheduler committed; `POST /api/artifact-series/{id}/preview`
(dry-run, never persists/sends) is the only pilot surface; auto-send stays gated post-pilot.

### Commit plan #3
1. Series data model — enums, `artifact_series`/`artifact_series_run` tables (+ **`CONTROL_PLANE_TABLES`
   registration**), sqlite migration (next free) + PG init (next free), `find_series_run_for_period`.
   **✅ SHIPPED** — sqlite migration 035, PG init 025, store CRUD (`create_series`/`get_series`/
   `create_series_run`/`finalize_series_run`). Gates: ruff 0, SQLite 9 + regression/guard 20, **PG fresh-vol
   lane 100**, schema clean, demo 9/9. No cache bump.
2. **✅ DONE** Investigation harvest rewire (single-hop, degrade-safe) — re-anchor against real `investigation.py`.
3. **✅ DONE** Recurring board-pack engine `briefing_artifact_engine.py` + fail-loud finalize gate.
4. **✅ DONE** API: `routers/artifacts.py` series CRUD + preview, `internal.py` cron (flag off).
5. **✅ DONE** FE: recurring series UI + degraded badge + preview (`ArtifactsPanel`/`WorkspaceHub`).
6. **✅ DONE** Docs + ADR.

**Cache: NO bump for #3** (artifact/briefing path doesn't route through the query-result cache).

---

## Gates (every commit)
`ruff check backend/ tests/ scripts/` 0 · `pytest tests/backend -q` · **Postgres fresh-volume lane**
(`docker compose down -v` first, `--wait`) · `verify_demo_9q_local.py` 9/9 · heavy-leak guard ·
`check_schema_sync.py --all` (new control-plane tables are NOT template tables → no SCHEMA_DDL drift) ·
FE `npm run test:run` + `npm run build`. Merge to v7 = separate CTO decision (branch does not auto-deploy).
