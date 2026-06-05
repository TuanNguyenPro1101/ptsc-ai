# Prod Smoke Test — Growth Paid Mechanical Flow

Date: 2026-06-05  
Environment: Production  
Frontend: https://orca.thegeng.com  
Backend: https://api.orca.thegeng.com  
Tester account: `langtu198@gmail.com`  
Tier under test: Growth paid / superadmin  
Template focus: mechanical/manufacturing

## Deploy Context

CTO reported production deploy is live:

- Railway backend `orca_ai / production / orca-ai`: active deployment `7d672abe`, commit `142e87f`, health `/api/health` returns 200.
- Vercel frontend production deploy is READY and timestamp matches the v7 push.
- Prod flags:
  - `MARKITDOWN_ENABLED=true`
  - `AI_EXCEL_IMPORT_ENABLED=true`
  - `AI_EXCEL_IMPORT_TIERS` unset, default `growth,business`
  - `WEB_SEARCH_AGENT_ENABLED`, `WEB_FUSION_ENABLED`, `FIRECRAWL_ENABLED` unset/OFF

## Test Files

Local mock files were generated under:

`/Users/zik/Desktop/orca_test_files`

Relevant files used so far:

- `01_excel_sach_mechanical_master_data.xlsx`
- `02_excel_sach_operations_may_2026.xlsx`
- `03_excel_sach_sales_ar_may_2026.xlsx`
- `04_excel_messy_shopfloor_daily_report.xlsx`

## Phase 1 — App Access / Growth Workspace Smoke

Status: PASS with non-app console noise

Observed:

- User can access production app.
- Basic workspace/API calls return OK.
- Console shows:

```text
onboarding.js:48 Uncaught (in promise) TypeError:
Cannot read properties of undefined (reading 'getImageNode')
```

Assessment:

- Stack trace points to `onboarding.js` and `content-script.js`, likely injected by a browser extension or onboarding script.
- Not currently considered an ORCA app blocker because the app loads and no ORCA asset stack/request failure was observed.

Follow-up:

- Retest in clean Chrome profile/Incognito if the error appears to affect UI actions.

## Phase 2 — Clean Excel Import

### 2A. Multi-file deterministic preview

Status: FAIL / BLOCKED

Action:

- Uploaded 3 clean Excel files together:
  - `01_excel_sach_mechanical_master_data.xlsx`
  - `02_excel_sach_operations_may_2026.xlsx`
  - `03_excel_sach_sales_ar_may_2026.xlsx`
- Used description:

```text
Dữ liệu test công ty cơ khí SMB tháng 5/2026. File master gồm máy, SKU, khách hàng, BOM. File operations gồm sản lượng, downtime, tồn kho. File sales gồm đơn hàng, hóa đơn và công nợ. Dùng để test deterministic import cho template mechanical/manufacturing.
```

Observed:

- `POST /api/orgs/current/data/import-preview` returns 422.
- Response:

```json
{
  "detail": [
    {
      "type": "list_type",
      "loc": ["body", "files"],
      "msg": "Input should be a valid list",
      "input": {
        "filename": "03_excel_sach_sales_ar_may_2026.xlsx",
        "size": 13793,
        "headers": {
          "content-disposition": "form-data; name=\"files\"; filename=\"03_excel_sach_sales_ar_may_2026.xlsx\"",
          "content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        }
      }
    }
  ]
}
```

Assessment:

- File content is not the cause. Validation fails before route logic.
- FastAPI/Pydantic is treating multipart field `files` as a single upload object while the endpoint expects `list[UploadFile]`.
- Backend should parse multipart upload fields manually instead of relying on automatic `list[UploadFile] | None` validation.

Required fix:

- Apply general multipart parsing fix to:
  - `/api/orgs/current/data/import-preview`
  - `/api/orgs/current/data/import-ai-map`
  - `/api/orgs/current/data/import`
- Support all client shapes:
  - `file`
  - repeated `files`
  - `files[]`

### 2B. Single-file clean import workaround

Status: PASS with expected partial-import behavior

Action:

- Uploaded only `01_excel_sach_mechanical_master_data.xlsx`.
- Clicked `Kiểm tra file`.
- Then clicked AI mapping.
- Then committed import.

Observed:

- Deterministic preview: `2 block / 7 warn`
- After AI mapping: `1 block / 5 warn`
- Commit succeeded.

Assessment:

- Single-file import path is usable.
- Remaining block/warn did not prevent commit because partial commit behavior is accepted by owner/CTO.
- Do not treat "commit with remaining block/warn" as a bug unless future CTO decision changes partial-commit semantics.

## Phase 3 — Premium AI Excel Import

### 3A. Messy shopfloor workbook

Status: TECHNICAL PASS, PRODUCT BEHAVIOR FAIL

Action:

- Uploaded `04_excel_messy_shopfloor_daily_report.xlsx`.
- Used description explaining aliases:

```text
File này là báo cáo shopfloor thô tháng 5/2026 từ tổ sản xuất và bảo trì. Header không theo schema chuẩn. MC là mã máy, Ngay SX/Ngay su co là ngày sản xuất hoặc ngày sự cố, Target là planned_qty, Output là actual_qty, NG là defect_qty, Stop Min là downtime hoặc duration, Ly do là reason_code/reason_desc. Dùng AI để map vào template mechanical/manufacturing.
```

Observed:

- Initial preview: `6 block / 8 warn`
- After clicking AI mapping: still `6 block / 8 warn`
- Console/network shows 200 responses, so routes and entitlement are alive.
- Commit is blocked.
- UI shows high table confidence for:
  - `May 2026 Output` -> `fact_production_run`
  - `Stop Log raw` -> `fact_downtime`
  - `README` -> mapped with lower confidence
