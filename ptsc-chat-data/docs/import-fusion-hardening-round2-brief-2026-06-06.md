# Brief (Round 2): Import + Fusion hardening — close ALL open findings

> **Type:** Dev execution brief. Round 1 (commits `ba6f4b9`, `e7a9cfd`, `b46d02f`) landed real fixes, but the dev's own local smoke ([docs/audit/import-fusion-hardening-local-smoke-2026-06-06.md](audit/import-fusion-hardening-local-smoke-2026-06-06.md)) correctly concluded **NOT READY TO MERGE**. CTO independently verified (see §0): the green items are genuinely fixed, but 2 round-1 items are incomplete and the smoke surfaced new P0/P1 issues. This brief closes **every** open finding. Every item has a CTO-verified **locus + repro + DoD**. Stay in scope — do not expand.
> **Target branch:** continue on `sprint/import-fusion-hardening-2026-06-05` (round-2 commits on top of `b46d02f`). **Do NOT push to `v7-fast-track`** — CTO merges once all P0s close (AGENTS.md §5b.0). Commit per cluster (§5b.1); never leave uncommitted overnight (iCloud repo, §5b.2).
> **Cascade points:** cache layer (`cache.py`, `sql_engine.py`) · tenant schema (`tenant_provisioner.py`) · import mapper/commit (`excel_schema_import.py`, `data_uploader.py`) · readiness/coverage (`readiness.py`, `routers/orgs.py`) · fusion (`fusion.py`) · web routing (`routers/query.py`). **Mandatory gates:** Postgres lane (`pytest -m postgres`) for anything touching importer/tenant-schema/coverage; **bump `CACHE_KEY_VERSION`** if planner/SQL/cache semantics change; `check_schema_sync.py --all`; `check_mojibake.py`.
> **Constraints:** Do NOT touch Stripe. Generic **ORCA** branding (no PTSC/PVN). No `--no-verify`/amend/force-push. **heavy_industry must not regress** (demo 9q stays 9/9; hybrid_eval heavy green). Co-author `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`.
> **Date:** 2026-06-06 · **Reviewer:** CTO

---

## 0. CTO verification of Round 1 (what's done vs open)

Reproduced independently: backend **1446 passed / 33 skipped**, Postgres lane **60 passed** (incl. the new CASCADE test), schema-sync clean, **heavy demo 9/9**. Dev's reported numbers are honest.

**✅ DONE — verified non-vacuous, keep as-is:** multipart 422 (`_multipart_uploads` getlist file/files/files[]) · revenue grain fan-out (pre-agg CTEs; test asserts `revenue==1000` not 2000) · lead-time fan-out (DISTINCT customer_products) · **Postgres CASCADE data-loss** (DELETE FK-safe; PG test asserts facts survive a dim-only reimport) · merge-aware preview (`existing_reference_values`) · actual-vs-plan→production routing · fusion: stale `mixed_sql_rag_unsupported`/PVN copy removed, SMB vocab (SOP/bảo trì) added, tier-gate option-2 (`hybrid_mode→False` for non-paid, both endpoints). Cache key bumped `sql-v61`.

**⚠️ Two round-1 items only PARTIALLY done** → R2-1, R2-2 below.
**🔴 New issues the smoke surfaced** (note: all are pre-existing or newly-found behaviors, **not regressions** introduced by round 1) → R2-3 … R2-8.
**🟡 UX/product gaps** (round-1 P2 carryover + smoke) → R2-9 … R2-14.

> **Process note for the dev (important):** the round-1 grain test goes through the **real builder** and asserts row counts — that's why it's trustworthy. The round-1 downtime test used a **hand-crafted plan that bypassed the mapper**, so it passed while the real messy path stayed broken. **Round-2 regression tests for import MUST drive the real preview→AI-map→commit pipeline with the actual fixture, not a hand-built plan.**

---

## 1. P0 — must close before CTO merge

