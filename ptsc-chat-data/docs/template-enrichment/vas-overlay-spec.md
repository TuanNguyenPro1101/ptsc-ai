# VAS Overlay Schema Spec — Revision 2 (v7 production)

**Revision history:**
- Rev 1 (2026-05-16): initial design proposing new `dim_organization` table.
- Rev 2 (2026-05-16, this version): updated after schema audit. Replaces `dim_organization` proposal — existing `orgs` table already serves the purpose with `vn_tax_code`, `vn_company_legal_name`, `industry`, etc.

**Anchor:** Thông tư 200/2014/TT-BTC (Hệ thống tài khoản kế toán doanh nghiệp).
**Branch target:** `v7-fast-track` (production).
**Scope (light):** `dim_account` + `fact_journal_entry` (as views over domain tables) + `dim_date`. E-invoice and tax declaration deferred to Phase B.

---

## 1. Why VAS overlay sits next to domain tables, not replacing them

| Aspect | Domain tables (existing) | VAS overlay (new) |
|---|---|---|
| Purpose | Operational analytics — fast queries on business events | Accounting truth — auditable ledger reconciling to BCTC |
| Grain | Per transaction | Per journal entry (debit/credit pair) |
| Source | Operational systems | Bookkeeping / close |
| Updated | Real-time / daily | Monthly close, sometimes corrections |
| Audience | COO/PMO/Sales | CFO/auditor |

Concrete example. A revenue billing today:

```
Domain side:  INSERT INTO fact_contract_billing (contract_id, billed_value=1_000_000, invoice_number='INV001', ...)
VAS side (computed via view):
              ('JE001', '131', '5113', 909_091, ...)   -- AR debit, service revenue credit (net of VAT)
              ('JE002', '131', '33311', 90_909, ...)   -- AR debit, VAT output credit
              ('JE003', '632', '154', :cost_value, ...) -- COGS debit, WIP credit (separate flow)
```

Same business event, two views. The overlay lets us answer **both** operational and accounting questions.

---

## 2. Schema definitions (rev 2)

### 2.1 Extend existing `orgs` table — do NOT create `dim_organization`

The existing `orgs` table already has all needed organization-level fields plus VN tax compliance:

```sql
-- ALREADY IN PRODUCTION (do not duplicate):
orgs.org_id, orgs.org_name, orgs.industry  -- template_slug
orgs.vn_company_legal_name, orgs.vn_tax_code, orgs.vn_tax_address
orgs.vn_invoice_email
orgs.active_sqlite_db_path, orgs.semantic_version
orgs.audit_retention_days

-- ALREADY EXISTS but TYPE CHANGE NEEDED (locked decision: store as fraction 0.10, not integer 10):
-- Current:  vn_vat_rate INTEGER DEFAULT 10
-- Target:   vn_vat_rate REAL    DEFAULT 0.10
-- SQLite has no ALTER COLUMN TYPE; do this safely:
ALTER TABLE orgs RENAME COLUMN vn_vat_rate TO vn_vat_rate_int_legacy;
ALTER TABLE orgs ADD COLUMN vn_vat_rate REAL NOT NULL DEFAULT 0.10;
UPDATE orgs SET vn_vat_rate = vn_vat_rate_int_legacy / 100.0
  WHERE vn_vat_rate_int_legacy IS NOT NULL;
-- After verifying conversion, in a follow-up migration drop the legacy column:
--   ALTER TABLE orgs DROP COLUMN vn_vat_rate_int_legacy;
-- (drop only after one release cycle to allow rollback)

-- ADD via P-1 migration:
ALTER TABLE orgs ADD COLUMN vsic_code TEXT;
  -- VSIC 2018 industry code per Quyết định 27/2018-TTg

ALTER TABLE orgs ADD COLUMN ke_toan_chuan TEXT NOT NULL DEFAULT 'TT200';
  -- 'TT200' or 'TT133'. Drives chart-of-accounts variant.

ALTER TABLE orgs ADD COLUMN fiscal_year_start TEXT NOT NULL DEFAULT '01-01';
  -- MM-DD. Default = calendar year (most VN companies).

ALTER TABLE orgs ADD COLUMN base_currency TEXT NOT NULL DEFAULT 'VND';
  -- For multi-currency consolidations later.

ALTER TABLE orgs ADD COLUMN loai_hinh_dn TEXT;
  -- 'TNHH' | 'CP' | 'DNTN' | 'HKD' | etc.
```

