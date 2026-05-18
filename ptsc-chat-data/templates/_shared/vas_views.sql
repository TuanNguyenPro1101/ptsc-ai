-- VAS journal-entry views per template (Phase 2 of template enrichment v2)
--
-- View columns: je_id, je_batch_id, posting_date, org_id, debit_account,
-- credit_account, amount, currency, exchange_rate, amount_vnd, description,
-- source_module, source_table, source_ref, period_year, period_month,
-- period_quarter, created_at, is_reversed, reverses_je_id.
--
-- Each business event (e.g. an invoice billed) generates 2-3 rows that
-- collectively balance (sum debit = sum credit per je_batch_id).
--
-- These are VIEWS for V2 — promoted to real fact_journal_entry table in Phase B
-- when manual journal entries / period close support is needed.
--
-- Per locked decision #3 (single tenant per DB), views resolve org context via:
--   (SELECT * FROM orgs ORDER BY created_at DESC LIMIT 1)
-- Safe because each tenant has its own SQLite DB file.
--
-- VAT arithmetic uses `orgs.vn_vat_rate` as fraction (e.g. 0.10 = 10%) per
-- locked decision #2.

-- Drop existing views before recreating so column-list changes apply cleanly.
DROP VIEW IF EXISTS v_journal_entry_heavy_industry;
DROP VIEW IF EXISTS v_journal_entry_commerce_logistics;
DROP VIEW IF EXISTS v_journal_entry_real_estate_services;
DROP VIEW IF EXISTS v_journal_entry_mechanical_manufacturing;
DROP VIEW IF EXISTS v_journal_entry_active;


-- ─────────────────────────────────────────────────────────────────────────────
-- HEAVY INDUSTRY: revenue from contract billing → TK 131/5113 + VAT 33311.
-- Cost from project finance → TK 632/154.
-- ─────────────────────────────────────────────────────────────────────────────

CREATE VIEW IF NOT EXISTS v_journal_entry_heavy_industry AS
-- Revenue (net of VAT): debit 131 (AR), credit 5113 (service revenue)
SELECT
    'JE-REV-' || cb.id                                AS je_id,
    'BATCH-REV-' || cb.id                             AS je_batch_id,
    cb.billing_date                                   AS posting_date,
    o.org_id                                          AS org_id,
    '131'                                             AS debit_account,
    '5113'                                            AS credit_account,
    ROUND(cb.billed_value / (1 + COALESCE(o.vn_vat_rate, 0.10)), 0)                          AS amount,
    COALESCE(cb.billing_currency, 'VND')              AS currency,
    COALESCE(cb.exchange_rate_on_date, 1.0)           AS exchange_rate,
    ROUND(cb.billed_value / (1 + COALESCE(o.vn_vat_rate, 0.10))
          * COALESCE(cb.exchange_rate_on_date, 1.0), 0)                                       AS amount_vnd,
    'Billing HĐ ' || cb.contract_id || ' (' || COALESCE(cb.invoice_number, '') || ')'         AS description,
    'billing'                                         AS source_module,
    'fact_contract_billing'                           AS source_table,
    CAST(cb.id AS TEXT)                               AS source_ref,
    CAST(strftime('%Y', cb.billing_date) AS INTEGER)  AS period_year,
    CAST(strftime('%m', cb.billing_date) AS INTEGER)  AS period_month,
    ((CAST(strftime('%m', cb.billing_date) AS INTEGER) - 1) / 3 + 1) AS period_quarter,
    cb.billing_date                                   AS created_at,
    0                                                 AS is_reversed,
    NULL                                              AS reverses_je_id
FROM fact_contract_billing cb
CROSS JOIN (SELECT * FROM orgs ORDER BY created_at DESC LIMIT 1) o

UNION ALL

