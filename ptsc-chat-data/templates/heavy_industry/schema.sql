-- Heavy Industry & EPC — Core Schema (v7 production, synced 2026-05-16)
-- Per locked decision: schema.sql is the authoritative source of truth.
-- mock_data.py + data importers seed data INTO these tables; they no longer declare structure.
--
-- All statements use IF NOT EXISTS so re-running is safe on existing tenant DBs.
-- Compatible with SQLite and PostgreSQL.
-- Tables match the FNA data contract used by Excel importers.

-- ───── Dimensions ─────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS dim_business_unit (
  business_unit_id   TEXT PRIMARY KEY,
  unit_code          TEXT NOT NULL UNIQUE,
  unit_name          TEXT NOT NULL,
  operation_zone     TEXT NOT NULL,
  manager_name       TEXT,
  established_date   DATE
);

CREATE TABLE IF NOT EXISTS dim_customer (
  customer_id        TEXT PRIMARY KEY,
  customer_name      TEXT NOT NULL,
  customer_type      TEXT NOT NULL,
  industry_segment   TEXT,
  country            TEXT,
  risk_tier          TEXT,                          -- low / medium / high / critical
  revenue_concentration_risk TEXT,
  revenue_loss_probability REAL,
  customer_financial_health TEXT,
  contract_payment_performance REAL,
  customer_revenue_risk_score REAL
);

