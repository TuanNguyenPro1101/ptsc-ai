# Phase A — Locked KPI List (v7 Production Target)

This document **locks** the KPI list shipping in Phase A of the template-enrichment initiative. It supersedes the wider catalog in `kpi-catalog.md` for purposes of v7 implementation.

Locking criteria:
1. KPI must compute against confirmed production schema (or template schema for `commerce_logistics` and `real_estate_services` until those have prod DBs).
2. KPI must have an industry-standard reference cited.
3. KPI must have at least 1 few-shot example planned.
4. KPI must be testable with currently available seed data.

KPIs that fail one or more criteria are deferred to Phase B (see `kpi-catalog.md` for the full superset).

---

## Heavy Industry — Phase A locked: 22 KPIs

Domain tables confirmed populated in production:
`dim_business_unit`, `dim_customer`, `dim_project`, `dim_contract`, `dim_asset`, `dim_employee`, `dim_vendor`, `dim_service_type`, `dim_work_package`, `fact_project_finance`, `fact_contract_billing`, `fact_work_progress`, `fact_manpower`, `fact_purchase_order`, `fact_asset_utilization`.

### Existing (12 of 13 kept; `cost_variance` deferred to Phase B as currently identical to `cost`)

1. `revenue_recognized` — `SUM(fact_project_finance.revenue)` — VAS §511
2. `revenue_billed` — `SUM(fact_contract_billing.billed_value)` — NĐ 123
3. `cost` — `SUM(fact_project_finance.cost)` — VAS §632
4. `profit` — `revenue − cost`
5. `margin` — `profit / revenue`
6. `billing_realization_rate` — billed / recognized
7. `contract_progress` — billed / `dim_contract.contract_value` (note: `contract_value` lives on `dim_contract`, not on `fact_contract_billing`)
8. `project_progress_vs_plan` — `AVG(fact_project_finance.actual_progress) − dim_project.planned_progress`
9. `backlog_value` — `SUM(dim_contract.contract_value) − SUM(fact_project_finance.revenue)` (with aware-of-double-count pre-agg per `dim_contract`)
10. `billing_gap` — `dim_contract.contract_value − fact_contract_billing.billed_value`
11. `on_time_delivery_rate` — `% projects where actual_progress >= planned_progress`
12. (skip ~~`cost_variance`~~ for now — placeholder formula in current yml)

### New — EVM (3 — PMI standard)

13. **`spi`** — Schedule Performance Index
    ```sql
    SELECT ROUND(SUM(wp.earned_value) / NULLIF(SUM(wp.planned_value_to_date), 0), 4)
    FROM fact_work_progress wp
    JOIN dim_work_package dwp ON wp.work_package_id = dwp.work_package_id
    WHERE dwp.project_id = :project_id   -- or no filter for portfolio-level
    ```
    Standard ref: `PMI PMBOK §EVM`.

14. **`cpi`** — Cost Performance Index
    ```sql
    WITH ac AS (
      SELECT project_id, SUM(cost) AS actual_cost
      FROM fact_project_finance GROUP BY project_id
    ),
    ev AS (
      SELECT dwp.project_id, SUM(wp.earned_value) AS earned_value
      FROM fact_work_progress wp
      JOIN dim_work_package dwp ON wp.work_package_id = dwp.work_package_id
      GROUP BY dwp.project_id
    )
    SELECT ROUND(ev.earned_value * 1.0 / NULLIF(ac.actual_cost, 0), 4)
    FROM ev JOIN ac ON ev.project_id = ac.project_id
    ```
    Standard ref: `PMI PMBOK §EVM`.

15. **`percent_complete_weighted`** — weighted % complete per project
    ```sql
    SELECT dwp.project_id,
           ROUND(SUM(wp.earned_value) / NULLIF(SUM(wp.planned_value_to_date), 0), 4) AS pct_complete
    FROM fact_work_progress wp
    JOIN dim_work_package dwp ON wp.work_package_id = dwp.work_package_id
    GROUP BY dwp.project_id
    ```

### New — Procurement (3 — uses `fact_purchase_order` + `dim_vendor`)

16. **`po_commitment_open`** — open PO value
    ```sql
    SELECT COALESCE(SUM(po_value), 0) AS open_commitment
    FROM fact_purchase_order
    WHERE po_status IN ('open', 'partial')   -- adjust to actual status values
    ```
    Standard ref: `VAS §331 procurement commitments`.

17. **`po_value_by_vendor`** — top vendors by spend
    ```sql
    SELECT v.vendor_name, SUM(po.po_value) AS total_po_value, COUNT(*) AS po_count
    FROM fact_purchase_order po
    JOIN dim_vendor v ON po.vendor_id = v.vendor_id
    GROUP BY v.vendor_name
    ORDER BY total_po_value DESC
    ```