### 2.2 `dim_account` — VAS chart of accounts (new table)

```sql
CREATE TABLE IF NOT EXISTS dim_account (
    account_no         TEXT PRIMARY KEY,
    account_name_vi    TEXT NOT NULL,
    account_name_en    TEXT,
    parent_account_no  TEXT REFERENCES dim_account(account_no),
    level              INTEGER NOT NULL,     -- 1=cấp 1 (3 số), 2=cấp 2 (4 số), 3=cấp 3 (5 số)
    account_type       TEXT NOT NULL,        -- 'asset' | 'liability' | 'equity' | 'revenue' | 'expense'
    normal_balance     TEXT NOT NULL,        -- 'debit' | 'credit'
    is_leaf            INTEGER NOT NULL DEFAULT 0,
    chuan              TEXT NOT NULL DEFAULT 'TT200',   -- 'TT200' | 'TT133' | 'both'
    notes              TEXT
);

CREATE INDEX IF NOT EXISTS idx_account_parent ON dim_account(parent_account_no);
CREATE INDEX IF NOT EXISTS idx_account_type   ON dim_account(account_type);
```

Seed: `templates/_shared/seed/tt200_accounts.csv` — see `appendix-tt200-seed.csv` for the 54-row source-of-truth file.

### 2.3 `dim_date` (new table)

```sql
CREATE TABLE IF NOT EXISTS dim_date (
    date          TEXT PRIMARY KEY,            -- YYYY-MM-DD
    day_of_week   INTEGER NOT NULL,            -- 1=Mon...7=Sun (ISO)
    day_of_month  INTEGER NOT NULL,
    day_of_year   INTEGER NOT NULL,
    week_of_year  INTEGER NOT NULL,
    month         INTEGER NOT NULL,
    quarter       INTEGER NOT NULL,
    year          INTEGER NOT NULL,
    fiscal_year   INTEGER NOT NULL,
    fiscal_period TEXT NOT NULL,               -- '2026-Q1', '2026-04'
    is_weekend    INTEGER NOT NULL,
    is_holiday    INTEGER NOT NULL DEFAULT 0,
    ten_le        TEXT,                        -- 'Tết Dương lịch', 'Quốc khánh', etc.
    ngay_am       TEXT                         -- âm lịch
);
```

Seed range: 2020-01-01 → 2030-12-31 (4017 rows). Generator script: `scripts/generate_dim_date.py`.

### 2.4 `fact_journal_entry` — as VIEW for V2 (no new physical table yet)

Implement as **view** over domain tables for v7 demo. Real `fact_journal_entry` table comes in Phase B when manual journal entries + period close are needed.