-- VAT output: debit 131, credit 33311
SELECT
    'JE-VAT-' || cb.id,
    'BATCH-REV-' || cb.id,
    cb.billing_date,
    o.org_id,
    '131',
    '33311',
    ROUND(cb.billed_value - cb.billed_value / (1 + COALESCE(o.vn_vat_rate, 0.10)), 0),
    COALESCE(cb.billing_currency, 'VND'),
    COALESCE(cb.exchange_rate_on_date, 1.0),
    ROUND((cb.billed_value - cb.billed_value / (1 + COALESCE(o.vn_vat_rate, 0.10)))
          * COALESCE(cb.exchange_rate_on_date, 1.0), 0),
    'VAT đầu ra HĐ ' || cb.contract_id,
    'billing',
    'fact_contract_billing',
    CAST(cb.id AS TEXT),
    CAST(strftime('%Y', cb.billing_date) AS INTEGER),
    CAST(strftime('%m', cb.billing_date) AS INTEGER),
    ((CAST(strftime('%m', cb.billing_date) AS INTEGER) - 1) / 3 + 1),
    cb.billing_date,
    0,
    NULL
FROM fact_contract_billing cb
CROSS JOIN (SELECT * FROM orgs ORDER BY created_at DESC LIMIT 1) o

UNION ALL

-- Direct cost: debit 632 (COGS), credit 154 (WIP)
SELECT
    'JE-COST-' || fpf.id,
    'BATCH-COST-' || fpf.id,
    fpf.date,
    o.org_id,
    '632',
    '154',
    fpf.cost,
    'VND',
    1.0,
    fpf.cost,
    'Kết chuyển giá vốn dự án ' || fpf.project_id,
    'project_finance',
    'fact_project_finance',
    CAST(fpf.id AS TEXT),
    CAST(strftime('%Y', fpf.date) AS INTEGER),
    CAST(strftime('%m', fpf.date) AS INTEGER),
    ((CAST(strftime('%m', fpf.date) AS INTEGER) - 1) / 3 + 1),
    fpf.date,
    0,
    NULL
FROM fact_project_finance fpf
CROSS JOIN (SELECT * FROM orgs ORDER BY created_at DESC LIMIT 1) o
WHERE fpf.cost > 0;


-- ─────────────────────────────────────────────────────────────────────────────
-- COMMERCE & LOGISTICS: sales revenue per channel → TK 131/51111-51113 + VAT.
-- COGS from fact_sales.cogs → TK 632/1561.
-- ─────────────────────────────────────────────────────────────────────────────

CREATE VIEW IF NOT EXISTS v_journal_entry_commerce_logistics AS
-- Net revenue per channel: debit 131, credit 5111X (channel-specific)
SELECT
    'JE-REV-' || s.id                                 AS je_id,
    'BATCH-REV-' || s.id                              AS je_batch_id,
    s.order_date                                      AS posting_date,
    o.org_id                                          AS org_id,
    '131'                                             AS debit_account,
    CASE s.channel
        WHEN 'offline' THEN '51111'
        WHEN 'online'  THEN '51112'
        ELSE '51113'  -- marketplace or default
    END                                               AS credit_account,
    ROUND(s.revenue / (1 + COALESCE(o.vn_vat_rate, 0.10)), 0)
                                                      AS amount,
    'VND'                                             AS currency,
    1.0                                               AS exchange_rate,
    ROUND(s.revenue / (1 + COALESCE(o.vn_vat_rate, 0.10)), 0)
                                                      AS amount_vnd,
    'Bán hàng đơn ' || s.order_id                     AS description,
    'sales'                                           AS source_module,
    'fact_sales'                                      AS source_table,
    CAST(s.id AS TEXT)                                AS source_ref,
    CAST(strftime('%Y', s.order_date) AS INTEGER)     AS period_year,
    CAST(strftime('%m', s.order_date) AS INTEGER)     AS period_month,
    ((CAST(strftime('%m', s.order_date) AS INTEGER) - 1) / 3 + 1) AS period_quarter,
    s.order_date                                      AS created_at,
    0                                                 AS is_reversed,
    NULL                                              AS reverses_je_id
