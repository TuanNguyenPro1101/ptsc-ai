# Phase 2 Local Nghiem Thu Results

**Date:** 2026-06-11  
**Reviewer:** Codex as CTO/QA reviewer  
**Branch / SHA:** `integrate-p2` / `9c88c6b5189db91fe123c9403a7fe87a13971a27`  
**Scenario:** `docs/audit/phase2-local-nghiem-thu-scenario-2026-06-11.md`  
**Local app:** FE `http://127.0.0.1:5173`, BE `http://127.0.0.1:8010/api`, org `default`, user `brian@local`, role `Admin`, template `mechanical_manufacturing`

## Verdict

**Do not merge as fully accepted yet if C2 brush/zoom is in merge scope.**

The core fixes are real:

- T2 honest-abstain returns 200, low-confidence, no fabricated rows for unsupported measures.
- C2 point drill works through API and UI: chart badge appears, clicking a bar opens a drill modal with a fresh pipeline query, detail table, SQL, and lineage artifact.
- M2 memory capture/read/delete works, and the number invariant holds.

Remaining gaps:

- **P0/P1:** real Postgres-local runtime failures on daily production trend questions due SQLite `strftime` leaking into generated SQL.
- **P1:** brush/zoom could not be demonstrated end-to-end from real query results; current trend questions produce bar/pie or one-row monthly outputs instead of brushable line/area charts.
- **P1:** M2 suggestion personalization is partially active but not visible end-to-end in the greeting/fallback suggestion list because current candidate suggestions do not include product-oriented options after repeated product/revenue questions.
- **P2:** drill modal says `Lineage` but no visible `AST` badge/text, while the scenario says "lineage/AST"; drill copy still exposes raw field names like `customer_name`.

## Environment Checks

- Backend health: `/api/health` OK.
- Current org: `default`, `Default Growth Workspace`, `mechanical_manufacturing`, `tier=growth`, `is_ready=true`.
- Feature flags observed in local `.env`: `ENABLE_RAG=true`, `CHART_DRILL_ENABLED=true`, `USER_MEMORY_INJECT=true`, `WEB_SEARCH_AGENT_ENABLED=true`, `WEB_FUSION_ENABLED=true`.
- Existing user memory before M2 test included `sales_revenue`, `product_name`, `customer_name`, `revenue`, `oee`, `downtime_hours_by_reason`.

## T2 Honest-Abstain

### Passed

All three unsupported-measure questions returned HTTP 200 with `query_mode=capability_gap`, `row_count=0`, empty SQL, and no fabricated table:

| Question | Result |
|---|---|
| `Lượng phát thải carbon theo từng dự án` | PASS, `capability_gap`, `insight.confidence=0.4` |
| `Điểm hài lòng khách hàng CSAT theo sản phẩm` | PASS, `capability_gap` |
| `Chi phí marketing và quảng cáo theo sản phẩm` | PASS, `capability_gap` |

Positive counter:

- `Khối lượng sản xuất theo máy` returned HTTP 200, `query_mode=breakdown`, 5 rows, chart configs present.

### Notes

- `Số lượng nhân viên theo phòng ban` returned HTTP 400: workspace lacks an employee table. This looks like a scenario-data mismatch for the current mechanical dataset rather than a T2 abstain regression.
- ESG abstain copy said "Không đủ dữ liệu phù hợp để trả lời chính xác theo chỉ số 'doanh thu'" while the missing topic is emissions/ESG. Safety behavior is correct, but copy/intent label should be tightened.

## C2 Chart Drill

### API Evidence

Parent query `Top 5 khách hàng theo doanh thu`:

- HTTP 200, `query_mode=ranking`, 4 rows.
- Charts: 3 configs, all `drillable=true`.
- SQL uses `fact_sales_order` + `dim_customer`.

Drill request on `customer_name = Samsung Supplier Center`:

- HTTP 200, latency about 4.7s.
- `drill_question`: `Phân tích chi tiết cho customer_name 'Samsung Supplier Center': Top 5 khách hàng theo doanh thu`
- Detail rows: 1.
- Lineage includes parent query id, drill dimension, drill value, and artifact id.
- `abstained=false`.

Parent query `Doanh thu theo sản phẩm`:

- HTTP 200, `query_mode=breakdown`, 4 rows.
- Drill on `Gear housing aluminum`: HTTP 200, detail rows 1, lineage artifact present.

### UI Evidence

Manual in-app browser smoke:

1. Opened `http://127.0.0.1:5173/dashboard`.
2. Accepted necessary cookies.
3. Opened chat and asked `Top 5 khách hàng theo doanh thu`.
4. Result page rendered 3 Recharts charts with visible `drill` badges.
5. Closed chat, clicked the first visible bar.
6. Drill modal opened with:
   - question `Phân tích chi tiết cho customer_name 'Samsung Supplier Center': Top 5 khách hàng theo doanh thu`;
   - detail table;
   - `Drill: customer_name = Samsung Supplier Center`;
   - `Lineage: art_4a9c2efb4a9e458d`;
   - `SQL truy vấn`.