18. **`po_by_contract`** — PO commitment per contract
    ```sql
    SELECT c.contract_name, SUM(po.po_value) AS po_committed, c.contract_value,
           ROUND(SUM(po.po_value) / NULLIF(c.contract_value, 0), 4) AS pct_committed
    FROM fact_purchase_order po
    JOIN dim_contract c ON po.contract_id = c.contract_id
    GROUP BY c.contract_id, c.contract_name, c.contract_value
    ```

### New — Manpower (2 — uses `fact_manpower` + `dim_employee`)

19. **`manpower_by_project`** — man-days per project per month
    ```sql
    SELECT period_month, project_id, SUM(man_days) AS total_man_days
    FROM fact_manpower
    GROUP BY period_month, project_id
    ```

20. **`manpower_by_role`** — staff breakdown
    ```sql
    SELECT role_on_project, SUM(man_days) AS total_man_days,
           COUNT(DISTINCT employee_id) AS staff_count
    FROM fact_manpower
    WHERE period_month >= date('now', '-3 months')
    GROUP BY role_on_project
    ORDER BY total_man_days DESC
    ```

### New — Risk (2 — uses risk score columns)

21. **`projects_high_risk`** — flagged projects by risk_category
    ```sql
    SELECT project_name, project_risk_score, risk_category,
           schedule_delay_flag, cost_overrun_flag
    FROM dim_project
    WHERE risk_category IN ('high', 'critical')
       OR schedule_delay_flag = 1
       OR cost_overrun_flag = 1
    ORDER BY project_risk_score DESC
    ```

22. **`contracts_billing_deviation`** — contracts flagged for billing anomaly
    ```sql
    SELECT contract_name, contract_value, financial_risk_level,
           performance_risk_level
    FROM dim_contract
    WHERE billing_deviation_flag = 1
    ORDER BY contract_value DESC
    ```
    Note: leverages the `billing_deviation_flag` already maintained in prod.

### Deferred to Phase B

`dso_aging_weighted`, `advance_payment_ratio`, `retention_money_outstanding`, `bg_outstanding`, `eac`, `vac`, `trir`, `ltifr`, `near_miss_count`, `supplier_otd`, `material_price_variance`, `doanh_thu_tk511`, `gia_von_tk632`, `chenh_lech_vas_vs_dieu_hanh` — require new tables or VAS overlay (`fact_ar_aging`, `fact_bank_guarantee`, `fact_hse_incident`, `fact_journal_entry`).

---

## Commerce & Logistics — Phase A locked: 18 KPIs

No production DB to validate against; all KPIs are designed against `templates/commerce_logistics/schema.sql`. Treat as DRAFT pending first tenant provisioning.

### Existing (kept verbatim — 13)

1. `revenue_by_channel`
2. `gross_margin_pct`
3. `inventory_turnover`
4. `dio`
5. `stockout_rate`
6. `aov`
7. `repeat_purchase_rate`
8. `on_time_delivery_pct`
9. `cost_per_delivery`
10. `fleet_utilization`
11. `return_rate`
12. `same_day_delivery_pct`
13. `cac` — keep but mark `category: optional` (currently `formula: NULL`)

### New — 5 demoable without new tables

14. **`revenue_net`** — gross − discounts − returns, using only existing `fact_sales` columns
    ```sql
    SELECT ROUND(SUM(revenue * (1 - COALESCE(discount_pct, 0))
                     * CASE WHEN is_returned = 1 THEN 0 ELSE 1 END), 0)
    FROM fact_sales
    WHERE order_date >= :date_from AND order_date < :date_to
    ```

15. **`gross_profit`** — absolute VND amount
    ```sql
    SELECT SUM(revenue - cogs) AS gross_profit FROM fact_sales WHERE ...
    ```

16. **`avg_basket_size`** — items per order
    ```sql
    SELECT ROUND(SUM(qty) * 1.0 / NULLIF(COUNT(DISTINCT order_id), 0), 2)
    FROM fact_sales WHERE ...
    ```

17. **`channel_mix_shift_mom`** — month-over-month channel concentration change
    ```sql
    WITH ch AS (
      SELECT channel,
             strftime('%Y-%m', order_date) AS ym,
             SUM(revenue) AS rev
      FROM fact_sales GROUP BY channel, ym
    ),
    totals AS (SELECT ym, SUM(rev) AS total FROM ch GROUP BY ym),
    shares AS (SELECT ch.ym, ch.channel, ch.rev * 1.0 / t.total AS share
               FROM ch JOIN totals t USING (ym))
    SELECT channel,
           MAX(CASE WHEN ym = strftime('%Y-%m', date('now','-1 month','start of month')) THEN share END) AS prev_share,
           MAX(CASE WHEN ym = strftime('%Y-%m', date('now','start of month')) THEN share END) AS curr_share
    FROM shares GROUP BY channel
    ```

