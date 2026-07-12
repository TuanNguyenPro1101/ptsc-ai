# Dev Brief — QA prod findings (2026-07-11) after CTO adjudication

**From:** CTO · **Build under test:** v95 (`sql-v95-chat-trust-guards`), current v7 code (verified, NOT stale)
**Source:** `QA_results_template.md` + `CTO_report_2026-07-11.md` (48 cases, 8 FAIL / 5 PARTIAL)
**Status of each finding was verified by the CTO against current code + real data — do NOT re-triage from scratch.**

---

## 0. Read this first — what is NOT a bug (do not touch)

The CTO recomputed these on the real Excel (`10_excel_chuan_full_...xlsx`). **The ANSWER_KEY was wrong, ORCA is right.** These were mis-classified P0 by QA. `test_data/ANSWER_KEY.md` has already been corrected.

- **C2 — OEE "reversed ranking": NOT A BUG.** ORCA's chat+dashboard show Assembly Cell 01 = 33.4% (lowest), Makino V33 = 64.2%. The builder formula `A × P × Q` (with **Performance = actual_qty ÷ (capacity_per_hour × run_time/60), capped 1.0**) reproduces those numbers EXACTLY. Assembly Cell is lowest because its output is far below rated capacity (P=34.8%) despite A=97%, Q=99%. The old "≈90.9%" proxy ignored the Performance term. **chat == dashboard ⇒ this was never a routing bug either.** Leave it.
- **C8 — WIP 43tr vs 235tr: NOT A BUG.** 5 snapshot dates; WIP is a point-in-time stock. ORCA reads the latest snapshot (43.1tr) — correct. The 235tr "answer" summed all 5 snapshots (quintuple-count). Leave it.

**Lesson for the batch:** when chat and dashboard AGREE on a number, it is not a routing bug — it is either correct or a shared-formula/data question. Only chat≠dashboard divergences below are real routing bugs.

---

## 1. Confirmed bugs to fix (root cause verified by CTO)

Common thread for D3/C4/C5/C9/D6: **the deterministic builders (which the dashboard uses) are correct; chat's runtime routing sometimes bypasses them.** The fix philosophy is *route chat through the same deterministic builder the dashboard already uses*, plus close the specific intent gaps below.