FROM fact_sales s
CROSS JOIN (SELECT * FROM orgs ORDER BY created_at DESC LIMIT 1) o
WHERE s.is_returned = 0

UNION ALL

-- VAT output: debit 131, credit 33311
SELECT
    'JE-VAT-' || s.id,
    'BATCH-REV-' || s.id,
    s.order_date,
    o.org_id,
    '131',
    '33311',
    ROUND(s.revenue - s.revenue / (1 + COALESCE(o.vn_vat_rate, 0.10)), 0),
    'VND',
    1.0,
    ROUND(s.revenue - s.revenue / (1 + COALESCE(o.vn_vat_rate, 0.10)), 0),
    'VAT đầu ra đơn ' || s.order_id,
    'sales',
    'fact_sales',
    CAST(s.id AS TEXT),
    CAST(strftime('%Y', s.order_date) AS INTEGER),
    CAST(strftime('%m', s.order_date) AS INTEGER),
    ((CAST(strftime('%m', s.order_date) AS INTEGER) - 1) / 3 + 1),
    s.order_date,
    0,
    NULL
FROM fact_sales s
CROSS JOIN (SELECT * FROM orgs ORDER BY created_at DESC LIMIT 1) o
WHERE s.is_returned = 0

UNION ALL

-- COGS: debit 632, credit 1561 (inventory cost)
SELECT
    'JE-COGS-' || s.id,
    'BATCH-COGS-' || s.id,
    s.order_date,
    o.org_id,
    '632',
    '1561',
    s.cogs,
    'VND',
    1.0,
    s.cogs,
    'Giá vốn đơn ' || s.order_id,
    'sales',
    'fact_sales',
    CAST(s.id AS TEXT),
    CAST(strftime('%Y', s.order_date) AS INTEGER),
    CAST(strftime('%m', s.order_date) AS INTEGER),
    ((CAST(strftime('%m', s.order_date) AS INTEGER) - 1) / 3 + 1),
    s.order_date,
    0,
    NULL
FROM fact_sales s
CROSS JOIN (SELECT * FROM orgs ORDER BY created_at DESC LIMIT 1) o
WHERE s.is_returned = 0 AND s.cogs > 0;


-- ─────────────────────────────────────────────────────────────────────────────
-- REAL ESTATE & SERVICES: booking deposit → TK 131/3387.
-- Recognized revenue per IFRS 15 → TK 3387/5117.
-- Hospitality/F&B revenue → TK 131/5118 + VAT.
-- ─────────────────────────────────────────────────────────────────────────────

CREATE VIEW IF NOT EXISTS v_journal_entry_real_estate_services AS
-- Booking deposit: debit 131 (AR), credit 3387 (deferred revenue)
SELECT
    'JE-DEPOSIT-' || b.id                             AS je_id,
    'BATCH-DEPOSIT-' || b.id                          AS je_batch_id,
    b.booking_date                                    AS posting_date,
    o.org_id                                          AS org_id,
    '131'                                             AS debit_account,
    '3387'                                            AS credit_account,
    b.booking_amount                                  AS amount,
    'VND'                                             AS currency,
    1.0                                               AS exchange_rate,
    b.booking_amount                                  AS amount_vnd,
    'Tiền đặt cọc booking ' || b.booking_id           AS description,
    'booking'                                         AS source_module,
    'fact_booking'                                    AS source_table,
    CAST(b.id AS TEXT)                                AS source_ref,
    CAST(strftime('%Y', b.booking_date) AS INTEGER)   AS period_year,
    CAST(strftime('%m', b.booking_date) AS INTEGER)   AS period_month,
    ((CAST(strftime('%m', b.booking_date) AS INTEGER) - 1) / 3 + 1) AS period_quarter,
    b.booking_date                                    AS created_at,
    0                                                 AS is_reversed,
    NULL                                              AS reverses_je_id
