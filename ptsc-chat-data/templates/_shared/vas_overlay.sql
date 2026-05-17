-- VAS Overlay schema (Phase 2 of template enrichment v2)
-- Per locked decision 2026-05-16: anchor standard = Thông tư 200/2014.
-- See docs/template-enrichment/vas-overlay-spec.md for full design context.
--
-- This file declares CROSS-TEMPLATE structures applied to every tenant DB.
-- Seed CSVs live alongside in seed/. View definitions live in vas_views.sql.

-- ───── dim_account ─────────────────────────────────────────────────────────────
-- VAS Chart of Accounts per Thông tư 200/2014/TT-BTC.
-- Self-referential parent-child up to 3 levels (e.g. 511 → 5111 → 51111).

CREATE TABLE IF NOT EXISTS dim_account (
    account_no         TEXT PRIMARY KEY,
    account_name_vi    TEXT NOT NULL,
    account_name_en    TEXT,
    parent_account_no  TEXT REFERENCES dim_account(account_no),
    level              INTEGER NOT NULL,             -- 1=cấp 1 (3 số), 2=cấp 2 (4 số), 3=cấp 3 (5 số)
    account_type       TEXT NOT NULL,                -- 'asset' | 'liability' | 'equity' | 'revenue' | 'expense' | 'off_balance'
    normal_balance     TEXT NOT NULL,                -- 'debit' | 'credit'
    is_leaf            INTEGER NOT NULL DEFAULT 0,
    chuan              TEXT NOT NULL DEFAULT 'TT200',-- 'TT200' | 'TT133' | 'both'
    notes              TEXT
);

CREATE INDEX IF NOT EXISTS idx_account_parent ON dim_account(parent_account_no);
CREATE INDEX IF NOT EXISTS idx_account_type   ON dim_account(account_type);


-- ───── dim_date ────────────────────────────────────────────────────────────────
-- Date dimension covering 2020-01-01 → 2030-12-31 (4017 rows).
-- Seed via scripts/generate_dim_date.py.

CREATE TABLE IF NOT EXISTS dim_date (
    date          TEXT PRIMARY KEY,                  -- YYYY-MM-DD
    day_of_week   INTEGER NOT NULL,                  -- 1=Mon...7=Sun (ISO)
    day_of_month  INTEGER NOT NULL,
    day_of_year   INTEGER NOT NULL,
    week_of_year  INTEGER NOT NULL,                  -- ISO week
    month         INTEGER NOT NULL,
    quarter       INTEGER NOT NULL,                  -- 1-4
    year          INTEGER NOT NULL,
    fiscal_year   INTEGER NOT NULL,                  -- = calendar year for VN default
    fiscal_period TEXT NOT NULL,                     -- 'YYYY-MM' format
    is_weekend    INTEGER NOT NULL,
    is_holiday    INTEGER NOT NULL DEFAULT 0,
    ten_le        TEXT,                              -- 'Tết Dương lịch', 'Quốc khánh', etc.
    ngay_am       TEXT                               -- âm lịch (placeholder; populate via lunardate when needed)
);

CREATE INDEX IF NOT EXISTS idx_dim_date_year_month ON dim_date(year, month);
CREATE INDEX IF NOT EXISTS idx_dim_date_fiscal     ON dim_date(fiscal_period);
