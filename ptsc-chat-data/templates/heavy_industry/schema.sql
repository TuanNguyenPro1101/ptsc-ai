-- Heavy Industry & EPC — Core Schema
-- Compatible with both SQLite and PostgreSQL.
-- Tables match the FNA data contract used in the demo database.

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
  customer_revenue_risk_score REAL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS dim_project (
  project_id         TEXT PRIMARY KEY,
  project_name       TEXT NOT NULL,
  business_unit_id   TEXT NOT NULL REFERENCES dim_business_unit(business_unit_id),
  project_type       TEXT,
  start_date         DATE,
  end_date           DATE,
  planned_progress   REAL DEFAULT 0.0,
  project_risk_score REAL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS dim_contract (
  contract_id        TEXT PRIMARY KEY,
  contract_name      TEXT NOT NULL,
  project_id         TEXT NOT NULL REFERENCES dim_project(project_id),
  customer_id        TEXT NOT NULL REFERENCES dim_customer(customer_id),
  signed_date        DATE,
  contract_value     REAL NOT NULL DEFAULT 0.0,
  currency           TEXT DEFAULT 'VND',
  payment_terms      TEXT,
  contract_risk_score REAL DEFAULT 0.0,
  currency_usd_exposure REAL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS fact_project_finance (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id         TEXT NOT NULL REFERENCES dim_project(project_id),
  date               DATE NOT NULL,
  revenue            REAL NOT NULL DEFAULT 0.0,
  cost               REAL NOT NULL DEFAULT 0.0,
  actual_progress    REAL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS fact_contract_billing (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  contract_id        TEXT NOT NULL REFERENCES dim_contract(contract_id),
  billing_date       DATE NOT NULL,
  billed_value       REAL NOT NULL DEFAULT 0.0,
  contract_value     REAL NOT NULL DEFAULT 0.0,
  status             TEXT DEFAULT 'invoiced'
);

CREATE TABLE IF NOT EXISTS fact_ar_aging (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id        TEXT NOT NULL REFERENCES dim_customer(customer_id),
  project_id         TEXT NOT NULL REFERENCES dim_project(project_id),
  as_of_date         DATE NOT NULL,
  bucket             TEXT NOT NULL,
  amount             REAL NOT NULL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS fact_work_progress (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  work_package_id    TEXT NOT NULL,
  project_id         TEXT NOT NULL REFERENCES dim_project(project_id),
  period_month       DATE NOT NULL,
  earned_value       REAL DEFAULT 0.0,
  planned_value_to_date REAL DEFAULT 0.0,
  percent_complete   REAL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS dim_asset (
  asset_id           TEXT PRIMARY KEY,
  asset_name         TEXT NOT NULL,
  asset_type         TEXT,
  business_unit_id   TEXT REFERENCES dim_business_unit(business_unit_id)
);

CREATE TABLE IF NOT EXISTS fact_asset_utilization (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  asset_id           TEXT NOT NULL REFERENCES dim_asset(asset_id),
  project_id         TEXT REFERENCES dim_project(project_id),
  period_month       DATE NOT NULL,
  utilization_hours  REAL DEFAULT 0.0,
  downtime_hours     REAL DEFAULT 0.0,
  operating_cost     REAL DEFAULT 0.0
);

CREATE INDEX IF NOT EXISTS idx_fpf_project_date    ON fact_project_finance(project_id, date);
CREATE INDEX IF NOT EXISTS idx_fcb_contract_date   ON fact_contract_billing(contract_id, billing_date);
CREATE INDEX IF NOT EXISTS idx_fara_customer_date  ON fact_ar_aging(customer_id, as_of_date);
