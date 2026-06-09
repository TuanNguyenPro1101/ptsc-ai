# ORCA Local Smoke - Import + Fusion Hardening

Date: 2026-06-06
Branch: sprint/import-fusion-hardening-2026-06-05
Environment: local Mac, frontend http://localhost:5173, backend http://127.0.0.1:8010 plus mirror http://127.0.0.1:8000
Tester: owner + Codex

## CTO Executive Summary

Overall status: NOT READY TO MERGE.

Smoke coverage:

- Phase A full import: blocked until local-only Postgres schema patch; confirms real schema-convergence gap.
- Phase B deterministic SQL: functional pass, but KPI-card/display metadata is still too financial-only for mechanical/manufacturing.
- Phase C partial import: fail; surfaced stale cached SQL answers after import/replace, a P0 correctness issue.
- Phase D messy downtime AI mapping: fail; AI mapping did not improve the deterministic plan, commit returned HTTP 200 but imported zero downtime rows.
- Phase E RAG/Fusion: routing improvements are real; old `mixed_sql_rag_unsupported` copy is gone when web search is off. However, fusion final answer still misses accuracy and latency targets.
- Phase F expanded API regression: 39 cases run by Codex, 24 PASS / 9 WARN / 6 FAIL. Import API shapes and role guard are good, but cache invalidation, data coverage, messy AI mapping, fusion synthesis/routing, and web-toggle semantics still block merge.

Highest-priority fixes before CTO merge:

1. P0: import commit must converge/migrate existing Postgres tenant schemas before copy, or block preview with actionable schema mismatch.
2. P0: any import/replace/partial commit must invalidate all per-org cached answers, or cache keys must include dataset/import version.
3. P0: messy downtime AI mapping must truly support synthetic `downtime_id` and derived `reason_code`; current route silently imports zero rows.
4. P1: data coverage/readiness must evaluate normalized Postgres facts using runtime columns (`machine_id`, `product_id`, `customer_id`), not source columns (`machine_code`, `sku`, `customer_code`).
5. P1: fusion synthesis must faithfully use retrieved RAG evidence. Current E3 retrieved the quote payment terms but claimed payment terms were missing.
6. P1: fusion final latency is above pilot target (`<5s`); E3/E4 took ~6.9s/~8.5s, though first table/source events are fast.
7. P1/P0: `web_search_mode=off` must be authoritative. Current backend still routes web-keyword questions to `web_company_fusion`, which defeats the user/admin toggle and can spend premium web-search latency/cost unexpectedly.

## Local Runtime

- Local frontend is running on port 5173.
- Local backend is running on port 8010.
- A temporary backend mirror is also running on port 8000 because `frontend/vite.config.ts` still proxies relative `/api` calls to `http://127.0.0.1:8000`.
- Local feature flags relevant to this smoke:
  - `ENABLE_RAG=true`
  - `WEB_FUSION_ENABLED=true`
  - `AI_EXCEL_IMPORT_ENABLED=true`
  - `MARKITDOWN_ENABLED=true`
- Test files created in `/Users/zik/Desktop/orca_test_files`:
  - `11_excel_hardening_full_mechanical_may_2026.xlsx`
  - `12_excel_hardening_partial_fact_only_may_2026.xlsx`
  - `13_excel_hardening_messy_downtime_no_id.xlsx`
  - `README_import_fusion_hardening_local_test.md`

## Phase A - Setup / Import

### A.1 Preview UX: warnings/errors are not collapsible

Status: FAIL
Severity: P1 UX

Repro:

1. Open `Quan ly workspace -> Thiet lap`.
2. Upload `11_excel_hardening_full_mechanical_may_2026.xlsx`.
3. Click `Kiem tra file`.
4. Review preview step.

Observed:

- Tester did not see expand/collapse behavior for warnings/errors in the import preview.

Expected:

- Warning/blocker lists should be compact by default when long, with explicit expand/collapse controls.
- This is important because previous prod smoke showed hundreds of warnings and the page became hard to scan.

Notes:

- This maps to the CTO brief item about making warning/blocker lists collapsible rather than rendering a long flat list.

### A.2 Commit import returns Internal Server Error

Status: FAIL
Severity: P0 blocker

Repro:

1. Continue from preview of `11_excel_hardening_full_mechanical_may_2026.xlsx`.
2. Commit import.

Observed:

- UI shows `Internal server error`.
- Backend returns HTTP 500 on `POST /api/orgs/current/data/import`.

Backend stacktrace root cause:

```text
psycopg.errors.UndefinedColumn: column "standard_cycle_min" of relation "dim_product" does not exist
LINE 1: ... "unit_cost", "unit_price", "unit_of_measure", "standard_...
```

Relevant code path:

```text
backend/routers/orgs.py::current_org_data_import
backend/agents/excel_schema_import.py::commit_with_mapping
backend/data_uploader.py::import_excel_to_postgres
backend/data_uploader.py::_copy_table_sqlite_to_postgres
```

Initial diagnosis:

- This is likely a real schema drift/migration issue, not only a bad test file.
- `templates/mechanical_manufacturing/schema.sql` defines `dim_product.standard_cycle_min`.
- `templates/mechanical_manufacturing/data_contract.py` also defines `standard_cycle_min`.
- The existing local Postgres relation `dim_product` does not contain this column, so commit can pass preview but fail during final copy into Postgres.

