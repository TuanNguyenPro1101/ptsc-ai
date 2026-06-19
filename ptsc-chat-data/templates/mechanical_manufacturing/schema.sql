-- Mechanical Manufacturing Template Schema
-- Industry: CNC/production machinery + B2B sales (order-line paradigm)
-- Compatible with SQLite and PostgreSQL
-- Standards: ISO 8601 dates, GS1 SKU-14

-- ============================================================
-- DIMENSION TABLES
-- ============================================================

CREATE TABLE IF NOT EXISTS dim_machine (
    machine_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    machine_code        TEXT NOT NULL UNIQUE,
    machine_name        TEXT NOT NULL,
    machine_type        TEXT,           -- CNC_lathe / CNC_mill / press / assembly / other
    production_line     TEXT NOT NULL,  -- LINE-A / LINE-B / LINE-C ...
    capacity_per_hour   REAL,           -- units per hour (rated)
    maintenance_cycle_days INTEGER,     -- planned PM interval
    commissioned_date   TEXT,
    is_active           INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS dim_product (
    product_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sku                 VARCHAR(14) NOT NULL UNIQUE,  -- GS1 GTIN-14 max
    product_name        TEXT NOT NULL,
    category            TEXT NOT NULL,   -- finished_good / sub_assembly / raw_material
    unit_cost           REAL NOT NULL DEFAULT 0,
    unit_price          REAL NOT NULL DEFAULT 0,
    unit_of_measure     TEXT DEFAULT 'piece',
    standard_cycle_min  REAL,            -- standard machining time (minutes/unit)
    is_active           INTEGER NOT NULL DEFAULT 1,
    created_at          TEXT NOT NULL DEFAULT (date('now'))
);

CREATE TABLE IF NOT EXISTS dim_bom (
    bom_id              INTEGER PRIMARY KEY AUTOINCREMENT,
    sku                 VARCHAR(14) NOT NULL,            -- FK to dim_product.sku (parent)
    component_sku       VARCHAR(14) NOT NULL,            -- FK to dim_product.sku (child)
    qty_per_unit        REAL NOT NULL DEFAULT 1,
    unit_cost           REAL NOT NULL DEFAULT 0,
    UNIQUE(sku, component_sku)
);

CREATE TABLE IF NOT EXISTS dim_customer (
    customer_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_code       TEXT NOT NULL UNIQUE,
    customer_name       TEXT NOT NULL,
    industry            TEXT,           -- automotive / electronics / construction / other
    channel             TEXT,           -- direct / distributor / oem / export
    region              TEXT,
    credit_limit        REAL,
    registered_at       TEXT
);

-- ============================================================
-- FACT TABLES — PRODUCTION
-- ============================================================

CREATE TABLE IF NOT EXISTS fact_production_run (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id              TEXT NOT NULL UNIQUE,
    batch_id            TEXT,
    machine_id          INTEGER NOT NULL REFERENCES dim_machine(machine_id),
    -- Nullable FK: partial import inserts runs without product master.
    -- Queries join dim_product only when populated.
    product_id          INTEGER REFERENCES dim_product(product_id),
    run_date            TEXT NOT NULL,   -- ISO 8601 YYYY-MM-DD
    shift               TEXT NOT NULL DEFAULT 'day',  -- day / night / overtime
    planned_qty         REAL NOT NULL DEFAULT 0,
    actual_qty          REAL NOT NULL DEFAULT 0,
    defect_qty          REAL NOT NULL DEFAULT 0,
    defect_reason       TEXT,            -- free-text defect reason from shop floor (e.g. mon dao, loi be mat)
    downtime_minutes    REAL NOT NULL DEFAULT 0,
    setup_minutes       REAL NOT NULL DEFAULT 0,       -- changeover time
    run_time_minutes    REAL NOT NULL DEFAULT 0        -- net production time
);

CREATE TABLE IF NOT EXISTS fact_downtime (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    downtime_id         TEXT NOT NULL UNIQUE,
    batch_id            TEXT,
    machine_id          INTEGER NOT NULL REFERENCES dim_machine(machine_id),
    incident_date       TEXT NOT NULL,   -- ISO 8601 YYYY-MM-DD
    start_time          TEXT,            -- HH:MM
    end_time            TEXT,
    duration_minutes    REAL NOT NULL DEFAULT 0,
    reason_code         TEXT NOT NULL,   -- mechanical / electrical / tooling / material / changeover / planned_pm
    reason_desc         TEXT,
    shift               TEXT
);

CREATE TABLE IF NOT EXISTS fact_inventory_on_hand (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id            TEXT,
    product_id          INTEGER NOT NULL REFERENCES dim_product(product_id),
    snapshot_date       TEXT NOT NULL,   -- ISO 8601 YYYY-MM-DD
    qty_on_hand         REAL NOT NULL DEFAULT 0,
    qty_wip             REAL NOT NULL DEFAULT 0,      -- work-in-progress
    qty_reserved        REAL NOT NULL DEFAULT 0,
    unit_cost           REAL NOT NULL DEFAULT 0,
    UNIQUE(product_id, snapshot_date)
);

-- ============================================================
-- FACT TABLES — SALES
-- ============================================================

CREATE TABLE IF NOT EXISTS fact_sales_order (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id            TEXT,
    order_id            TEXT NOT NULL,
    product_id          INTEGER NOT NULL REFERENCES dim_product(product_id),
    customer_id         INTEGER NOT NULL REFERENCES dim_customer(customer_id),
    order_date          TEXT NOT NULL,
    promised_date       TEXT,
    actual_ship_date    TEXT,
    qty                 REAL NOT NULL DEFAULT 1,
    unit_price          REAL NOT NULL DEFAULT 0,
    discount_pct        REAL NOT NULL DEFAULT 0,
    revenue             REAL NOT NULL DEFAULT 0,   -- qty * unit_price * (1 - discount_pct)
    cogs                REAL NOT NULL DEFAULT 0,   -- qty * unit_cost
    channel             TEXT,
    status              TEXT NOT NULL DEFAULT 'confirmed'  -- draft / confirmed / shipped / cancelled
);

CREATE TABLE IF NOT EXISTS fact_invoice (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id          TEXT NOT NULL UNIQUE,
    batch_id            TEXT,
    order_id            TEXT NOT NULL,
    customer_id         INTEGER NOT NULL REFERENCES dim_customer(customer_id),
    invoice_date        TEXT NOT NULL,
    due_date            TEXT,
    gross_amount        REAL NOT NULL DEFAULT 0,   -- before VAT
    vat_amount          REAL NOT NULL DEFAULT 0,
    net_amount          REAL NOT NULL DEFAULT 0,   -- gross + vat
    paid_amount         REAL NOT NULL DEFAULT 0,
    status              TEXT NOT NULL DEFAULT 'open'  -- open / partial / paid / overdue / cancelled
);

CREATE TABLE IF NOT EXISTS fact_ar_aging (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id            TEXT,
    customer_id         INTEGER NOT NULL REFERENCES dim_customer(customer_id),
    invoice_id          TEXT NOT NULL REFERENCES fact_invoice(invoice_id),
    snapshot_date       TEXT NOT NULL,
    days_outstanding    INTEGER NOT NULL DEFAULT 0,
    outstanding_amount  REAL NOT NULL DEFAULT 0,
    bucket              TEXT NOT NULL DEFAULT 'current',  -- current / 1-30 / 31-60 / 61-90 / 90+
    UNIQUE(invoice_id, snapshot_date)
);

-- ============================================================
-- INDEXES
-- ============================================================

CREATE INDEX IF NOT EXISTS idx_fact_production_run_date      ON fact_production_run (run_date);
CREATE INDEX IF NOT EXISTS idx_fact_production_run_machine   ON fact_production_run (machine_id);
CREATE INDEX IF NOT EXISTS idx_fact_production_run_product   ON fact_production_run (product_id);
CREATE INDEX IF NOT EXISTS idx_fact_production_run_shift     ON fact_production_run (shift);
CREATE INDEX IF NOT EXISTS idx_fact_production_run_defect_reason ON fact_production_run (defect_reason);

CREATE INDEX IF NOT EXISTS idx_fact_downtime_date            ON fact_downtime (incident_date);
CREATE INDEX IF NOT EXISTS idx_fact_downtime_machine         ON fact_downtime (machine_id);
CREATE INDEX IF NOT EXISTS idx_fact_downtime_reason          ON fact_downtime (reason_code);

CREATE INDEX IF NOT EXISTS idx_fact_inventory_date           ON fact_inventory_on_hand (snapshot_date);
CREATE INDEX IF NOT EXISTS idx_fact_inventory_product        ON fact_inventory_on_hand (product_id);

CREATE INDEX IF NOT EXISTS idx_fact_sales_order_date         ON fact_sales_order (order_date);
CREATE INDEX IF NOT EXISTS idx_fact_sales_order_ship_date    ON fact_sales_order (actual_ship_date);
CREATE INDEX IF NOT EXISTS idx_fact_sales_order_product      ON fact_sales_order (product_id);
CREATE INDEX IF NOT EXISTS idx_fact_sales_order_customer     ON fact_sales_order (customer_id);
CREATE INDEX IF NOT EXISTS idx_fact_sales_order_channel      ON fact_sales_order (channel);

CREATE INDEX IF NOT EXISTS idx_fact_invoice_date             ON fact_invoice (invoice_date);
CREATE INDEX IF NOT EXISTS idx_fact_invoice_customer         ON fact_invoice (customer_id);
CREATE INDEX IF NOT EXISTS idx_fact_invoice_status           ON fact_invoice (status);

CREATE INDEX IF NOT EXISTS idx_fact_ar_aging_snapshot        ON fact_ar_aging (snapshot_date);
CREATE INDEX IF NOT EXISTS idx_fact_ar_aging_customer        ON fact_ar_aging (customer_id);
CREATE INDEX IF NOT EXISTS idx_fact_ar_aging_bucket          ON fact_ar_aging (bucket);
