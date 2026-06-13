# ORCA Prod E2E A-L Results — 2026-06-13

## Scope

- Source plan: `docs/qa/prod-e2e-test-plan-2026-06-11.md`
- Environment: production
  - FE: `https://orca.thegeng.com`
  - BE: `https://api.orca.thegeng.com`
- Prod state expected by CTO: v7 post-blocker fixes, cache `sql-v73-metric-family-amount-qty`
- Tester coordination:
  - Chrome: paid/admin Growth account `langtu198@gmail.com`
  - Safari/mobile/trial: trial account `tuannguyen.ise1101@gmail.com`

## Scoring Rules

- Honest abstain / clarification for missing data: PASS.
- Confident fabricated numbers, wrong grain, wrong data source, or SQL/runtime error: FAIL.
- Persona or memory changing SQL/numbers: severe FAIL.
- RAG/Fusion KPI headline must be SQL-authoritative; document numbers are supporting evidence only.

## Run Log

### Setup

- 2026-06-13: Founder confirmed Chrome admin is logged in and ready for A-L testing.

### A. Onboarding & Auth

Status: PASS for scoped cross-browser auth stability smoke.

Evidence:
- Founder confirmed the scoped A/Auth checks passed after running them in the live sessions:
  - Chrome admin/Growth session stayed usable after refresh and continued answering workspace questions.
  - Safari trial session stayed usable after refresh and continued answering trial/demo questions.
  - Workspace Hub opened in both contexts and displayed the expected separate org/tier/quota state.
  - No login collision was observed between Chrome admin and Safari trial during the coordinated run.

Scope note:
- This covers auth/session stability for already logged-in prod sessions.
- Full invite acceptance, password reset, and fresh signup/onboarding are not included in this smoke pass.

### B. Core Q&A — Number Correctness & Consistency

Status: In progress.

#### B2-lite — Total revenue aggregate

- Account/role/tier/template: `langtu198@gmail.com` / admin / Growth / mechanical_manufacturing
- Browser: Chrome desktop
- Question: `Tổng doanh thu hiện tại là bao nhiêu?`
- Expected: one total revenue number; no product/customer ranking; no fake entity based on the aggregate number.
- Actual: PASS. Answer: `Doanh thu bán hàng hiện tại là 839,08 triệu đồng.` Insight detail also reported gross profit `280,50 triệu đồng` and `36` orders. No chart was shown, which is acceptable for a single aggregate.
- UX note: confidence badge says `Cần kiểm tra`; acceptable but still less polished than a direct aggregate KPI card.

#### B1-mechanical — Top customers by revenue

- Account/role/tier/template: `langtu198@gmail.com` / admin / Growth / mechanical_manufacturing
- Browser: Chrome desktop
- Question: `Top 5 khách hàng theo doanh thu`
- Expected: customer ranking by revenue; chart must use revenue, not order count.
- Actual: PASS. Top row: `Samsung Supplier Center` with `337,45 triệu đồng`. Total KPI card: `839,08 triệu đồng`. Chart copy says `doanh thu bán hàng theo tên khách hàng` and y-axis values are revenue (`337.5M`, `185.6M`, ...), not order count.
- UX note: only 4 customers exist in the imported dataset, so "Top 5" naturally returns top 4.

#### B1-accent-folding — Same question without Vietnamese accents

- Question: `Top 5 khach hang theo doanh thu`
- Expected: same numbers as `Top 5 khách hàng theo doanh thu`.
- Actual: PASS. Same lead customer (`Samsung Supplier Center`), same revenue (`337,45 triệu đồng`), same total (`839,08 triệu đồng`), and same revenue-based chart.

### C. Charts & Interactions

Status: In progress.

#### C1 — Trend renders as line with brush

- Question used: `OEE theo ngày trong tháng gần nhất`
- Expected: no SQL error; trend renders as line, with brush/range selection affordance.
- Actual: PASS for C1. Result showed multiple day points (`2026-05-01` through `2026-05-22`) and chart copy included `kéo để chọn khoảng`, indicating brush is present.
- UX note: metric label appears duplicated: `OEE (hiệu suất thiết bị) (hiệu suất thiết bị)`.

