# KPI Catalog — Enriched (v2 design)

**Status:** Design draft, not yet merged into `templates/*/metrics.yml`.
**Anchor standards:** VAS Thông tư 200/2014 (chart of accounts), Nghị định 123/2020 (e-invoice), plus industry-specific standards per template.
**Cache impact:** Merging this catalog requires bumping `CACHE_KEY_VERSION` in `backend/cache.py` from `sql-v8-demo9-locked` → `sql-v9-enriched-2026q2`.

---

## How to read this catalog

Each KPI has:

| Field | Meaning |
|---|---|
| `name` | Stable identifier used in planner intent + SQL |
| `label` | Vietnamese display name |
| `category` | NEW field — `core` / `accounting_vas` / `operational` / `risk` / `optional` |
| `standard_ref` | NEW field — citation (TT200/PMI/STR/NRF/...) |
| `formula` | SQL fragment, may use shared CTEs |
| `grain` | Smallest time bucket the metric is meaningful at |
| `owner` | Functional team responsible for the metric definition |
| `aliases` | Tokens the planner can match (VN + EN + slug) |
| `requires_tables` | NEW field — tables that must exist for SQL to run |

KPIs marked `[NEW]` are proposed additions. KPIs marked `[KEEP]` exist today and need no change. KPIs marked `[FIX]` exist today but have a known bug.

---

## Template 1: heavy_industry — 25 KPIs

### Core financial (5)

| # | name | label | std | grain | notes |
|---|---|---|---|---|---|
| 1 | `revenue_recognized` `[KEEP]` | Doanh thu ghi nhận | VAS TT200 §511 | month | Existing. Add `standard_ref`. |
| 2 | `revenue_billed` `[KEEP]` | Doanh thu đã xuất HĐ | NĐ 123/2020 | month | Existing. |
| 3 | `cost` `[KEEP]` | Chi phí dự án | VAS TT200 §632/§154 | month | Rename to `cost_direct` for clarity. |
| 4 | `profit` `[KEEP]` | Lợi nhuận gộp dự án | VAS TT200 §421 derived | month | Existing. |
| 5 | `margin` `[KEEP]` | Biên lợi nhuận gộp | — | month | Existing. |

### EVM — Earned Value Management (5 NEW)

PMI PMBOK 7th edition. Fields already in `fact_work_progress` (`earned_value`, `planned_value_to_date`, `percent_complete`) — just need metrics on top.

```yaml
- name: spi
  label: Schedule Performance Index (SPI)
  category: operational
  standard_ref: "PMI PMBOK §EVM"
  description: |
    SPI = Earned Value / Planned Value. SPI < 1 → trễ tiến độ; SPI > 1 → nhanh hơn kế hoạch.
    Tính trên toàn dự án (tổng work packages) hoặc per work package.
  formula:
    type: sql
    expression: |
      ROUND(SUM(wp.earned_value) / NULLIF(SUM(wp.planned_value_to_date), 0), 4)
      FROM fact_work_progress wp
  grain: month
  owner: PMO
  requires_tables: [fact_work_progress]
  aliases: [SPI, schedule performance, hiệu suất tiến độ]

- name: cpi
  label: Cost Performance Index (CPI)
  category: operational
  standard_ref: "PMI PMBOK §EVM"
  description: |
    CPI = Earned Value / Actual Cost. CPI < 1 → đang chi vượt budget.
    Tiêu chuẩn project quản trị: CPI ≥ 0.95 acceptable, ≥ 1.00 good.
  formula:
    type: sql
    expression: |
      WITH ac AS (SELECT project_id, SUM(cost) AS actual_cost FROM fact_project_finance GROUP BY project_id)
      SELECT ROUND(SUM(wp.earned_value) / NULLIF(SUM(ac.actual_cost), 0), 4)
      FROM fact_work_progress wp
      JOIN ac ON ac.project_id = wp.project_id
  grain: month
  owner: PMO
  requires_tables: [fact_work_progress, fact_project_finance]

- name: eac
  label: Estimate at Completion (EAC)
  category: operational
  standard_ref: "PMI PMBOK §EVM"
  description: |
    EAC = Budget at Completion / CPI = dự báo tổng chi phí thực tế khi hoàn thành dự án.
    Dùng để cảnh báo sớm vượt budget khi CPI < 1.
  formula:
    type: sql
    expression: |
      -- BAC = contract_value (giả định không có overhead)
      ROUND(SUM(c.contract_value) / NULLIF(:cpi, 0), 0)
      FROM dim_contract c WHERE c.project_id = :project_id
  grain: project
  owner: PMO

- name: vac
  label: Variance at Completion (VAC)
  category: operational
  standard_ref: "PMI PMBOK §EVM"
  description: |
    VAC = BAC − EAC. Số âm = dự kiến vượt budget tại completion.
  formula:
    type: sql
    expression: "MAX(c.contract_value) - :eac FROM dim_contract c WHERE c.project_id = :project_id"
  grain: project
  owner: PMO

- name: percent_complete_weighted
  label: % hoàn thành trọng số theo work package
  category: operational
  standard_ref: "PMI PMBOK"
  description: |
    Σ(earned_value) / Σ(planned_total_value). Khác với `project_progress_vs_plan` ở chỗ
    weighted theo giá trị từng work package thay vì simple average.
  formula:
    type: sql
    expression: |
      ROUND(SUM(wp.earned_value) / NULLIF(SUM(wp.planned_value_to_date), 0), 4)
      FROM fact_work_progress wp WHERE wp.project_id = :project_id
  grain: project
  owner: PMO
```