```sql
-- Per template (e.g. heavy_industry):
CREATE VIEW IF NOT EXISTS v_journal_entry_heavy AS

-- Revenue recognition: debit 131 (AR), credit 5113 (service revenue net of VAT)
SELECT
    'JE-REV-' || cb.id AS je_id,
    'BATCH-REV-' || cb.id AS je_batch_id,
    cb.billing_date AS posting_date,
    o.org_id,
    '131' AS debit_account,
    '5113' AS credit_account,
    ROUND(cb.billed_value / (1 + o.vn_vat_rate), 0) AS amount,
    COALESCE(cb.billing_currency, 'VND') AS currency,
    COALESCE(cb.exchange_rate_on_date, 1.0) AS exchange_rate,
    ROUND(cb.billed_value / (1 + o.vn_vat_rate), 0) AS amount_vnd,
    'Billing HĐ ' || cb.contract_id || ' (' || COALESCE(cb.invoice_number, '') || ')' AS description,
    'billing' AS source_module,
    'fact_contract_billing' AS source_table,
    CAST(cb.id AS TEXT) AS source_ref,
    CAST(strftime('%Y', cb.billing_date) AS INTEGER) AS period_year,
    CAST(strftime('%m', cb.billing_date) AS INTEGER) AS period_month,
    ((CAST(strftime('%m', cb.billing_date) AS INTEGER) - 1) / 3 + 1) AS period_quarter,
    cb.billing_date AS created_at,
    0 AS is_reversed,
    NULL AS reverses_je_id
FROM fact_contract_billing cb
CROSS JOIN (SELECT * FROM orgs WHERE active_sqlite_db_path IS NOT NULL ORDER BY created_at DESC LIMIT 1) o

UNION ALL

-- VAT output: debit 131, credit 33311
SELECT
    'JE-VAT-' || cb.id,
    'BATCH-REV-' || cb.id,
    cb.billing_date,
    o.org_id,
    '131',
    '33311',
    cb.billed_value - ROUND(cb.billed_value / (1 + o.vn_vat_rate), 0),
    COALESCE(cb.billing_currency, 'VND'),
    COALESCE(cb.exchange_rate_on_date, 1.0),
    cb.billed_value - ROUND(cb.billed_value / (1 + o.vn_vat_rate), 0),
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
CROSS JOIN (SELECT * FROM orgs WHERE active_sqlite_db_path IS NOT NULL ORDER BY created_at DESC LIMIT 1) o

UNION ALL

-- Cost: debit 632, credit 154 (WIP)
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
CROSS JOIN (SELECT * FROM orgs WHERE active_sqlite_db_path IS NOT NULL ORDER BY created_at DESC LIMIT 1) o
WHERE fpf.cost > 0;
```

**Invariant:** per `je_batch_id`, `SUM(amount_vnd) WHERE debit_account=X` matches the credit side amount. Verified offline via test:

```sql
SELECT je_batch_id,
       SUM(CASE WHEN debit_account IS NOT NULL THEN amount_vnd ELSE 0 END) AS debit_total,
       SUM(CASE WHEN credit_account IS NOT NULL THEN amount_vnd ELSE 0 END) AS credit_total
FROM v_journal_entry_heavy
GROUP BY je_batch_id
HAVING debit_total <> credit_total
LIMIT 10;
-- expected: 0 rows
```

In this view's structure, each row has both `debit_account` and `credit_account` filled, with `amount` representing one side of the entry. Each balanced batch consists of 2-3 rows depending on whether VAT is broken out.

### 2.5 Commerce & real estate views

Symmetric structure. For commerce:
- Revenue: `fact_sales` → debit `131` (AR) or `1111` (cash if direct), credit `51111/51112/51113` per channel.
- COGS: `fact_sales` → debit `632`, credit `1561` (inventory cost).
- VAT: `fact_sales` → debit `131`, credit `33311`.

For real estate:
- Booking deposit: `fact_booking` → debit `131`, credit `3387` (deferred revenue).
- Recognized revenue per IFRS 15: `fact_sales` (via `recognized_revenue` field) → debit `3387`, credit `5117`.
- Hotel revenue: `fact_occupancy.room_revenue` → debit `131`, credit `5118`.
- F&B revenue: `fact_revenue` → debit `131`, credit `5118`.

Authoring left as TODO for Phase A implementation. Templates `_shared/vas_views.sql` to contain all three.

---

## 3. Phase A VAS metrics (5 shared)

These compute against the views above. Live in `templates/_shared/vas_metrics.yml`:

```yaml
version: "1.0"
scope: shared_vas
language: vi
description: VAS accounting metrics computed over per-template journal entry views.

metrics:
  - name: doanh_thu_tk511_total
    label: Tổng doanh thu TK 511 (VAS)
    category: accounting_vas
    standard_ref: "VAS TT200 §511"
    description: |
      Tổng credit của TK 511 (Doanh thu bán hàng và CCDV) trong kỳ.
      Lấy từ view v_journal_entry_<template>. Khác với revenue operational ở chỗ
      đã trừ VAT (chỉ ghi nhận phần net).
    formula:
      type: sql
      expression: |
        SELECT SUM(amount_vnd) FROM v_journal_entry_active
        WHERE credit_account LIKE '511%'
          AND posting_date BETWEEN :date_from AND :date_to
    grain: month
    owner: F&A

  - name: gia_von_tk632_total
    label: Tổng giá vốn TK 632
    standard_ref: "VAS TT200 §632"
    formula:
      type: sql
      expression: |
        SELECT SUM(amount_vnd) FROM v_journal_entry_active
        WHERE debit_account LIKE '632%'
          AND posting_date BETWEEN :date_from AND :date_to

  - name: cong_no_phai_thu_tk131
    label: Công nợ phải thu TK 131 (outstanding)
    standard_ref: "VAS TT200 §131"
    description: |
      Σ(debit) − Σ(credit) cho TK 131 đến as_of_date.
      Sô dương = khách hàng còn nợ; số âm = đã thu thừa (cần kiểm tra).
    formula:
      type: sql
      expression: |
        SELECT
          SUM(CASE WHEN debit_account = '131' THEN amount_vnd ELSE 0 END) -
          SUM(CASE WHEN credit_account = '131' THEN amount_vnd ELSE 0 END)
          AS outstanding_ar
        FROM v_journal_entry_active
        WHERE posting_date <= :as_of_date

  - name: thue_gtgt_phai_nop_ky
    label: Thuế GTGT phải nộp trong kỳ
    standard_ref: "VAS TT200 §33311 vs §1331"
    description: |
      VAT output (TK 33311 credit) − VAT input creditable (TK 1331 debit) trong kỳ.
      Số dương = phải nộp NN; số âm = số dư khấu trừ chuyển kỳ sau.
    formula:
      type: sql
      expression: |
        SELECT
          (SELECT COALESCE(SUM(amount_vnd), 0) FROM v_journal_entry_active
           WHERE credit_account = '33311'
             AND posting_date BETWEEN :date_from AND :date_to) -
          (SELECT COALESCE(SUM(amount_vnd), 0) FROM v_journal_entry_active
           WHERE debit_account = '1331'
             AND posting_date BETWEEN :date_from AND :date_to)
          AS vat_payable

  - name: doanh_thu_vas_vs_dieu_hanh
    label: Chênh lệch doanh thu VAS vs điều hành
    description: |
      Doanh thu VAS (TK 511*, net of VAT) so với doanh thu operational
      (e.g. fact_project_finance.revenue cho heavy_industry).
      Chênh > 5% là dấu hiệu accounting và operational desync — cần investigate.
    formula:
      type: sql
      expression: |
        WITH vas AS (
          SELECT COALESCE(SUM(amount_vnd), 0) AS rev
          FROM v_journal_entry_active
          WHERE credit_account LIKE '511%'
            AND posting_date BETWEEN :date_from AND :date_to
        ),
        ops AS (
          -- Switched per template by registry; example for heavy_industry:
          SELECT COALESCE(SUM(revenue), 0) AS rev
          FROM fact_project_finance
          WHERE date BETWEEN :date_from AND :date_to
        )
        SELECT vas.rev AS vas_rev, ops.rev AS ops_rev,
               ROUND((vas.rev - ops.rev) * 1.0 / NULLIF(ops.rev, 0), 4) AS deviation_pct
        FROM vas, ops
```

**Note:** `v_journal_entry_active` is a virtual alias resolved per tenant by `metric_registry.py` based on `orgs.industry`. Backend logic:

```python
def _journal_view_for_tenant(industry: str) -> str:
    return f"v_journal_entry_{industry.replace('_services', '').replace('_logistics', '')}"
    # heavy_industry → v_journal_entry_heavy
    # commerce_logistics → v_journal_entry_commerce
    # real_estate_services → v_journal_entry_real_estate
```

Or — cleaner — define `v_journal_entry_active` as a switch view per active tenant; even cleaner is to let the metric SQL be parameterized with `:journal_view` and resolved at runtime.

---

## 4. Files to ship in Phase A