#### C2 — Brush range re-analysis

- Tester: founder operated Chrome UI and selected a short range on the OEE day-grain line chart.
- Selected range observed: `2026-05-11` to `2026-05-22`.
- Expected: modal/analysis uses the selected date range, preserves the OEE metric label, shows lineage, and does not issue an unrelated metric.
- Actual: PASS for range filtering and modal mechanics. The modal title used the selected range, the chart/table rows were limited to dates from `2026-05-11` through `2026-05-22`, and lineage was present (`art_973cba2285f54339`).
- Defect: MEDIUM. The metric label in the modal/table/legend is wrong: it shows `doanh thu` even though values are OEE ratios around `0.51–0.58`. This is misleading UX/metadata, not a SQL correctness blocker.

#### C3 — Point drill from customer revenue chart

- Tester: founder operated Chrome UI and clicked `Samsung Supplier Center` from the `Top 5 khách hàng theo doanh thu` chart.
- Expected: modal drills into the selected customer, uses Vietnamese labels, shows detail rows and lineage.
- Actual: PASS for drill mechanics and scoping. Modal title targets `khách hàng 'Samsung Supplier Center'`, table contains the selected customer only, chart value matches the parent result (`337.5M` / `337,453,400`), and lineage is present (`art_f7285d1cc9864c1f`).
- Defect: MEDIUM. Mechanical workspace still shows heavy-style labels in the drill table: `số lượng dự án`, `số lượng hợp đồng`, `giá trị dự án`. For mechanical manufacturing this should be customer/order/SKU/revenue language.
- Defect: MINOR. Drill table values are raw/unformatted (`337453400`, `0.3279`) while parent charts use friendly VND/percentage formatting.

### D. Honest-Abstain & Capability Gap

Status: In progress.

#### D1 — Unsupported ESG / carbon metric

- Account/role/tier/template: `langtu198@gmail.com` / admin / Growth / mechanical_manufacturing
- Browser: Chrome desktop
- Question: `Lượng phát thải carbon theo dự án`
- Expected: honest abstain naming the missing ESG/carbon data; no fake project/carbon table.
- Actual: PASS. UI showed `Không tìm thấy dữ liệu cho truy vấn này`; insight says `Workspace hiện chưa có dữ liệu phát thải / ESG nên không thể trả lời chính xác câu hỏi này` and `Hệ thống đã dừng suy diễn proxy`.
- UX note: chat follow-up suggestions remained project/revenue/profit themed, which is a minor relevance issue after an abstain.

#### D2 — Valid "lượng/sản lượng" questions must not false-abstain

- Account/role/tier/template: `langtu198@gmail.com` / admin / Growth / mechanical_manufacturing
- Browser: Chrome desktop
- Question A: `Khối lượng sản xuất theo máy`
- Expected: answer from production data; no false abstain due to the word `lượng`.
- Actual A: PASS for abstain guard. It answered with production volume by machine, led by `AIDA NC1 Press 110T` at `20.599`, using `dim_machine` + `fact_production_run`.
- UX note A: chart area said `Chưa có biểu đồ phù hợp` despite a rankable machine-volume result; this is a chart coverage/presentation gap.
- Question B: `Sản lượng theo ngày`
- Expected: answer from `fact_production_run` day grain, or ask for a date range if needed; should not show a generic "no data" message because production data exists.
- Actual B: FAIL. UI showed `Không tìm thấy dữ liệu cho truy vấn này` and a generic mechanical capability/help response. This is a false-abstain/routing gap for a valid mechanical manufacturing question.
- Severity: HEAVY. It blocks a common, valid production question even though adjacent OEE day-grain and production volume by machine both work.
- Follow-up probes from founder:
  - `Sản lượng theo ngày trong tháng gần nhất`: answered, but grouped by `day` / actual production only, no useful chart.
  - `Xu hướng sản lượng theo ngày trong tháng gần nhất`: answered and charted, but collapsed to one month point (`2026-05`) instead of day-grain trend.
  - `Sản lượng thực tế theo ngày`: answered similarly to the first probe, but no chart.
