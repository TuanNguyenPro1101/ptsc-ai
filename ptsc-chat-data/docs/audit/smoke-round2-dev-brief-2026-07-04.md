# Dev Brief — Smoke Round 2 fixes (mechanical pilot hardening)

**Date:** 2026-07-04
**Source:** Broadened authenticated smoke on prod (tenant **The GenG**, `mechanical_manufacturing`, admin),
`/api/query/stream`, 16 single-shot KPI questions + 3 multi-turn chains. Harness:
`scratchpad/kpi_smoke.py` (value-bounds + table↔insight-consistency assertions).
**Why these are invisible to CI/evals:** the gates check SQL validity + unit-family, not
*semantic value-bounds* (OEE ≤ 100%), *table↔insight metric consistency*, or *multi-turn context*.

---

## 0. Ground rules (read first)

- **Target branch:** create `fix/smoke-round2-2026-07` off **current `v7-fast-track` HEAD**.
  **Do NOT push to `v7-fast-track`** — it auto-deploys to prod. CTO re-runs full gates on your
  branch and decides the merge. (AGENTS.md §5b.0.)
- **Bump `CACHE_KEY_VERSION`** in `backend/cache.py` (SQL/insight semantics change). Suggest
  `sql-v90-smoke-round2`.
- **Do NOT touch** Stripe files (`billing_webhooks.py`, `stripe_state_machine.py`, `billing.py`
  Stripe sections). **Do NOT reseed** `ptsc_demo.db`.
- **Do NOT let "keep demo 9q green" veto a pilot fix.** The heavy 9q demo is a fixture — if a
  correct mechanical fix changes a heavy fixture value, update the fixture, don't weaken the fix.
