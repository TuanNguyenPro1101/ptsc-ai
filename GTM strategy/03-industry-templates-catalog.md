# ORCA AI — Industry Templates Catalog
## Pre-built Schemas, KPIs, Sample Corpus & Starter Questions · May 2026

---

## Context

Mỗi template là một "starter pack" giúp Fast Track user **chỉ cần upload Excel của mình là chạy được**, không cần data engineer setup. Template gồm 5 phần:

1. **Schema** — bảng + relationship
2. **KPIs** — 10–15 chỉ số pre-defined với formula + NL description
3. **Sample RAG corpus** — 6–8 docs tiếng Việt (contracts, regulations, policies)
4. **Starter questions** — 10 câu hỏi gợi ý
5. **Excel template file** — empty workbook với column headers cho user download

User có thể:
- Dùng nguyên template default
- Override bất kỳ KPI nào (Definition Editor trong onboarding step 6)
- Thêm KPI mới
- Thêm RAG docs riêng (upload PDF/DOCX)
- Đổi sang template khác bất cứ lúc nào

**Tham chiếu:**
- Wizard flow: `02-fast-track-website-plan.md` §Step 4 + §Step 6
- Schema reuse: `ptsc-chat-data/backend/fna_data_contract.py` (làm base cho Heavy Industry)
- Existing corpus: `ptsc-chat-data/docs/sample-rag/` (Heavy Industry đã sẵn)

---

## Template Anatomy (Common Structure)

Mỗi template nằm trong thư mục `templates/<industry_slug>/`:

```
templates/heavy-industry/
├── metrics.yml              # KPI definitions (dbt-style)
├── schema.sql               # Table DDL
├── data_contract.py         # Pydantic validation rules
├── starter_questions.json   # 10 câu hỏi VN + EN
├── excel_template.xlsx      # Empty workbook cho user download
├── sample_corpus/
│   ├── README.md            # Manifest list of files
│   ├── contract_*.md        # 2–3 contract templates
│   ├── regulation_*.md      # 2–3 regulation extracts
│   ├── policy_*.md          # 1–2 internal policy samples
│   └── audit_*.md           # 1 audit report sample
└── landing/
    ├── hero.md              # Landing page copy
    ├── faq.md               # Industry-specific FAQ
    └── case_study.md        # Customer story placeholder
```

---

## Template #1 — Heavy Industry & EPC

**Target:** Oil & Gas (PTSC, PVN, EVN), Manufacturing (sản xuất nặng), EPC contractors (Conteccons, Coteccons, Newtecons), Infrastructure (cầu, đường, nhà máy), Mining.

**Status:** ✅ **READY** — corpus + schema đã có từ pilot PTSC, chỉ cần generalize column names.

### Schema (tái dùng từ FNA data contract)

```
dim_business_unit (mã BU, tên BU, người phụ trách)
  └─ dim_customer (mã KH, tên KH, segment, country)
      └─ dim_contract (số HĐ, ngày ký, giá trị, currency, BU, KH)
          └─ dim_project (mã DA, tên DA, loại, ngày start/end, contract_id)
              ├─ fact_project_finance (revenue, cost, profit theo period)
              ├─ fact_contract_billing (số hóa đơn, ngày, giá trị, % thực thu)
              └─ fact_progress (% hoàn thành, milestone, plan vs actual)
```

### KPIs (12)

| KPI | NL Description | Formula sketch |
|---|---|---|
| `revenue_recognized` | Doanh thu ghi nhận theo % hoàn thành công việc | `SUM(fact_project_finance.revenue)` |
| `revenue_billed` | Doanh thu đã xuất hóa đơn | `SUM(fact_contract_billing.amount)` |
| `contract_value_realized` | Giá trị HĐ đã thực hiện vs đã ký | `revenue_recognized / SUM(dim_contract.value)` |
| `project_progress_vs_plan` | Tiến độ thực tế so với kế hoạch | `actual_progress - planned_progress` |
| `cost_variance` | Chênh lệch chi phí thực tế vs budget | `actual_cost - budget` |
| `billing_realization_rate` | Tỷ lệ thu tiền trên doanh thu ghi nhận | `revenue_billed / revenue_recognized` |
| `customer_concentration` | Doanh thu top 3 KH / tổng doanh thu | `top3_revenue / total_revenue` |
| `project_margin_gross` | Lợi nhuận gộp dự án | `revenue - direct_cost` |
| `project_margin_net` | Lợi nhuận ròng dự án | `revenue - direct_cost - overhead_alloc` |
| `backlog_value` | Giá trị HĐ chưa thực hiện | `SUM(dim_contract.value) - revenue_recognized` |
| `dso` | Days Sales Outstanding — số ngày thu tiền trung bình | `(AR / revenue) * period_days` |
| `on_time_delivery_rate` | Tỷ lệ dự án giao đúng hạn | `COUNT(on_time) / COUNT(total)` |

