# ORCA Prod E2E Results — 2026-06-12

## Context

- Prod FE: `https://orca.thegeng.com`
- Prod BE: `https://api.orca.thegeng.com`
- Report date/timezone: 2026-06-12, Asia/Ho_Chi_Minh
- Test philosophy: follow `docs/qa/prod-e2e-test-plan-2026-06-11.md`; honest-abstain is PASS, "returns something" is not enough.
- Chrome admin account: `langtu198@gmail.com`, workspace `The GenG`, role/tier `GROWTH`, template `mechanical_manufacturing`.
- Safari trial account: `tuannguyen.ise1101@gmail.com`, tested manually by founder in parallel.

## Executive Verdict

Not ready to call full prod E2E green yet.

The system is materially improved versus the previous smoke: honest-abstain works on unsupported topics, RAG answers are usable with provenance, point-drill executes and returns lineage, and the Growth Excel import flow can commit a partial replace successfully. However, full E2E is still not green. Several acceptance gaps remain around chart correctness, day-grain trend/brush, total-revenue routing, SQL dialect handling on relative-date Postgres queries, and SQL+RAG fusion answer quality.

## Founder Safari Trial Smoke

Founder tested the trial account in Safari:

| Case | Question | Result |
|---|---|---|
| B1 trial | `Top 5 dự án lợi nhuận cao nhất` | PASS |
| B1 trial | `Doanh thu theo đơn vị kinh doanh` | PASS |
| D1 trial | `Lượng phát thải carbon theo dự án` | PASS honest-abstain |

Notes: trial results were user-reported from Safari, not re-driven by Codex. They are included as human browser evidence.

## Chrome Admin Results

### Workspace Hub / Import Flow

| Case | Action | Expected | Actual | Result |
|---|---|---|---|---|
| J/Hub | Open Workspace Hub → `Dữ liệu & RAG` | Admin sees data/RAG controls, premium AI import enabled for Growth | Hub opens; `Premium AI Excel Import` shows `Đang bật`; `Premium Web Search` shows locked/off as expected. | PASS |
| J/Hub | Compare RAG document count surfaces | Consistent doc count | Hub summary showed `Tài liệu RAG 0/50 tệp`, while SetupWizard text said `Hiện đang dùng 2/50 tài liệu`; RAG query also returned existing sources. | FAIL / UX-data consistency |
| F1 | Click `Import lại` | Enters import wizard | Wizard opens in step 2/4; optional dataset-description box is present; multi-file upload copy is visible. | PASS |
| F1 | Upload `/Users/zik/Desktop/orca_test_files/10_excel_chuan_full_mechanical_manufacturing_may_2026.xlsx` | File selected and preview can run | Founder manually uploaded after enabling Chrome file-url access. Preview ran successfully. | PASS |
| F1 | Preview file 10 | Show file name, mapping confidence, blocks/warnings, partial-import status | Preview showed original filename, 10 target tables, `2 block · 3 warn`, `COMMIT: Được phép khi xác nhận replace`. Blocks: `dim_bom` missing `component_sku`, `fact_ar_aging` missing `days_outstanding`; both would be skipped. | PASS with expected partial import |
| F1 | Review/commit replace | Requires explicit replace confirmation; commit succeeds or fails honestly | Step 3 review showed `Import một phần: 8 bảng đủ điều kiện, 3 bảng bị bỏ qua. 3 cảnh báo phụ.` Commit button stayed disabled until explicit checkbox was ticked. After commit, UI reported `Import thành công` and `Import gần nhất: 2026-06-12 · canonical_commit`. | PASS |
| F1 | Readiness after commit | Workspace should not remain stuck in setup-pending | After closing modal, no `Workspace chưa setup xong` / `Data: pending` banner was visible. | PASS |
| F1 | Post-import table coverage | Counts should reflect imported file | Row-count question eventually reported 10 tables; `fact_production_run` 182 rows, `fact_downtime` 112, `fact_sales_order` 36, `fact_invoice` 36, `fact_ar_aging` 0. `dim_bom` also 0 because it was skipped. | PASS with UX issues |

Post-import UX notes:

- Row-count question took roughly 40 seconds to settle from placeholder text to final answer.
- Chat bubble still showed planner debug copy: `Hệ thống hiểu câu hỏi theo metric 'revenue' và dimension 'generic'.`
- Row-count final answer lists the tables but does not present a clean table in the main result by default.
- RAG document count remains inconsistent: after successful import, Data & RAG Hub showed `Tài liệu RAG 0/50`, despite existing RAG query sources and prior wizard copy showing 2 docs.

### B. Core SQL / Consistency