### Cash & treasury (4 NEW)

```yaml
- name: dso_aging_weighted
  label: DSO theo bucket AR aging
  category: operational
  standard_ref: "VAS TT200 §131"
  description: |
    Days Sales Outstanding weighted theo aging bucket.
    Bucket weights: 0-30 (15), 31-60 (45), 61-90 (75), 91-180 (135), >180 (270).
    DSO > 90 ngày là red flag cho ngành EPC.
  formula:
    type: sql
    expression: |
      ROUND(SUM(
        CASE bucket
          WHEN '0-30' THEN amount * 15
          WHEN '31-60' THEN amount * 45
          WHEN '61-90' THEN amount * 75
          WHEN '91-180' THEN amount * 135
          ELSE amount * 270
        END) / NULLIF(SUM(amount), 0), 1)
      FROM fact_ar_aging WHERE as_of_date = :as_of_date
  grain: month
  owner: F&A Team
  requires_tables: [fact_ar_aging]
  aliases: [DSO, công nợ trung bình, số ngày thu tiền]

- name: advance_payment_ratio
  label: Tỷ lệ tạm ứng vs giá trị HĐ
  category: operational
  standard_ref: "NĐ 37/2015 hợp đồng xây dựng"
  description: |
    Tỷ lệ tiền tạm ứng đã nhận trên tổng giá trị HĐ.
    Theo NĐ 37/2015, tạm ứng tối đa 50% (xây dựng dân dụng) hoặc 30% (hợp đồng tư vấn).
  formula:
    type: sql
    expression: |
      ROUND(SUM(CASE WHEN b.status = 'advance' THEN b.billed_value ELSE 0 END)
            / NULLIF(MAX(c.contract_value), 0), 4)
      FROM fact_contract_billing b JOIN dim_contract c ON b.contract_id = c.contract_id
  grain: contract
  owner: F&A Team

- name: retention_money_outstanding
  label: Tiền giữ lại bảo hành (retention)
  category: operational
  standard_ref: "NĐ 37/2015 §18"
  description: |
    Thông thường 5-10% giá trị HĐ giữ lại đến hết thời hạn bảo hành.
    Số dương = chưa được giải ngân, đại diện working capital bị khóa.
  formula:
    type: sql
    expression: "SUM(CASE WHEN b.status = 'retained' THEN b.billed_value ELSE 0 END) FROM fact_contract_billing b"
  grain: contract
  owner: F&A Team

- name: bg_outstanding
  label: Bảo lãnh ngân hàng còn hiệu lực
  category: risk
  standard_ref: "Thông tư 11/2022/TT-NHNN"
  description: |
    Tổng giá trị BG (bảo lãnh thực hiện HĐ + tạm ứng + bảo hành) còn hiệu lực.
    Cần thêm bảng `fact_bank_guarantee` (bg_id, contract_id, type, value, expiry_date).
  formula:
    type: sql
    expression: "SUM(value) FROM fact_bank_guarantee WHERE expiry_date >= date('now')"
  grain: snapshot
  owner: Treasury
  requires_tables: [fact_bank_guarantee]
```

### Procurement (3 NEW)