CREATE TABLE IF NOT EXISTS dim_service_type (
  service_type_id    TEXT PRIMARY KEY,
  service_code       TEXT NOT NULL UNIQUE,
  service_name       TEXT NOT NULL,
  category           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_employee (
  employee_id        TEXT PRIMARY KEY,
  full_name          TEXT NOT NULL,
  title              TEXT NOT NULL,
  department         TEXT NOT NULL,
  hire_date          DATE,
  skill_band         TEXT
);

CREATE TABLE IF NOT EXISTS dim_vendor (
  vendor_id          TEXT PRIMARY KEY,
  vendor_name        TEXT NOT NULL,
  vendor_type        TEXT NOT NULL,
  country            TEXT,
  rating             REAL
);

CREATE TABLE IF NOT EXISTS dim_asset (
  asset_id           TEXT PRIMARY KEY,
  asset_name         TEXT NOT NULL,
  asset_type         TEXT NOT NULL,
  business_unit_id   TEXT REFERENCES dim_business_unit(business_unit_id),
  commissioning_date DATE,
  status             TEXT NOT NULL,
  owner_department   TEXT
);

CREATE TABLE IF NOT EXISTS dim_project (
  project_id         TEXT PRIMARY KEY,
  project_name       TEXT NOT NULL,
  business_unit_id   TEXT NOT NULL REFERENCES dim_business_unit(business_unit_id),
  project_manager_id TEXT REFERENCES dim_employee(employee_id),
  project_type       TEXT,
  start_date         DATE NOT NULL,
  end_date           DATE,
  planned_progress   REAL NOT NULL,
  project_risk_score REAL,
  risk_category      TEXT,                          -- low / medium / high / critical
  schedule_delay_flag INTEGER,                      -- 0/1 boolean
  cost_overrun_flag  INTEGER
);

CREATE TABLE IF NOT EXISTS dim_contract (
  contract_id        TEXT PRIMARY KEY,
  contract_name      TEXT NOT NULL,
  project_id         TEXT REFERENCES dim_project(project_id),
  customer_id        TEXT REFERENCES dim_customer(customer_id),
  service_type_id    TEXT REFERENCES dim_service_type(service_type_id),
  contract_type      TEXT,
  contract_value     REAL NOT NULL,                 -- in contract_currency
  signed_date        DATE NOT NULL,
  status             TEXT NOT NULL,                 -- draft / active / on_hold / completed / cancelled
  contract_currency  TEXT,                          -- ISO 4217 (VND / USD / EUR / ...)
  currency_usd_exposure REAL,                       -- USD-equivalent unhedged exposure
  contract_risk_score REAL,
  risk_category      TEXT,
  schedule_risk_level TEXT,
  financial_risk_level TEXT,
  performance_risk_level TEXT,
  billing_deviation_flag INTEGER                    -- 0/1 boolean from periodic audit
);

CREATE TABLE IF NOT EXISTS dim_work_package (
  work_package_id    TEXT PRIMARY KEY,
  work_package_name  TEXT NOT NULL,
  contract_id        TEXT REFERENCES dim_contract(contract_id),
  project_id         TEXT REFERENCES dim_project(project_id),
  wp_owner_id        TEXT REFERENCES dim_employee(employee_id),
  planned_start_date DATE,
  planned_end_date   DATE,
  weight             REAL NOT NULL                  -- relative weight in EVM aggregation
);

-- ───── Facts ──────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS fact_project_finance (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id         TEXT REFERENCES dim_project(project_id),
  date               DATE NOT NULL,
  revenue            REAL NOT NULL,
  cost               REAL NOT NULL,
  actual_progress    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_contract_billing (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  contract_id        TEXT REFERENCES dim_contract(contract_id),
  billing_date       DATE NOT NULL,
  billed_value       REAL NOT NULL,                 -- gross billed amount (VAT-inclusive if applicable)
  invoice_number     TEXT,                          -- aligns with NĐ 123/2020 e-invoice numbering
  billing_currency   TEXT,
  exchange_rate_on_date REAL
);

-- Note: fact_work_progress is keyed on work_package_id only. To attribute progress
-- to a project, JOIN via dim_work_package.project_id. There is NO direct project_id
-- column here in production schema (intentional — work happens at WP grain).
CREATE TABLE IF NOT EXISTS fact_work_progress (
  id                   INTEGER PRIMARY KEY AUTOINCREMENT,
  work_package_id      TEXT REFERENCES dim_work_package(work_package_id),
  period_month         DATE NOT NULL,
  percent_complete     REAL NOT NULL,
  earned_value         REAL NOT NULL,              -- EV for PMI EVM calculations
  planned_value_to_date REAL NOT NULL              -- PV (cumulative planned to period end)
);

CREATE TABLE IF NOT EXISTS fact_purchase_order (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  po_number          TEXT NOT NULL UNIQUE,
  contract_id        TEXT REFERENCES dim_contract(contract_id),
  vendor_id          TEXT REFERENCES dim_vendor(vendor_id),
  po_date            DATE NOT NULL,
  po_value           REAL NOT NULL,
  po_status          TEXT NOT NULL                  -- draft / open / partial / closed / cancelled
);

CREATE TABLE IF NOT EXISTS fact_manpower (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id         TEXT REFERENCES dim_project(project_id),
  employee_id        TEXT REFERENCES dim_employee(employee_id),
  period_month       DATE NOT NULL,
  man_days           REAL NOT NULL,
  role_on_project    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_asset_utilization (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  asset_id           TEXT REFERENCES dim_asset(asset_id),
  project_id         TEXT REFERENCES dim_project(project_id),
  period_month       DATE NOT NULL,
  utilization_hours  REAL NOT NULL,
  downtime_hours     REAL NOT NULL,
  operating_cost     REAL NOT NULL
);

-- ───── Optional / on-demand facts ─────────────────────────────────────────────
-- fact_ar_aging is materialised on demand by the Excel importer
-- (backend/fna_excel_importer.py + backend/data_uploader.py). Declared here
-- so new tenants get the empty table ready to receive imports.

CREATE TABLE IF NOT EXISTS fact_ar_aging (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id        TEXT REFERENCES dim_customer(customer_id),
  project_id         TEXT REFERENCES dim_project(project_id),
  as_of_date         DATE NOT NULL,
  bucket             TEXT NOT NULL,                 -- '0-30' / '31-60' / '61-90' / '91-180' / '180+'
  amount             REAL NOT NULL
);

-- ───── Indexes ────────────────────────────────────────────────────────────────

CREATE INDEX IF NOT EXISTS idx_fpf_project_date     ON fact_project_finance(project_id, date);
CREATE INDEX IF NOT EXISTS idx_fcb_contract_date    ON fact_contract_billing(contract_id, billing_date);
CREATE INDEX IF NOT EXISTS idx_fwp_wp_month         ON fact_work_progress(work_package_id, period_month);
CREATE INDEX IF NOT EXISTS idx_fpo_vendor_date      ON fact_purchase_order(vendor_id, po_date);
CREATE INDEX IF NOT EXISTS idx_fpo_contract         ON fact_purchase_order(contract_id);
CREATE INDEX IF NOT EXISTS idx_fmp_project_month    ON fact_manpower(project_id, period_month);
CREATE INDEX IF NOT EXISTS idx_fmp_employee_month   ON fact_manpower(employee_id, period_month);
CREATE INDEX IF NOT EXISTS idx_fau_asset_month      ON fact_asset_utilization(asset_id, period_month);
CREATE INDEX IF NOT EXISTS idx_far_customer_date    ON fact_ar_aging(customer_id, as_of_date);