Additional schema diff evidence from local Postgres versus `templates/mechanical_manufacturing/schema.sql`:

```text
dim_product
  missing: standard_cycle_min
  extra: brand, supplier_id
dim_customer
  missing: industry, credit_limit
  extra: segment
```

This means the current failure is not isolated to one workbook column. The mechanical template/schema contract has moved ahead of the already-created Postgres workspace tables.

Why this matters:

- Import preview accepted the mapping but commit crashed with a raw 500.
- Existing paid workspaces that created template tables before the latest schema may hit the same drift if migrations do not add new mechanical columns.
- This blocks Phase A and prevents reliable testing of SQL/RAG/fusion on freshly imported mechanical data.

Expected:

- Postgres migrations/template application must converge existing org tables to the current mechanical schema.
- Import preview should validate against the actual target DB schema, not only the template/data contract, and block unsupported columns before commit.
- Commit route should return a structured 4xx import error with actionable message instead of an unhandled 500.

Proposed DoD:

- Add migration/backfill guard for missing `dim_product.standard_cycle_min` and any other current mechanical columns on existing Postgres workspaces.
- Include at least `dim_customer.industry` and `dim_customer.credit_limit` in the schema convergence audit.
- Add a Postgres-lane regression test that creates an older mechanical schema without `standard_cycle_min`, then imports a current mechanical workbook and passes after migration/convergence.
- Add import commit error handling around undefined-column/schema mismatch so users never see generic `Internal server error`.
- Re-run Phase A with `11_excel_hardening_full_mechanical_may_2026.xlsx` and confirm commit succeeds.

### A.3 Temporary local unblock applied

Status: LOCAL ONLY
Severity: test unblock, not a product fix

At tester request, Codex applied a temporary schema patch to local Postgres only:

```sql
ALTER TABLE dim_product ADD COLUMN IF NOT EXISTS standard_cycle_min DOUBLE PRECISION;
ALTER TABLE dim_customer ADD COLUMN IF NOT EXISTS industry TEXT;
ALTER TABLE dim_customer ADD COLUMN IF NOT EXISTS credit_limit DOUBLE PRECISION;
```

After this local-only patch, a commit smoke with `11_excel_hardening_full_mechanical_may_2026.xlsx` returned HTTP 200 and workspace readiness returned:

```json
{"is_ready": true, "template_applied": true, "has_data": true, "missing_steps": []}
```

Row counts after the successful local commit:

```text
dim_machine: 5
dim_product: 6
dim_bom: 0
dim_customer: 4
fact_production_run: 6
fact_downtime: 4
fact_inventory_on_hand: 4
fact_sales_order: 6
fact_invoice: 5
fact_ar_aging: 5
```

Important:

- This confirms the blocker is schema convergence, not the workbook itself.
- The local patch is not a substitute for a real migration/test fix.
- Continue smoke from Phase B on this patched local DB.

Additional observation after successful commit:

- `/api/orgs/current/data-coverage` returns `is_ready=true` at readiness level, but marks several fact tables as `effectively_populated=false` because it checks for source/import columns such as `machine_code`, `sku`, and `customer_code` on normalized fact tables.
- This may be a separate readiness/data-coverage bug if it locks sample questions or misleads the setup UX after a valid normalized Postgres import.

## Phase B - SQL Deterministic Smoke After Full Import

Status: PASS with UX/planner observations

Tester ran the 5 planned SQL questions after the local-only schema unblock. None failed functionally.

Questions tested:

1. `Workspace hien co nhung bang du lieu nao va moi bang co bao nhieu dong?`
2. `May nao co downtime nhieu nhat trong thang 5/2026?`
3. `San luong thuc te so voi ke hoach theo may trong thang 5/2026`
4. `Top khach hang theo doanh thu hien tai`
5. `Top SKU theo doanh thu va bien loi nhuan gop`

Observed result:

- All 5 produced data-backed answers.
- Only question 5 rendered headline KPI summary cards (`Tong doanh thu`, `Loi nhuan`).

Why only question 5 rendered KPI cards:

- Frontend `ResultPanel.tsx` derives these cards heuristically; there is no explicit backend `kpi_cards` payload.
- Cards render only when:
  - `query_mode` is one of `ranking`, `comparison`, `breakdown`; and
  - the result has additive currency columns matching revenue/cost/profit patterns.
- Actual response metadata:

```text
Q1 query_mode=generic, columns=table_name,row_count
Q2 query_mode=generic, columns=machine_name,period,downtime_hours_by_reason
Q3 query_mode=comparison, columns=machine_name,period,production_yield,planned_qty,actual_qty,yield_vs_plan_rate
Q4 query_mode=generic, columns=customer_name,channel,sales_revenue,order_count
Q5 query_mode=ranking, columns=product_name,category,sales_revenue,gross_profit,gross_margin_pct,total_qty
```

Assessment:

- Q1/Q2/Q3 hiding KPI cards is reasonable because they are metadata/count/operational ratio questions, not financial KPI summary questions.
- Q5 showing cards is correct because it is a financial ranking with additive `sales_revenue` and `gross_profit`.
- Q4 likely should be `query_mode=ranking`, not `generic`, because the question starts with `Top khach hang theo doanh thu`. This is a planner classification consistency issue. It did not break the answer, but it hid headline revenue cards and can affect UX consistency.

Founder product expectation:

- Founder expects headline KPI cards to support mechanical/manufacturing operational KPIs as first-class metrics, not only financial currency totals.
- Examples that should be eligible for KPI cards when the query asks for them or the result contains the right fields: volume/actual output, OEE, production yield, downtime, inventory on hand, inventory turnover, backlog/delivery risk, and gross margin.
- This should be implemented with domain-aware/backend-authored display metadata rather than frontend-only currency heuristics, otherwise mechanical/manufacturing answers will look weaker than finance/revenue answers even when the underlying data is correct.

Recommended follow-up:

- Add a regression test: mechanical/manufacturing `Top khach hang theo doanh thu hien tai` should produce `query_mode=ranking`.
- Consider moving headline KPI summary from frontend heuristic to backend-authored display metadata, or at least normalize deterministic builder responses so financial top-N queries consistently return `query_mode=ranking`.
- Extend KPI card rules for mechanical/manufacturing metrics such as volume, OEE, downtime, inventory and inventory turnover, ideally via backend-authored `kpi_cards`/display metadata with units and formatting.

## Phase C - Partial Import / Readiness / Cache Freshness

Status: FAIL
Severity: P0 data correctness + P1 UX

Tester observation after partial import:

- Import completion page showed:
  - `Da bo 4 dong do thieu ma tham chieu`
  - dropped rows: `fact_downtime.machine_code -> dim_machine` = 1, `fact_production_run.machine_code -> dim_machine` = 2, `fact_sales_order.sku -> dim_product` = 1
  - `Import mot phan: 1 bang bi bo qua` (`README`)
  - capability card: `The nang luc - 0/10 cau hoi san sang`
- After clicking `Trai nghiem ngay`, workspace still showed the banner:
  - `Workspace chua setup xong`
  - `Con thieu: Import du lieu`
  - `Template: done`, `Data: pending`

API evidence:

```json
GET /api/orgs/current
{
  "setup_step": "done",
  "setup_template": "mechanical_manufacturing",
  "active_import_batch_id": "mechanical_manufacturing-20260606051812",
  "active_imported_at": "2026-06-06T05:18:12.155123+00:00"
}
```

```json
GET /api/orgs/current/readiness
{
  "is_ready": false,
  "template_applied": true,
  "has_data": false,
  "missing_steps": ["data"]
}
```

```text
Current local Postgres row counts after partial import:
dim_machine: 5
dim_product: 6
dim_customer: 4
dim_bom: 0
fact_production_run: 0
fact_downtime: 0
fact_inventory_on_hand: 4
fact_sales_order: 0
fact_invoice: 5
fact_ar_aging: 5
```

Assessment:

- The readiness banner is technically consistent with the current fact row counts: primary mechanical fact tables are empty, so `has_data=false`.
- However, the UX is confusing because setup state is `done` while readiness says `Data: pending`. If partial import is allowed, ORCA needs a clearer state such as `partial_data` / `usable_with_limited_questions` instead of treating it like no import happened.
- The import completion CTA should not imply the workspace is fully ready when capability coverage is `0/10`.

Critical cache issue:

- Tester asked SQL questions after this partial import and still saw data-backed answers for:
  - `May nao co downtime nhieu nhat trong thang 5/2026?`
  - `Top khach hang theo doanh thu hien tai`
- Current DB has `fact_downtime=0` and `fact_sales_order=0`, so those answers cannot be fresh.
- Session evidence shows the assistant payload had `cached: true` and returned rows from the previous full import:

```text
Question: May nao co downtime nhieu nhat trong thang 5/2026?
cached: true
rows: Makino V33 CNC Mill 2.27h, Assembly Cell 01 0.8h, Haas ST-20 CNC Lathe 0.58h
source tables: dim_machine, fact_downtime

Question: Top khach hang theo doanh thu hien tai
cached: true
rows: Samsung Supplier Center 164.43m, Honda VN Vendor Hub 124.92m, ...
source tables: dim_customer, fact_sales_order
```

This is a P0 correctness bug: after data import/replace, stale cached SQL answers can be served even when the underlying tenant data has changed or disappeared.

Expected:

- Import commit must invalidate per-org SQL/semantic/result caches, or cache keys must include `active_import_batch_id` / `active_imported_at` / dataset version.
- Cached answers must never survive a data replace/partial import that changes source tables.
- After import commit, FE should refetch org/readiness/data-coverage and avoid showing stale result panels as if they were current workspace evidence.
- If import results in `0/10` starter questions ready, CTA should say something like `Xem du lieu da nap` or `Bo sung du lieu`, not `Trai nghiem ngay`.

Recommended DoD:

- Add a regression test:
  1. Import workbook A with rows in `fact_downtime`/`fact_sales_order`.
  2. Ask a question and confirm result caches.
  3. Import workbook B that replaces or empties those tables.
  4. Ask the same question.
  5. Expected: no stale rows from workbook A; response reflects current data or says no data.