```yaml
- name: po_commitment_open
  label: Giá trị PO còn mở
  category: operational
  description: |
    Σ(PO value) − Σ(PO invoiced amount) cho các PO chưa close.
    Đại diện commitments chưa được record vào AP.
  requires_tables: [fact_purchase_order]
  standard_ref: "VAS TT200 §331"

- name: supplier_otd
  label: Tỷ lệ giao hàng đúng hạn của nhà cung cấp
  category: operational
  description: "% delivery thực tế <= delivery promised theo PO."
  requires_tables: [fact_purchase_order, dim_supplier]

- name: material_price_variance
  label: Biến động giá vật tư so với plan
  category: operational
  description: "(unit_price_actual − unit_price_standard) × qty_received."
  requires_tables: [fact_purchase_order, dim_material]
```

### HSE — Health, Safety, Environment (3 NEW)

```yaml
- name: trir
  label: Total Recordable Incident Rate
  category: risk
  standard_ref: "ISO 45001 / OSHA 1904"
  description: |
    TRIR = (số vụ tai nạn recordable × 200,000) / tổng giờ làm việc.
    Target ngành dầu khí: ≤ 0.5. Trên 1.0 cần action plan.
  formula:
    type: sql
    expression: |
      ROUND(COUNT(CASE WHEN severity IN ('lost_time','medical','restricted') THEN 1 END) * 200000.0
            / NULLIF(SUM(worker_hours), 0), 2)
      FROM fact_hse_incident i JOIN fact_worker_hours w ON i.project_id = w.project_id
  requires_tables: [fact_hse_incident, fact_worker_hours]

- name: ltifr
  label: Lost Time Injury Frequency Rate
  category: risk
  standard_ref: "ISO 45001"
  description: "LTI × 1,000,000 / tổng giờ làm. Đo riêng severe incidents."
  requires_tables: [fact_hse_incident, fact_worker_hours]

- name: near_miss_count
  label: Số vụ suýt tai nạn (near-miss) đã báo cáo
  category: risk
  standard_ref: "HSE leading indicator"
  description: |
    Đếm số near-miss reports trong kỳ. Tăng = văn hóa báo cáo tốt, không phải xấu.
    Drop đột ngột → cảnh báo under-reporting.
```

### Existing kept (5)

`billing_realization_rate`, `contract_progress`, `project_progress_vs_plan`, `backlog_value`, `billing_gap`, `cost_variance`, `on_time_delivery_rate` — giữ nguyên, thêm `category` + `standard_ref` field.

### VAS accounting (3 NEW)

Dependent on `fact_journal_entry` + `dim_account` (xem `vas-overlay-spec.md`).

```yaml
- name: doanh_thu_tk511
  label: Doanh thu theo TK 511 (VAS)
  category: accounting_vas
  standard_ref: "VAS TT200 §511"
  description: |
    Tổng credit của TK 511 (Doanh thu bán hàng & cung cấp dịch vụ) trong kỳ.
    Khác với `revenue_recognized` ở chỗ tính từ ledger (audit-grade), không phải fact_project_finance.
  formula:
    type: sql
    expression: |
      SELECT SUM(amount) FROM fact_journal_entry
      WHERE credit_account LIKE '511%'
        AND posting_date BETWEEN :date_from AND :date_to
  requires_tables: [fact_journal_entry, dim_account]

- name: gia_von_tk632
  label: Giá vốn theo TK 632
  category: accounting_vas
  standard_ref: "VAS TT200 §632"
  formula:
    type: sql
    expression: |
      SELECT SUM(amount) FROM fact_journal_entry
      WHERE debit_account LIKE '632%' AND posting_date BETWEEN :date_from AND :date_to

- name: chenh_lech_vas_vs_dieu_hanh
  label: Chênh lệch doanh thu VAS vs điều hành
  category: accounting_vas
  description: |
    `doanh_thu_tk511` − `revenue_recognized`. Chênh > 5% = signal accounting/ops desync.
```

---

## Template 2: commerce_logistics — 25 KPIs

### Core (4)

| # | name | label | std | grain |
|---|---|---|---|---|
| 1 | `revenue_by_channel` `[KEEP]` | Doanh thu theo kênh | NRF + VAS §511 | month |
| 2 | `gross_margin_pct` `[KEEP]` | Tỷ suất LN gộp | NRF | month |
| 3 | `aov` `[KEEP]` | Giá trị đơn TB | NRF | month |
| 4 | `revenue_net` `[NEW]` | Doanh thu thuần (sau giảm giá + returns) | NRF | month |