FROM fact_booking b
CROSS JOIN (SELECT * FROM orgs ORDER BY created_at DESC LIMIT 1) o
WHERE b.status IN ('pending', 'confirmed')

UNION ALL

-- IFRS 15 recognized revenue: debit 3387, credit 5117 (BĐS revenue)
SELECT
    'JE-REC-' || s.id,
    'BATCH-REC-' || s.id,
    s.contract_date,
    o.org_id,
    '3387',
    '5117',
    ROUND(s.sale_price * s.completion_pct, 0),
    'VND',
    1.0,
    ROUND(s.sale_price * s.completion_pct, 0),
    'Ghi nhận doanh thu BĐS IFRS 15 sale ' || s.sale_id,
    'real_estate_sales',
    'fact_sales',
    CAST(s.id AS TEXT),
    CAST(strftime('%Y', s.contract_date) AS INTEGER),
    CAST(strftime('%m', s.contract_date) AS INTEGER),
    ((CAST(strftime('%m', s.contract_date) AS INTEGER) - 1) / 3 + 1),
    s.contract_date,
    0,
    NULL
FROM fact_sales s
CROSS JOIN (SELECT * FROM orgs ORDER BY created_at DESC LIMIT 1) o
WHERE s.completion_pct > 0

UNION ALL

-- Hospitality / F&B revenue: debit 131, credit 5118 (net of VAT)
SELECT
    'JE-SVC-' || r.id,
    'BATCH-SVC-' || r.id,
    r.period_date,
    o.org_id,
    '131',
    '5118',
    ROUND(r.amount / (1 + COALESCE(o.vn_vat_rate, 0.10)), 0),
    'VND',
    1.0,
    ROUND(r.amount / (1 + COALESCE(o.vn_vat_rate, 0.10)), 0),
    'Doanh thu hospitality / F&B ngày ' || r.period_date,
    'service_revenue',
    'fact_revenue',
    CAST(r.id AS TEXT),
    CAST(strftime('%Y', r.period_date) AS INTEGER),
    CAST(strftime('%m', r.period_date) AS INTEGER),
    ((CAST(strftime('%m', r.period_date) AS INTEGER) - 1) / 3 + 1),
    r.period_date,
    0,
    NULL
FROM fact_revenue r
CROSS JOIN (SELECT * FROM orgs ORDER BY created_at DESC LIMIT 1) o
WHERE r.revenue_type IN ('service', 'rental') AND r.amount > 0

UNION ALL

-- Hospitality F&B COGS: debit 632, credit 156 (inventory)
SELECT
    'JE-COGS-FNB-' || r.id,
    'BATCH-SVC-' || r.id,
    r.period_date,
    o.org_id,
    '632',
    '156',
    r.cogs,
    'VND',
    1.0,
    r.cogs,
    'Giá vốn F&B ngày ' || r.period_date,
    'service_revenue',
    'fact_revenue',
    CAST(r.id AS TEXT),
    CAST(strftime('%Y', r.period_date) AS INTEGER),
    CAST(strftime('%m', r.period_date) AS INTEGER),
    ((CAST(strftime('%m', r.period_date) AS INTEGER) - 1) / 3 + 1),
    r.period_date,
    0,
    NULL
FROM fact_revenue r
CROSS JOIN (SELECT * FROM orgs ORDER BY created_at DESC LIMIT 1) o
WHERE r.cogs > 0;


-- ─────────────────────────────────────────────────────────────────────────────
-- MECHANICAL MANUFACTURING: invoice revenue → TK 131/511 + VAT 33311.
-- COGS from sales_order.cogs → TK 632/1551 (WIP/finished goods).
-- ─────────────────────────────────────────────────────────────────────────────

