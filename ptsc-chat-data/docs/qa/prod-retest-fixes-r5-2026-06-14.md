# CTO Fix Report — Prod QA #6/#7 ROOT CAUSE (round 5, 2026-06-14)

**Branch:** `sprint/qa-retest-r5-2026-06-14` (off v7 `d37f8d5`) → CTO merge to `v7-fast-track`.
**Cache:** `sql-v81-…` → **`sql-v82-nonheavy-detail-coverage`**.

Round 4 confirmed **M2 PASS** and shipped the logging fix that made the `chart_drill:` diagnostics visible. The captured prod log finally resolved #6/#7 — and **overturned every prior theory (mine and QA's).**

## The decisive evidence
The two log lines QA captured:
```
chart_drill: running drill org_id=org_5494ae8b8d97e5de template=mechanical_manufacturing dimension=customer_name has_value=True
chart_drill: drill result  org_id=org_5494ae8b8d97e5de template=mechanical_manufacturing columns=['customer_name','project_count','contract_count','project_value','revenue','cost','profit','margin']
```
`template=mechanical_manufacturing` resolves **correctly** (the round-3 org-context pin works) — yet the result carries the 8 heavy columns. So it was **never** template mis-resolution, and **never** the B8 builder (B8 emits `customer_name/channel/sales_revenue/order_count`).

Direct (read-only) inspection of the prod tenant schema `org_org_5494ae8b8d97e5de` (note the double `org_` prefix — the schema name doubles the already-`org_`-prefixed id):
- purely **mechanical** — `dim_customer` HAS `channel`, `fact_sales_order` intact, and **no heavy tables** (`fact_project_finance`/`dim_contract`/`dim_project` absent);
- the connection `search_path` is `tenant, public`, and the **heavy demo dataset lives in `public`**.

## Root cause (reproduced locally)
`build_coverage_profile` / `build_requested_fields` (planner_sql.py) assign a **detail** plan's coverage from the heavy `DETAIL_COVERAGE_BY_INTENT` whenever the intent isn't a COMPILER_FIRST intent — and the `customer` intent isn't one. So a **mechanical** customer-*detail* plan (the drill synthesises "Phân tích chi tiết cho khách hàng …") gets `coverage_profile=[customer_name, project_count, contract_count, project_value, revenue, cost, profit, margin]`. The deterministic B8 builder still produces correct mechanical SQL, but the heavy coverage makes the plan-validation loop demand those columns → it regenerates SQL that joins `dim_contract`/`fact_project_finance`, which **resolve from `public` via the search_path fallback** → the 8 heavy columns surface in the drill. QA's instinct ("hardcoded heavy") was directionally right — the hardcoded heavy is the **coverage map**, not B8.

## Fix
`build_coverage_profile` / `build_requested_fields` are now **template-aware**: a non-heavy detail plan covers the detected **dimension + KPIs** (matching the non-heavy builders' output) and never the heavy `DETAIL_COVERAGE_BY_INTENT`. Verified:
- mechanical customer-detail coverage → `['customer_name','sales_revenue']` (no heavy fields);
- heavy_industry customer-detail coverage → `['customer_name','project_value','revenue','profit','margin']` (**unchanged** — demo 9/9 + heavy builders depend on it).
File: `backend/planner_sql.py`.

This is the genuine root cause of the drill heavy-label contamination across rounds 1–4 (the double-WHERE fix, the org-context pin, and the logging fix were all real but addressed adjacent layers / unblocked the evidence).

## Verification
| Gate | Result |
|---|---|
| ruff `E,F,W` | **0** |
| backend `pytest tests/backend -q` | **1636 passed**, 0 failed (+3 new) |
| Postgres lane | **68 passed** |
| demo 9q (heavy — coverage unchanged) | **9/9** |
| schema sync | clean |

**New tests** (`test_nonheavy_detail_coverage.py`): non-heavy customer-detail coverage excludes `project_count/contract_count/project_value` (mechanical + commerce + real_estate); heavy_industry coverage still includes `project_value`.

## QA re-test target
- **#6/#7:** re-run `Top 5 khách hàng theo doanh thu` → click a customer → the drill table columns must be **customer/channel/revenue/order** (mechanical), with **no** `số lượng dự án` / `số lượng hợp đồng` / `giá trị dự án`. (The `chart_drill:` log will now show `columns=['customer_name','channel','sales_revenue','order_count']`.)

## Follow-up (separate, low priority)
The schema-name double-`org_` prefix and the `public` heavy-demo data being reachable via search_path from a tenant connection are latent foot-guns worth a dedicated cleanup (not required for this fix — the coverage fix removes the trigger).