```yaml
- name: revenue_net
  label: Doanh thu thuần
  category: core
  standard_ref: "NRF / VAS TT200 §521 (giảm trừ)"
  description: |
    Gross revenue − discounts − returns. Khác `revenue_by_channel` ở chỗ trừ returns
    (is_returned=1 trong fact_sales) và actual discount_pct applied.
  formula:
    type: sql
    expression: |
      ROUND(SUM(revenue * (1 - COALESCE(discount_pct, 0))
                * CASE WHEN is_returned = 1 THEN 0 ELSE 1 END), 0)
      FROM fact_sales
```

### NRF retail core (4 NEW)

```yaml
- name: sell_through_rate
  label: Tỷ lệ bán hết (sell-through)
  category: operational
  standard_ref: "NRF"
  description: |
    Units sold / units received in period. Tiêu chuẩn fast fashion: ≥70%/season; staples: ≥85%/year.
  formula:
    type: sql
    expression: |
      WITH sold AS (SELECT product_id, SUM(qty) AS qty_sold FROM fact_sales
                    WHERE order_date BETWEEN :date_from AND :date_to GROUP BY product_id),
           received AS (SELECT product_id, SUM(qty_received) AS qty_received FROM fact_inventory_receipt
                        WHERE received_date BETWEEN :date_from AND :date_to GROUP BY product_id)
      SELECT ROUND(SUM(s.qty_sold) * 1.0 / NULLIF(SUM(r.qty_received), 0), 4)
      FROM received r LEFT JOIN sold s ON r.product_id = s.product_id
  requires_tables: [fact_sales, fact_inventory_receipt]

- name: gmroi
  label: Gross Margin Return on Inventory Investment
  category: operational
  standard_ref: "NRF"
  description: |
    Gross margin $ / average inventory cost. NRF benchmark: ≥2.0 healthy, ≥3.0 excellent.
  formula:
    type: sql
    expression: |
      WITH gm AS (SELECT SUM(revenue - cogs) AS gross_margin FROM fact_sales WHERE ...),
           avg_inv AS (SELECT AVG(qty_on_hand * p.unit_cost) AS avg_cost
                       FROM fact_inventory i JOIN dim_product p ON i.product_id = p.product_id)
      SELECT ROUND(gm.gross_margin / NULLIF(avg_inv.avg_cost, 0), 2) FROM gm, avg_inv

- name: markdown_pct
  label: Tỷ lệ markdown
  category: operational
  standard_ref: "NRF"
  description: |
    (Σ list_price − Σ revenue_actual) / Σ list_price. Markdown cao = sản phẩm bán không như giá kỳ vọng.
  formula:
    type: sql
    expression: |
      ROUND((SUM(qty * p.unit_price) - SUM(s.revenue)) / NULLIF(SUM(qty * p.unit_price), 0), 4)
      FROM fact_sales s JOIN dim_product p ON s.product_id = p.product_id

- name: sales_per_sqm
  label: Doanh thu/m² (cửa hàng offline)
  category: operational
  standard_ref: "NRF retail KPI"
  description: |
    Tổng doanh thu / tổng diện tích sàn (m²). Cần `dim_store.area_sqm`.
    Benchmark FMCG VN: 0.8-1.5tr/m²/tháng.
  requires_tables: [fact_sales, dim_store]
```

### SCOR — Supply Chain Operations Reference (1 NEW)

```yaml
- name: perfect_order_rate
  label: Tỷ lệ đơn hoàn hảo (Perfect Order)
  category: operational
  standard_ref: "SCOR Model"
  description: |
    % đơn đạt cả 4 điều kiện: on-time + complete + damage-free + correct documentation.
    SCOR Excellence: ≥95%.
  formula:
    type: sql
    expression: |
      ROUND(COUNT(CASE WHEN d.is_on_time = 1 AND d.is_complete = 1
                       AND d.is_damage_free = 1 AND d.is_doc_correct = 1
                       THEN 1 END) * 1.0 / NULLIF(COUNT(*), 0), 4)
      FROM fact_delivery d
  -- requires extending fact_delivery with is_complete, is_damage_free, is_doc_correct
```

### Last-mile VN (4 NEW)