- Add/import-update cache invalidation for all relevant layers: semantic SQL cache, query result cache, insight cache, session result reuse if any, and frontend stale result state.
- Add a UX state for partial import readiness so `setup_step=done` and `has_data=false` do not produce a contradictory experience.

## Phase D - Messy Downtime AI Mapping

Status: FAIL
Severity: P0 import correctness

Test file:

```text
/Users/zik/Desktop/orca_test_files/13_excel_hardening_messy_downtime_no_id.xlsx
```

Optional description used:

```text
Sheet Stop Log raw la log dung may; MC la ma may, Ngay su co la ngay su co, Stop Min la thoi luong dung, Ly do la mo ta loi de ORCA suy ra reason_code. Sheet README chi la ghi chu, khong phai du lieu can import.
```

Preview result:

```json
{
  "summary": {
    "block_count": 4,
    "warn_count": 7,
    "can_commit": true,
    "committable_tables_count": 1,
    "skipped_tables_count": 1
  },
  "requires_ai_mapping": true,
  "ai_mapping_available": true,
  "mapping_plan_id": "imp_60dd9d7a2fc84b89",
  "suggested_action": "ai_mapping_review"
}
```

Deterministic mapping observed:

```text
Stop Log raw -> fact_downtime, confidence 0.7595, rows 3
  mc -> machine_code
  ngay su co -> incident_date
  stop min -> duration_minutes
  ly do -> reason_desc
  ca -> shift

README -> fact_downtime, confidence 0.7, rows 1
  purpose -> ignored
  long README text -> duration_minutes
```

AI mapping result:

- `POST /api/orgs/current/data/import-ai-map` completed in ~13.4s.
- AI mapping returned the same plan shape as deterministic mapping.
- It did not ignore the `README` sheet despite the description explicitly saying it was notes only.
- It did not resolve the final blockers/warnings.

Commit result:

```json
{
  "batch_id": "mechanical_manufacturing-20260606054739",
  "imported_tables": {},
  "skipped_tables": [
    {
      "table": "fact_downtime",
      "reason": "missing_required_columns",
      "missing_columns": ["downtime_id", "machine_code", "incident_date"]
    }
  ],
  "dropped_total": 3,
  "warnings_count": 0
}
```

Post-commit row-count evidence:

```text
dim_machine: 5
dim_product: 6
fact_production_run: 6
fact_downtime: 0
fact_sales_order: 6
```

Assessment:

- The Phase D goal is not met. ORCA did not successfully import the messy downtime log.
- The advertised synthetic-key/derived-code behavior is not wired correctly for the commit path.
- `can_commit=true` is misleading because the result imports no table and drops all three downtime rows.
- Response notes are contradictory: `imported_tables` is empty, but notes say "1 bảng được nhập".
- AI mapping currently adds latency but no accuracy lift for this fixture.

Expected:

- `README` sheet should be ignored when description marks it as notes/non-data.
- `Stop Log raw` should commit into `fact_downtime`.
- Backend should synthesize `downtime_id` and derive or default `reason_code` from `reason_desc`.
- If commit cannot import any row, return structured 422, not HTTP 200 with `imported_tables={}`.
- Import completion UI should clearly state "0 rows imported" and not imply success.

Recommended DoD:

- Add a fixture test using `13_excel_hardening_messy_downtime_no_id.xlsx`.
- Assert preview/AI mapping maps `Stop Log raw` only and ignores `README`.
- Assert commit inserts 3 `fact_downtime` rows with non-empty `downtime_id`, `machine_id`, `incident_date`, `duration_minutes`, and `reason_code`.
- Assert `can_commit=false` or HTTP 422 when all committable rows would be dropped.
- Assert response notes cannot claim imported tables when `imported_tables={}`.

Before Phase E, Codex re-seeded the workspace with `11_excel_hardening_full_mechanical_may_2026.xlsx` to restore baseline SQL/RAG/Fusion data.

## Phase E - RAG / SQL+RAG Fusion

Status: PARTIAL PASS
Severity: P1 accuracy + P1 latency

Setup:

- Uploaded RAG docs through `/api/orgs/current/documents`:
  - `06_rag_sop_bao_tri_cnc.docx` -> converted, 2 chunks
  - `07_rag_bao_gia_gia_cong_co_khi.pdf` -> converted, 3 chunks
- Existing local doc `hop dong honda 2026` remained in the corpus.
- Official Phase E test was run with `web_search_mode=off`, matching frontend default when the globe toggle is off. This isolates SQL+RAG fusion from Premium Web Search.

### E1 - SOP downtime threshold

Question:

```text
Theo SOP bao tri CNC, khi downtime vuot nguong do thi can lam gi?
```

Observed:

```text
request_intent=document_lookup
response_type=rag
rag_sources streamed at ~367ms
final answer at ~4.46s
```

Result: PASS with latency note.

- Answer correctly cited the SOP threshold: red threshold is `>45 phút hoặc lặp lại 2 ca`.
- It correctly listed actions: record details within 15 minutes, maintenance checks tooling/sensor/spindle/load/material input, pause lot/QA for repeated tooling issue, Production Manager approves recovery plan within 24h if downtime >60 minutes.
- Final latency is slightly above the target RAG final `<4s`.