### Gaps

- Scenario says `lineage/AST`, but UI evidence only showed `Lineage`; no visible `AST` marker.
- Raw field names (`customer_name`) leak into the modal title and drill metadata. Recommend mapping to Vietnamese display labels (`khách hàng`, `sản phẩm`, etc.).
- Some drill SQL previews contain SQLite-style `strftime('%Y', ...)` even in the local Postgres-backed flow. It executed for customer/product drill, but this is a smell given the trend failures below.

## C2 Brush / Zoom

### Not Accepted Yet

I could not produce a real end-to-end brushable line/area chart from the scenario prompts.

Observed real prompts:

| Question | Result |
|---|---|
| `Xu hướng doanh thu theo tháng` | HTTP 200, 1 row, charts are bar/bar/pie, `brushable=false` |
| `Xu hướng downtime theo ngày trong tháng 5/2026` | HTTP 200, 1 monthly row, bar/pie, `brushable=false` |
| `Xu hướng doanh thu theo ngày trong tháng 5/2026` | HTTP 200, 1 monthly row, bar/bar/pie, `brushable=false` |
| `OEE theo ngày trong tháng 5/2026` | HTTP 200, 5 rows, but charts still bar/pie, `brushable=false` |

Runtime failures:

| Question | Result |
|---|---|
| `Xu hướng sản lượng theo ngày trong tháng 5/2026` | HTTP 400 |
| `Sản lượng theo ngày theo máy trong tháng 5/2026` | HTTP 400 |

Error class:

```text
SQL không hợp lệ hoặc lỗi SQLite runtime: function strftime(unknown, text) does not exist
LINE 2: strftime('%Y-%m-%d', run_date)...
```

This is a real dialect/runtime bug in a Postgres-backed local environment: at least one daily production path still emits SQLite `strftime`.

Recommendation:

- Fix day-grain mechanical production trend builders to use `sql_dialect` helpers for Postgres.
- Add a non-vacuous Postgres-lane test that runs through the real planner/query path for daily production trend prompts.
- Add an end-to-end chart config assertion for at least one multi-row time-series question: chart type line/area, `brushable=true`, and brush-drill request accepted.

## M2 User Memory

### Passed

Memory capture is active:

- Before test, `brian@local` had memory entries for `sales_revenue`, `product_name`, `customer_name`, etc.
- After asking product/revenue questions, hits increased:
  - `sales_revenue`: 15 -> 18
  - `product_name`: 5 -> 8
  - new `gross_margin_by_sku` signal captured.

Delete works:

- Deleted low-risk signal `kpi_affinity: revenue`.
- `/api/users/me/memory/{id}` returned `{"deleted": true}`.
- Subsequent memory list no longer included that entry.

Number invariant holds:

```json
{
  "question": "Doanh thu theo sản phẩm",
  "same_sql": true,
  "same_rows": true,
  "query_mode": "breakdown",
  "row_count": 4,
  "sql_hash": "88d68f9ed2a2",
  "rows_hash": "445efab992b8"
}
```

### Partial / Gap

End-to-end suggestion re-ranking was not visibly proven in the real greeting flow.

After repeated product/revenue questions, asking `xin chào` still returned:

1. `Top 5 khách hàng theo doanh thu hiện tại`
2. `Top 5 dự án có lợi nhuận cao nhất`
3. `Hợp đồng nào có tiến độ billing chậm?`
4. `Dự án nào đang trễ tiến độ nhưng billing vẫn cao?`

There was no product-oriented suggestion candidate to lift, so `rank_suggestions()` may be working technically but the user-visible M2 promise ("doanh thu/sản phẩm lên trước") is not demonstrated. Recommend either:

- generate candidates that include current-template product/manufacturing suggestions before ranking; or
- update the acceptance criterion to say M2 only reorders candidate suggestions, not generates new ones.

## Automated Gates Run

Targeted backend:

```bash
.venv/bin/pytest \
  tests/backend/test_unsupported_measure_abstain.py \
  tests/backend/test_chart_drill.py \
  tests/backend/test_user_memory_inject.py \
  tests/backend/test_user_memory_store.py -q
```

Result:

```text
77 passed, 196 warnings in 0.79s
```

Targeted frontend:

```bash
cd frontend && npm run test:run -- ChartView DrillResultModal
```

Result:

```text
2 files passed, 24 tests passed
```

Warnings:

- Existing React test warnings around mocked SVG tags in `ChartView.test.tsx`; not a runtime blocker.

## Recommended Acceptance Decision

Suggested CTO decision:

1. Accept T2 honest-abstain with a P2 copy cleanup ticket.
2. Accept C2 point drill as functionally working, with P2 UI label cleanup and AST badge clarification.
3. Do not accept C2 brush/zoom until a real time-series prompt produces line/area + `brushable=true` and the daily production Postgres `strftime` failure is fixed.
4. Accept M2 capture/delete/invariant, but mark suggestion personalization as partial until real candidate generation makes the ranking visible to users.

---

## CTO Verification & Fixes (2026-06-11, integrate-p2)

Independently re-verified the report and resolved the two P0/P1 blockers (#3). Branch: `integrate-p2`. Cache bumped `sql-v66-abstain-measure` → `sql-v67-daygrain-timeaxis`.

### Fix 1 (P0) — day-grain `strftime` leaked to Postgres → 400

**Root cause:** `PostgreSQLConnector._adapt_sql` rewrote only `strftime('%Y-%m'/'%Y'/'%m', col)`. A day-grain trend from the **LLM SQL path** emits `strftime('%Y-%m-%d', col)` (or `'%d'`), which sailed past the adapter unconverted and hit raw Postgres (`function strftime(unknown, text) does not exist`). LLM-nondeterministic — the same prompt sometimes emits adapter-safe `date(col)`, which is why it was intermittent. The SQLite-only default suite could never see it.

**Fix:** extended both `_adapt_sql` regex blocks to cover `%Y-%m-%d` and `%d` (longest-format-first in the alternation so `%Y-%m` can't strand `-%d`). `backend/data_connector.py`.

**Proof:**
- Unit (default suite): `test_postgres_connector_adapts_day_grain_strftime[_now]` — `%Y-%m-%d`/`%d` now → `to_char(...,'YYYY-MM-DD'/'DD')`, no `strftime` survives.
- **Non-vacuous Postgres lane:** `test_day_grain_strftime_runs_on_postgres` — proves the raw form raises `UndefinedFunction` on real Postgres and the adapted form executes.

### Fix 2 (P1) — brush never appeared because trends rendered as bar

**Root cause:** `_fallback_chart_configs` detected a time axis only by x-column **name** (`date/month/thang/ngay/year`). Every deterministic trend builder aliases the bucket column **`period`**, which matched none → trends rendered `bar`, so the line-only brush interaction never showed (`brushable=false`), independent of the data.

**Fix:** `_x_is_time_axis(x_key, rows)` — recognizes `period` + a value-shape fallback (`YYYY-MM` / `YYYY-MM-DD` / `YYYY-Qn` / `YYYY-Www`; dash-form required so 4-digit codes aren't flagged). Time axis → `line` → `_apply_drillable` marks `brushable=true`. Line-over-time is the correct viz, so this is a strict improvement. `backend/insight.py`.

**Proof (live, Postgres-backed local):**
- `Xu hướng doanh thu theo tháng` → `line`, `brushable=true`, `drill_dim=period` (1 row — single-month data, correctly typed but not visually brushable).
- **`OEE theo ngày trong tháng 5/2026` → 6 rows, `line`, `brushable=true`** — the multi-point brushable series the report could not produce. Brush is now demonstrable end-to-end.
- Tests: `test_x_is_time_axis_detection`, `test_fallback_trend_period_renders_brushable_line` (+ negatives for customer names / 4-digit codes).

### Gates (all green on integrate-p2)

| Gate | Result |
|---|---|
| Default backend suite | 1579 passed, 33 skipped |
| Postgres lane (`-m postgres`) | 63 passed (62 + new day-grain) |
| Demo 9q (heavy) | 9/9 |
| Schema sync (4 templates) | clean (39 tables) |
| Dev's 77 targeted + 24 FE | re-confirmed (FE untouched) |
| ruff (touched files) / mojibake | 0 / clean |

### Acceptance (revised)

1. **T2 honest-abstain — ACCEPT.** P2 ticket: abstain copy should name the missing topic (ESG/CSAT/marketing), not echo `'doanh thu'`.
2. **C2 point drill — ACCEPT.** P2 cosmetic: VN field labels in the drill modal (`customer_name` → "khách hàng"); AST-badge clarification.
3. **C2 brush/zoom — NOW ACCEPTABLE.** Both blockers fixed + proven live (6-row brushable line) and in the PG lane. Caveat: only the day-grain mechanical path has multi-month data; monthly sales is single-period, so demo brush on the **`... theo ngày`** prompts.
4. **M2 — ACCEPT capture/delete/invariant; personalization stays partial.** The greeting suggestion bank has no product-oriented candidate to lift; either add candidates or scope the criterion to "reorders existing candidates only" (no number impact either way).

Remaining (non-blocking, Brian's call): the P2 copy/label cleanups above; the planner swallowing `theo ngày` into a month builder for some prompts; drill-on-empty-grain 400→200.

