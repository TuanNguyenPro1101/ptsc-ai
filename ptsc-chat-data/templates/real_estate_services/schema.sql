-- Real Estate & Services Template Schema
-- Covers 4 sub-segments: Residential Dev, Hospitality, F&B Chain, Professional Services
-- Compatible with SQLite and PostgreSQL
-- Standards: IFRS 15 (revenue recognition for RE contracts), STR (hotel KPIs)

-- ─── Common Dimension Tables ────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS dim_property (
    property_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    property_code   TEXT NOT NULL UNIQUE,
    property_name   TEXT NOT NULL,
    project         TEXT,
    property_type   TEXT NOT NULL,   -- residential / commercial / hotel / fnb / service
    sub_type        TEXT,            -- apartment / villa / shophouse / serviced-apt / resort
    location        TEXT,
    district        TEXT,
    city            TEXT,
    area_sqm        REAL,
    total_units     INTEGER,
    launch_date     TEXT,
    legal_status    TEXT             -- red_book / pink_book / pending / disputed
);

CREATE TABLE IF NOT EXISTS dim_unit (
    unit_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    unit_code       TEXT NOT NULL UNIQUE,
    property_id     INTEGER NOT NULL REFERENCES dim_property(property_id),
    floor           INTEGER,
    unit_type       TEXT,            -- studio / 1br / 2br / 3br / penthouse / shophouse
    area_sqm        REAL,
    list_price      REAL NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'available'  -- available / booked / sold / reserved
);

CREATE TABLE IF NOT EXISTS dim_customer (
    customer_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_code   TEXT NOT NULL UNIQUE,
    customer_name   TEXT NOT NULL,
    segment         TEXT,            -- vip / retail / corporate / institutional
    source          TEXT,            -- referral / digital / agent / walk-in / developer
    nationality     TEXT
);

CREATE TABLE IF NOT EXISTS dim_agent (
    agent_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_code      TEXT NOT NULL UNIQUE,
    agent_name      TEXT NOT NULL,
    team            TEXT,
    commission_tier TEXT,            -- bronze / silver / gold / platinum
    is_active       INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS dim_service_line (
    service_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    service_code    TEXT NOT NULL UNIQUE,
    service_name    TEXT NOT NULL,
    service_type    TEXT NOT NULL,   -- hotel / fnb / consulting / agency / maintenance
    is_active       INTEGER NOT NULL DEFAULT 1
);

-- ─── Real Estate Fact Tables ────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS fact_booking (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id      TEXT NOT NULL UNIQUE,
    unit_id         INTEGER REFERENCES dim_unit(unit_id),
    property_id     INTEGER NOT NULL REFERENCES dim_property(property_id),
    customer_id     INTEGER NOT NULL REFERENCES dim_customer(customer_id),
    agent_id        INTEGER REFERENCES dim_agent(agent_id),
    booking_date    TEXT NOT NULL,
    booking_amount  REAL NOT NULL DEFAULT 0,   -- deposit amount
    status          TEXT NOT NULL DEFAULT 'pending'  -- pending / confirmed / cancelled
);

CREATE TABLE IF NOT EXISTS fact_sales (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id         TEXT NOT NULL UNIQUE,
    unit_id         INTEGER NOT NULL REFERENCES dim_unit(unit_id),
    customer_id     INTEGER NOT NULL REFERENCES dim_customer(customer_id),
    agent_id        INTEGER REFERENCES dim_agent(agent_id),
    booking_id      TEXT REFERENCES fact_booking(booking_id),
    contract_date   TEXT NOT NULL,
    sale_price      REAL NOT NULL DEFAULT 0,
    list_price      REAL NOT NULL DEFAULT 0,
    payment_schedule TEXT,            -- JSON: [{milestone, amount, due_date}]
    recognized_revenue REAL NOT NULL DEFAULT 0,   -- IFRS 15: % of completion × price
    completion_pct  REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS fact_commission (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    commission_id   TEXT NOT NULL UNIQUE,
    agent_id        INTEGER NOT NULL REFERENCES dim_agent(agent_id),
    sale_id         TEXT NOT NULL REFERENCES fact_sales(sale_id),
    commission_pct  REAL NOT NULL DEFAULT 0,
    commission_amount REAL NOT NULL DEFAULT 0,
    payout_date     TEXT,
    status          TEXT NOT NULL DEFAULT 'pending'   -- pending / paid / cancelled
);

-- ─── Hospitality Fact Tables ────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS fact_occupancy (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    property_id     INTEGER NOT NULL REFERENCES dim_property(property_id),
    date            TEXT NOT NULL,
    available_rooms INTEGER NOT NULL DEFAULT 0,
    occupied_rooms  INTEGER NOT NULL DEFAULT 0,
    adr             REAL NOT NULL DEFAULT 0,     -- Average Daily Rate (STR standard)
    room_revenue    REAL NOT NULL DEFAULT 0,
    channel         TEXT,            -- direct / ota / corporate / group
    UNIQUE(property_id, date, channel)
);

-- ─── Revenue Fact Table (multi-segment) ────────────────────────────────────

CREATE TABLE IF NOT EXISTS fact_revenue (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    service_id      INTEGER REFERENCES dim_service_line(service_id),
    property_id     INTEGER REFERENCES dim_property(property_id),
    customer_id     INTEGER REFERENCES dim_customer(customer_id),
    period_date     TEXT NOT NULL,
    amount          REAL NOT NULL DEFAULT 0,
    revenue_type    TEXT NOT NULL DEFAULT 'service',   -- service / rental / management_fee
    cogs            REAL NOT NULL DEFAULT 0,
    is_same_store   INTEGER NOT NULL DEFAULT 1     -- for SSS Growth calculation
);

-- ─── Indexes ─────────────────────────────────────────────────────────────────

CREATE INDEX IF NOT EXISTS idx_fact_sales_contract_date  ON fact_sales (contract_date);
CREATE INDEX IF NOT EXISTS idx_fact_sales_unit           ON fact_sales (unit_id);
CREATE INDEX IF NOT EXISTS idx_fact_booking_date         ON fact_booking (booking_date);
CREATE INDEX IF NOT EXISTS idx_fact_booking_status       ON fact_booking (status);
CREATE INDEX IF NOT EXISTS idx_fact_occupancy_date       ON fact_occupancy (date);
CREATE INDEX IF NOT EXISTS idx_fact_occupancy_property   ON fact_occupancy (property_id);
CREATE INDEX IF NOT EXISTS idx_fact_revenue_date         ON fact_revenue (period_date);
CREATE INDEX IF NOT EXISTS idx_fact_commission_agent     ON fact_commission (agent_id);