### E2 - Quote table extraction/rendering

Question:

```text
Trinh bay MOQ, don gia, VAT va lead time trong bao gia thanh bang
```

Observed:

```text
request_intent=document_lookup
response_type=rag
rag_sources streamed at ~183ms
final answer at ~3.76s
```

Result: PASS.

- Answer rendered a useful Markdown table with MOQ, price before VAT, VAT, lead time and notes.
- Correctly extracted VAT 8%, payment/lead-time context and item rows from the quote.
- Meets RAG source and final latency targets.

### E3 - Top customers + quote payment terms

Question:

```text
Ket hop top khach hang theo doanh thu voi dieu khoan thanh toan trong bao gia, rui ro van hanh/thanh toan can luu y la gi?
```

Observed:

```text
request_intent=analytics_query
hybrid_mode=true
secondary_intent=document_lookup
query_mode=hybrid_sql_rag
table streamed at ~18ms
rag_sources streamed at ~202ms
final answer at ~6.93s
```

Result: FAIL accuracy, PASS routing.

Good:

- The old `mixed_sql_rag_unsupported` block/copy did not appear.
- SQL leg returned top customers by revenue correctly.
- RAG leg retrieved the quote chunk containing payment terms.

Bad:

- The final fusion narrative said the document did not contain payment terms, even though the retrieved chunk contains:

```text
Thanh toán: đặt cọc 40% khi xác nhận PO, 60% còn lại trong vòng 15 ngày sau nghiệm thu.
```

- This is a synthesis/evidence-use failure, not a retrieval failure.
- Final latency exceeds target `<5s`.

Expected:

- Answer should combine:
  - SQL: Samsung Supplier Center and Honda VN Vendor Hub are top revenue customers.
  - RAG: quote payment term is 40% deposit at PO confirmation, remaining 60% within 15 days after acceptance.
  - Risk: concentrated revenue/customer exposure + working-capital risk if acceptance/payment is delayed; operational delivery risk if customer drawing changes reset lead time.

### E4 - SKU revenue + SOP delivery-risk control

Question:

```text
Dua tren du lieu doanh thu SKU va SOP bao tri CNC, ORCA nen uu tien kiem soat san pham/may nao neu muon giam rui ro giao hang?
```

Observed:

```text
request_intent=analytics_query
hybrid_mode=true
secondary_intent=document_lookup
query_mode=hybrid_sql_rag
table streamed at ~20ms
rag_sources streamed at ~521ms
final answer at ~8.48s
```

Result: PASS accuracy, FAIL latency.

- Answer correctly prioritized `Gear housing aluminum` on `Makino V33 CNC Mill`.
- It combined SQL evidence: revenue, gross margin, actual vs planned quantity, downtime hours.
- It correctly used SOP evidence: downtime >60 minutes requires Production Manager recovery plan within 24h.
- Final latency exceeds target `<5s`.

### Web Search Mode Note

Additional probe with `web_search_mode=auto`:

- All four E questions routed to `web_company_fusion`.
- External sources were pulled from open web, e.g. `help.sap.com`, `indeed.com`, `sec.gov`, `mckinsey.com`.
- This is not the frontend default; frontend default is `off` and only flips to `auto` when the user turns on the globe button or uses explicit web keywords.

Product implication:

- The default UI path is safe for SQL+RAG fusion testing only when the question has no explicit web/search keywords.
- Phase F later found that `web_search_mode=off` is not authoritative if the question contains web keywords such as `tin tuc moi nhat`; the backend still routes to `web_company_fusion`.
- If user manually turns web on, or if keyword override remains enabled, internal RAG/SQL questions can become web-company-fusion and may get noisy external sources. This may be acceptable for premium search, but the UI and backend must make the trade-off explicit and respect the off toggle.

### Phase E Latency Against Pilot Targets

Target:

```text
RAG: sources <1.5s, final <4s.
Fusion: first SQL/RAG leg <2s, final <5s.
```

Observed:

```text
E1 RAG: sources ~0.37s, final ~4.46s
E2 RAG: sources ~0.18s, final ~3.76s
E3 Fusion: table ~0.02s, rag ~0.20s, final ~6.93s
E4 Fusion: table ~0.02s, rag ~0.52s, final ~8.48s
```

Assessment:

- Streaming targets are met: the user sees sources/table quickly.
- Final narrative latency is still too slow for fusion.
- The expensive part is `llm_fusion`/`fusion_synthesis` (~6.6s to ~7.9s in these runs), not SQL/RAG retrieval.

Recommended DoD:

- Add fusion evals for E3/E4 exact questions.
- E3 assertion must fail before fix/pass after fix: retrieved payment terms must appear in the final answer.
- Add a structured evidence pack for fusion prompt:
  - SQL facts table
  - RAG facts extracted into concise bullets
  - required-answer checklist derived from the user question
- Keep SQL and RAG streaming behavior as-is.
- Reduce fusion prompt/output budget or add deterministic fusion templates for common mechanical questions so final answer lands under 5s without losing accuracy.
- Add test ensuring web-search `auto` is used only when the chat toggle is on or web-keywords are present; default internal questions must stay SQL/RAG.

## Phase F - Expanded API Regression Smoke