### Sample RAG corpus (8 docs — ĐÃ SẴN)

Tái dùng từ `ptsc-chat-data/docs/sample-rag/`:
1. `hop_dong_pvn_binh_minh.md` — EPC contract template (Oil & Gas)
2. `hop_dong_vsp_lan_do.md` — Service contract template (drilling)
3. `quy_che_tam_ung.md` — Quy chế tạm ứng nội bộ
4. `quy_che_thanh_toan_nha_thau.md` — Quy chế thanh toán nhà thầu
5. `cong_van_pttep_gia_han.md` — Công văn gia hạn HĐ
6. `kiem_toan_noi_bo_2024.md` — Báo cáo kiểm toán nội bộ
7. `thong_tu_btc_thue_nha_thau.md` — Thông tư thuế nhà thầu
8. `quy_dinh_quan_ly_tai_san.md` — Nghị định quản lý tài sản

### Starter questions (10)

1. Top 5 dự án doanh thu tháng này?
2. Dự án nào đang trễ tiến độ trên 10%?
3. Doanh thu Q1 theo BU so với kế hoạch?
4. Top 3 khách hàng theo backlog?
5. Tỷ lệ thu tiền tháng trước có cải thiện không?
6. Quy định về thuế nhà thầu cho HĐ ngoại tệ?
7. Điều khoản thanh toán trong hợp đồng Bình Minh là gì?
8. Dự án nào có cost variance lớn nhất 6 tháng qua?
9. DSO trung bình theo nhóm khách hàng?
10. Liệt kê các milestone delayed trong 30 ngày qua?

### Required Excel files

User upload 3 sheets (template có sẵn cho download):
- `projects.xlsx` — mã DA, tên, BU, KH, ngày start/end, giá trị
- `contracts.xlsx` — số HĐ, KH, ngày ký, giá trị, currency
- `billing.xlsx` — số hóa đơn, ngày, giá trị, status

### Customization tips (suggest user thêm)

- **O&G specific:** tỷ lệ tận thu (recovery rate), workover vs drilling cost ratio
- **EPC specific:** claim variations, change order amount, retention release timing
- **Manufacturing specific:** OEE (Overall Equipment Effectiveness), defect rate
- **Mining specific:** stripping ratio, ore grade variance

### Custom column examples

- `project_type`: workover / drilling / EPC / O&M / consulting
- `customer_segment`: state-owned / private VN / MNC / foreign
- `currency`: VND / USD / EUR
- `payment_terms`: net30 / net60 / milestone-based

---

## Template #2 — Commerce & Logistics

**Target:** Retail chains, E-commerce (Tiki/Shopee sellers), Wholesale, 3PL providers, Fleet operators, Last-mile delivery.

**Status:** 🟡 **PARTIAL** — schema design xong, cần generate corpus mới (~3 ngày).

### Schema

```
dim_product (SKU, category, brand, supplier, unit_cost)
  └─ dim_warehouse (mã kho, location, capacity)
      └─ fact_inventory (SKU, warehouse, qty_on_hand, date)

dim_customer (mã KH, segment, channel, region)
  └─ fact_sales (order_id, SKU, qty, price, customer, channel, date)
      └─ fact_shipment (shipment_id, order_id, route, driver, status)
          └─ fact_delivery (delivery_id, shipment, on_time, customer_rating)

dim_route (mã tuyến, distance, region)
dim_driver (mã tài xế, license, vehicle_type)
```

### KPIs (13)