- Recognized table summary still shows 0 rows for canonical tables.
- Block examples:
  - `fact_production_run` missing required `run_id`
  - `fact_downtime` missing required `downtime_id`
  - `fact_downtime` also reports missing `machine_code`, `incident_date`, `duration_minutes` for one mapping path
  - core tables such as `dim_product`, `dim_customer`, `fact_sales_order` reported missing for workspace readiness

Assessment:

- Growth entitlement and `/import-ai-map` route are working.
- AI mapping did not improve the realistic messy shopfloor import.
- Current AI Import Agent appears to be mapping-only; it does not synthesize required IDs or make preview merge-aware with already imported workspace data.

Required product fixes:

- Add transform layer for synthetic required IDs:
  - Generate `run_id` when missing, for example from date + machine + shift + row.
  - Generate `downtime_id` when missing, for example from date + machine + row.
- Make preview/import merge-aware with active workspace dataset:
  - If `dim_machine`, `dim_product`, `dim_customer` already exist in the workspace, do not block append-only operation files just because the current upload does not include master sheets.
- Improve error copy:
  - Distinguish "this file is missing master data" from "workspace is missing master data".
  - If AI cannot create required IDs in current version, show that explicitly.
- Investigate why the AI-mapped `fact_downtime` path still reports missing `machine_code`, `incident_date`, `duration_minutes` despite source aliases being present.

### 3B. Messy sales export workbook

Status: TECHNICAL PASS, PRODUCT PARTIAL PASS WITH UX GAP

Action:

- Uploaded `05_excel_messy_sales_export.xlsx`.
- Used description explaining aliases:

```text
File này là export đơn hàng từ kế toán. SO No là order_id, Ngay dat là order_date, KH là customer_code, Ma hang là sku, QTY là qty, Don gia là unit_price, CK % là discount_pct, Doanh thu là revenue, Gia von là cogs, Kenh là channel, Trang thai là status.
```

Observed:

- Initial preview: `1 block / 33 warn`
- After clicking AI mapping: still `1 block / 33 warn`
- Commit succeeded.
- UI warning panel shows many rows will be skipped:
  - `fact_sales_order`: SKU values such as `SKU-GEAR-02` and `SKU-ASM-04` not found in `dim_product.sku`.
  - `24/24 dòng (100%)` of `fact_sales_order` will be skipped due to missing FK references.
  - `fact_invoice` and `fact_ar_aging` have no real rows in the current upload.
- After commit, Workspace data card shows:

```text
Dữ liệu Excel
Import gần nhất: 2026-06-05 · canonical_commit
```

Assessment:

- Growth entitlement, AI-map route, and commit route are technically working.
- The messy sales file can reach commit, but commit may import little/no fact data because all sales rows are skipped by FK mismatch.
- AI mapping did not reduce blocker/warn count.
- The current UI does not clearly tell the user which original file was imported after ORCA canonicalized/adjusted it.

Required UX fix:

- After preview/AI mapping/commit, show the original source filename(s), not only `canonical_commit`.
- Add a clear tag/badge when AI mapping was used, for example:
  - `05_excel_messy_sales_export.xlsx`
  - `AI mapping`
  - `canonicalized by ORCA`
- Workspace data card should display something like:

```text
Import gần nhất: 2026-06-05 · 05_excel_messy_sales_export.xlsx · AI mapping
```

- For multi-file imports, show a compact source list or count:

```text
Import gần nhất: 2026-06-05 · 3 files · AI mapping
```

- Commit summary should call out when `0 valid fact rows` were imported despite successful partial commit, so user does not confuse a successful commit with useful imported data.

## Phase 4 — SQL Mechanical/Manufacturing

### 4.1. Dataset health / row-count queries

Status: PARTIAL PASS

Setup:

- Due to the multi-file upload bug, tester re-uploaded/committed `01_excel_sach_mechanical_master_data.xlsx` only.
- Active workspace dataset has master/dimension data, but no fact rows.

Query 1:

```text
Workspace hiện có những bảng dữ liệu nào và mỗi bảng có bao nhiêu dòng?
```

Observed:

- App returns a correct table/catalog-style result.
- Workspace data tab shows:
  - `dim_machine`: 5 rows
  - `dim_product`: 6 rows
  - `dim_bom`: 5 rows
  - `dim_customer`: 4 rows
  - `fact_production_run`: 0 rows
  - `fact_downtime`: 0 rows
  - `fact_inventory_on_hand`: 0 rows
  - `fact_sales_order`: 0 rows
  - `fact_invoice`: 0 rows
  - `fact_ar_aging`: 0 rows
- Narrative correctly says workspace has 10 tables, dimension tables have data, and all fact tables currently have 0 rows.
- App also correctly flags abnormality: fact row counts are 0 while dimension tables are populated.

Assessment:

- Table/catalog query path works.
- The response is truthful and does not hallucinate fact data.

Query 2:

```text
Tóm tắt dữ liệu đã import hiện tại: máy, sản phẩm, khách hàng và đơn hàng có gì?
```

Observed:

- App returns:

```text
Không có dữ liệu để hiển thị.
```

Assessment:

- This is a product/SQL-routing gap.
- The workspace does have useful imported dimension data (`dim_machine`, `dim_product`, `dim_customer`, `dim_bom`), so a summary query should not collapse to "no data".
- Correct behavior should summarize available master data and explicitly state that order/fact data is currently empty.

Required fix:

- Improve planner/summary handling for partial datasets:
  - If dimension tables have rows but fact tables are empty, answer from dimensions where relevant.
  - For mixed query "máy, sản phẩm, khách hàng và đơn hàng", return a structured partial summary:
    - Machines: 5
    - Products/SKUs: 6
    - Customers: 4
    - Orders: 0 / not imported yet
  - Do not return generic "Không có dữ liệu để hiển thị" when at least some requested entities are present.
- Add regression test for dimension-only mechanical workspace summary.

### 4.2. Dimension table SQL queries

Status: PASS with minor insight/label polish needed

Query 1:

```text
Liệt kê các máy sản xuất hiện có, line sản xuất và công suất mỗi giờ
```

Observed:

- App returns 5 rows from `dim_machine`.
- Result table includes machine name, production line, and capacity per hour:
  - AIDA NC1 Press 110T — LINE-B — 120
  - Assembly Cell 01 — LINE-C — 75
  - Fiber Laser 3kW — LINE-B — 58
  - Haas ST-20 CNC Lathe — LINE-A — 42
  - Makino V33 CNC Mill — LINE-A — 36
- Insight panel identifies AIDA NC1 Press 110T as highest capacity.
- Source shown: `dim_machine`.

Assessment:

- Dimension SQL query path works for machines.
- Answer is truthful and grounded in imported dimension data.
- Minor polish: insight phrase "cơ cấu hiệu quả chưa phân tán đều" is generic for a capacity listing; better copy would say capacity is concentrated in press/assembly machines and not over-interpret efficiency.

Query 2:

```text
Danh sách SKU hiện có, nhóm sản phẩm, unit cost và unit price
```

Observed:

- App returns 6 rows from `dim_product`.
- Result table includes SKU, product name, category, unit cost, unit price, and SKU status:
  - `RM-AL6061-02` — Aluminum billet 6061 — raw_material — unit cost 64k VND — unit price 0
  - `RM-SS304-01` — Stainless steel bar 304 — raw_material — unit cost 72k VND — unit price 0
  - `SKU-ASM-04` — Motor mount assembly — sub_assembly — unit cost 185k VND — unit price 285k VND
  - `SKU-BRKT-03` — Bracket stamped steel — finished_good — unit cost 42k VND — unit price 76k VND
  - `SKU-GEAR-02` — Gear housing aluminum — finished_good — unit cost 128k VND — unit price 198k VND
  - `SKU-SHAFT-01` — Precision shaft inox 304 — finished_good — unit cost 95k VND — unit price 145k VND
- Insight panel identifies `SKU-ASM-04` as highest unit cost.
- Source shown: `dim_product`.

Assessment:

- Dimension SQL query path works for SKUs/products.
- Answer is grounded and useful enough for pilot.
- Minor label/copy polish:
  - Column label appears as `unit chi phí`; should be `unit cost`, `chi phí đơn vị`, or `giá vốn đơn vị`.
  - Insight says "cơ cấu hiệu quả chưa phân tán đều", which is not very meaningful for a SKU master list.

Required follow-up:

- Add copy/insight polish for dimension-only list queries:
  - Avoid over-interpreting a simple master-data list as an efficiency/concentration analysis.
  - Use natural Vietnamese labels for common fields: `unit_cost`, `unit_price`, `capacity_per_hour`.
  - Prefer concise summary: "Có 5 máy, công suất cao nhất là AIDA NC1 Press 110T (120/h)." / "Có 6 SKU; raw material có unit price 0 vì không bán trực tiếp."

### 4.3. Sales fact queries

Status: ACCURACY PASS, UX COPY GAP

Queries:

```text
Top khách hàng theo doanh thu hiện tại
```

```text
Top SKU theo doanh thu và biên lợi nhuận gộp
```

Observed:

- Both queries return:

```text
Không có dữ liệu để hiển thị.
```

Assessment:

- This is accurate for the current test dataset because only `01_excel_sach_mechanical_master_data.xlsx` was successfully imported.
- Current row counts show `fact_sales_order = 0`, so there is no revenue or gross margin fact data to aggregate.
- This should not be counted as a numerical/planner hallucination bug.
- UX gap: response is too generic. User should be told which required table/data is missing.

Expected behavior:

- Return a helpful no-data explanation:
  - "Chưa có dữ liệu đơn hàng/doanh thu (`fact_sales_order` = 0 dòng), nên ORCA chưa thể xếp hạng khách hàng/SKU theo doanh thu."
  - "Workspace hiện mới có master data: `dim_customer`, `dim_product`, `dim_machine`, `dim_bom`."
  - "Hãy import sales/order fact data để chạy câu hỏi này."

### 4.4. Production/downtime fact queries

Status: BLOCKED BY IMPORT PIPELINE

Queries:

```text
Máy nào có downtime nhiều nhất trong tháng 5/2026?
```

```text
Sản lượng thực tế so với kế hoạch theo máy trong tháng 5/2026
```

Observed:

- Both queries return:

```text
Không có dữ liệu để hiển thị.
```

Initial assessment before operations import:

- This is accurate for the current test dataset because `fact_downtime = 0` and `fact_production_run = 0`.
- File `01_excel_sach_mechanical_master_data.xlsx` only contains master/dimension tables; it does not contain operations facts.
- This should be considered an expected no-data response, not an SQL accuracy failure.
- UX gap is the same as Phase 4.3: the app should explain which fact tables are missing instead of returning a generic no-data message.

Expected behavior:

- For downtime:
  - "Chưa có dữ liệu downtime (`fact_downtime` = 0 dòng), nên chưa thể xếp hạng máy theo downtime."