CREATE VIEW IF NOT EXISTS v_journal_entry_mechanical_manufacturing AS
-- Net revenue (pre-VAT): debit 131 (AR), credit 511 (manufacturing revenue)
SELECT
    'JE-REV-' || i.id                                  AS je_id,
    'BATCH-REV-' || i.id                               AS je_batch_id,
    i.invoice_date                                     AS posting_date,
    o.org_id                                           AS org_id,
    '131'                                              AS debit_account,
    '511'                                              AS credit_account,
    i.gross_amount                                     AS amount,
    'VND'                                              AS currency,
    1.0                                                AS exchange_rate,
    i.gross_amount                                     AS amount_vnd,
    'Xuất HĐ hàng cơ khí ' || i.invoice_id             AS description,
    'invoice'                                          AS source_module,
    'fact_invoice'                                     AS source_table,
    CAST(i.id AS TEXT)                                 AS source_ref,
    CAST(strftime('%Y', i.invoice_date) AS INTEGER)    AS period_year,
    CAST(strftime('%m', i.invoice_date) AS INTEGER)    AS period_month,
    ((CAST(strftime('%m', i.invoice_date) AS INTEGER) - 1) / 3 + 1) AS period_quarter,
    i.invoice_date                                     AS created_at,
    0                                                  AS is_reversed,
    NULL                                               AS reverses_je_id
FROM fact_invoice i
CROSS JOIN (SELECT * FROM orgs ORDER BY created_at DESC LIMIT 1) o
WHERE i.status NOT IN ('cancelled')

UNION ALL

-- VAT output: debit 131, credit 33311
SELECT
    'JE-VAT-' || i.id,
    'BATCH-REV-' || i.id,
    i.invoice_date,
    o.org_id,
    '131',
    '33311',
    i.vat_amount,
    'VND',
    1.0,
    i.vat_amount,
    'VAT đầu ra HĐ ' || i.invoice_id,
    'invoice',
    'fact_invoice',
    CAST(i.id AS TEXT),
    CAST(strftime('%Y', i.invoice_date) AS INTEGER),
    CAST(strftime('%m', i.invoice_date) AS INTEGER),
    ((CAST(strftime('%m', i.invoice_date) AS INTEGER) - 1) / 3 + 1),
    i.invoice_date,
    0,
    NULL
FROM fact_invoice i
CROSS JOIN (SELECT * FROM orgs ORDER BY created_at DESC LIMIT 1) o
WHERE i.status NOT IN ('cancelled') AND i.vat_amount > 0

UNION ALL

-- COGS: debit 632, credit 1551 (finished goods inventory)
SELECT
    'JE-COGS-' || so.id,
    'BATCH-COGS-' || so.id,
    so.order_date,
    o.org_id,
    '632',
    '1551',
    so.cogs,
    'VND',
    1.0,
    so.cogs,
    'Giá vốn bán hàng đơn ' || so.order_id,
    'sales_order',
    'fact_sales_order',
    CAST(so.id AS TEXT),
    CAST(strftime('%Y', so.order_date) AS INTEGER),
    CAST(strftime('%m', so.order_date) AS INTEGER),
    ((CAST(strftime('%m', so.order_date) AS INTEGER) - 1) / 3 + 1),
    so.order_date,
    0,
    NULL
FROM fact_sales_order so
CROSS JOIN (SELECT * FROM orgs ORDER BY created_at DESC LIMIT 1) o
WHERE so.status NOT IN ('cancelled', 'draft') AND so.cogs > 0;


-- ─────────────────────────────────────────────────────────────────────────────
-- v_journal_entry_active: tenant-facing alias. Created by migration 011 as a
-- thin `CREATE VIEW v_journal_entry_active AS SELECT * FROM v_journal_entry_<industry>`
-- — NOT defined here because each tenant DB only has fact tables for ONE
-- template, so a UNION ALL across all three would reference non-existent
-- tables. See backend/sqlite_migrations.py:_m011_vas_views.
-- ─────────────────────────────────────────────────────────────────────────────