### R2-1 (P0) — Messy downtime import still imports 0 rows (README mis-mapping defeats synthetic-id)
**Status:** round-1 built synthetic `downtime_id` + derived `reason_code`, but end-to-end still fails.
**Locus:** sheet→table assignment + committable build in `backend/agents/excel_schema_import.py` (matcher around `_best_table_candidates`/`_canonical_tables_from_plan`, ~`:1248-1410`); synthetic-key helpers `_synthesizable_key_columns`/`_fill_synthetic_import_keys` (`:1295-1410`) are correct but never reached for the real sheet.
**Repro (real pipeline, fixture `13_excel_hardening_messy_downtime_no_id.xlsx`):** preview→AI-map→commit. The `README` sheet is mis-mapped to `fact_downtime` (confidence ~0.7, its long note text → `duration_minutes`); that impoverished mapping shadows the real `Stop Log raw`→`fact_downtime` (mc/incident_date/duration mapped). Commit reports `skipped fact_downtime missing [downtime_id, machine_code, incident_date]` and imports 0 rows while `imported_tables={}` yet notes say a table was imported.
**Root cause:** (a) no note-only-sheet exclusion → README competes for `fact_downtime`; (b) when two sheets map to one fact table, the impoverished one wins/conflicts so `required_inputs ⊄ mapped_targets` → synthetic-id path is skipped.
**Fix:** (1) **Exclude note-only sheets** from committable candidates: detect by sheet name (`readme`, `notes`, `ghi chú`, `huong dan`) AND/OR structure (single long-text column, no tabular header row); honor a user description that marks a sheet as notes. (2) When multiple sheets map to the same target table, prefer the candidate whose mapping satisfies the table's `required_inputs`; never let a sub-`required_inputs` mapping evict a complete one. (3) Then the existing synthetic-id path fires for `Stop Log raw`.
**DoD:** fixture test driving the **real preview/AI-map/commit** (not a hand-built plan): asserts `README` is ignored (in `skipped_tables` with a note-only reason, or absent), `Stop Log raw`→`fact_downtime` commits **3 rows** with non-empty `downtime_id`/`machine_id`/`incident_date`/`duration_minutes`/`reason_code`; a downtime SQL query then returns rows. (Pairs with R2-8: zero-effective-row commit must not return success-looking 200.)