| KPI | NL Description | Formula sketch |
|---|---|---|
| `revenue_by_channel` | Doanh thu theo kênh (online/offline/marketplace) | `SUM(fact_sales.price * qty) GROUP BY channel` |
| `gross_margin_pct` | Tỷ suất lợi nhuận gộp | `(revenue - cogs) / revenue` |
| `inventory_turnover` | Vòng quay hàng tồn kho | `cogs / avg_inventory` |
| `dio` | Days Inventory Outstanding | `avg_inventory / cogs * 365` |
| `stockout_rate` | Tỷ lệ hết hàng (SKU x ngày out-of-stock) | `out_of_stock_days / total_days` |
| `aov` | Average Order Value | `total_revenue / order_count` |
| `cac` | Customer Acquisition Cost | `marketing_spend / new_customers` |
| `repeat_purchase_rate` | Tỷ lệ KH mua lại trong 90 ngày | `repeat_customers / total_customers` |
| `on_time_delivery_pct` | % giao hàng đúng hạn | `on_time_deliveries / total_deliveries` |
| `cost_per_delivery` | Chi phí trung bình mỗi đơn giao | `total_delivery_cost / delivery_count` |
| `fleet_utilization` | % thời gian xe hoạt động | `active_hours / available_hours` |
| `return_rate` | Tỷ lệ hoàn hàng | `returned_orders / total_orders` |
| `same_day_delivery_pct` | % đơn giao trong ngày | `same_day_orders / total_orders` |

### Sample RAG corpus (6 — cần generate)

1. `chinh_sach_doi_tra.md` — Inventory & return/refund policy
2. `hop_dong_3pl.md` — 3PL service agreement template
3. `sla_tai_xe.md` — Driver SLA agreement
4. `nghi_dinh_10_2020_van_tai.md` — VN logistics regulation extract (Nghị định 10/2020/NĐ-CP)
5. `dieu_khoan_khach_hang.md` — Customer T&C cho e-commerce
6. `quy_che_kho_van.md` — Quy chế quản lý kho

### Starter questions (10)

1. Top 5 SKU doanh thu cao nhất tuần qua?
2. SKU nào sắp hết hàng trong 7 ngày tới?
3. Doanh thu theo kênh tháng này vs tháng trước?
4. Tài xế nào có rating thấp nhất 30 ngày qua?
5. Tuyến giao nào có tỷ lệ trễ cao nhất?
6. Tổng chi phí vận chuyển Q1?
7. Chính sách hoàn hàng cho đơn marketplace là gì?
8. Quy định gì về thời gian giao hàng theo Nghị định 10/2020?
9. So sánh AOV B2B vs B2C tháng qua?
10. Khách hàng nào churn risk cao (no purchase 60+ ngày)?

### Required Excel files

User upload 4 sheets:
- `products.xlsx` — SKU, name, category, cost, supplier
- `sales.xlsx` — order_id, SKU, qty, price, customer, channel, date
- `inventory.xlsx` — SKU, warehouse, qty, date (snapshot daily/weekly)
- `shipments.xlsx` — order_id, route, driver, status, on_time

### Customization tips

- **B2C retail:** loyalty tier, customer LTV, basket analysis
- **B2B wholesale:** payment terms by customer, credit limit utilization
- **Marketplace seller:** commission %, refund rate by platform, ad spend ROI
- **3PL:** customer count per warehouse, peak season capacity
- **Fleet:** fuel cost per km, maintenance schedule adherence

---

## Template #3 — Real Estate & Services

**Target:** Property developers (Vinhomes, Novaland, Đất Xanh tier), Brokerages, Hospitality (hotel, resort), F&B chains, Professional services (consulting, agency).

**Status:** 🟡 **PARTIAL** — schema + KPI list xong, cần corpus + Excel template (~3 ngày).

### Schema

```
dim_property (mã BĐS, project, type, area_sqm, location)
  └─ dim_unit (mã unit, property, floor, type, price_list)
      └─ fact_sales (unit, customer, booking_date, contract_date, price)

dim_customer (mã KH, segment, source)
dim_agent (mã env, team, commission_tier)
dim_service_line (mã dịch vụ, type)

fact_booking (booking_id, property/unit, customer, date, status)
fact_occupancy (property, date, available_units, occupied_units)  -- hotel
fact_revenue (service_line, customer, date, amount, type)
fact_commission (agent, unit, amount, payout_date)
```