```yaml
- name: ndr_first_attempt
  label: Tỷ lệ giao thất bại lần 1 (NDR)
  category: operational
  standard_ref: "GHTK/VTP/Grab benchmark"
  description: |
    % đơn fail ở attempt #1. Benchmark VN: ≤15% là tốt cho COD.
  formula:
    type: sql
    expression: |
      ROUND(COUNT(CASE WHEN attempt_no = 1 AND status = 'failed' THEN 1 END) * 1.0
            / NULLIF(COUNT(DISTINCT shipment_id), 0), 4)
      FROM fact_delivery_attempt
  requires_tables: [fact_delivery_attempt]

- name: avg_reattempts
  label: Số lần giao lại trung bình
  category: operational
  description: "AVG(attempts per shipment)."

- name: cod_collection_rate
  label: Tỷ lệ thu hộ COD thành công
  category: operational
  description: |
    Σ(cod_collected) / Σ(cod_expected). COD = Cash on Delivery, ~70% e-commerce VN.

- name: fuel_cost_per_km
  label: Chi phí nhiên liệu/km
  category: operational
  description: "SUM(fuel_cost) / SUM(distance_km)."
  requires_tables: [fact_vehicle_usage]
```

### Marketplace economics (3 NEW)

```yaml
- name: marketplace_commission_rate
  label: Tỷ lệ commission marketplace
  category: operational
  description: |
    Average % commission Shopee/Lazada/Tiki giữ lại. Cần fact_marketplace_settlement.

- name: voucher_subsidy_pct
  label: Tỷ lệ subsidy voucher
  category: operational
  description: "Voucher value seller chịu / gross revenue."

- name: ad_spend_roas
  label: ROAS quảng cáo
  category: optional
  description: "Revenue attributed / ad_spend. Cần marketing data."
```

### Inventory health (3 NEW)

```yaml
- name: aging_stock_pct
  label: Tỷ lệ hàng tồn quá hạn (>90 ngày)
  category: operational
  standard_ref: "APICS"
  description: |
    Σ(value of stock with last_movement > 90d ago) / Σ(total inventory value).
  formula:
    type: sql
    expression: |
      WITH last_sold AS (
        SELECT product_id, MAX(order_date) AS last_date FROM fact_sales GROUP BY product_id
      ),
      stock_value AS (
        SELECT i.product_id, i.qty_on_hand * p.unit_cost AS value
        FROM fact_inventory i JOIN dim_product p ON i.product_id = p.product_id
        WHERE i.snapshot_date = (SELECT MAX(snapshot_date) FROM fact_inventory)
      )
      SELECT ROUND(SUM(CASE WHEN ls.last_date < date('now','-90 days') OR ls.last_date IS NULL
                            THEN sv.value ELSE 0 END)
                   * 1.0 / NULLIF(SUM(sv.value), 0), 4)
      FROM stock_value sv LEFT JOIN last_sold ls ON sv.product_id = ls.product_id

- name: dead_stock_value
  label: Giá trị dead stock (>365 ngày không bán)
  category: operational
  description: "Σ(value of stock not sold in 365 days)."

- name: abc_class_distribution
  label: Phân loại ABC theo doanh thu
  category: operational
  standard_ref: "Pareto / APICS"
  description: |
    Trả về count SKUs trong class A (top 80% revenue), B (next 15%), C (last 5%).
```

### Compliance VN (2 NEW)

```yaml
- name: gps_coverage_pct
  label: Tỷ lệ chuyến có GPS data đầy đủ
  category: risk
  standard_ref: "NĐ 10/2020 + NĐ 47/2022"
  description: |
    Theo NĐ 10/2020, xe tải ≥3.5T phải có thiết bị giám sát hành trình.
    GPS coverage thấp = risk vi phạm.

- name: driver_hours_violation_count
  label: Số lượt vi phạm giờ lái xe
  category: risk
  standard_ref: "Luật GTĐB §65 (lái xe ≤10h/ngày, ≤4h liên tục)"
```

### VAS accounting (3 NEW)

Same pattern as heavy_industry: `doanh_thu_tk511_theo_kenh`, `gia_von_tk632`, `ton_kho_tk156`.

### Existing kept (5)

`inventory_turnover`, `dio`, `stockout_rate`, `repeat_purchase_rate`, `on_time_delivery_pct`, `cost_per_delivery`, `fleet_utilization`, `return_rate`, `same_day_delivery_pct`, `cac` — giữ. `cac` đang `formula: NULL` → giữ làm placeholder + mark `category: optional`.