### F1 — D3 (P0): "Doanh thu tháng này" returns a product ranking identical to "Top 5 SKU"
**QA hypothesis was a cache/session collision. It is NOT.** Reproduced deterministically:
```
heuristic_plan("Doanh thu tháng này")     → kpis=['sales_revenue'], dims=[]  →  SQL groups by p.product_name (product breakdown)
heuristic_plan("Top 5 SKU theo doanh thu")→ kpis=['sales_revenue'], dims=['product_name'] → SAME product-breakdown SQL
```
Two real defects:
1. **Dimensionless revenue mis-routes to a product breakdown.** "Doanh thu tháng này" (a single total, or by-channel like C1) should NOT default to a per-SKU ranking. Because it produces the same SQL as the prior "Top 5 SKU", the two answers are byte-identical → *looks* like a stale cache, but it is deterministic mis-routing. Fix the mechanical `sales_revenue` builder so `dims=[]` → a single total (or by-channel), not a product ranking.
2. **"tháng này" (current period) is not detected/applied.** No date filter → runs over all data; no empty-period amber fallback (data is anchored to May 2026, so a real "this month" is empty and should show the amber "latest period" notice per D3's spec).

**Verify:** repro via the **streaming endpoint** (`/api/query/stream`), not just `heuristic_plan`, to confirm the runtime pipeline. Regression test: dimensionless mechanical revenue → total/by-channel SQL, never `GROUP BY product_name`.

### F2 — C9 (P0): "Khách hàng nào nợ nhiều nhất" returns sales revenue, not AR
Reproduced: `heuristic_plan("Khách hàng nào nợ nhiều nhất")` → **kpis=['revenue'], dims=['customer_name']** → sums `so.revenue` (sales), not AR outstanding.
- **Intent gap:** the AR regex (`planner_intent.py:209`) requires `công\s*nợ`; bare **"nợ nhiều nhất"** ("who owes most") is not matched → falls through to default `revenue`.
- **Metric gap:** even when AR intent fires ("công nợ phải thu"), it maps to `ar_days_outstanding` (**days**), but the "who owes the most" framing means **amount**. QA confirmed: rephrasing to "Tổng số tiền phải thu" returned correct amounts (Samsung 172.5tr…).
**Fix:** (a) broaden AR intent to catch `nợ`, `nợ nhiều nhất`, `còn nợ`, `dư nợ`; (b) route the "nợ nhiều nhất / owes most" framing to **AR outstanding amount**, not days. Regression tests for both.

### F3 — C5 (P0): OTD in chat = 0.50%, dashboard/truth ≈ 44%
The deterministic builder `_mechanical_otd` (`planner_sql_nonheavy.py:1049`) is **correct** — it returns 0–100 points and the dashboard shows 43.48% (truth = 16/36 = 44.4%). Chat's 0.50% means chat did **not** reach that builder (LLM re-plan / period / phrasing).
**Fix:** ensure OTD phrasings route to `_mechanical_otd`; add a guard that OTD is always 0–100 points (a sub-1 ratio for a %-metric is a red flag → fail-loud, don't render). Repro via streaming endpoint with QA's phrasing.

### F4 — C4 (P1): "Giờ dừng máy theo nguyên nhân" returns a single total, not grouped
Deterministic builder groups by `reason_code` correctly (dashboard Pareto is right). Chat returned one scalar (74.27h) — same class as C5 (chat bypassed the builder).
**Fix:** route downtime-by-reason chat questions to `downtime_hours_by_reason` (groups by reason). Same root as F3; likely one routing fix covers both.

### F5 — D6 (P0, reputational): follow-up "máy nào tệ nhất?" leaks internal error + raw SQL table names to chat
After an OEE question, the follow-up routed to heavy profile `generic:ranking:summary:asset_downtime_hours`, which requires heavy-only tables `dim_asset`/`fact_asset_utilization` (absent in mechanical) → the raw planner error AND the two table names were shown to the user (table names as suggestion chips).
- **Root (heavy-first instance H):** `asset_downtime_hours` is a heavy metric still wired into intent (`planner_intent.py:161`); `LEGACY_KPI_TEMPLATE_MAP` remaps it to `downtime_hours_by_reason` (`:253`) but the generic-ranking follow-up path bypasses that remap.
**Fix (three parts):**
1. Template-gate `asset_downtime_hours` so a mechanical follow-up remaps to `downtime_hours_by_reason` on the generic-ranking path too.
2. **Never leak planner internals / SQL table names to chat.** A profile-resolution failure must degrade to an honest abstain ("Chưa đủ dữ liệu để xếp hạng theo tiêu chí này…"), never a raw error or table names as chips. This is a general UX guard, not just this profile.
3. **Extend the heavy-leak detector to profile-resolution failures** — our current `detect_heavy_leak` only inspects *executed* SQL, so this leak slipped past the fail-loud net (planner failed before execution). Add a Sentry signal when a non-heavy tenant resolves a heavy-only profile/table at plan time.

### F6 — B9/C9 (P0, silent data loss): manual column map `days_past_due → days_outstanding` dropped at commit
UI shows "Đã xác nhận" but after commit all 21 AR rows have `days_outstanding = 0`. Root: the ingest reads `int(_number(row, "days_outstanding", 0.0))` (`data_uploader.py:1616`); the user's manual synonym mapping is **not applied to the `fact_ar_aging` rows**, so the key is missing and it silently 0-fills.
**Fix (two parts):**
1. Apply the manual column mapping to `fact_ar_aging` rows before ingest (trace where `column_mapping` rewrites row keys and why this fact/column is missed).
2. **Fail-loud:** if a user explicitly mapped a required column and it resolves to all-defaults (0 for every row), the commit must surface a warning/quarantine, not report "Import thành công". This is a direct "no silent data loss" violation (CLAUDE.md).

### F7 — minor polish (P2/P3), batch together
- **J1:** column header "production yield" untranslated (C6); "mã mã SKU" duplicated word (D2).
- **J5:** persona change keeps numbers correct (good) but insight tone doesn't visibly change; first dropdown click doesn't apply (needs 2nd click).
- **D1/D5:** right panel stuck on "Đang phân tích dữ liệu…" though status = completed (P3 UI).

---

## 2. Scope, cadence, gates (MANDATORY)

- **Target branch:** a NEW `sprint/qa-2026-07` (or `fix/*`) off current v7 HEAD — **NOT v7 directly.** CTO decides the merge.
- **One shipment = one PR = one CI = one deploy.** Bundle all fixes + tests + docs (this brief, the corrected ANSWER_KEY note, CHANGELOG entry, CLAUDE.md cache pointer) into ONE PR. Do not split.
- **Cache bump REQUIRED** — F1–F5 change planner/SQL routing semantics. Bump `CACHE_KEY_VERSION` in `backend/cache.py` (v95 → v96, name it for this batch).
- **Gates (run all, independently):**
  - `ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402` → 0
  - `pytest tests/backend -q` (OPENAI_API_KEY=test-key, `.env` aside) → baseline + new tests green
  - **Postgres lane (MANDATORY — F1/F3/F4 touch prod-executed SQL):** `docker compose down -v && docker compose up -d postgres --wait && DATABASE_URL=…:5432/ptsc_ai pytest tests/backend -m postgres -q`
  - `python scripts/verify_demo_9q_local.py` → 9/9 (then `git restore '*.json'`)
  - `python scripts/check_schema_sync.py --all` → clean
  - `cd frontend && npm run test:run && npm run build`
- **Number-integrity contract:** add regression tests for every numeric fix (F1 dimensionless-revenue-is-total, F2 AR-owes→amount, F3 OTD-0-to-100, F4 grouped-by-reason, F5 no-heavy-leak-followup + no-internals-in-chat, F6 mapped-column-applied-or-fail-loud). Per AGENTS.md §2.4, any new number-emitting surface must be covered.

## 3. Verification standard (definition of done)
Each fix must be reproduced **via the real runtime pipeline** (streaming endpoint / import wizard), not only via a unit helper — several of these bugs live specifically where the runtime diverges from the deterministic builder. A green string-assertion test is not sufficient for F1/F3/F4 (prod-executed SQL) — they need a PG-execution test.

## 4. Priority order
1. F6 (silent data loss — trust-critical) 2. F5 (leak internals — reputational) 3. F1 (D3 mis-route — user can't self-detect) 4. F2 (AR) 5. F3+F4 (OTD + downtime routing, likely one fix) 6. F7 (polish).