### KPIs (12)

| KPI | NL Description | Formula sketch |
|---|---|---|
| `units_sold` | Số căn đã bán trong kỳ | `COUNT(fact_sales WHERE contract_date IN period)` |
| `asp` | Average Selling Price | `total_sales_value / units_sold` |
| `sell_through_rate` | Tỷ lệ bán trên tổng inventory | `units_sold / total_inventory` |
| `occupancy_rate` | Tỷ lệ phòng có khách (hospitality) | `occupied / available` |
| `revpar` | Revenue Per Available Room | `room_revenue / available_room_nights` |
| `adr` | Average Daily Rate | `room_revenue / occupied_room_nights` |
| `sss_growth` | Same-Store Sales Growth (F&B) | `(this_period - last_period) / last_period` |
| `clv` | Customer Lifetime Value | `avg_order * order_freq * customer_lifespan` |
| `pipeline_coverage` | Pipeline so với target | `pipeline_value / target` |
| `conversion_rate` | Lead → contract conversion | `contracts / leads` |
| `commission_payout` | Tổng hoa hồng đã trả | `SUM(fact_commission)` |
| `cogs_pct_fnb` | Chi phí giá vốn / doanh thu (F&B) | `food_cost / fnb_revenue` |

### Sample RAG corpus (6 — cần generate)

1. `hop_dong_mua_ban_bds.md` — Real estate sales contract template
2. `chinh_sach_dat_cho.md` — Booking & cancellation policy (hospitality)
3. `hop_dong_dich_vu.md` — Service agreement (consulting/agency)
4. `luat_kinh_doanh_bds.md` — VN Real Estate Business Law extract
5. `hop_dong_nhuong_quyen.md` — Franchise agreement (F&B)
6. `dieu_khoan_loyalty.md` — Loyalty program T&C

### Starter questions (10)

1. Top 5 dự án BĐS có sell-through cao nhất?
2. Occupancy rate khách sạn tuần qua so với cùng kỳ năm trước?
3. Pipeline tháng tới có đủ phủ target Q2 không?
4. Same-store sales growth của các store F&B tháng qua?
5. Agent nào có commission cao nhất 6 tháng qua?
6. ADR theo segment khách (corp / leisure / OTA)?
7. Quy định về thuế chuyển nhượng BĐS theo Luật KD BĐS?
8. Conversion rate từ lead sang HĐ theo source?
9. CLV nhóm khách hàng VIP vs Regular?
10. Cost of goods sold % của chi nhánh A vs B?

### Required Excel files

User upload 3–4 sheets tùy sub-segment:
- **Real estate dev:** `properties`, `units`, `sales`, `bookings`
- **Hospitality:** `properties`, `bookings`, `occupancy`, `revenue`
- **F&B:** `stores`, `menu`, `sales`, `cogs`
- **Professional services:** `clients`, `engagements`, `time_billing`, `revenue`

### Customization tips

- **Residential dev:** legal status (sổ hồng / sổ đỏ), payment schedule milestones
- **Commercial dev:** tenant mix, lease term, anchor tenant flag
- **Hospitality:** booking channel (direct/OTA/corporate), seasonality factor
- **F&B chain:** new store ramp curve, menu engineering (star/cow/dog/puzzle)
- **Professional services:** utilization rate (billable hours / total), realization rate

---

## Template #4 — Financial Services (Regulated)

**Target:** Banks (corp + retail), Insurance (life + non-life), Fintech (lending, payment), Securities, Asset management.

**Status:** 🔴 **PLANNING** — cần legal review + corpus + compliance scaffolding (~1 tuần).

### ⚠ Important Positioning

Theo `Commercialization Strategy.md` §1.2, segment Financial Services được **route về Deep Track** vì compliance, data residency, audit requirements. Template này có 2 mục đích:

1. **Self-service demo (sandbox only)**: free tier với mock data, cho fintech SMB và analyst tự explore — không cho upload real data trên Fast Track
2. **Pre-sales asset cho Deep Track sales team**: KPI catalog + sample questions làm tài liệu trong pre-sales meeting với CFO/CRO banking/insurance

**Fast Track UX:**
- Card này hiển thị badge "⚠ Regulated — Contact sales for production use"
- User vẫn có thể chọn template cho free demo
- Khi user cố upload real data → modal "Industry này cần triển khai Enterprise. [Contact sales]"

### Schema

```
dim_customer (mã KH, segment_individual/corp, KYC_status, risk_tier)
                                                — PII fields tự động mask
dim_product (mã SP, type: loan/deposit/insurance/securities)
dim_branch (mã CN, region, type)
dim_channel (digital / branch / ATM / call_center / agent)

fact_transaction (txn_id, customer, product, amount, date, branch, channel)
fact_loan (loan_id, customer, product, principal, balance, rate, status, NPL_flag)
fact_deposit (deposit_id, customer, product, balance, maturity, rate)
fact_premium (policy_id, customer, product, premium_paid, status)
fact_claim (claim_id, policy, amount, status, paid_date)
```

### KPIs (15)

| KPI | NL Description | Formula sketch |
|---|---|---|
| `nim` | Net Interest Margin | `(interest_income - interest_expense) / earning_assets` |
| `npl_ratio` | Non-Performing Loan Ratio | `npl_balance / total_loans` |
| `cir` | Cost-to-Income Ratio | `opex / total_income` |
| `branch_roa` | Return on Assets by branch | `branch_profit / branch_assets` |
| `premium_written` | Tổng phí bảo hiểm thu được | `SUM(fact_premium.premium_paid)` |
| `combined_ratio` | Combined Ratio (insurance) | `(losses + opex) / premium_earned` |
| `loss_ratio` | Tỷ lệ tổn thất | `claims_paid / premium_earned` |
| `claim_frequency` | Tần suất claim | `claim_count / policy_count` |
| `claim_severity` | Mức độ tổn thất trung bình | `total_claims / claim_count` |
| `customer_attrition_rate` | Tỷ lệ KH rời đi | `churned_customers / total_customers` |
| `cross_sell_ratio` | KH có ≥2 sản phẩm | `multi_product_customers / total_customers` |
| `digital_adoption_pct` | % giao dịch qua kênh số | `digital_transactions / total_transactions` |
| `ldr` | Loan-to-Deposit Ratio | `total_loans / total_deposits` |
| `car` | Capital Adequacy Ratio | `eligible_capital / risk_weighted_assets` |
| `top_exposures` | Top 10 KH theo dư nợ | `TOP 10 customers BY loan_balance` |

### Sample RAG corpus (8 — cần legal review)

1. `thong_tu_39_2016_NHNN.md` — VN circular 39/2016/TT-NHNN (lending operations)
2. `basel_iii_tom_tat.md` — Basel III framework summary (VN bank applicability)
3. `hop_dong_bao_hiem.md` — Standard insurance contract template
4. `nghi_dinh_116_2013_aml.md` — AML/KYC policy (Decree 116/2013)
5. `quy_che_giao_dich_chung_khoan.md` — Securities trading rule
6. `chinh_sach_tin_dung.md` — Internal credit policy sample
7. `bao_cao_kiem_toan_ngan_hang.md` — Bank audit report template
8. `bao_cao_sbv_dinh_ky.md` — SBV reporting template

### Starter questions (10)

1. NPL ratio theo chi nhánh quý này vs quý trước?
2. Top 10 khách hàng dư nợ cao nhất?
3. NIM của mảng corp banking 6 tháng qua?
4. Combined ratio sản phẩm bảo hiểm xe cơ giới?
5. Tỷ lệ giao dịch digital theo tháng năm 2026?
6. Quy định gì về phân loại nợ theo TT39/2016?
7. CAR hiện tại có đạt yêu cầu SBV không?
8. Claim severity của sản phẩm bảo hiểm nhân thọ?
9. AML policy có quy định gì về giao dịch >300tr VND?
10. Customer attrition rate retail banking theo segment?

### Required Excel files (sandbox demo only)