---

## Template 3: real_estate_services — 25 KPIs

### Core RE (4)

| # | name | label | std | grain |
|---|---|---|---|---|
| 1 | `units_sold` `[KEEP]` | Số căn đã bán | — | month |
| 2 | `asp` `[KEEP]` | Giá bán TB | — | month |
| 3 | `sell_through_rate` `[KEEP]` | Tỷ lệ hấp thụ | VN market | month |
| 4 | `conversion_rate` `[KEEP]` | Booking → contract | — | month |

### Real estate Vietnam-specific (3 NEW)

```yaml
- name: recognized_revenue_pct_completion
  label: Doanh thu ghi nhận theo % hoàn thành (IFRS 15)
  category: accounting_vas
  standard_ref: "IFRS 15 + VAS TT200 §5117"
  description: |
    Σ(sale_price × completion_pct) − doanh thu đã ghi nhận trước đó.
    Áp dụng IFRS 15 cho BĐS dự án xây dựng đa kỳ.
  formula:
    type: sql
    expression: |
      SUM(s.sale_price * s.completion_pct) - SUM(s.recognized_revenue_prior)
      FROM fact_sales s

- name: deferred_revenue_balance
  label: Doanh thu chưa ghi nhận (TK 3387)
  category: accounting_vas
  standard_ref: "VAS TT200 §3387"
  description: |
    Σ(tiền đã thu) − Σ(doanh thu đã ghi nhận). Balance dương = nợ ghi nhận trong tương lai.

- name: bg_chu_dau_tu_active
  label: BG ngân hàng của chủ đầu tư còn hiệu lực
  category: risk
  standard_ref: "Luật KDBĐS 2023 §27"
  description: |
    Luật KDBĐS 2023 yêu cầu chủ đầu tư phải có BG ngân hàng trước khi bán BĐS hình thành tương lai.
    Metric = SUM(value) WHERE issuer_type='bank' AND expiry_date >= NOW().
  requires_tables: [fact_bank_guarantee]
```

### Pipeline (2 NEW + 1 FIX)

```yaml
- name: pipeline_coverage  # [FIX]
  label: Hệ số phủ pipeline
  description: |
    SỬA: Hiện đang NULLIF(0, 0) → luôn NULL. Cần dim_target để có denominator.
  formula:
    type: sql
    expression: |
      SELECT ROUND(SUM(b.booking_amount) / NULLIF(MAX(t.target_revenue), 0), 2)
      FROM fact_booking b
      JOIN dim_target t ON t.period_month = strftime('%Y-%m', :as_of_date)
                       AND t.metric = 'revenue'
      WHERE b.status IN ('pending', 'confirmed')
        AND b.booking_date >= date(:as_of_date, '-30 days')
  requires_tables: [fact_booking, dim_target]

- name: booking_to_sale_velocity_days
  label: Số ngày trung bình từ booking → contract
  category: operational
  description: "AVG(contract_date − booking_date) cho các deals chốt."

- name: lead_to_booking_velocity_days
  label: Số ngày trung bình từ lead → booking
  category: operational
  description: |
    Cần fact_lead với lead_date. Nếu chưa có, mark optional.
```

### Hospitality — STR/HotStats full (4 NEW)

```yaml
- name: trevpar
  label: Total RevPAR (gồm F&B + spa + dịch vụ phụ)
  category: operational
  standard_ref: "STR / HotStats"
  description: |
    (room_revenue + non_room_revenue) / available_rooms. Tổng quát hơn RevPAR.
  formula:
    type: sql
    expression: |
      ROUND((SUM(o.room_revenue) + COALESCE(SUM(r.amount), 0))
            / NULLIF(SUM(o.available_rooms), 0), 0)
      FROM fact_occupancy o
      LEFT JOIN fact_revenue r ON r.property_id = o.property_id AND r.period_date = o.date
        AND r.revenue_type IN ('service','rental')

- name: goppar
  label: Gross Operating Profit per Available Room
  category: operational
  standard_ref: "HotStats / STR"
  description: |
    Gross operating profit / available rooms. Cần fact_hotel_expense.

- name: alos
  label: Average Length of Stay
  category: operational
  standard_ref: "STR"
  description: |
    AVG(checkout_date − checkin_date) cho reservations.
    Cần fact_reservation (chưa có trong schema hiện tại).

- name: market_penetration_index
  label: Market Penetration Index (MPI)
  category: operational
  standard_ref: "STR"
  description: |
    Property OCC / market OCC. Cần dim_market_benchmark feed bên ngoài.
```

