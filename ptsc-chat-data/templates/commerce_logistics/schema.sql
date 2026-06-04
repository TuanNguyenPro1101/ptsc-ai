-- Commerce & Logistics Template Schema
-- Compatible with SQLite and PostgreSQL
-- Standards: GS1 (SKU/GTIN-14), ISO 8601 dates, RFC 4180 CSV import

CREATE TABLE IF NOT EXISTS dim_product (
    product_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    sku             VARCHAR(14) NOT NULL UNIQUE,   -- GS1 GTIN-14 max
    product_name    TEXT NOT NULL,
    category        TEXT NOT NULL,
    brand           TEXT,
    supplier_id     INTEGER,
    unit_cost       REAL NOT NULL DEFAULT 0,
    unit_price      REAL NOT NULL DEFAULT 0,
    unit_of_measure TEXT DEFAULT 'unit',
    is_active       INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL DEFAULT (date('now'))
);

CREATE TABLE IF NOT EXISTS dim_warehouse (
    warehouse_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    warehouse_code  TEXT NOT NULL UNIQUE,
    warehouse_name  TEXT NOT NULL,
    location        TEXT,
    region          TEXT,
    capacity_sqm    REAL,
    is_active       INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS dim_customer (
    customer_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_code   TEXT NOT NULL UNIQUE,
    customer_name   TEXT NOT NULL,
    segment         TEXT,          -- B2C / B2B / wholesale / marketplace
    channel         TEXT,          -- online / offline / marketplace
    region          TEXT,
    registered_at   TEXT
);

CREATE TABLE IF NOT EXISTS dim_route (
    route_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    route_code      TEXT NOT NULL UNIQUE,
    route_name      TEXT,
    origin          TEXT,
    destination     TEXT,
    distance_km     REAL,
    region          TEXT
);

CREATE TABLE IF NOT EXISTS dim_driver (
    driver_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    driver_code     TEXT NOT NULL UNIQUE,
    driver_name     TEXT NOT NULL,
    license_type    TEXT,
    vehicle_type    TEXT,
    is_active       INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS fact_inventory (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id      INTEGER NOT NULL REFERENCES dim_product(product_id),
    warehouse_id    INTEGER NOT NULL REFERENCES dim_warehouse(warehouse_id),
    snapshot_date   TEXT NOT NULL,             -- ISO 8601 YYYY-MM-DD
    qty_on_hand     REAL NOT NULL DEFAULT 0,
    qty_reserved    REAL NOT NULL DEFAULT 0,
    qty_available   REAL NOT NULL DEFAULT 0,
    reorder_point   REAL,
    UNIQUE(product_id, warehouse_id, snapshot_date)
);

CREATE TABLE IF NOT EXISTS fact_sales (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id        TEXT NOT NULL,
    -- Nullable FKs: partial import inserts sales without product/customer master.
    -- Queries join dim_product/dim_customer only when those tables are populated.
    product_id      INTEGER REFERENCES dim_product(product_id),
    customer_id     INTEGER REFERENCES dim_customer(customer_id),
    order_date      TEXT NOT NULL,
    qty             REAL NOT NULL DEFAULT 1,
    unit_price      REAL NOT NULL DEFAULT 0,
    discount_pct    REAL NOT NULL DEFAULT 0,
    revenue         REAL NOT NULL DEFAULT 0,   -- imported directly or qty * unit_price * (1 - discount_pct)
    cogs            REAL NOT NULL DEFAULT 0,   -- imported directly or qty * unit_cost
    channel         TEXT,
    is_returned     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS fact_shipment (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    shipment_id     TEXT NOT NULL UNIQUE,
    order_id        TEXT NOT NULL,
    route_id        INTEGER REFERENCES dim_route(route_id),
    driver_id       INTEGER REFERENCES dim_driver(driver_id),
    warehouse_id    INTEGER REFERENCES dim_warehouse(warehouse_id),
    ship_date       TEXT NOT NULL,
    promised_date   TEXT NOT NULL,
    actual_date     TEXT,
    status          TEXT NOT NULL DEFAULT 'in_transit',  -- pending / in_transit / delivered / failed
    delivery_cost   REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS fact_delivery (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    delivery_id     TEXT NOT NULL UNIQUE,
    shipment_id     TEXT NOT NULL REFERENCES fact_shipment(shipment_id),
    delivered_at    TEXT,
    is_on_time      INTEGER NOT NULL DEFAULT 0,
    customer_rating REAL,    -- 1–5
    failure_reason  TEXT
);

-- Indexes for common query patterns
CREATE INDEX IF NOT EXISTS idx_fact_sales_order_date    ON fact_sales (order_date);
CREATE INDEX IF NOT EXISTS idx_fact_sales_product       ON fact_sales (product_id);
CREATE INDEX IF NOT EXISTS idx_fact_sales_customer      ON fact_sales (customer_id);
CREATE INDEX IF NOT EXISTS idx_fact_sales_channel       ON fact_sales (channel);
CREATE INDEX IF NOT EXISTS idx_fact_inventory_date      ON fact_inventory (snapshot_date);
CREATE INDEX IF NOT EXISTS idx_fact_inventory_product   ON fact_inventory (product_id);
CREATE INDEX IF NOT EXISTS idx_fact_shipment_ship_date  ON fact_shipment (ship_date);
CREATE INDEX IF NOT EXISTS idx_fact_shipment_status     ON fact_shipment (status);
CREATE INDEX IF NOT EXISTS idx_fact_delivery_on_time    ON fact_delivery (is_on_time);