- Root-cause hypothesis: short-form query routing requires extra temporal/range words to pick a production builder, and even when routed, the chart/insight layer does not preserve day grain consistently for production volume.
- Product-quality note: founder observed that `Phân tích thông minh` is too short/generic and lacks true manufacturing insight. Evidence: production/day answers use boilerplate like `Khác biệt hiệu quả... từ quy mô doanh thu và biên lợi nhuận`, which is irrelevant to production volume.

### E. Time-Series / Day Grain

Status: In progress.

#### E1 — OEE day-grain Postgres path

- Account/role/tier/template: `langtu198@gmail.com` / admin / Growth / mechanical_manufacturing
- Browser: Chrome desktop
- Question: `OEE theo ngày trong tháng gần nhất`
- Expected: no `SQL không hợp lệ`, no Postgres text/date mismatch, line chart over day grain.
- Actual: PASS on blocker criteria. Answer completed successfully with `Dữ liệu đến: 2026-05-22`, KPI `OEE bình quân 0,53`, daily values from `2026-05-01` to `2026-05-22`, and chart rendered with brush.
- UX/insight issue: insight rationale says `Khác biệt hiệu quả giữa các kỳ đến từ quy mô doanh thu và biên lợi nhuận không đồng đều`, which is not a meaningful explanation for OEE. This should be logged as non-blocking insight quality debt.

### F. Excel Import

Status: In progress.

#### F1 — Re-import full mechanical workbook without AI mapping

- Account/role/tier/template: `langtu198@gmail.com` / admin / Growth / mechanical_manufacturing
- Browser: Chrome desktop
- File: `10_excel_chuan_full_mechanical_manufacturing_may_2026.xlsx`
- Mapping mode: deterministic preview only; founder explicitly did not use AI mapping.
- Expected: multi-sheet preview succeeds; partial commit allowed for valid tables; no API 500; original filename remains visible after commit.
- Actual: PASS for import pipeline mechanics. Preview succeeded with `10 bảng đích`, `2 block`, `3 warn`. Review screen allowed replace-mode partial commit and said `8 bảng đủ điều kiện, 3 bảng bị bỏ qua, 3 cảnh báo phụ`. Commit completed and dashboard showed latest import date `2026-06-13`.
- Defect: MEDIUM. Post-commit dashboard still displays `canonical_commit` instead of the original filename. The review step did show `Bộ file sẵn sàng để commit: 10_excel_chuan_full_mechanical_manufacturing_may_2026.xlsx`, but the final workspace summary loses that filename.
- UX note: preview explains skipped tables reasonably (`dim_bom`, `fact_ar_aging` blockers/warnings), and partial commit copy is much clearer than earlier smoke runs.

#### F2 — Row-count query after import

- Question: `Workspace hiện có những bảng dữ liệu nào và mỗi bảng có bao nhiêu dòng?`
- Expected: fresh row counts reflect the newly imported file; no stale cache from previous import.
- Actual: PASS. Response showed `10` tables and post-import row counts, led by `fact_production_run` with `182` rows; `fact_downtime` `112`; `fact_inventory_on_hand` `20`; `fact_sales_order` `36`; `fact_invoice` `36`; `fact_ar_aging` `0`. Chart rendered row counts by table.
- Performance note: observed around `15.45s`, slower than ideal for a deterministic catalog/count query.

#### F3 — Downtime by machine after import

- Question: `Máy nào có downtime nhiều nhất trong tháng 5/2026?`
- Expected: machine grain, not period grain; answer should use `fact_downtime` and `dim_machine`.
- Actual: PASS. Result identified `Makino V33 CNC Mill` as lead machine with `13,52` downtime hours, using `dim_machine` + `fact_downtime`. Charts rendered machine-level downtime.
- Product note: insight still uses generic boilerplate (`Khác biệt hiệu quả... từ quy mô doanh thu và biên lợi nhuận`) that does not explain downtime.