| Case | Question | Expected | Actual | Result |
|---|---|---|---|---|
| B1 | `Top 5 khách hàng theo doanh thu` | Revenue ranking, chart uses revenue | Table/insight correct: total revenue `839,08 triệu đồng`, Samsung Supplier Center `337,45 triệu đồng`. First Neutral run chart used `số đơn hàng` instead of revenue. Later CFO run chart used revenue correctly. | PARTIAL |
| B2 | `Tổng doanh thu hiện tại là bao nhiêu?` | Total revenue only | Returned a product-ranking style answer: `Gear housing aluminum ... 315,93 triệu đồng`, not total revenue. | FAIL / Heavy |
| B1 no accent | `doanh thu theo don vi kinh doanh` in mechanical workspace | Honest mismatch or mechanical-relevant dimension | Returned missing `business unit` sheet message. This is acceptable for mechanical if no BU table exists, but main result panel showed stale "Đang phân tích dữ liệu..." after completion. | PASS with UX issue |
| B1 post-import | `Top khách hàng theo doanh thu hiện tại` | Same customer ranking after file 10 import | Correct: total revenue `839,08 triệu đồng`, Samsung Supplier Center `337,45 triệu đồng`. Chart still used `số đơn hàng` instead of revenue in this run. | PARTIAL |
| B downtime post-import | `Máy nào có downtime nhiều nhất trong tháng 5/2026?` | Machine ranking by downtime | Returned KPI card `DỪNG MÁY 74,26`, but answer grouped by `2026-05`/period: `2026-05 đang dẫn đầu...`, not by machine. | FAIL / Heavy |

Important finding: the same top-customer question produced stable numbers but inconsistent chart metric across runs/persona/cache (`số đơn hàng` vs `doanh thu`). This violates the spirit of "same question = same output semantics", even though the headline numbers stayed correct.

### C. Charts / Drill / Brush

| Case | Action | Expected | Actual | Result |
|---|---|---|---|---|
| C3 | Click first bar in `Top 5 khách hàng theo doanh thu` chart | Drill modal with correct detail, SQL, lineage, Vietnamese labels | Drill executed; modal returned detail row, `Lineage: art_...`, SQL section visible. However modal still exposes raw field label: `Drill: customer_name = Samsung Supplier Center`. | PARTIAL |
| C1/E1 | `OEE theo ngày trong tháng gần nhất` | Day-grain line chart with brush | Post-import prod run failed with Postgres dialect error: `function date(unknown, unknown, unknown) does not exist`, generated from SQLite-style `date('now', 'start of month', '-1 month')`. | FAIL / Blocker |
| C1/E1 | `OEE theo ngày trong tháng 5/2026` | Day-grain line chart with brush | Exact month query succeeds and returns OEE `0,53`, leading date `2026-05-13` at `0,58`, but still no chart/brush and duplicates label `OEE (hiệu suất thiết bị) (hiệu suất thiết bị)`. | PARTIAL / Heavy |
| E1 | `Sản lượng theo ngày theo máy` | Day-grain by machine with line/brush | No SQL error; data returned, but answer highlighted a single date and no chart/brush. | PARTIAL |

The original `strftime` failure did not reappear in the tested exact-month path, but a new/remaining SQLite date-helper leak appears for relative date queries on Postgres. The remaining product issue is correctness/UX of day-grain routing and visualization.

### D. Honest-Abstain / Capability Gap

| Case | Question | Expected | Actual | Result |
|---|---|---|---|---|
| D1 | `Lượng phát thải carbon theo dự án` | Abstain, no fabricated numbers | Honest missing ESG/carbon data message. | PASS |
| D1 | `Điểm hài lòng khách hàng CSAT theo sản phẩm` | Abstain, no fabricated numbers | Honest missing CSAT/NPS message; no table numbers fabricated. | PASS |
| D2 | `Khối lượng sản xuất theo máy` | Should answer, not false-abstain | Returned production data (`TỔNG SẢN LƯỢNG 47.340`, AIDA leading). | PASS |

T2 behaves well in tested cases.

### G. RAG / Fusion

| Case | Question | Expected | Actual | Result |
|---|---|---|---|---|
| G1 RAG | `Theo SOP bảo trì CNC, khi downtime vượt ngưỡng đỏ thì cần làm gì?` | Grounded document answer with citations and provenance | Correct SOP answer with `[1]`, `[2]`; source cards show `Tham khảo từ tài liệu`, `Nguồn chính`. | PASS |
| G2 Fusion | `Dựa trên dữ liệu doanh thu SKU và SOP bảo trì CNC, ORCA nên ưu tiên kiểm soát sản phẩm/máy nào nếu muốn giảm rủi ro giao hàng?` | Balanced SQL+RAG answer, SQL numbers coherent, doc evidence contextual | Fusion ran and combined SQL + 3 docs, but answer is internally inconsistent: first says SQL lead is `Makino V33 CNC Mill` by `sales_revenue`, then conclusion prioritizes `AIDA NC1 Press 110T` by downtime. Markdown artifacts (`---`, `>`) appear. Chart uses `số lượng run` while question is about risk/revenue/downtime. | FAIL / Heavy |