- `customers.xlsx` — auto-masked PII columns
- `transactions.xlsx` — txn detail (anonymized)
- `products.xlsx` — product catalog
- `branches.xlsx` — branch network

### Compliance notes (mandatory cho Deep Track production)

- **PII masking**: từ moment upload, all PII auto-detected + masked (đã có C7 baseline)
- **Data residency**: VN-only hosting required (FPT Cloud / Viettel IDC)
- **Audit log retention**: 5 năm (vs default 90 ngày)
- **SBV reporting compatibility**: export to SBV reporting format
- **Encryption**: TDE at rest + TLS 1.3 in transit (đã có C7)
- **Access review**: quarterly automated review (SOC2 D6)
- **Penetration test**: annual third-party pen test required

### Customization tips

- **Corp banking:** industry concentration risk, single-name exposure limit
- **Retail banking:** segment by income tier, geographic concentration
- **Insurance non-life:** claim trend by hazard, fraud detection signals
- **Insurance life:** persistency rate, agent productivity
- **Fintech lending:** approval rate, FPD (First Payment Default), 30+/60+/90+ DPD bucket
- **Securities:** turnover ratio, margin lending exposure
- **Asset management:** AUM growth, expense ratio, performance vs benchmark

---

## Cross-Template Customization Framework

User có thể làm những gì sau bất kể template nào chọn:

### a. Thêm KPI mới
- UI: Definition Editor → "+ Thêm KPI mới"
- Required: name, NL description
- Optional: SQL formula (nếu để trống, LLM tự generate khi query)
- Tags để filter trong dashboard

### b. Sửa template KPI default
- Override stored trong `tenant_overrides/<org_id>.yml`
- Template default vẫn read-only — user thấy được "original" để compare
- "Reset to default" button restore template version

### c. Thêm column description
- Per column: business description (free text)
- Auto-suggest button: LLM gợi description từ column name + 5 sample rows
- Stored trong `column_descriptions` table với (org_id, table, column, description)

### d. Thêm RAG doc riêng
- Upload PDF/DOCX/MD
- Tagged với metadata: doc_type, department, project, sensitivity_level
- Indexed vào tenant-scoped RAG store
- Limit theo plan tier (Starter: 10, Growth: 100, Business: unlimited)

### e. Đổi industry template
- Setting page → "Change template"
- Warning: schema mới sẽ tạo migration; data đã upload có thể incompatible
- 2 options:
  - "Keep my data" — chỉ swap metrics + corpus, giữ schema cũ (advanced)
  - "Start fresh" — wipe data, dùng template mới hoàn toàn
- Recommend backup trước khi đổi

### Merge logic

```yaml
# Effective semantic layer for tenant org_42 with heavy-industry template:
effective_metrics = {
    # From templates/heavy-industry/metrics.yml (read-only)
    "revenue_recognized": { ... template default ... },
    "revenue_billed": { ... template default ... },
    ...

    # From tenant_overrides/org_42.yml (user customization)
    "revenue_recognized": { ... user override (wins) ... },
    "my_custom_kpi": { ... user-added ... },
}

# Cache key: semantic:org_42:v{template_version}:{override_hash}
```

---

## Template Expansion Roadmap

| Phase | Timeline | Templates to add |
|---|---|---|
| **Phase 1 (now)** | Month 1–3 | 4 templates trên (Heavy / Commerce / Real Estate / Financial) |
| **Phase 2** | Q3 2026 | Tách Manufacturing thành template riêng (khác EPC ở fact_production) |
| **Phase 3** | Q4 2026 | Healthcare, Education (theo demand từ signups) |
| **Phase 4** | Year 2 | Marketplace template — community contributed, ORCA curated |

**Trigger để add template mới:**
- ≥10 signups trong 30 ngày chọn "Other" industry với consistent vertical
- Sales pipeline có ≥3 prospects cùng industry
- SI partner request cho their customer base

---

## Sample Template File Format (YAML reference)

`templates/heavy-industry/metrics.yml` (excerpt):