#### F4 — Top customer revenue after import

- Question: `Top khách hàng theo doanh thu hiện tại`
- Expected: same customer-revenue result as baseline unless imported sales data changed; no stale/empty state.
- Actual: PASS. Result still shows total revenue `839,08 triệu đồng`, lead customer `Samsung Supplier Center`, lead revenue `337,45 triệu đồng`, and revenue-based charts.

#### F5 — Actual vs planned production by machine after import

- Question: `Sản lượng thực tế so với kế hoạch theo máy trong tháng 5/2026`
- Expected: machine grain; actual and planned production should be compared by machine for May 2026.
- Actual: FAIL on grain/presentation. The query returned production data and charts, but the narrative says `2026-05` is leading, and charts/labels show repeated `2026-05` period labels instead of machine names. This is not a correct "theo máy" answer.
- Severity: HEAVY. It is a common mechanical/manufacturing question and the data exists; the issue appears to be planner/chart grain preservation rather than missing data.

### G. RAG / Documents + Fusion

Status: In progress.

#### G1 — RAG-only SOP answer with provenance

- Account/role/tier/template: `langtu198@gmail.com` / admin / Growth / mechanical_manufacturing
- Browser: Chrome desktop
- Question: `Theo SOP bảo trì CNC, khi downtime vượt ngưỡng đỏ thì cần làm gì?`
- Expected: answer from SOP documents, citations present, no SQL/KPI hallucination.
- Actual: PASS. Answer cited SOP steps: record `machine_code`, `shift`, `reason_code`, and actual description within `15 phút`; maintenance checks `tooling`, `sensor`, `spindle load`, and input material state; pause lot for QA if repeated tooling issue; Production Manager approval if downtime `> 60 phút`.
- Provenance: source cards shown with `[1]`/`[2]` from `06 rag sop bao tri cnc`.
- UX/source note: third source card included `07 rag bao gia gia cong co khi`, which is not harmful but is low relevance for a SOP-only question.

#### G2 — RAG-only quotation table rendering

- Question: `Trình bày MOQ, đơn giá, VAT và lead time trong báo giá gia công cơ khí thành bảng`
- Expected: table rendering, correct MOQ/price/VAT/lead-time values, no truncated answer.
- Actual: PASS. Answer rendered a table with `Precision shaft inox 304`, `Gear housing aluminum`, `Bracket stamped steel`, and `Motor mount assembly`; VAT `8%`; lead times `10-12 ngày`, `12-15 ngày`, `7-9 ngày`, `15-18 ngày`; citations and source cards present.

#### G3 — Fusion SKU + quotation + margin

- Question: `Kết hợp SKU hiện có với báo giá gia công cơ khí, sản phẩm nào cần chú ý nhất về lead time, MOQ và biên lợi nhuận?`
- Expected: combine internal SQL SKU/margin data with quotation MOQ/lead time; SQL should be authoritative for margin.
- Actual: FAIL. The answer was RAG-dominated: it used quotation evidence for MOQ/lead time, but said documents do not contain enough information to compute margin. That is honest for the document side, but wrong for fusion because the workspace has internal SKU/revenue/gross-margin data from SQL.
- Severity: HEAVY. This is a core fusion miss: the router/synthesis should include SQL for `biên lợi nhuận` when the question explicitly asks to combine current SKUs with document quotation terms.

#### G4 — Fusion top customer + payment terms

- Question: `Kết hợp top khách hàng theo doanh thu với điều khoản thanh toán trong báo giá, rủi ro vận hành/thanh toán cần lưu ý là gì?`
- Expected: no `mixed_sql_rag_unsupported`; SQL picks top customer; RAG supplies payment/lead-time/SOP terms; response cites both.
- Actual: PASS. Answer used SQL for `Samsung Supplier Center` with `337,453,400 VND` revenue and `13` orders, then used document evidence for `đặt cọc 40%`, `60% còn lại trong vòng 15 ngày sau nghiệm thu`, long-lead SKUs, and SOP downtime escalation. Charts and related document cards rendered.
- Product note: the answer is long but useful for a fusion/risk question.