### F&B chain — NRA standards (3 NEW)

```yaml
- name: prime_cost_ratio
  label: Prime Cost Ratio (Food + Labor)
  category: operational
  standard_ref: "NRA (National Restaurant Association)"
  description: |
    (food_cost + labor_cost) / revenue. Benchmark NRA: ≤60% healthy, ≤55% excellent.
    Food cost = cogs trong fact_revenue. Labor cần fact_payroll.
  requires_tables: [fact_revenue, fact_payroll]

- name: check_average
  label: Doanh thu trung bình mỗi bàn / order
  category: operational
  standard_ref: "NRA"
  description: "Revenue / số orders (check count)."

- name: table_turn_rate
  label: Tỷ lệ vòng quay bàn
  category: operational
  description: "Số orders / số bàn / shift. Cần dim_table + fact_check với table_id."
```

### Professional services — SPI (3 NEW)

```yaml
- name: utilization_rate
  label: Tỷ lệ sử dụng nhân sự (billable / total hours)
  category: operational
  standard_ref: "SPI (Service Performance Insight)"
  description: |
    Σ(billable_hours) / Σ(total_hours). SPI benchmark consulting: 70-80%.
  requires_tables: [fact_timesheet]

- name: realization_rate
  label: Tỷ lệ thực thu (billed vs billable)
  category: operational
  standard_ref: "SPI"
  description: |
    Σ(billed_hours × rate_billed) / Σ(billable_hours × rate_standard). Đo discount/giảm giá.

- name: wip_aging
  label: WIP aging (giờ làm chưa bill)
  category: operational
  standard_ref: "SPI"
  description: |
    Σ(billable_hours × rate) chưa được xuất hóa đơn, breakdown theo aging bucket.
```

### Existing kept (8)

`occupancy_rate`, `revpar`, `adr`, `sss_growth`, `clv`, `commission_payout`, `cogs_pct_fnb` — giữ nguyên, thêm `category` + `standard_ref`.

### VAS accounting (3 NEW)

```yaml
- name: doanh_thu_tk5117
  label: Doanh thu BĐS theo TK 5117
  category: accounting_vas
  standard_ref: "VAS TT200 §5117"

- name: tien_nhan_truoc_tk131
  label: Tiền KH ứng trước (TK 131 credit)
  category: accounting_vas
  standard_ref: "VAS TT200 §131"

- name: chi_phi_san_pham_dang_dang_tk154
  label: Chi phí SXKD dở dang (TK 154 — chi phí dự án BĐS)
  category: accounting_vas
  standard_ref: "VAS TT200 §154"
```

---

## Summary

| Template | KPIs today | KPIs after enrichment | New tables required |
|---|---|---|---|
| heavy_industry | 13 | 25 | `fact_bank_guarantee`, `fact_purchase_order`, `dim_supplier`, `fact_hse_incident`, `fact_worker_hours` |
| commerce_logistics | 13 | 25 | `fact_inventory_receipt`, `fact_delivery_attempt`, `fact_vehicle_usage`, `fact_marketplace_settlement`, `dim_store` |
| real_estate_services | 13 | 25 | `dim_target`, `fact_reservation`, `fact_hotel_expense`, `fact_payroll`, `fact_timesheet`, `dim_market_benchmark` |
| **Shared** | — | +9 (VAS) | `dim_account`, `fact_journal_entry`, `dim_organization`, `dim_date`, `dim_einvoice` (optional), `fact_tax_declaration` (optional) |

**Total new KPIs:** 36 per template × 3 templates + 9 shared = ~117 new metric definitions, ~12 new tables.

**Realistic delivery:** không nên ship tất cả new tables ngay. Đề xuất phân 2 phases:
- **Phase A (V2 demo):** EVM + NRF + STR full + VAS overlay. ~6 new tables, ~50 KPIs total. 2-3 tuần.
- **Phase B (V3):** HSE, Procurement, Marketplace, F&B/Pro services. Rest of tables/KPIs.

Phase A tự nó đã đủ để claim "MISA-compatible, PMI/NRF/STR aligned" cho 3 templates.
