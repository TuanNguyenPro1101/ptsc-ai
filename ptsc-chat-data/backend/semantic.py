KPI_DEFINITIONS = {
  "revenue":           "SUM(f.revenue) FROM fact_project_finance f",
  "project_value":     "SUM(c.contract_value) FROM dim_contract c",
  "cost":              "SUM(f.cost) FROM fact_project_finance f",
  "profit":            "SUM(f.revenue - f.cost) FROM fact_project_finance f",
  "margin":            "ROUND(SUM(f.revenue - f.cost) / NULLIF(SUM(f.revenue), 0), 4)",
  "contract_progress": "ROUND(SUM(b.billed_value) / NULLIF(MAX(c.contract_value), 0), 4)",
  "project_progress":  "AVG(f.actual_progress)",
  "duration_vs_plan":  "estimated_duration_months_actual = elapsed_months / NULLIF(AVG(f.actual_progress), 0); estimated_duration_months_plan = elapsed_months / NULLIF(MAX(p.planned_progress), 0)",
  "delay_flag":        "AVG(f.actual_progress) < MAX(p.planned_progress)",
  "billing_gap":       "MAX(c.contract_value) - SUM(b.billed_value)"
}

ALLOWED_TABLES = [
  "dim_project", "fact_project_finance",
  "dim_contract", "fact_contract_billing", "dim_customer"
]

SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS dim_project (
  project_id     TEXT PRIMARY KEY,
  project_name   TEXT NOT NULL,
  business_unit  TEXT NOT NULL,           -- e.g. "Offshore", "Onshore", "Marine"
  start_date     DATE NOT NULL,
  end_date       DATE,
  planned_progress REAL NOT NULL          -- 0.0 to 1.0
);

CREATE TABLE IF NOT EXISTS fact_project_finance (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id     TEXT REFERENCES dim_project,
  date           DATE NOT NULL,           -- monthly grain
  revenue        REAL NOT NULL,
  cost           REAL NOT NULL,
  actual_progress REAL NOT NULL           -- 0.0 to 1.0
);

CREATE TABLE IF NOT EXISTS dim_contract (
  contract_id    TEXT PRIMARY KEY,
  contract_name  TEXT NOT NULL,
  project_id     TEXT REFERENCES dim_project,
  customer_id    TEXT REFERENCES dim_customer,
  contract_value REAL NOT NULL,
  signed_date    DATE NOT NULL,
  status         TEXT NOT NULL            -- "active", "completed", "pending"
);

CREATE TABLE IF NOT EXISTS fact_contract_billing (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  contract_id    TEXT REFERENCES dim_contract,
  billing_date   DATE NOT NULL,
  billed_value   REAL NOT NULL,
  invoice_number TEXT
);

CREATE TABLE IF NOT EXISTS dim_customer (
  customer_id    TEXT PRIMARY KEY,
  customer_name  TEXT NOT NULL,
  customer_type  TEXT NOT NULL            -- "internal", "external"
);
"""