Codex ran an expanded HTTP/API smoke harness after Phase D/E to cover import API shapes, role guardrails, cache invalidation, data coverage, document ingestion, SQL, RAG, SQL+RAG fusion, Web Search mode, and feedback.

Artifact:

```text
/tmp/orca_comprehensive_smoke_20260606.json
```

Summary:

```text
39 cases total
24 PASS
9 WARN
6 FAIL
```

Important environment note:

- Local `org_id=default` is tier `growth`.
- Local `web_search` and `ai_excel_import` feature settings are both enabled.
- The final destructive import tests were followed by a full restore using `11_excel_hardening_full_mechanical_may_2026.xlsx`.
- Final readiness after the expanded smoke returned `is_ready=true`.

### Phase F Matrix

| Area | Result | Evidence |
|---|---:|---|
| Health/org/readiness/features/data-coverage endpoints | PASS | 5/5 endpoints returned 200 |
| Single-file import preview, FE shape `file` | PASS | `block_count=2`, `warn_count=2`, `can_commit=true` |
| Single-file import preview, legacy/alt shape `files` | PASS | Confirms old 422 `list_type` issue is not present in backend parser |
| Multi-file preview, 3 clean split files | PASS | `file_name=3 files`, 10 table summaries detected, `committable_tables_count=8` |
| Viewer role import preview | PASS | Rejected with 403/401 class response |
| Cache after import/replace | FAIL | Same exact customer query after partial import returned `cached=true` with stale Samsung rows |
| Messy downtime AI map + commit | FAIL | AI mapping kept 4 blocks / 7 warns and commit imported zero rows |
| Full dataset restore | PASS | 9 populated tables restored; final readiness true |
| Data coverage after valid full import | FAIL | 10/10 starter questions still locked despite populated facts |
| RAG DOCX/PDF upload | PASS | `06_rag_sop_bao_tri_cnc.docx` and `07_rag_bao_gia_gia_cong_co_khi.pdf` accepted |
| RAG PPTX/XLSX upload | WARN | Both rejected 400: only `.docx`, `.md`, `.pdf`, `.txt` supported |
| SQL deterministic questions | PASS/WARN | 7 tested, functional coverage mostly good; 3 latency/no-row warnings |
| RAG document questions | PASS/WARN | 3 tested, answer quality good; one quote-table query slightly over latency budget |
| SQL+RAG fusion | FAIL/WARN | 4 tested; routing improved but 2 accuracy/routing failures and all long-form fusion cases miss latency |
| Web Search explicit auto | PASS/WARN | `web_company_fusion` route works, but first web event took ~15.3s |
| Web Search off toggle | FAIL | `web_search_mode=off` still routed web-keyword question to `web_company_fusion` |
| Positive feedback endpoint | PASS | Upvote endpoint returned 200 twice for same query id; negative/export not hit to avoid sheet noise |

### F1 - Import API Shape + Role Guard

Result: PASS.

The backend now accepts all relevant upload shapes:

```text
single file as "file"  -> 200
single file as "files" -> 200
multi-file as repeated "files" -> 200
```

This means the earlier prod 422 `Input should be a valid list` is likely a frontend/request-shape regression from an older deployed bundle or a stale client path, not the current backend parser.

Role guard also works:

```text
viewer role import-preview -> rejected
```

Recommended DoD:

- Keep the current `_multipart_uploads()` parser.
- Add backend regression tests for `file`, `files`, and `files[]` shapes.
- Add FE test asserting one-file upload uses `file` and multi-file upload uses repeated `files`.

### F2 - Cache Invalidation After Import/Replace

Result: FAIL.

Repro:

1. Ask exact query:

```text
Top khach hang theo doanh thu hien tai
```

2. Repeat it once to populate/confirm cache.
3. Commit partial replacement import with `12_excel_hardening_partial_fact_only_may_2026.xlsx`.
4. Ask the exact same query again.

Observed:

```text
after_import cached=true
rows=4
stale_samsung=true
```

The answer still returned the old Samsung customer rows after the dataset had been replaced.

Severity: P0 correctness.

Why it matters:

- A paid user can replace/import data and still see old answers for exact repeated questions.
- This is worse than a slow response because it is confidently wrong.

Recommended DoD:

- On every successful import commit, invalidate all org-scoped query/insight/RAG/fusion caches.
- Better long term: include `org.active_import_batch_id` or a monotonic `dataset_version` in every SQL/RAG/fusion cache key.
- Add a regression test:
  - Query A on dataset v1.
  - Import/replace dataset v2.
  - Query A again.
  - Assert `cached=false` and result reflects v2.

### F3 - Partial Import Response Consistency

Result: FAIL/WARN.

During partial commit with `12_excel_hardening_partial_fact_only_may_2026.xlsx`, commit returned HTTP 200 and `activated=true`, but the response was internally inconsistent:

```text
imported_tables: {}
notes: "Import mot phan: 3 bang duoc nhap..."
dropped_total: 4
```

This is separate from the stale-cache bug. Even if partial commit is allowed, the API response should clearly state what actually landed.

Recommended DoD:

- `imported_tables` must reflect actually inserted rows/tables, not an empty dict when notes say tables were imported.
- If all candidate fact rows are dropped due FK misses, surface that as partial/no-effective-data, not success-looking activation.
- UI should show "imported 0 usable rows" as a blocker/warning, not a normal success.