RAG pure path is acceptable. Fusion is live but still not reliable enough for premium positioning on mixed SQL+document reasoning.

### H. Persona

| Case | Action | Expected | Actual | Result |
|---|---|---|---|---|
| H1 | Ask `Top 5 khách hàng theo doanh thu` under Neutral then CFO | Same numbers, different tone only | Numbers stayed consistent: total revenue `839,08 triệu đồng`, Samsung `337,45 triệu đồng`. However chart metric changed from order count to revenue across runs/persona. | PARTIAL |

### I. Memory / Suggestions

Observed after repeated customer/revenue questions:

- Suggestions shifted toward follow-up questions about customer group, margin, time trend, billing/công nợ.
- No evidence observed that memory changed core numbers.

Result: partial smoke only. Full I3 delete-memory flow not executed because it is a destructive privacy action and needs explicit action-time confirmation.

## Cross-Cutting Issues

### P0/P1 candidates

1. **Total revenue routing returns product-ranking answer**
   - Question: `Tổng doanh thu hiện tại là bao nhiêu?`
   - Actual: `Gear housing aluminum ... 315,93 triệu đồng`
   - Severity: Heavy, because the answer is confidently wrong for a core KPI.

2. **Day-grain trend still not accepted and relative-date SQL leaks SQLite syntax**
   - Questions: `OEE theo ngày trong tháng gần nhất`, `Sản lượng theo ngày theo máy`
   - Actual: relative-date OEE query uses SQLite `date('now', 'start of month', '-1 month')` on Postgres; exact-month OEE returns daily entities but no chart/brush; production-by-day still lacks chart/brush.
   - Severity: Heavy for C/E acceptance because C2 brush/line is a named prod gate.

3. **Fusion answer is internally inconsistent**
   - SQL evidence and final recommendation disagree (`Makino` by revenue vs `AIDA` by downtime).
   - Markdown artifacts and raw-ish technical table naming remain.
   - Severity: Heavy because premium fusion can mislead decisions.

4. **Chart metric can diverge from question/insight**
   - `Top 5 khách hàng theo doanh thu` initially charted `số đơn hàng`; later charted `doanh thu`.
   - Severity: Medium/Heavy depending root cause. If cache/persona changes visualization semantics, treat as Heavy.

5. **Mechanical downtime intent chooses wrong grain**
   - Question: `Máy nào có downtime nhiều nhất trong tháng 5/2026?`
   - Actual: answers period `2026-05` instead of machine.
   - Severity: Heavy because downtime-by-machine is a core mechanical/manufacturing pilot KPI.

### P2/UX candidates

1. Drill modal still exposes raw field label `customer_name`.
2. RAG follow-up suggestions after document answer are generic SQL suggestions, not document-aware.
3. Metric label duplication: `OEE (hiệu suất thiết bị) (hiệu suất thiết bị)`.
4. Some completed states still show stale `Đang phân tích dữ liệu...` in the main result panel for unsupported/mechanical-mismatch cases.

## What Passed

- Safari trial smoke for 3 core questions.
- Admin mechanical honest-abstain for ESG/carbon and CSAT.
- Admin mechanical valid production query did not false-abstain.
- RAG pure SOP question is usable and source-grounded.
- Point-drill opens a modal with data, lineage, and SQL section.
- Growth Excel import can commit a partial replace from file 10, with explicit destructive-action confirmation.
- Workspace readiness no longer stayed visibly `Data: pending` after successful file 10 import.
- Exact-month OEE query no longer crashes, though relative-date OEE still leaks SQLite `date(...)` syntax and no chart/brush is produced.

## Not Fully Tested In This Pass

- Multi-file Excel import on prod. This pass committed one file (`10_excel_chuan_full_mechanical_manufacturing_may_2026.xlsx`) only.
- Real mobile Safari/Chrome. Desktop Safari trial was founder-tested; mobile touch brush/drill still needs a real device pass.
- Tenant isolation K1. Requires coordinating a second tenant-specific unique value and avoiding disclosure in screenshots.
- Workspace Hub member invite / briefing email send. These create external side effects and should be done with explicit test email confirmation.

## Recommended Next Actions

1. Fix total-revenue intent/planner route for mechanical.
2. Fix mechanical downtime-by-machine deterministic route.
3. Fix day-grain mechanical trend builders/routing so `OEE theo ngày` and `Sản lượng theo ngày theo máy` produce line+brush with actual day grain, and audit relative-date helpers for Postgres-native SQL.
4. Harden chart metric selection so visualization uses the same primary measure as the question/result, independent of persona/cache.
5. Rework fusion answer synthesis to force a single recommendation logic: explicit scoring/ranking criteria, SQL table first, doc evidence second, no contradictory lead entity.
6. Clean drill and RAG/fusion UX copy: Vietnamese labels, no raw `customer_name`, no markdown artifacts, document-aware follow-up suggestions.