- For production plan vs actual:
  - "Chưa có dữ liệu sản lượng (`fact_production_run` = 0 dòng), nên chưa thể so sánh planned_qty và actual_qty."
- Suggest next import:
  - `02_excel_sach_operations_may_2026.xlsx` once multi-file or single-file append path works.

Retest with operations file:

- Uploaded `02_excel_sach_operations_may_2026.xlsx` as a single-file append because multi-file upload is currently broken.
- Preview produced approximately `340 warn`, making the warning/block list too long to use comfortably.
- Warning panel reports:
  - `dim_machine`: no real rows in current upload
  - `dim_product`: missing required core data
  - `dim_customer`: missing required core data
  - many FK mismatches, for example `MC-CNC-01` not found in `dim_machine.machine_code`
  - many rows will be skipped:
    - `fact_production_run`: 120 rows
    - `fact_downtime`: 73 rows
    - `fact_inventory_on_hand`: 20 rows
  - total: `213 dòng` will be skipped due to FK mismatch.
- Completed import and clicked `Trải nghiệm ngay`.
- Workspace readiness still shows:
  - `Workspace chưa setup xong`
  - missing: `Import dữ liệu`
  - `Template: done`
  - `Data: pending`
- Re-asked:

```text
Máy nào có downtime nhiều nhất trong tháng 5/2026?
```

```text
Sản lượng thực tế so với kế hoạch theo máy trong tháng 5/2026
```

- Both still return:

```text
Không có dữ liệu để hiển thị.
```

Updated assessment:

- This is not an SQL planner failure yet. The production/downtime fact rows never became usable.
- Root cause is import pipeline/preview/commit not being merge-aware with existing active workspace data:
  - `01_excel_sach_mechanical_master_data.xlsx` already imported `dim_machine`, `dim_product`, `dim_customer`.
  - When appending `02_excel_sach_operations_may_2026.xlsx`, FK validation still checks only dimensions present in the current upload/canonical preview, not active workspace dimensions.
  - Result: valid operation facts are skipped even though referenced dimension rows exist in the workspace.
- Workspace readiness remains `Data: pending` after commit, likely because committed fact row counts are still 0 due to skipped rows.

Required fixes:

- Make append imports validate FK references against the union of:
  - current upload canonical dimensions, and
  - active workspace dataset dimensions.
- When committing append fact files, preserve/merge existing dimensions instead of requiring each upload to contain all core dimensions.
- After commit, readiness should use active dataset row counts, not only the latest canonical commit artifact.
- Add a compact import outcome summary:
  - rows detected
  - rows imported
  - rows skipped
  - top skip reasons
  - whether skip is due to missing current-file dimensions vs missing workspace dimensions.
- Add a collapsible warning UI:
  - show summary counts by severity/table/reason by default
  - expand details only on user click
  - cap initially rendered warning rows to avoid 300+ row wall.

### 4.5. Retest with full single-workbook dataset

Status: PARTIAL PASS, IMPORT/API STABILITY GAP

Setup:

- Created and uploaded a single all-in-one workbook to bypass current multi-file and append-import issues:

```text
10_excel_chuan_full_mechanical_manufacturing_may_2026.xlsx
```

- Workbook contains all mechanical/manufacturing tables in one file:
  - dimensions: machines, products, BOM, customers
  - facts: production runs, downtime, inventory, sales orders, invoices, AR aging

Import observed:

- Step 2 preview recognized 11 sheets:
  - all core sheets show high mapping confidence (`100%`) except `README` (`66%`)
  - UI summary shows `4 block / 4 warn`
  - commit state says `Được phép khi xác nhận replace`
- AI mapping was attempted 4 times and failed/canceled each time.
- Network shows repeated `import-ai-map` fetches canceled after about 20 seconds:

```text
import-ai-map (canceled) fetch ~20.00s
```

- Step 3 commit/action then showed API connection timeout/fallback error:

```text
Không thể kết nối tới máy chủ API. Đã thử:
https://api.orca.thegeng.com/api, /api, https://orca.thegeng.com:8000/api,
https://orca.thegeng.com:8010/api, http://127.0.0.1:8000/api,
http://localhost:8000/api, http://127.0.0.1:8010/api, http://localhost:8010/api
(signal timed out)
```

- After browser refresh, import page still showed the same preview state.
- Subsequent SQL queries indicate at least some data from the full workbook became queryable, especially sales/product facts.

Assessment:

- The import flow has an API/client timeout stability problem for larger workbooks.
- AI mapping should probably be disabled or hidden when deterministic mapping is already 100% for core sheets, or it should stream/progress for long-running calls instead of repeated 20s canceled requests.
- The API fallback error is confusing on production because it lists localhost and alternate ports after a prod timeout. Production UX should not show local fallback URLs to users.
- Need to verify whether the commit truly completed or whether only a stale/previous dataset was active. Sales query success suggests some fact data is active, but the UI/commit confirmation path was ambiguous.

SQL retest results:

#### Query 1 — downtime

```text
Máy nào có downtime nhiều nhất trong tháng 5/2026?
```

Observed:

- App returns:

```text
Không có dữ liệu để hiển thị.
```

Assessment:

- Fail for the full workbook retest, because the test workbook includes `fact_downtime`.
- Possible causes:
  - `fact_downtime` rows were not committed despite mapping confidence 100%.
  - planner/query path for downtime is still not reading the imported downtime table.
  - active dataset after timeout may be partial/stale.

Required fix:

- Verify commit result row counts after replace import and surface them in UI.
- Add backend/observability trace for which tables were actually committed.
- Add regression test for mechanical downtime query after importing a full workbook containing `fact_downtime`.