### R2-2 (P1→treat as P0 for pilot) — Fusion ignores retrieved RAG evidence
**Locus:** `backend/fusion.py::fuse_responses` (`:155-206`) + `_FUSION_PROMPT_TEMPLATE` (`:132-152`); summarisers `_summarise_sql`/`_summarise_rag` (`:213-243`).
**Repro:** smoke E3 / FUSION1 — "Kết hợp top khách hàng… điều khoản thanh toán trong báo giá…". RAG **retrieved** the payment terms chunk (`đặt cọc 40%… 60% trong 15 ngày sau nghiệm thu`), but the fused narrative claims the document has no payment terms. Standalone RAG (F8) answers it correctly → **synthesis failure, not retrieval**.
**Fix:** (1) Build a **structured evidence pack** for the fusion prompt: `SQL facts` (table), `RAG facts` (concise bullets extracted from retrieved chunks), and a `must-answer checklist` derived from the question. (2) Add a **guardrail**: if a directly-requested fact is present in the retrieved RAG passages, the fusion answer must not state it is missing (post-generation check; if violated, retry once with the fact pinned, else fall back to listing the evidence). (3) Ensure both legs are represented when `hybrid_mode=true` (don't let RAG-only or SQL-only silently win — see R2-7 degradation note).
**DoD:** exact regression for E3/FUSION1 — the 40/60/15 payment term **appears** in the final answer; test fails before fix, passes after. Add the guardrail unit test (RAG passage contains fact X → fused answer cannot say "no X").

### R2-3 (P0) — Stale cached SQL answers served after import/replace
**Locus:** `backend/sql_engine.py:1805` `cache_meta = {...}` — contains `pipeline_cache_version`, `primary_intent`, `heuristic_profile`, `planner_rationale`, `followup`; **no org id, no dataset version**. Key built in `cache.py::get_cache_key` (`:58-60`).
**Repro:** smoke C / F2 — ask "Top khách hàng theo doanh thu", import/replace dataset, ask again → `cached=true` with **old Samsung rows** even though facts were replaced/emptied. Confidently wrong.
**Severity scope:** the query cache is gated off when `rbac_enabled` (`sql_engine.py:1816`), so multi-tenant prod (rbac on) bypasses it — but the **mechanical pilot runs rbac-off**, so the cache is live and this bug bites the pilot. Fixing it also makes the cache safe to enable for rbac-on later.
**Fix:** inject a **dataset version** into `cache_meta` so any import rotates the key: add `"dataset_version": org.active_import_batch_id` (and `"org_id": org_id`) — both available from the request-scoped `get_org()`. Because `active_import_batch_id` changes on every commit, stale entries become unreachable automatically. (Bump `CACHE_KEY_VERSION` for the one-time global rotation; the per-import rotation is the durable fix.) Also confirm `org_id` belongs in the key (today two rbac-off orgs asking the same question can share an entry — add it).
**DoD:** regression — query A on dataset v1 (assert cached on 2nd call), import/replace to v2, query A again → `cached=false` and result reflects v2 (or "no data" if v2 emptied the table). Add a unit asserting `get_cache_key` differs when `active_import_batch_id` differs.

### R2-4 (P0) — Mechanical import 500s on existing Postgres tenants (schema drift)
**Locus:** `backend/tenant_provisioner.py::apply_postgres_tenant_patches` (the idempotent `ALTER TABLE … ADD COLUMN IF NOT EXISTS` block across `org_%` schemas, `:273-309`) — currently patches only `actual_ship_date`, `defect_reason`. Commit copy path: `data_uploader.py::_copy_table_sqlite_to_postgres`.
**Repro:** smoke A.2 — commit `11_excel_hardening_full_mechanical_*.xlsx` → `psycopg.errors.UndefinedColumn: column "standard_cycle_min" of relation "dim_product" does not exist` → raw **HTTP 500**. Local schema diff vs `templates/mechanical_manufacturing/schema.sql`: `dim_product` missing `standard_cycle_min`; `dim_customer` missing `industry`, `credit_limit`. Tenant tables were provisioned before these template columns were added → drift.
**Fix:** (1) **Extend `apply_postgres_tenant_patches`** with every currently-missing mechanical column (`dim_product.standard_cycle_min DOUBLE PRECISION`, `dim_customer.industry TEXT`, `dim_customer.credit_limit DOUBLE PRECISION`, plus a full audit of `mechanical_manufacturing/schema.sql` vs a freshly-drifted tenant — and the other 3 templates). Idempotent `ADD COLUMN IF NOT EXISTS`; it already runs inside `provision_tenant`, which the import path calls. (2) **Durable root-cause fix:** generate the patch set by diffing `templates/<industry>/schema.sql` against `information_schema.columns` at provision time so the patch block can never drift again (preferred over hand-listing). (3) Wrap the commit copy in structured error handling: an undefined-column/schema mismatch must return a **structured 4xx** with an actionable message, never a raw 500.
**DoD:** Postgres-lane test — create a tenant with an **older** mechanical schema (drop `standard_cycle_min`), import a current mechanical workbook, assert commit **succeeds** after convergence and the column is populated. Separate test: a residual unknown-column mismatch returns 4xx (not 500). Re-run smoke A with `11_…xlsx` → commit 200. (Add the convergence audit to `scripts/check_schema_sync.py` coverage if feasible.)

---

## 2. P1 — close in the pilot window

### R2-5 (P1) — Data-coverage locks all starter questions on a valid normalized import
**Locus:** `backend/readiness.py::get_column_coverage_map` (`:147-205`) — checks `col.required` columns from `build_import_table_specs(template)`, which use **source/import** names (`machine_code`, `sku`, `customer_code`). Consumed by `routers/orgs.py::current_org_data_coverage` (`:933-1034`, `_table_effectively_populated` / `null_required_columns`).
**Repro:** smoke F5 — after a valid full import, `readiness.is_ready=true` but `/data-coverage` reports `fact_production_run null_required_columns: machine_code, sku`, `fact_sales_order: sku, customer_code` → 10/10 starter questions locked. Those source columns don't exist on the normalized Postgres facts (which use `machine_id`/`product_id`/`customer_id`), so the `WHERE machine_code IS NOT NULL` probe raises → coverage False.
**Fix:** coverage must evaluate the **runtime** schema. Map each required source column to its runtime FK column (the same source→runtime mapping the importer uses: `machine_code→machine_id`, `sku→product_id`, `customer_code→customer_id`), or probe the actual runtime columns. Starter-question unlock must match what the planner can actually answer.
**DoD:** test — seed a normalized mechanical workspace (runtime FK columns populated, source columns absent), assert `get_column_coverage_map` marks the fact tables covered and starter questions unlock. Postgres lane + SQLite.

### R2-6 (P1) — `web_search_mode=off` is not authoritative — **DECISION needed (§3)**
**Locus:** `backend/routers/query.py::_apply_web_search_intent_override` (`:153-188`). Lines `:171-179` deliberately promote to web (`mode→'auto'`) on a web-keyword hit **even when `mode='off'`** — an intentional prior design (the comment + task #30 "keyword override"). Applies to both endpoints.
**Repro:** smoke F10 — "tin tức mới nhất…" with `web_search_mode=off` → routed to `web_company_fusion`, first web event ~14s. The user/admin "web off" toggle is overridden.
**Decision (§3):** this **reverses a prior CTO-approved behavior**, so confirm before coding. CTO recommendation: **`off` = hard off** (respect the toggle; keyword-auto only when `mode != 'off'`) — privacy/cost/trust outweigh keyword convenience, and prod ships web flag-off anyway.
**Fix (pending decision = hard-off):** when `mode == 'off'`, do not promote on keyword and do not upgrade an already-`web_company_fusion` intent to a running web leg; keyword-auto fires only when `mode in {'auto', on}`.
**DoD:** test on **both** endpoints — `off` + web-keyword → **no** `web_sources`, not `web_company_fusion`; `auto` + same question → may emit `web_sources`. (Keep the shared-override helper so the two endpoints can't drift — task #30 lesson.)

### R2-7 (P1) — Fusion final latency > 5s target + hybrid sometimes degrades to one leg
**Locus:** `fusion.py::fuse_responses` (LLM call uses `settings.SAVING_MODEL`, `max_tokens=900`, `:192-199`); `_query_pipeline.py::_handle_hybrid_query` degrade branches (`:1060-1146`).
**Repro:** smoke E3 ~6.93s, E4 ~8.48s, FUSION3 ~6.99s vs target <5s; `fusion_synthesis` is the cost (~6.6–7.9s). FUSION2/FUSION4: `hybrid_mode=true` but answer degraded to RAG-only (SQL/margin missing) or routed RAG-only.
**Fix:** (1) reduce fusion output budget and/or add deterministic fusion templates for common mechanical hybrid questions so the final lands <5s without losing the required facts (pairs with R2-2's evidence pack — a tighter, structured prompt is both faster and more faithful). (2) When `hybrid_mode=true`, ensure both legs are attempted and surfaced; if one leg legitimately returns nothing, say so explicitly rather than silently dropping it. Keep table/source streaming as-is (already meets targets).
**DoD:** E3/E4 final < 5s in the smoke harness (or documented model/token budget that achieves it); regression that a `hybrid_mode=true` question exposes both legs or an explicit reason one is empty.

### R2-8 (P1) — Import commit response must reflect reality (no success-looking zero-row commits)
**Locus:** commit response assembly in `routers/orgs.py::current_org_data_import` (`:794+`) + `excel_schema_import.py::commit_with_mapping` notes.
**Repro:** smoke D / F3 — commit returns HTTP 200 with `imported_tables={}`, `dropped_total=3/4`, yet `notes: "Import một phần: N bảng được nhập"`. Internally contradictory; UI implies success.
**Fix:** `imported_tables` must reflect actually-inserted tables/rows. If all committable fact rows are dropped (FK/required), return a **structured 422** (or a clear partial/no-effective-data status), not a success-looking 200. Notes must not claim imported tables when none landed.
**DoD:** test — a commit where every fact row is dropped → 422 (or explicit `effective_rows=0` status); `imported_tables` is empty **and** notes do not claim imports. Pairs with R2-1.

---

## 3. Product decisions needed (before R2-6 / R2-13)

1. **Web `off` toggle (R2-6):** make `off` hard-off (CTO recommended) vs keep keyword-override. This reverses task #30's deliberate design — confirm.
2. **RAG file types (R2-13):** support `.pptx`/`.xlsx` via MarkItDown now, or keep them unsupported and fix the UI copy? MarkItDown can convert them; question is pilot scope.

---

## 4. P2 — UX / product polish (close opportunistically; do not change numeric behavior)

> Keep truthful no-data behavior. These improve *messaging/UX*, never make the app guess numbers.

- **R2-9 — Collapsible import warnings** (smoke A.1; round-1 P2 carryover): preview warning/blocker lists must be compact-by-default with expand/collapse. Locus: `SetupWizard.tsx` preview step. DoD: long warning list renders collapsed summary by table/reason, expands on click, caps initial rows.
- **R2-10 — Mechanical KPI cards** (smoke Phase B / F7): headline KPI cards are frontend currency-only heuristics (`ResultPanel.tsx`). Founder expectation: first-class operational KPI cards (volume/output, OEE, production yield, downtime, inventory/WIP, inventory turnover, AR aging, gross margin). Fix: backend-authored display metadata (`kpi_cards` with unit/format) rather than FE currency heuristics. DoD: a mechanical operational query (e.g. downtime, OEE, WIP) renders appropriate KPI cards; finance queries unchanged.
- **R2-11 — Partial-import readiness state** (smoke C): `setup_step=done` + `has_data=false` is contradictory. Add a `partial_data` / "usable with limited questions" state; CTA should not say "Trải nghiệm ngay" when coverage is 0/10 (use "Xem dữ liệu đã nạp" / "Bổ sung dữ liệu"). After commit, FE must refetch org/readiness/data-coverage and not show a stale result panel as current evidence.
- **R2-12 — RAG/import source cards** (round-1 P2-3 carryover): show original filename + `AI mapping`/`canonicalized` tag; group table+text chunks from the same file under one source card; workspace data card shows original filename(s) not `canonical_commit`.
- **R2-13 — RAG `.pptx`/`.xlsx`** (smoke F6, §3 decision): if in scope, extend the upload allowlist + MarkItDown conversion + tests; if not, fix the UI copy so users don't expect them.
- **R2-14 — Planner `query_mode` consistency** (smoke Phase B Q4): "Top khách hàng theo doanh thu" returned `query_mode=generic` (hid KPI cards) instead of `ranking`. Fix: deterministic top-N revenue questions classify as `ranking`. DoD: regression asserting that question → `query_mode=ranking`.

---

## 5. Gates + sequencing

```bash
cd ptsc-chat-data
.venv/bin/python -m pytest tests/backend -q                         # 1446+ baseline + new tests
docker compose up -d postgres && DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai \
  .venv/bin/python -m pytest tests/backend -m postgres -q           # R2-1, R2-3, R2-4, R2-5 (importer/tenant/coverage)
.venv/bin/python scripts/verify_demo_9q_local.py                    # heavy 9/9; then git restore '*.json'
.venv/bin/python tests/eval/hybrid_eval.py --connector sqlite       # R2-2, R2-7 (4 templates)
.venv/bin/python scripts/eval_sql_accuracy.py --strict
.venv/bin/python scripts/check_schema_sync.py --all                 # R2-4
.venv/bin/python -m ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402
.venv/bin/python scripts/check_mojibake.py
cd frontend && npm run test:run && npm run build                    # R2-9..R2-12, R2-14 FE
```
**Bump `CACHE_KEY_VERSION`** (R2-3, and any planner/SQL change). **Update ADR-009** if web-off semantics change (R2-6).
**Priority order:** R2-3 (stale answers — confidently wrong) → R2-4 (existing-tenant 500) → R2-1 (downtime e2e) → R2-2 (fusion evidence) → R2-5 → R2-8 → R2-6/R2-7 → P2. R2-3 + R2-4 + R2-1 + R2-2 are the merge-blockers; the rest strongly preferred in the same round.
**Branch:** keep `sprint/import-fusion-hardening-2026-06-05`; CTO re-runs full gates and merges to v7 once all P0s close. **Dev does not merge v7.** Sprint report must include commit SHAs (§5b.3) + honest before/after test counts (§5b.5).

---

## 6. One-paragraph summary for the dev

Round 1 was solid and your honest smoke caught the gaps — good work. Round 2 closes them: the four merge-blockers are **stale cache after import** (add `active_import_batch_id`+`org_id` to `cache_meta`), **existing-tenant import 500** (extend `apply_postgres_tenant_patches` from the template schema + structured 4xx), **messy downtime still 0 rows** (exclude README/note sheets so the real sheet wins and synthetic-id fires — and test through the *real* mapper, not a hand-built plan), and **fusion ignoring retrieved RAG facts** (structured evidence pack + "can't claim missing if retrieved" guardrail). Then data-coverage on runtime columns, honest commit responses, fusion latency, the web-off decision, and the UX polish. Don't expand scope; drive import regressions through the real preview→commit pipeline; keep heavy green.