- **Prefer template-awareness** (`TEMPLATE_KPI_KEYWORDS` / `profile_for(template)`) over heavy globals.
- **Gates before handing back (all must pass):**
  - `ruff check backend --select E,F,W` → 0
  - `pytest tests/backend -q` (baseline ~1755 pass)
  - **Postgres lane, FRESH volume** (this batch touches prod-executed SQL — mandatory):
    `docker compose down -v && docker compose up -d --wait postgres && \
     DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai pytest tests/backend -m postgres -q`
    (Run with `.env` moved aside; a stale cached PG volume hides bugs — see MEMORY
    `project_pg_lane_local_match_ci`.)
  - `python scripts/verify_demo_9q_local.py` → 9/9
  - `python scripts/check_schema_sync.py --all` → clean
  - `cd frontend && npm run test:run && npm run build` (only if you touch FE — #8 may)
- **Every fix needs a regression test** that fails before, passes after. Value-bounds/consistency
  assertions where possible (not just "SQL contains X").

---

## Findings (9). Severity: 🔴 P0 = crash / flagship-KPI wrong · 🟠 P1 = wrong answer · 🟡 P2 = polish/data.

### 🔴 #1 — `strftime` leaks to Postgres → hard crash (sales-by-channel)
- **Repro:** *"Doanh thu tháng này theo kênh bán hàng — kênh nào tăng trưởng mạnh nhất so với tháng trước?"*
- **Observed:** stream `error`, HTTP 400: `function strftime(unknown, date) does not exist`,
  `LINE 15: SUM(CASE WHEN period = strftime(...))`. No `done` event → the panel shows an error.
- **Root cause:** the month-over-month comparison isn't covered by a deterministic builder
  (the channel builder `planner_sql_nonheavy.py:731` is a flat aggregate, no time axis) → falls to
  the **LLM path**, which emits `strftime('%…', <expr>)` where the 2nd arg is **not a bare column**
  (here a `CASE`/nested expr). The dialect adapter `PostgreSQLConnector._adapt_sql`
  (`backend/data_connector.py:145-172`) only converts `strftime` whose 2nd arg matches
  `[a-zA-Z_][a-zA-Z0-9_.]*` (a bare column) and 5 hard-coded formats → this shape leaks.
- **This is a recurrence** (a prior `strftime` day-grain leak was patched narrowly). Fix the **class**.
- **Fix direction:** generalize the `strftime`→`to_char` conversion in `_adapt_sql` to accept a
  **balanced-paren 2nd argument** (mirror the existing `julianday` handler at
  `data_connector.py:279`: `r"...\(\s*(?P<expr>(?:[^()]|\([^()]*\))+?)\s*\)"`), and map a broader
  format-token set (at minimum add the tokens the planner/LLM actually emit — `%Y%m`, `%m-%Y`, etc.;
  keep longest-format-first ordering). Unknown tokens: fail loud in tests, don't silently pass through.
- **Tests:** unit tests over synthetic `strftime` shapes the current regex misses — nested-expr 2nd
  arg, `SUM(CASE WHEN period = strftime('%Y-%m', x) …)`, plus the existing bare-column cases still
  convert. **Add a `-m postgres` test** that executes an adapted month-over-month CASE query end-to-end.

### 🔴 #2 — OEE > 100% on "OEE theo máy" over a multi-month window (deterministic path, LLM-regen)
- **Repro:** *"OEE trung bình 6 tháng gần đây theo máy"* (also *"OEE theo máy 6 tháng gần đây"*).
- **Observed:** columns `[period, machine_name, oee]`, `oee` raw ≈ **4.23, 3.82, 3.06 …** (must be
  0–1) → rendered **"4,23%"** (ratio family, `already_scaled` because >1.5). Insight: *"2026-05 dẫn
  đầu về OEE với 4,52%"*. Flagship KPI shown as nonsense on a very common phrasing.
- **Root cause (confirmed by local repro + code):** NOT the deterministic OEE-by-machine builder
  (`planner_sql_nonheavy.py:317-340`) — that one is **correctly clamped** and returns
  `[machine_name, oee]` with no period, oee≈0.84. The failure is the **time_grain → LLM-regeneration**
  path: the window phrase "6 tháng gần đây" is mis-read as a **grouping grain** (`plan.time_grain=month`,
  set in `planner.py`), so the deterministic result (no `period` column) **fails**
  `_validate_sql_result_against_plan` (`sql_engine.py:1356-1361`: *"Thiếu cột thời gian (period/date)
  theo time_grain"*) → the pipeline **regenerates via the LLM**, which re-buckets to `period×machine`
  **without the performance clamp** → `performance = actual_qty / capacity` can exceed 1 → OEE > 1.
  (The mechanism is documented verbatim at `planner.py:839-841`.)
- **Fix direction (pick one; state which):**
  - **(a) Preferred — treat "N tháng/ngày gần đây" + an entity grain ("theo máy") as a window FILTER,
    not a grain.** Extend the filter-vs-grain logic (`planner.py:829-847`, same place "trong tháng 5"
    is handled) so time_grain becomes `none` when the grouping dimension is a non-time entity → the
    **clamped deterministic builder 317 serves it**. Also apply the time window as a WHERE filter in
    builder 317 (today it aggregates all-time — add the trailing-N-month filter so "6 tháng" is honored).
  - (b) If `period×machine` grain is genuinely wanted, add a **clamped deterministic** period×machine
    OEE builder so the LLM fallback is never reached.
- **Durable guard (do this regardless):** add a **fail-loud OEE/ratio bound** — any `oee`
  (or ratio-family KPI declared 0–1) with a value > ~1.05 on ANY path → clamp to the valid formula
  and log+Sentry (reuse the `heavy_leak`-style observability). OEE must never render > 100%, whatever
  path produced it. This closes the class, not just this phrasing.
- **Tests:** `-m postgres` end-to-end on "OEE theo máy 6 tháng" against seeded data → every `oee` ≤ 1.0;
  plus a unit test on the plan (window+entity → time_grain=none) and on the bound guard.

### 🟠 #3 — defect-rate trend insight ranks by OEE, not defect
- **Repro:** *"tỷ lệ lỗi theo tháng"*
- **Observed:** columns `[period, oee, defect_rate_pct, actual_qty]`; insight *"2026-06 dẫn đầu về
  OEE (hiệu suất thiết bị) với 86,87%"* — wrong metric; defect numbers present but not the headline.
- **Root cause:** the trend branch `planner_sql_nonheavy.py:1355` handles `("oee","defect_rate")`
  together and always emits **`oee` as the first numeric column**; insight `_pick_primary_metric`
  leads with the first numeric.
- **Fix direction:** split the branch — for `metric == "defect_rate"` lead with `defect_rate_pct`
  (put it first in SELECT; drop or trail `oee`); keep the `oee` branch as-is.
- **Tests:** deterministic-SQL assertion (defect trend → first numeric col is `defect_rate_pct`) +
  an insight-level test that the headline metric label is defect, not OEE.

### 🟠 #4 — "số ngày tồn kho / inventory days" returns quantities, not days
- **Repro:** *"Số ngày tồn kho (inventory days) của top 10 SKU …"*
- **Observed:** columns `[product_name, category, qty_on_hand, qty_wip, qty_reserved, inventory_value]`,
  ORDER BY qty. No days column. Insight *"… dẫn đầu về tồn kho với 3.400"* — answers a different question.
- **Root cause:** builder `planner_sql_nonheavy.py:847-866` (`inventory_on_hand_days`) never computes
  a days column despite the metric name.
- **Fix direction:** compute DIO. `fact_sales_order.qty` exists → `inventory_days =
  latest qty_on_hand / NULLIF(avg daily units sold over a trailing window, 0)` where daily rate =
  `SUM(so.qty)/window_days` per product over ~last 90 days. Add `inventory_days` as the leading metric;
  keep qty/value as supporting columns. Guard div-by-zero (no recent sales → NULL, not ∞).
- **Tests:** deterministic-SQL assertion (output has an `inventory_days` column, ordered by it) +
  a `-m postgres` sanity run on seeded data (days are finite, non-negative).

### 🟠 #5 — insight leads with PERIOD instead of the asked entity (systematic)
- **Repro:** *"OEE theo máy 6 tháng"*, *"Giờ dừng máy theo từng máy 3 tháng"* → all lead
  *"2026-05 dẫn đầu…"* although the question asks **"theo máy"**.
- **Root cause:** `_pick_dimension_column` (`insight.py:971-977`) returns the **first non-numeric,
  non-`_id` string column** → `period` ("2026-05") wins over `machine_name`.
- **Fix direction:** when a non-time entity dimension exists, **do not** pick a time column
  (`period`/`date`/`month`/`quarter`/`year`) as the ranking dimension — treat time as the axis, the
  entity as the dimension. Simplest: skip time-like columns in the `_pick_dimension_column` loop when
  another string dimension is present (fall back to time only if it's the sole dimension). Consider
  passing the plan's `dimensions` hint if cleanly threadable.
- **Cascade note:** `_pick_dimension_column` is used at insight.py:506/551/1553 — verify all callers;
  don't regress single-dimension time-series (a pure trend with only `period` must still lead period).
- **Tests:** insight-level — `[period, machine_name, oee]` → dimension = `machine_name`;
  `[period, revenue]` (pure trend) → dimension = `period` (unchanged).

### 🟠 #6 — multi-turn refinement loses metric context
- **Repro (shared session_id):** turn1 *"OEE theo máy 6 tháng"* → turn2 *"chi tiết theo tháng"*
  → **switches to REVENUE** (`[period, revenue]`); turn3 *"máy nào thấp nhất"* → generic help fallback.
- **Observed:** the drill drops the active metric (OEE) and defaults to revenue / help.
- **Root cause (investigate):** the follow-up plan builder doesn't carry the prior turn's KPI when the
  refinement phrase has no explicit metric ("chi tiết theo tháng", "máy nào thấp nhất"). Likely in the
  refinement/`conversation_context` merge in `planner.py` (follow-up path) and/or `_query_pipeline`.
  Related to the same time_grain/LLM-fallback machinery as #2.
- **Fix direction:** when a follow-up has no explicit metric, **inherit the previous turn's KPI +
  dimensions** from `conversation_context`; only a clear topic-switch (new KPI/dimension keyword — cf.
  the existing template-aware topic-switch guard) resets it. "chi tiết theo tháng" = same metric, add
  month grain; "máy nào thấp nhất" = same metric, rank ascending by entity.
- **Tests:** a multi-turn test (mirror existing refinement tests) asserting metric inheritance across
  turns 2/3; and that a genuine topic switch still resets.

### 🟡 #7 — "tháng này" returns 0 rows (data-window; design decision)
- **Repro:** *"OEE … tháng này"* (Q1), *"Sản lượng thực xuất tháng này …"* (Q4) → 0 rows.
- **Observed:** honest empty ("Truy vấn đã chạy thành công nhưng không có dữ liệu") — **not a crash** —
  because the imported data doesn't cover the current calendar month (2026-07). A pilot partner asking
  "tháng này" on freshly-imported historical data will see empty panels → looks broken.
- **This is NOT a code bug.** It needs a **product decision** (flag to CTO/owner, don't silently
  implement): options — (a) when a current-period filter yields 0 rows, **fall back to the latest
  period that has data** and label it ("Dữ liệu mới nhất: 2026-06"); (b) surface a clear "no data for
  this period, latest is X" message; (c) leave as-is. Recommend (a) or (b) but **confirm before building** —
  a silent latest-period fallback changes answer semantics on every time-filtered query.
- **If green-lit:** implement the fallback at the plan/window layer, template-agnostic, with tests for
  both the fallback and the honest-empty path; bump cache.

### 🟡 #8 — raw column names leak into insight labels
- **Repro:** *"Giờ dừng máy theo từng máy 3 tháng"* → *"… dẫn đầu về **dừng máy giờ by reason**"*;
  *"Công nợ …"* → *"… về **ar ngày outstanding**"*.
- **Root cause:** the metric-label humanizer falls back to a mechanical de-snake of the column name
  (`downtime_hours_by_reason` → "dừng máy giờ by reason") instead of a curated VN label.
- **Fix direction:** add curated VN labels for these columns to the metric-label map the insight uses
  (find where `metric_label` is resolved in `insight.py`); ensure trend/aggregate columns like
  `downtime_hours_by_reason`, `ar_days_outstanding`, `otd_pct`, `gross_margin_by_sku` have clean labels.
- **Tests:** label-resolution unit test for the offending columns.

### 🟡 #9 — "tỷ lệ lỗi theo máy" leads with output qty, not defect rate
- **Repro (chain C2 turn2):** *"còn tỷ lệ lỗi theo máy thì sao"* → columns include `defect_qty`/
  `yield_rate` but insight leads *"… dẫn đầu về **sản lượng thực** với 13.154"*.
- **Root cause:** for this phrasing the builder/`_pick_primary_metric` leads with `actual_qty` instead
  of a defect metric. (The topic-switch itself worked — good; only the primary metric is off.)
- **Fix direction:** ensure a "tỷ lệ lỗi / defect" question ranks by `defect_rate`/`defect_rate_pct`,
  not `actual_qty` — align builder column order and/or `_metric_preferences_from_question`.
- **Tests:** insight-level assertion that a defect-by-machine question leads with a defect metric.

---

## Suggested commit structure (logical, reviewable)
1. `fix(sql): generalize strftime→to_char adapter (balanced-paren arg)` — #1 + tests (incl PG lane)
2. `fix(oee): window-vs-grain + OEE ≤100% bound guard` — #2 + tests
3. `fix(insight): defect-trend headline + entity-over-period dimension + defect-by-machine metric` — #3,#5,#9
4. `fix(builder): inventory DIO (days, not qty)` — #4
5. `fix(refine): carry metric context across follow-up turns` — #6
6. `feat(labels): curated VN metric labels` — #8
7. `chore(cache): bump CACHE_KEY_VERSION` — after all semantics land
8. **#7 held for product decision** — do not implement without CTO/owner go.

## Verification (re-run the smoke after)
Re-run `scratchpad/kpi_smoke.py` against a fresh JWT (Phase 1 + Phase 2). Expected after fix:
Q7 returns rows (no strftime error); Q14/C1.t1 OEE ≤ 100% and insight leads a **machine**; Q13 leads
defect; Q6 has an `inventory_days` column; C1.t2/t3 stay on OEE; labels are clean. #7 per the product
decision. Report the harness output in the PR.