### F4 - Messy Downtime AI Mapping

Result: FAIL.

Input:

```text
13_excel_hardening_messy_downtime_no_id.xlsx
description: Stop Log raw has MC, Ngay su co, Stop Min, Ly do; README is notes only
```

Observed:

```text
preview: block_count=4, warn_count=7
AI map: block_count=4, warn_count=7
commit: HTTP 200
imported_tables={}
dropped_total=3
skipped fact_downtime missing downtime_id, machine_code, incident_date
```

Product issue:

- The premium AI mapping path did not improve over deterministic mapping.
- It did not ignore README.
- It did not synthesize `downtime_id`.
- It did not preserve/derive required machine/date fields through commit.
- It activated the import while importing zero rows.

Recommended DoD:

- AI mapping should be able to produce deterministic derived columns for:
  - `downtime_id`: stable synthetic id from file/sheet/row hash.
  - `reason_code`: normalized from `Ly do` or left nullable only if schema allows it.
  - `incident_date`: parsed from `Ngay su co`.
  - `machine_code`: mapped from `MC`.
- README/note-only sheets should be excluded from committable table candidates.
- If AI mapping cannot reduce blockers, the UI should say so explicitly and not imply the user can proceed normally.

### F5 - Data Coverage / Starter Questions

Result: FAIL.

After restoring the full valid mechanical dataset, readiness returns true:

```json
{"is_ready": true, "template_applied": true, "has_data": true, "missing_steps": []}
```

But `/api/orgs/current/data-coverage` still reports 10/10 starter questions locked.

Root symptom:

```text
fact_production_run null_required_columns: machine_code, sku
fact_downtime null_required_columns: machine_code
fact_sales_order null_required_columns: sku, customer_code
```

These are source/import columns. The normalized Postgres facts use runtime foreign keys such as `machine_id`, `product_id`, and `customer_id`.

Severity: P1 UX/readiness, with possible P0 if it blocks onboarding.

Recommended DoD:

- Data coverage must evaluate the actual runtime schema for the active connector.
- For Postgres normalized facts, coverage should use id columns and joinable dimensions.
- Starter-question unlock should match what the SQL planner can actually answer.

### F6 - RAG Document File Support

Result: PASS for DOCX/PDF, WARN for PPTX/XLSX.

Observed:

```text
06_rag_sop_bao_tri_cnc.docx -> accepted
07_rag_bao_gia_gia_cong_co_khi.pdf -> accepted
08_rag_pitch_deck_nang_luc_san_xuat.pptx -> 400 unsupported
09_rag_quality_control_plan.xlsx -> 400 unsupported
```

Error copy:

```text
Dinh dang file khong ho tro. Chi chap nhan: .docx, .md, .pdf, .txt.
```

Product implication:

- MarkItDown is installed/enabled, but the RAG document upload route still does not accept PPTX/XLSX.
- If ORCA positions MarkItDown as broad office-file ingestion, this route needs extension beyond PDF/DOCX/TXT/MD.

Recommended DoD:

- Decide whether PPTX/XLSX are in scope for RAG now.
- If yes, add route allowlist + conversion tests for `.pptx` and `.xlsx`.
- If no, update UI copy so users do not expect those files to work.

### F7 - SQL Deterministic Coverage + Latency

Result: functional PASS with latency WARNs.

Questions tested:

```text
Workspace hien co nhung bang du lieu nao va moi bang co bao nhieu dong?
May nao co downtime nhieu nhat trong thang 5/2026?
San luong thuc te so voi ke hoach theo may trong thang 5/2026
Top khach hang theo doanh thu hien tai
Top SKU theo doanh thu va bien loi nhuan gop
Khach hang nao dang no qua 60 ngay va tong gia tri la bao nhieu?
Gia tri WIP hien tai la bao nhieu? SKU nao dang co luong hang do dang lon nhat?
```

Good:

- Production, downtime, customer, SKU margin, and inventory/WIP questions routed through analytics and returned structured tables.
- Top customer and SKU margin results were correct on the test dataset.

Warnings:

```text
Q1 table catalog/counts: first table ~6.7s, final ~11.5s
Q2 downtime by machine: first table ~3.1s
Q6 AR >60 days: first table ~5.8s, row_count=0
```

Assessment:

- The target for deterministic SQL is first table `<1s P50`, `<2s P95`.
- Some deterministic/generic paths still exceed that by a lot on local.
- Q6 no-row may be data-valid if the test file has no AR >60 rows, but latency is still too high for a no-row deterministic answer.

Recommended DoD:

- Add per-query trace to identify why Q1/Q2/Q6 table events are delayed. They should not need LLM.
- Ensure table-first SSE is emitted before insight/chart work for every deterministic path, including generic/catalog and no-row paths.
- Add mechanical KPI cards for volume, OEE, downtime, WIP/inventory, inventory days/turnover, AR aging and gross margin; current KPI card heuristics are still too financial-only.

### F8 - RAG Quality + Latency

Result: PASS with one latency WARN.

Questions tested:

```text
Theo SOP bao tri CNC, khi downtime vuot nguong do thi can lam gi?
Trinh bay MOQ, don gia, VAT va lead time trong bao gia thanh bang
Dieu khoan thanh toan trong bao gia gia cong co khi la gi?
```

Observed:

```text
SOP red downtime: PASS
Quote MOQ/VAT/lead-time table: PASS accuracy, final ~4.66s
Quote payment terms only: PASS, final ~1.47s
```

Important evidence:

- The standalone RAG query for payment terms correctly answers:

```text
dat coc 40% khi xac nhan PO, 60% con lai trong vong 15 ngay sau nghiem thu
```

This proves the later fusion failure is not a retrieval failure.

Recommended DoD:

- Keep the table rendering behavior for quote questions.
- Tune quote-table answer budget/caching so final answer stays under `<4s` more reliably.

### F9 - SQL+RAG Fusion

Result: PARTIAL / NOT MERGE READY.

Questions tested:

```text
Ket hop top khach hang theo doanh thu voi dieu khoan thanh toan trong bao gia, rui ro van hanh/thanh toan can luu y la gi?
Ket hop SKU hien co voi bao gia gia cong co khi, san pham nao can chu y nhat ve lead time, MOQ va bien loi nhuan?
Dua tren du lieu doanh thu SKU va SOP bao tri CNC, ORCA nen uu tien kiem soat san pham/may nao neu muon giam rui ro giao hang?
May downtime nhieu nhat thang 5/2026 co lien quan gi den nguong do trong SOP bao tri CNC?
```

Observed:

```text
FUSION1: FAIL accuracy; hybrid route works, but answer misses 40/60/15 payment term evidence.
FUSION2: WARN/P1; intent says hybrid but response degraded to RAG/document_lookup with no SQL table, so margin evidence is weak/missing.
FUSION3: PASS accuracy, WARN latency; table ~0.38s, RAG ~0.67s, final ~6.99s.
FUSION4: FAIL routing; question asks downtime machine + SOP threshold but routed RAG-only, so it missed Makino SQL evidence.
```

Key conclusion:

- Fusion is not greenfield and it is routing many questions correctly.
- The remaining problem is consistency:
  - sometimes synthesis ignores retrieved RAG facts;
  - sometimes hybrid intent degrades to RAG-only;
  - sometimes document keywords overpower the SQL side;
  - fusion final answers are too slow.

Recommended DoD:

- Add exact regression questions for FUSION1-FUSION4.
- Fusion prompt input should include a structured evidence checklist:
  - required SQL facts;
  - required RAG facts;
  - must-answer items derived from the question.
- If `hybrid_mode=true`, final response must expose both legs or explicitly say why one leg failed.
- Add a guardrail: if standalone RAG contains a directly requested fact, fusion cannot claim the fact is missing.
- Optimize final synthesis latency; streaming first table/source is good, but final should land `<5s`.

### F10 - Web Search Toggle Semantics

Result: FAIL for off-toggle authority, PASS for explicit auto route.

Cases:

```text
WEB1: question has "tin tuc moi nhat", web_search_mode=off
WEB2: same question, web_search_mode=auto
WEB3: internal fusion question, web_search_mode=off
```

Observed:

```text
WEB1: FAIL - routed to web_company_fusion despite mode=off, first web event ~14.4s
WEB2: PASS route - explicit auto web search worked, first web event ~15.3s
WEB3: PASS route but latency WARN - stayed SQL+RAG, no web event, final ~11.5s
```

Why this matters:

- A user/admin-visible "Web off" toggle should prevent external web search.
- Current backend keyword override makes `off` non-authoritative for questions containing web keywords.
- This can create unexpected cost/latency and a privacy/product-trust issue.

Recommended DoD:

- Interpret `web_search_mode=off` as hard off.
- If product wants keyword auto-activation, use a separate mode such as `auto` only when the UI toggle is enabled.
- Add test:

```text
web_search_mode=off + "tin tuc moi nhat..." -> must not emit web_sources and must not return web_company_fusion.
web_search_mode=auto + same question -> may emit web_sources.
```

### F11 - Feedback Endpoint

Result: PASS for positive feedback API smoke.

Codex tested only positive feedback to avoid creating noisy rows in the external dislike Google Sheet:

```text
POST /api/feedback rating=up -> 200
repeat same query_id rating=up -> 200
```

Recommended follow-up:

- Keep previous prod dislike/export tests as the source of truth for negative feedback sheet append.
- Add a backend unit test around idempotency/export trigger:
  - first downvote inserts and schedules export;
  - duplicate downvote does not append a second sheet row.

## CTO Merge Recommendation After Expanded Smoke

Do not merge yet.

Minimum required before CTO merge:

1. Fix cache invalidation/dataset-versioning after import.
2. Fix messy downtime AI mapping or clearly mark it not supported and block zero-row commit.
3. Fix data coverage/readiness for normalized Postgres facts.
4. Fix fusion evidence use for payment terms and hybrid degradation.
5. Make `web_search_mode=off` authoritative.
6. Add regression tests for:
   - import file/files/files[] upload shapes;
   - cache invalidation after import;
   - messy downtime AI map;
   - data coverage after valid full import;
   - fusion FUSION1-FUSION4;
   - web off-toggle hard guard.