```yaml
version: 1.0
industry: heavy_industry
language: vi
description: Heavy Industry & EPC template - O&G, manufacturing, EPC

metrics:
  - name: revenue_recognized
    label: Doanh thu ghi nhận
    description: |
      Tổng doanh thu ghi nhận theo % hoàn thành công việc của dự án,
      tính từ fact_project_finance. Loại trừ VAT và doanh thu chưa
      được nghiệm thu.
    formula:
      type: sql
      expression: SUM(fact_project_finance.revenue)
    grain: month
    owner: F&A Team
    tags: [revenue, financial, core]
    aliases: [doanh thu, revenue, sales]

  - name: project_progress_vs_plan
    label: Tiến độ vs kế hoạch
    description: |
      Chênh lệch tiến độ thực tế so với kế hoạch ban đầu,
      tính theo % hoàn thành.
    formula:
      type: sql
      expression: |
        fact_progress.actual_pct - fact_progress.planned_pct
    grain: project
    owner: PMO
    tags: [project, operational]
    aliases: [tiến độ, progress, delay]

  # ... 10 more KPIs
```

`templates/heavy-industry/starter_questions.json`:

```json
{
  "version": "1.0",
  "language": "vi",
  "questions": [
    {
      "id": "Q1",
      "text": "Top 5 dự án doanh thu tháng này?",
      "expected_intent": "analytics_query",
      "expected_metric": "revenue_recognized",
      "expected_dim": "dim_project"
    },
    {
      "id": "Q7",
      "text": "Điều khoản thanh toán trong hợp đồng Bình Minh là gì?",
      "expected_intent": "document_lookup",
      "expected_doc_type": "contract"
    }
    // ... 8 more
  ]
}
```

---

## How to Add a New Industry Template (Internal Runbook)

| Step | Owner | Deliverable | Effort |
|---|---|---|---|
| 1. Demand validation | Business | ≥10 signup "Other" or 3 sales prospects | Ongoing |
| 2. SME interview | Business | KPI list + sample question list (2 SMEs × 2h) | 1 tuần |
| 3. Schema design | Tech (Data Eng) | `templates/<industry>/schema.sql` + `data_contract.py` | 3 ngày |
| 4. metrics.yml draft | Tech + SME review | 10–15 KPIs with NL descriptions | 4 ngày |
| 5. Corpus generation | Business (LLM offline) | 6–8 docs VN, SME fact-check | 1 tuần |
| 6. Starter questions | Business | 10 questions, expected_intent labeled | 2 ngày |
| 7. Excel template | Tech | Empty workbook với column headers | 1 ngày |
| 8. Template card UI | Frontend | New card trong industry selection screen | 1 ngày |
| 9. Eval suite | Tech | 10 question fixture, ≥80% accuracy | 3 ngày |
| 10. Industry landing page | Marketing | `/industries/<slug>` SEO page | 3 ngày |
| 11. Launch | Marketing + Sales | Blog post + email campaign | 1 ngày |

**Total effort: ~3 tuần engineering + business effort, calendar ~4 tuần với parallel work.**

---

## Verification (template ready to ship)

Mỗi template ship phải pass checklist:

- [ ] `metrics.yml` có ≥10 KPIs với NL description ≥30 chars
- [ ] `schema.sql` tạo được clean trên Postgres + SQLite
- [ ] `data_contract.py` validate được sample Excel
- [ ] ≥6 RAG docs với header `# Title`, metadata block, body
- [ ] 10 starter questions, mỗi câu có `expected_intent`
- [ ] Excel template file download được, headers khớp data_contract
- [ ] Eval suite ≥80% accuracy trên 10 starter questions
- [ ] Industry landing page /industries/<slug> live với CTA "Start trial"
- [ ] SME review sign-off

---

## Open Decisions

| # | Decision | Owner | Default |
|---|---|---|---|
| 1 | Có cho user "merge" 2 templates (advanced user dual-vertical)? | PM | No — keep simple, 1 template per org |
| 2 | Template versioning — auto-upgrade hay opt-in? | Tech | Opt-in via Settings notification |
| 3 | Cho phép template private (custom built for 1 customer)? | PM | Yes cho Business+ tier |
| 4 | Marketplace template do community contribute — moderation policy? | PM | Year 2 decision |
| 5 | Industry sub-template (e.g., Heavy → O&G specific) — bao nhiêu deep? | PM | 1 level deep cho Year 1 |