#### Query 2 — production actual vs plan

```text
Sản lượng thực tế so với kế hoạch theo máy trong tháng 5/2026
```

Observed:

- App returns an analysis, but it is not the requested view.
- It says:

```text
Kết quả hiện cho thấy 2026-05 đang dẫn đầu về OEE (hiệu suất thiết bị)
(hiệu suất thiết bị) với 0,53.
```

- Sources: `dim_machine`, `fact_production_run`.

Assessment:

- The query is misrouted/misinterpreted.
- User asked for actual vs planned output by machine in May 2026.
- App answered OEE by month and repeats label "hiệu suất thiết bị" twice.
- This is a planner/metric-selection issue, not merely insight wording.

Expected behavior:

- Return a table by machine:
  - machine name/code
  - planned_qty
  - actual_qty
  - attainment %
  - variance
- Optional insight: identify machines below plan and likely contributors.

Required fix:

- Improve mechanical planner intent for "sản lượng thực tế so với kế hoạch theo máy" to route to production actual-vs-plan, not monthly OEE.
- Add regression test for this exact Vietnamese query.
- Fix duplicate display label for OEE.

#### Query 3 — customer revenue

```text
Top khách hàng theo doanh thu hiện tại
```

Observed:

- App returns 4 customers with revenue and order count:
  - Samsung Supplier Center — `337,45 triệu đồng` — 13 orders
  - Honda VN Vendor Hub — `185,58 triệu đồng` — 9 orders
  - Kita Precision Trading — `162,85 triệu đồng` — 7 orders
  - An Phat Industrial Supply — `153,21 triệu đồng` — 7 orders
- Sources: `dim_customer`, `fact_sales_order`.

Assessment:

- PASS.
- Sales/customer fact query works after the full workbook test.
- Insight remains somewhat generic ("cơ cấu hiệu quả chưa phân tán đều") but the data table is useful and grounded.

#### Query 4 — SKU revenue and gross margin

```text
Top SKU theo doanh thu và biên lợi nhuận gộp
```

Observed:

- App returns 4 SKU/product rows with revenue, gross profit, gross margin %, and total quantity:
  - Gear housing aluminum — `315,93 triệu đồng` revenue — `100,89 triệu đồng` gross profit — `31,90%`
  - Motor mount assembly — `268,87 triệu đồng` revenue — `87,57 triệu đồng` gross profit — `32,60%`
  - Precision shaft inox 304 — `149,12 triệu đồng` revenue — `46,52 triệu đồng` gross profit — `31,20%`
  - Bracket stamped steel — `105,17 triệu đồng` revenue — `45,53 triệu đồng` gross profit — `43,30%`
- KPI cards show:
  - total revenue `839,08 triệu đồng`
  - profit `280,5 triệu đồng`
- Sources: `dim_product`, `fact_sales_order`.

Assessment:

- PASS.
- SKU revenue/gross-margin query works and is useful for pilot.
- Insight/action suggestion is still generic but acceptable for now.

Summary of full-workbook retest:

- Import/AI-map: unstable for larger workbook; repeated 20s canceled AI map and prod API timeout UX.
- Sales SQL: pass.
- SKU margin SQL: pass.
- Downtime SQL: fail/no-data despite workbook containing downtime.
- Production actual-vs-plan SQL: fail/misrouted to monthly OEE.

## Phase 5 — RAG + MarkItDown

### 5.1. Document upload support

Status: PARTIAL PASS

Action:

- Attempted to upload RAG test files:
  - `06_rag_sop_bao_tri_cnc.docx`
  - `07_rag_bao_gia_gia_cong_co_khi.pdf`
  - `08_rag_pitch_deck_nang_luc_san_xuat.pptx`
  - `09_rag_quality_control_plan.xlsx`

Observed:

- `06_rag_sop_bao_tri_cnc.docx` upload/index appears successful.
- `07_rag_bao_gia_gia_cong_co_khi.pdf` upload/index appears successful.
- `08_rag_pitch_deck_nang_luc_san_xuat.pptx` and `09_rag_quality_control_plan.xlsx` appear unsupported or could not be uploaded/indexed through the current UI/API.
- During/after upload, one `health` request appears red/canceled in DevTools:

```text
health (canceled) fetch 0.0 kB ~8.00 s
```

- Other `health` requests around the same time return 200.

Assessment:

- DOCX and PDF RAG ingestion works enough for user-facing retrieval.
- PPTX/XLSX RAG support is not aligned with the MarkItDown objective. Since MarkItDown local can support Office/Excel-style document normalization, ORCA should either support these formats or show a clear unsupported-format message.
- The canceled `health` request is likely a frontend polling/abort/timeout artifact during indexing rather than confirmed backend downtime, because subsequent health calls return 200. Still worth monitoring.

Required fixes / follow-up:

- Align RAG upload allowlist with local MarkItDown-supported formats:
  - DOCX
  - PDF
  - PPTX
  - XLSX
  - CSV/HTML/TXT if product scope allows
- If a file type is intentionally unsupported, show explicit UI copy before upload attempt.
- Avoid alarming "health red" UX during long document indexing:
  - keep health polling from surfacing canceled requests as product health failure
  - or show "indexing in progress" separately from backend health.

### 5.2. RAG answer quality — quotation terms

Status: PASS with minor source/UX polish

Query:

```text
Tóm tắt các điều khoản chính trong báo giá gia công cơ khí đã upload
```

Observed:

- App returns a strong structured answer from the uploaded quote.
- Answer includes:
  - Quotation `#ACME-Q-2026-058`
  - Prepared for `ORCA Pilot Manufacturing`
  - validity until `30/06/2026`
  - VAT `8%`
  - payment terms `40%` deposit and `60%` within `15 days` after acceptance
  - delivery/incoterms note and `1,800,000 VND/chuyến` shipping fee under 120m VND
  - drawing change resets lead time
  - item table with MOQ, unit price, lead time, notes:
    - Precision shaft inox 304 — 200 pcs — 145,000 VND/pcs — 10-12 days
    - Gear housing aluminum — 120 pcs — 198,000 VND/pcs — 12-15 days
    - Bracket stamped steel — 500 pcs — 76,000 VND/pcs — 7-9 days
    - Motor mount assembly — 80 sets — 285,000 VND/set — 15-18 days
- Answer includes useful insight:
  - Motor mount assembly has longest lead time.
  - Payment milestone is tied to acceptance.
  - Drawing change may create schedule risk.
- Sources shown:
  - `[1]` `07 rag bao gia gia cong co khi` with `_tables` marker, labeled `Nguồn chính`
  - `[2]` `07 rag bao gia gia cong co khi`
  - `[3]` `06 rag sop bao tri cnc`

Assessment:

- RAG answer synthesis quality is good for pilot.
- Table rendering works.
- Citations are present and mostly useful.
- The answer is grounded in the quote and does not hallucinate obvious unsupported totals.
- Minor source/UX polish:
  - Duplicate source entries `[1]` and `[2]` both point to the same PDF; this is understandable because one is table extraction, but UI should group or label them clearly.
  - Source display names drop separators/extensions (`07 rag bao gia gia cong co khi`) and show temp-like ids (`tmp...`); should prefer original filename with extension.
  - Source `[3]` SOP appears as a lower-priority related source even though the query asks specifically about quote terms; not harmful, but source ranking could be tighter.

Required polish:

- Group table and text chunks from the same file under one source card where possible:
  - `07_rag_bao_gia_gia_cong_co_khi.pdf`
  - badges: `table extraction`, `text`
- Preserve original filename/extension in source cards.
- Keep related but less relevant documents collapsed below quote sources.

### 5.3. RAG answer quality — SOP downtime red threshold

Status: PASS with minor source ranking polish

Query:

```text
Theo SOP bảo trì CNC, khi downtime vượt ngưỡng đỏ thì cần làm gì?
```

Observed:

- App returns a correct answer from `06_rag_sop_bao_tri_cnc.docx`.
- Answer identifies red threshold as:
  - `> 45 phút` or repeated across `2 ca`
- Answer lists the correct procedure:
  1. Production lead records `machine_code`, `shift`, `reason_code`, and actual description within 15 minutes.
  2. Maintenance team checks tooling, sensor, spindle load, and input material condition.
  3. If `reason_code` is tooling and same SKU repeats, pause the lot for QA dimensional check.
  4. If downtime `> 60 phút`, Production Manager approves recovery/output catch-up plan within 24 hours.
- Includes a useful short insight about escalating from record/check to pause lot/QA and recovery plan.
- Sources shown:
  - `[1]` `06 rag sop bao tri cnc` — `Nguồn chính`
  - `[2]` `06 rag sop bao tri cnc`
  - `[3]` `07 rag bao gia gia cong co khi`

Assessment:

- DOCX RAG extraction and answer synthesis are good enough for pilot.
- The answer is grounded, concise, and actionable.
- Minor source ranking/gating issue:
  - The quotation PDF appears as source `[3]` for a SOP-specific query. It is likely harmless retrieval noise but should be demoted/collapsed or filtered if it does not support the specific answer.
  - Duplicate source cards from the same DOCX should be grouped.

### 5.4. RAG answer quality — quote table rendering

Status: PASS with source grouping polish

Query:

```text
Trình bày MOQ, đơn giá, VAT và lead time trong báo giá thành bảng
```

Observed:

- App returns a clean table with:
  - item
  - MOQ
  - unit price before VAT
  - VAT
  - lead time
  - notes
- Values are correct:
  - Precision shaft inox 304 — 200 pcs — 145,000 VND/pcs — VAT 8% — 10-12 days
  - Gear housing aluminum — 120 pcs — 198,000 VND/pcs — VAT 8% — 12-15 days
  - Bracket stamped steel — 500 pcs — 76,000 VND/pcs — VAT 8% — 7-9 days
  - Motor mount assembly — 80 sets — 285,000 VND/set — VAT 8% — 15-18 days
- Insight correctly notes Motor mount assembly has the longest lead time and Bracket stamped steel is faster.
- Sources shown are all from `07_rag_bao_gia_gia_cong_co_khi`, including `_tables` and repeated text chunks.

Assessment:

- PDF table extraction + RAG synthesis + frontend table rendering are strong.
- This is a pilot-positive result.
- Remaining source UX issue is duplicate cards from the same file/table/text chunks.

## Phase 6 — Internal SQL + RAG Fusion

### 6.1. SKU + quotation fusion

Status: PARTIAL PASS / MOSTLY RAG, FUSION GAP

Query:

```text
Kết hợp SKU hiện có với báo giá gia công cơ khí, sản phẩm nào cần chú ý nhất về lead time, MOQ và biên lợi nhuận?
```

Observed:

- App returns a detailed answer with a table for quote items:
  - Gear housing aluminum — MOQ 120 pcs — 198,000 VND/pcs — 12-15 days
  - Motor mount assembly — MOQ 80 sets — 285,000 VND/set — 15-18 days
  - Precision shaft inox 304 — MOQ 200 pcs — 145,000 VND/pcs — 10-12 days
  - Bracket stamped steel — MOQ 500 pcs — 76,000 VND/pcs — 7-9 days