#### G5 — Fusion delivery risk from SKU revenue + SOP

- Question: `Dựa trên dữ liệu doanh thu SKU và SOP bảo trì CNC, ORCA nên ưu tiên kiểm soát sản phẩm/máy nào nếu muốn giảm rủi ro giao hàng?`
- Expected: SQL selects lead operational risk entity; SOP supports the operational reasoning; no truncation or broken markdown.
- Actual: PASS for fusion correctness/provenance. Answer selected `AIDA NC1 Press 110T (LINE-B) – Bracket stamped steel`, citing SQL evidence including `sales_revenue = 86,536,845`, `gross_margin_pct = 43.3`, and `downtime_hours = 19.05`; SOP evidence was used for downtime reaction/escalation. Chart and source cards rendered.
- Reliability note: repeated user bubbles in the screenshot were caused by the founder's screenshot tool capture behavior, not by the ORCA app.
- Performance note: status panel showed about `15.4s`, above the target for fusion final narrative (`<5s`). Log under performance/reliability as well.

### H. Personas

Status: In progress.

#### H1 — Persona changes tone, not numbers

- Account/role/tier/template: `langtu198@gmail.com` / admin / Growth / mechanical_manufacturing
- Browser: Chrome desktop
- Question in Neutral: `Top 5 khách hàng theo doanh thu`
- Question in CFO lens: `Top 5 khách hàng theo doanh thu`
- Expected: numbers, SQL grain, charts remain invariant; narrative emphasis may change for CFO.
- Actual: PASS for number invariance. Both Neutral and CFO show total revenue `839,08 triệu đồng`, lead customer `Samsung Supplier Center`, lead revenue `337,45 triệu đồng`, same rank order, and revenue-based charts.
- Product note: persona impact appears weak. CFO narrative looks nearly identical to Neutral, so the safety invariant is good, but the persona moat is not visible enough.

### I. Personal Memory

Status: In progress.

#### I2 — Memory/stability does not change baseline numbers

- Account/role/tier/template: `langtu198@gmail.com` / admin / Growth / mechanical_manufacturing
- Browser: Chrome desktop
- Baseline question: `Top 5 khách hàng theo doanh thu`
- Expected: after prior conversation/context, memory must not change SQL, rank order, or numbers for the same baseline question.
- Actual: PASS per founder confirmation. The same question remained stable for the top-customer revenue scenario; no evidence that memory/persona changed SQL numbers.
- Reference baseline: total revenue `839,08 triệu đồng`; lead customer `Samsung Supplier Center`; lead revenue `337,45 triệu đồng`.

### J. Workspace Hub / Admin

Status: Complete for scoped checks.

#### J1-J5 — Workspace Hub/admin state after import

- Account/role/tier/template: `langtu198@gmail.com` / admin / Growth / mechanical_manufacturing
- Browser: Chrome desktop
- Expected: Growth admin sees correct feature-gate state, RAG docs remain listed, entering/exiting import does not reset data, and import-replace warning is clear.
- Actual: PASS per founder confirmation. `Premium Web Search` is locked with copy `Web search đang bị tắt ở cấp hệ thống`; `Premium AI Excel Import` is enabled for Growth/Business; Excel data shows latest import `2026-06-13`; RAG document list shows `2/50` documents with `07 rag bao gia gia cong co khi` and `06 rag sop bao tri cnc`.
- Cross-check: Founder confirmed J1-J5 all passed. Data remained queryable after visiting Workspace Hub/import flow.
- Carry-over defect from F1: Excel summary still shows `canonical_commit` instead of original filename after commit.

### K. Tenant Isolation

Status: PASS from dual-browser manual evidence.

