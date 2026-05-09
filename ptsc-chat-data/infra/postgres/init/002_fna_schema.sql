CREATE TABLE IF NOT EXISTS dim_business_unit (
    business_unit_id TEXT PRIMARY KEY,
    unit_code TEXT NOT NULL UNIQUE,
    unit_name TEXT NOT NULL,
    operation_zone TEXT NOT NULL,
    manager_name TEXT,
    established_date DATE
);

CREATE TABLE IF NOT EXISTS dim_customer (
    customer_id TEXT PRIMARY KEY,
    customer_name TEXT NOT NULL,
    customer_type TEXT NOT NULL DEFAULT 'Unknown',
    industry_segment TEXT,
    country TEXT,
    risk_tier TEXT,
    revenue_concentration_risk TEXT,
    revenue_loss_probability NUMERIC,
    customer_financial_health TEXT,
    contract_payment_performance NUMERIC,
    customer_revenue_risk_score NUMERIC
);

CREATE TABLE IF NOT EXISTS dim_project (
    project_id TEXT PRIMARY KEY,
    project_name TEXT NOT NULL,
    business_unit_id TEXT NOT NULL REFERENCES dim_business_unit(business_unit_id),
    project_manager_id TEXT,
    project_type TEXT,
    start_date DATE NOT NULL DEFAULT DATE '2024-01-01',
    end_date DATE,
    planned_progress NUMERIC NOT NULL DEFAULT 0,
    project_risk_score NUMERIC,
    risk_category TEXT,
    schedule_delay_flag INTEGER,
    cost_overrun_flag INTEGER
);

CREATE TABLE IF NOT EXISTS dim_contract (
    contract_id TEXT PRIMARY KEY,
    contract_name TEXT NOT NULL,
    project_id TEXT REFERENCES dim_project(project_id),
    customer_id TEXT REFERENCES dim_customer(customer_id),
    service_type_id TEXT,
    contract_type TEXT,
    contract_value NUMERIC NOT NULL DEFAULT 0,
    signed_date DATE NOT NULL DEFAULT DATE '2024-01-01',
    status TEXT NOT NULL DEFAULT 'Active',
    contract_currency TEXT,
    currency_usd_exposure NUMERIC,
    contract_risk_score NUMERIC,
    risk_category TEXT,
    schedule_risk_level TEXT,
    financial_risk_level TEXT,
    performance_risk_level TEXT,
    billing_deviation_flag INTEGER
);

CREATE TABLE IF NOT EXISTS fact_project_finance (
    id BIGSERIAL PRIMARY KEY,
    project_id TEXT REFERENCES dim_project(project_id),
    date DATE NOT NULL,
    revenue NUMERIC NOT NULL DEFAULT 0,
    cost NUMERIC NOT NULL DEFAULT 0,
    profit NUMERIC GENERATED ALWAYS AS (revenue - cost) STORED,
    actual_progress NUMERIC NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_fna_finance_project_date ON fact_project_finance(project_id, date);

CREATE TABLE IF NOT EXISTS fact_contract_billing (
    id BIGSERIAL PRIMARY KEY,
    contract_id TEXT REFERENCES dim_contract(contract_id),
    billing_date DATE NOT NULL,
    billed_value NUMERIC NOT NULL DEFAULT 0,
    contract_value NUMERIC,
    invoice_number TEXT,
    billing_currency TEXT,
    exchange_rate_on_date NUMERIC
);

CREATE INDEX IF NOT EXISTS idx_fna_billing_contract_date ON fact_contract_billing(contract_id, billing_date);

CREATE TABLE IF NOT EXISTS fact_ar_aging (
    id BIGSERIAL PRIMARY KEY,
    customer_id TEXT REFERENCES dim_customer(customer_id),
    project_id TEXT REFERENCES dim_project(project_id),
    as_of_date DATE NOT NULL,
    bucket TEXT NOT NULL,
    amount NUMERIC NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_fna_ar_customer_project ON fact_ar_aging(customer_id, project_id, as_of_date);