- It identifies Motor mount assembly and Gear housing aluminum as priority items due to long lead time / lower MOQ / higher unit price.
- It correctly states the quote document alone does not provide enough internal cost/sales data to directly calculate margin from the document.
- It recommends reviewing backlog and capacity for Gear housing and Motor mount assembly.

Assessment:

- The answer is useful and grounded in RAG quotation/document evidence.
- However, it does not appear to truly combine SQL SKU revenue/margin facts with the quote, even though those facts are available after the full workbook retest.
- It frames "biên lợi nhuận" as not directly computable from the document instead of using internal `dim_product`/`fact_sales_order` gross margin results.

Required fix:

- Fusion should combine:
  - SQL SKU revenue/gross margin by SKU, and
  - RAG quote MOQ/lead time/unit price.
- Output should rank products by combined risk, for example:
  - high revenue/gross-margin exposure
  - long lead time
  - MOQ constraint
- Add a visible evidence split:
  - `Dữ liệu nội bộ`
  - `Tài liệu báo giá`

### 6.2. Customer revenue + quotation payment terms

Status: FAIL

Query:

```text
Kết hợp top khách hàng theo doanh thu với điều khoản thanh toán trong báo giá, rủi ro vận hành/thanh toán cần lưu ý là gì?
```

Observed:

- App returns unsupported mixed SQL/RAG message:

```text
Câu hỏi này đang trộn tra cứu tài liệu và phân tích số liệu. Ở Phase 2, hệ thống chưa ghép SQL + RAG trong một câu trả lời; vui lòng tách thành hai câu hỏi:
- Điều khoản bảo lãnh trong hợp đồng PVN nói gì?
- Lợi nhuận dự án PVN năm 2024 là bao nhiêu?
```

- UI also shows "Không tìm thấy dữ liệu cho truy vấn này" above the analysis panel.
- The fallback examples mention old heavy-industry/PVN content and are wrong for this mechanical/manufacturing workspace.

Assessment:

- Fusion intent routing is not wired for this query on prod.
- Fallback copy is stale/hardcoded to an old Phase 2/PVN workflow.
- This is a high-priority UX/product gap because the exact premium use case is combining company SQL + documents.

Required fix:

- Remove stale "Phase 2" and PVN examples from fallback copy.
- For Growth/Premium workspaces, mixed SQL+RAG should route to fusion runtime when both internal data and RAG docs are available.
- If fusion is disabled/unavailable, fallback must be template-aware:
  - SQL example: "Top khách hàng theo doanh thu hiện tại"
  - RAG example: "Điều khoản thanh toán trong báo giá là gì?"
- Add regression for this exact query in mechanical/manufacturing.

### 6.3. SKU revenue + SOP delivery-risk fusion

Status: PARTIAL PASS / SQL ONLY, RAG NOT USED

Query:

```text
Dựa trên dữ liệu doanh thu SKU và SOP bảo trì CNC, ORCA nên ưu tiên kiểm soát sản phẩm/máy nào nếu muốn giảm rủi ro giao hàng?
```

Observed:

- Chat bubble says:

```text
Đã phân tích xong dữ liệu.
```

- Result table returns 14 rows with:
  - machine
  - product
  - sales revenue
- Top rows include:
  - Assembly Cell 01 / Motor mount assembly — `8,07 tỷ đồng`
  - AIDA NC1 Press 110T / Bracket stamped steel — `4,00 tỷ đồng`
  - Fiber Laser 3kW / Motor mount assembly — `3,50 tỷ đồng`
  - Makino V33 CNC Mill / Gear housing aluminum — `3,48 tỷ đồng`
- Insight says Assembly Cell 01 leads in sales revenue and recommends periodic monitoring.
- Sources are SQL tables only:
  - `dim_machine`
  - `dim_product`
  - `fact_production_run`
  - `fact_sales_order`
- No RAG SOP citations/sources are visible.
- Dislike was submitted with reason "Trả lời quá dài/ngắn"; Google Sheet export captured the row.

Assessment:

- SQL path produced a plausible table.
- However, query explicitly asks to use SOP maintenance document, and response did not use RAG/SOP evidence.
- It also appears to aggregate sales revenue by machine/product through production-run joins, which may duplicate revenue if a SKU has many production runs unless deduped carefully.
- Needs SQL correctness review to avoid over-counting revenue when joining fact sales to production runs by product without grain control.

Required fix:

- Route this query to fusion, not SQL-only.
- Include SOP evidence/citations:
  - downtime red thresholds
  - tooling/sensor/spindle/material checks
  - escalation >60 minutes / 24h recovery plan
- Audit SQL grain:
  - Do not multiply sales revenue by joining `fact_sales_order` to multiple `fact_production_run` rows by `product_id`.
  - Use pre-aggregated sales by product and separate production/machine evidence, then join/relate at controlled grain.

## Phase 7 — Feedback Like/Dislike

Status: PASS with prior duplicate/idempotency risk to keep monitoring

Actions:

- Submitted dislike for Phase 6.2 unsupported mixed SQL/RAG response.
- Submitted dislike for Phase 6.3 SQL-only risk response.

Observed Google Sheet rows:

```text
2026-06-05T13:11:06.684514Z ... query_mode=mixed_sql_rag_unsupported
question=Kết hợp top khách hàng theo doanh thu với điều khoản thanh toán trong báo giá, rủi ro vận hành/thanh toán cần lưu ý là gì?
reason=Không đúng ý
answer_preview=Câu hỏi này đang trộn tra cứu tài liệu và phân tích số liệu...
```