18. **`driver_otd`** — per-driver on-time rate
    ```sql
    SELECT d.driver_name,
           COUNT(*) AS total_shipments,
           ROUND(SUM(CASE WHEN fd.is_on_time = 1 THEN 1 ELSE 0 END) * 1.0
                 / NULLIF(COUNT(*), 0), 4) AS otd_rate
    FROM fact_delivery fd
    JOIN fact_shipment fs ON fd.shipment_id = fs.shipment_id
    JOIN dim_driver d ON fs.driver_id = d.driver_id
    GROUP BY d.driver_name
    HAVING COUNT(*) >= 10
    ORDER BY otd_rate ASC
    ```

### Deferred to Phase B

`sell_through_rate`, `gmroi`, `markdown_pct`, `sales_per_sqm`, `perfect_order_rate`, `ndr_first_attempt`, `avg_reattempts`, `cod_collection_rate`, `fuel_cost_per_km`, marketplace KPIs, inventory health KPIs, compliance KPIs — require new tables (`fact_inventory_receipt`, `fact_delivery_attempt`, `fact_vehicle_usage`, `fact_marketplace_settlement`, `dim_store`).

---

## Real Estate & Services — Phase A locked: 16 KPIs (incl. 1 bug fix)

### Existing (13 kept; 1 fixed)

1. `units_sold`
2. `asp`
3. `sell_through_rate`
4. `occupancy_rate`
5. `revpar`
6. `adr`
7. `sss_growth`
8. `clv`
9. `pipeline_coverage` **— FIX: replace `NULLIF(0, 0)` with `dim_target` lookup. If `dim_target` not yet available, return placeholder value with `is_estimate: true` flag.**
10. `conversion_rate`
11. `commission_payout`
12. `cogs_pct_fnb`
13. (one to mark `[deferred]` if no data)

### New — 3 demoable without new tables

14. **`booking_to_sale_velocity_days`**
    ```sql
    SELECT AVG(julianday(s.contract_date) - julianday(b.booking_date)) AS avg_days
    FROM fact_sales s JOIN fact_booking b ON s.booking_id = b.booking_id
    WHERE s.contract_date >= :date_from
    ```

15. **`agent_productivity`** — deals per agent per month
    ```sql
    SELECT a.agent_name,
           strftime('%Y-%m', s.contract_date) AS ym,
           COUNT(DISTINCT s.sale_id) AS deals,
           SUM(s.sale_price) AS gmv
    FROM dim_agent a JOIN fact_sales s ON a.agent_id = s.agent_id
    GROUP BY a.agent_name, ym
    ```

16. **`recognized_revenue_pct_completion`** — IFRS 15 / VAS §5117
    ```sql
    SELECT SUM(s.sale_price * s.completion_pct) AS recognized
    FROM fact_sales s
    WHERE s.contract_date >= :date_from
    ```
    Standard ref: `IFRS 15 / VAS TT200 §5117`.

### Deferred to Phase B

`trevpar`, `goppar`, `alos`, `market_penetration_index`, `prime_cost_ratio`, `check_average`, `table_turn_rate`, `utilization_rate`, `realization_rate`, `wip_aging`, `deferred_revenue_balance`, `bg_chu_dau_tu_active` — require new tables (`dim_target`, `fact_reservation`, `fact_hotel_expense`, `fact_payroll`, `fact_timesheet`, `fact_bank_guarantee`).

---

## Phase A scoring summary

| Template | Current | Phase A | Lift | Notes |
|---|---|---|---|---|
| heavy_industry | 13 | 22 | +9 | EVM (3) + Procurement (3) + Manpower (2) + Risk (2). Drops `cost_variance`. |
| commerce_logistics | 13 | 18 | +5 | Net/profit/basket/channel-shift/driver-OTD. No new tables. |
| real_estate_services | 13 | 16 | +3 + 1 fix | Velocity/agent productivity/IFRS revenue. Fix pipeline_coverage. |
| **Total** | **39** | **56** | **+17** | |

Plus VAS overlay (Phase A): **+5 shared KPIs** via `fact_journal_entry` views (see `vas-overlay-spec.md` rev 2).

**Grand total Phase A: 61 KPIs across 3 templates.** Realistic to demo to customers. Phase B (additional ~56 KPIs) defers to Q3 once supporting tables ship.

---

## Approval / sign-off

- [ ] Phase A scope reviewed by PM
- [ ] Schema sync (`schema-sync.md`) completed before P3 begins
- [ ] At least 1 few-shot example per Phase A KPI (target 56 examples Phase A; 19 already drafted in appendix)
- [ ] Eval golden set covers all Phase A KPIs