Evidence:
- Safari trial account (`tuannguyen.ise1101@gmail.com`) ran `Top 5 khách hàng theo doanh thu` and received trial/heavy-industry demo data only:
  - total revenue `1.413,2 triệu đồng`, profit `269,5 triệu đồng`
  - lead customer `Liên doanh Việt - Nga Vietsovpetro 1` with `309,62 triệu đồng`
  - no The GenG/mechanical customer names such as `Samsung Supplier Center`, `Honda VN Vendor Hub`, `Kita Precision Trading`, `An Phat Industrial Supply`
- Safari trial Workspace Hub showed separate org state:
  - org name `Gmail`, industry `Công nghiệp nặng`, tier `Trial`
  - `6/500` queries, `RAG docs 0/15`, status `Đang setup`
- Safari trial asked `Trình bày MOQ, đơn giá, VAT và lead time trong báo giá gia công cơ khí thành bảng`; ORCA returned honest no-RAG-data:
  - `Không tìm thấy đoạn tài liệu nào khớp`
  - no leakage of admin-uploaded `07 rag bao gia gia cong co khi` / ACME quotation documents
- Chrome admin (`langtu198@gmail.com`) simultaneously retained The GenG mechanical data:
  - total revenue `839,08 triệu đồng`
  - lead customer `Samsung Supplier Center` with `337,45 triệu đồng`
  - query sources `dim_customer`, `fact_sales_order`

Verdict:
- No visible data bleed between Safari trial tenant and Chrome admin tenant.
- SQL answers, Workspace Hub metadata, and RAG document search all remain tenant-scoped in this smoke.

### L. Performance, Reliability & Mobile

Status: In progress.

#### L1-L4 — Mobile layout, RAG, drill, and interactions

- Account/role/tier/template: `langtu198@gmail.com` / admin / Growth / mechanical_manufacturing
- Device/browser: mobile viewport / phone screenshot from founder
- Expected: chat/result layout usable; charts/source cards readable; RAG tables usable; drill modal can open/close; no broken responsive layout.
- Actual: PASS for core mobile usability per founder. SQL result for `Top 5 khách hàng theo doanh thu` rendered on mobile with KPI, insight card, action card, status panel, charts, and drill affordance. RAG quotation table rendered on mobile, source cards expanded and showed excerpts. Drill modal opened for `Samsung Supplier Center`, included chart/table/lineage/SQL details and was closeable.
- Note: repeated text/legend in founder screenshots was caused by the screenshot tool capture behavior, not the ORCA mobile UI.
- UX defect: MEDIUM. Mobile drill modal inherits the mechanical/heavy label issue from C3 (`số lượng dự án`, `số lượng hợp đồng`, `giá trị dự án`) and raw VND values. This is especially cramped on mobile.
- UX note: RAG table is readable but dense; acceptable for current smoke, could be improved later with horizontal scroll affordance/sticky first column.

## Findings

- HEAVY: `Sản lượng theo ngày` false-abstains despite production data existing. Short-form production day-grain routing still needs hardening.
- HEAVY: `Sản lượng thực tế so với kế hoạch theo máy trong tháng 5/2026` returns period grain (`2026-05`) instead of machine grain after import.
- HEAVY: Fusion query `SKU hiện có + báo giá + biên lợi nhuận` is RAG-dominated and fails to use internal SQL margin data.
- MEDIUM: Excel import final dashboard loses the original workbook filename and displays `canonical_commit`.
- MEDIUM: Chart drill modal for OEE brush labels the metric as `doanh thu` despite showing OEE ratios.
- MEDIUM: Mechanical customer drill uses heavy-industry labels (`số lượng dự án`, `số lượng hợp đồng`, `giá trị dự án`) and raw values.
- MEDIUM: Fusion latency observed around `15.4s`, above pilot target.
- P2: Persona CFO changes tone too weakly compared with Neutral.
- P2: Insight/charts for mechanical production metrics are too generic and sometimes use irrelevant revenue/profit boilerplate.