```text
2026-06-05T13:11:52.914991Z ... query_mode=risk
question=Dựa trên dữ liệu doanh thu SKU và SOP bảo trì CNC, ORCA nên ưu tiên kiểm soát sản phẩm/máy nào nếu muốn giảm rủi ro giao hàng?
reason=Trả lời quá dài/ngắn
answer_preview=Đã phân tích xong dữ liệu.
sql_preview=SELECT m.machine_name AS machine_name, p.product_name AS product_name, SUM(o.revenue) ...
```

Assessment:

- Dislike popup/export path works on production.
- Google Sheet receives org, user email, role, query mode, question, reason, answer preview, and SQL preview.
- Need to keep monitoring duplicate exports because this was a prior issue, but current two dislikes appear recorded as expected.
- Feedback row for Phase 6.3 exposes useful SQL preview, which helped identify possible grain over-counting.

## Current Summary

| Phase | Area | Status | Notes |
|---|---|---|---|
| 1 | Production access | PASS | App accessible; browser-extension noise only. |
| 2A | Clean multi-file import | FAIL/BLOCKED | Multipart `files` validation bug. |
| 2B | Clean single-file import | PASS | Partial commit accepted by CTO/owner. |
| 3A | Premium AI messy import | TECH PASS / PRODUCT FAIL | Routes return 200, but AI mapping does not reduce blockers. |
| 3B | Premium AI messy sales import | TECH PASS / PRODUCT PARTIAL PASS | Commit succeeds, but AI mapping does not reduce warnings and FK skips all sales rows. UX needs original filename + AI mapping tag. |
| 4.1 | SQL dataset health | PARTIAL PASS | Row-count query works, but mixed summary says no data despite available dimension data. |
| 4.2 | SQL dimension queries | PASS | Machine/SKU dimension queries work; minor label and insight copy polish needed. |
| 4.3 | SQL sales fact queries | ACCURACY PASS / UX GAP | No sales fact rows exist, so no-data is accurate, but copy should name missing `fact_sales_order`. |
| 4.4 | SQL production/downtime queries | BLOCKED | Operations file import skips all fact rows because append FK validation is not merge-aware with existing master data. |
| 4.5 | Full-workbook SQL retest | PARTIAL PASS | Sales/SKU margin queries pass; downtime no-data and actual-vs-plan misroutes to OEE. Import/AI-map has timeout UX. |
| 5.1 | RAG document upload | PARTIAL PASS | DOCX/PDF work; PPTX/XLSX appear unsupported despite MarkItDown goal. One health request canceled during indexing. |
| 5.2 | RAG quote answer | PASS | Strong structured answer with table/citations; source grouping/display polish needed. |
| 5.3 | RAG SOP answer | PASS | DOCX SOP answer is grounded and actionable; source ranking pulls one unrelated quote source. |
| 5.4 | RAG quote table | PASS | PDF table extraction/rendering works well; duplicate source cards remain. |
| 6.1 | Fusion SKU + quote | PARTIAL PASS | Useful RAG answer, but does not actually combine internal SQL margin/revenue facts. |
| 6.2 | Fusion customer + payment terms | FAIL | Returns stale unsupported mixed SQL/RAG/PVN fallback. |
| 6.3 | Fusion SKU revenue + SOP | PARTIAL PASS / SQL ONLY | SQL table returns, but SOP/RAG not used and revenue may be over-counted by grain mismatch. |
| 7 | Feedback dislike export | PASS | Google Sheet rows captured for two dislikes with reason/query/sql preview. |

## Open Issues For Dev/CTO

1. Fix multipart multi-file upload parsing across preview, AI-map, and commit routes.
2. Add AI import transform support for synthetic required IDs.
3. Make import preview merge-aware with existing active workspace data.
4. Improve UI/error copy around partial import, missing required generated IDs, and workspace-vs-file coverage.
5. Show original source filename(s) and an `AI mapping`/`canonicalized by ORCA` tag after AI-assisted imports and on the Workspace data card.
6. Add commit summary copy for successful partial commits that import 0 valid fact rows because all rows were skipped by FK checks.
7. Fix SQL/planner summary behavior for dimension-only partial datasets.
8. Polish labels/insights for dimension-only list queries (`unit_cost`, `capacity_per_hour`, master-data summaries).
9. Improve no-data responses to name missing fact tables and suggest the next import file/data category.
10. Add collapsible warning/block UI for import previews with large warning counts.
11. Fix workspace readiness after partial/append import so `Data` reflects active imported rows, not stale/latest-artifact state.
12. Fix production planner intent for "sản lượng thực tế so với kế hoạch theo máy" so it returns actual-vs-plan by machine, not monthly OEE.
13. Investigate why `fact_downtime` remains unavailable/no-data after full-workbook import.
14. Make larger import/AI-map flows progress-aware and avoid production UI listing localhost fallback URLs after timeout.
15. Align RAG upload support with MarkItDown local formats or show explicit unsupported-format UX for PPTX/XLSX.
16. Improve RAG source cards: preserve original filename/extension and group table/text chunks from the same document.
17. Wire/repair internal SQL+RAG fusion for Growth/Premium mechanical workspaces.
18. Remove stale Phase 2/PVN fallback copy and replace with template-aware split-query suggestions.
19. Audit SQL grain for machine/product revenue queries to avoid multiplying sales by production-run rows.
20. Continue monitoring dislike export idempotency in Google Sheet.