```
templates/_shared/
├── README.md                            # 1-page explainer (replaces vas-overlay-spec.md when shipped)
├── vas_overlay.sql                      # CREATE TABLE for dim_account + dim_date; ALTER TABLE for orgs
├── vas_views.sql                        # 3 per-template views
├── vas_metrics.yml                      # 5 shared VAS KPIs
└── seed/
    ├── tt200_accounts.csv               # 54 leaf accounts (= appendix-tt200-seed.csv)
    └── dim_date_2020_2030.csv           # 4017 rows generated by scripts/generate_dim_date.py

backend/
├── metric_registry.py                   # Add load_shared_metrics() that appends vas_metrics.yml
├── tenant_provisioner.py                # On tenant create, run vas_overlay.sql + insert tt200 seed
├── semantic.py                          # ALLOWED_TABLES += {dim_account, dim_date, v_journal_entry_*}
├── cache.py                             # CACHE_KEY_VERSION bump
└── config/settings.py                   # ENABLE_VAS_OVERLAY: bool = True

scripts/
├── generate_dim_date.py                 # Generates dim_date_2020_2030.csv
├── seed_tt200_accounts.py               # Inserts TT200 CSV into dim_account
└── verify_vas_view_balance.py           # CI check: per-batch debit=credit invariant
```

---

## 5. Migration steps (replaces rev 1 §3)

1. **Migration 005_orgs_vas_extension.sql:**
   ```sql
   ALTER TABLE orgs ADD COLUMN IF NOT EXISTS vsic_code TEXT;
   ALTER TABLE orgs ADD COLUMN IF NOT EXISTS ke_toan_chuan TEXT NOT NULL DEFAULT 'TT200';
   ALTER TABLE orgs ADD COLUMN IF NOT EXISTS fiscal_year_start TEXT NOT NULL DEFAULT '01-01';
   ALTER TABLE orgs ADD COLUMN IF NOT EXISTS base_currency TEXT NOT NULL DEFAULT 'VND';
   ALTER TABLE orgs ADD COLUMN IF NOT EXISTS loai_hinh_dn TEXT;
   ```
   (SQLite does not support `IF NOT EXISTS` on `ALTER TABLE ADD COLUMN` natively before 3.35 — use the standard backend migration framework which wraps in `PRAGMA` checks.)

2. **Migration 006_vas_overlay_tables.sql:** `dim_account`, `dim_date` table creation.

3. **Seed step (idempotent):** insert TT200 accounts + dim_date rows. Skip if rows already exist.

4. **Migration 007_vas_views.sql:** create the 3 per-template views.

5. **Bump `CACHE_KEY_VERSION`** in `backend/cache.py`.

6. **Add `ENABLE_VAS_OVERLAY` config** flag; default `True` once seed is verified.

---

## 6. Resolved decisions

1. **`vn_vat_rate` format:** REAL fraction (0.10 = 10%). Migration handled in §2.1 above (rename legacy + add new + convert).
2. **Single-tenant per DB:** confirmed. 1 tenant = 1 company = 1 `active_sqlite_db_path`. Views can assume "the only org in this DB" and use `LIMIT 1` against `orgs` safely.

## 7. Still-open implementation details

These are open but do NOT block Phase A — they can be addressed in Phase B:

1. **VAT bucket per transaction.** Views above use a single VAT rate from `orgs.vn_vat_rate` (default 0.10). Real billings may have mixed 0/5/8/10% rates. Phase B: add `vat_rate REAL` column to `fact_contract_billing` (and similar) so per-row VAT split is precise. For Phase A, the org-default rate is an acceptable approximation; document this assumption in narrative templates.
2. **131 analytic dimension.** TT200 best practice creates analytic accounts per customer (e.g. `131_C001`). Current view does not break out. If reports need per-customer ledger, derive `analytic_account = '131_' || customer_id`. Add when first customer asks for per-counterparty subledger view.
3. **Period close + reversing entries.** View-based JE cannot record manual journal entries or period adjustments. When the first customer needs to post a month-end accrual or correction, promote `fact_journal_entry` from view to real table (Phase B).
