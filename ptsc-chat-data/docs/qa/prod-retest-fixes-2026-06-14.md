# CTO Fix Report — Prod QA Re-test FAILs (2026-06-14)

**Branch:** `sprint/qa-retest-fixes-2026-06-14` (off v7 `82aec93`) → CTO merge to `v7-fast-track`.
**Cache:** `sql-v78-…` → **`sql-v79-drill-where-sku-margin`**.
**Source QA:** [docs/qa/prod-retest-results-2026-06-13.md](prod-retest-results-2026-06-13.md) — 4 FAILs (1×P0, 2×P1, 1×P2).

Every root cause was found by **reproducing the real planner/SQL path locally** (not trusting the symptom), fixed at the root, and guarded with a **real-execution** regression test (no monkeypatching the function under test).

---

## P0 — #8 Fusion margin went RAG-only (`sql_executed: null`)

**Symptom:** `Kết hợp SKU… biên lợi nhuận?` returned MOQ/lead-time from the quotation doc but said *"chưa thể tính biên lợi nhuận"* — no SQL fired.

**Root cause (two parts):**
1. There was **no by-SKU/product gross-margin builder** — `_mechanical_customer_margin` only handles `customer_name`, returns `None` for a product dimension.
2. The planner detects `production_lead_time_days` **and** `gross_margin_by_sku`, and the **lead-time builder won the dispatch** → SQL emitted lead-time columns, never a margin column. On the imported tenant the lead-time SQL also tends to error (missing `run_time_minutes`/`setup_minutes`), so the SQL pipeline returned nothing → `run_hybrid_pipelines` left `sql_answer=None` → `_handle_hybrid_query` degraded to **RAG-only**.

**Fix:** new `_mechanical_sku_margin` builder (gross margin from `fact_sales_order JOIN dim_product`, source-of-truth `metrics.yml: gross_margin_by_sku`), routed **before** the lead-time builder when a margin KPI is requested on a product/sku dimension. The SQL side now returns `gross_profit` + `gross_margin_pct` reliably → fusion fuses both → **margin comes from SQL (authoritative)**, MOQ/lead-time stay from the quotation doc.
Files: `backend/planner_sql_nonheavy.py`.

---

## P1 — #6/#7 Drill modal showed heavy-industry columns on a mechanical tenant

**Symptom:** drilling a customer bar on mechanical showed `số lượng dự án` / `số lượng hợp đồng` / `giá trị dự án` (heavy EPC fields; `giá trị dự án`=0).

**Root cause:** the B8 customer-drill builder hardcodes `WHERE so.status NOT IN (…)`, then `apply_where_clause` **appended a second `WHERE`** for the drill focus filter → invalid SQL (two WHERE clauses) → validation/execution failed → the pipeline fell back to the LLM/heavy path → on the over-provisioned prod tenant it regenerated the **heavy customer-detail SQL**. This is a **whole class** of latent bugs: ~8 non-heavy builders hardcode a base `WHERE` then call `apply_where_clause`; any of them, used as a drill/follow-up target, produced the same double-`WHERE`.

**Fix (single point):** `apply_where_clause` is now **WHERE/AND-aware** — `_has_top_level_where` scans at parenthesis-depth 0 (skipping sub-query/CTE WHEREs and string literals); when a top-level WHERE exists it appends with `AND`, else `WHERE`. Provably safe (AND-combining is always correct when a WHERE exists; no caller wants a double-WHERE).
Files: `backend/planner_sql.py`.

---

## P1 — #1 Short-form `Sản lượng theo ngày` false-abstained

**Finding: NOT reproducible as a code bug.** Local repro through the **real** `build_query_plan` produces a **byte-identical** plan to the passing explicit form (#2): `mode=trend, strategy=deterministic, kpis=[production_yield], grain=day`, valid day-grain SQL; the M3 coverage guard keys off `planner.dimensions`/`planner.kpis` (identical), not the question text. The existing test `test_san_luong_theo_ngay_is_day_grain_production_volume` already locks this exact short form and passes.

**Conclusion:** the prod abstain was almost certainly a **stale-cache or session-context carryover** artifact, not a routing bug. No code change. The cache bump (v79) clears any stale entry. **QA: re-test on a fresh session** — flag if it recurs with the captured `/api/query` response.

---

## P2 — #11 FE doubled the `(hiệu suất thiết bị)` label suffix

**Symptom:** chart title/description rendered `OEE (hiệu suất thiết bị) (hiệu suất thiết bị)`. The API string was correct (single suffix).

**Root cause:** `sanitizeDisplayText` replaces each raw column key with its label, but the backend description **already** carries the label `OEE (hiệu suất thiết bị)`, whose `OEE` prefix matches key `oee` → re-expanded → doubled. The function was **not idempotent**.

**Fix:** when a label begins with its key, add a negative lookahead for the label's suffix so an already-expanded occurrence is skipped; raw field-name tokens still expand.
Files: `frontend/src/components/ResultPanel.tsx`.

---

## Verification (all green on the sprint branch)

| Gate | Result |
|---|---|
| ruff `E,F,W` (CI invocation) | **0** |
| mojibake guard | clean |
| backend `pytest tests/backend -q` | **1619 passed**, 33 skipped, 0 failed (+4 new) |
| Postgres lane `-m postgres` | **66 + 2 new passed**, 0 failed |
| demo 9q (heavy regression for the `apply_where_clause` change) | **9/9** |
| schema sync (4 templates) | clean (39 tables) |
| frontend build + `npm run test:run` | build OK, **177 passed** (+1 new) |

**New regression tests (real execution, no stubbing the function under test):**
- `test_apply_where_clause_uses_and_when_base_already_has_where` — WHERE/AND combine + sub-query case.
- `test_customer_drill_executes_single_where_and_returns_mechanical_columns` — B8 drill runs, returns mechanical columns only, no heavy contamination.
- `test_sku_margin_fusion_question_routes_to_margin_builder_and_computes_margin` — G3 question → margin SQL, executes, 40% margin.
- `test_lead_time_question_still_routes_to_lead_time_not_margin` — dispatch-reorder regression guard.
- `test_mechanical_sku_margin_runs_on_postgres` / `test_mechanical_customer_drill_runs_on_postgres` — PG lane (ROUND-cast + single-WHERE on real Postgres).
- `phase2-ui` — `does not double the label suffix when the description already carries it`.

## QA re-test targets after deploy
- **#8 (P0):** re-run the exact G3 question — expect a computed **biên lợi nhuận (%)** per SKU from SQL **plus** MOQ/lead-time from the quotation doc with citations. Capture `/api/query` (must show SQL fired + a margin column).
- **#6/#7 (P1):** `Top 5 khách hàng theo doanh thu` → click a customer bar — drill table must show **customer/channel/revenue/order** columns, never `dự án`/`hợp đồng` fields.
- **#1 (P1):** `Sản lượng theo ngày` on a fresh session — expect the day-grain production line chart (should now be clean post cache-bump).
- **#11 (P2):** any OEE chart — `OEE (hiệu suất thiết bị)` exactly once in title/legend/description.
