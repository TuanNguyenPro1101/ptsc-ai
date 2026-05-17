# Schema Sync — Production DB vs Template Files

**Critical finding.** `templates/heavy_industry/schema.sql` is significantly out of date with what is actually in production `ptsc_demo.db` on `v7-fast-track`. Before any KPI enrichment lands, the template file must be reconciled.

Branch: `v7-fast-track`. Audit date: 2026-05-16.

---

## 1. Tables present in production but missing from `templates/heavy_industry/schema.sql`

These 6 tables are populated in production and referenced by working code, but the template file declares none of them:

| Table | Rows | Purpose |
|---|---|---|
| `dim_employee` | 40 | Project manager / staff dimension |
| `dim_vendor` | 25 | Procurement vendor dimension |
| `dim_service_type` | 8 | Service category lookup |
| `dim_work_package` | 533 | WP decomposition under contracts |
| `fact_manpower` | 6,912 | Employee × project × month man-days |
| `fact_purchase_order` | 247 | PO header (commitments) |

Implication: any KPI using these tables (e.g. SPI per work package, vendor OTD, manpower utilization) was technically inaccessible to a fresh-tenant deploy because the template file doesn't create them.

## 2. Tables declared in template but missing from production

| Table | Status |
|---|---|
| `fact_ar_aging` | Declared in `templates/heavy_industry/schema.sql:65` but does NOT exist in `ptsc_demo.db`. Likely `mock_data.py` does not seed it. |

Implication: every AR / DSO KPI in `metrics.yml` that joins `fact_ar_aging` will fail at runtime against this DB.

## 3. Column-level drift (existing tables)

### 3.1 `dim_project`

| Column | Template | Production | Action |
|---|---|---|---|
| `project_id` | ✓ PRIMARY KEY | ✓ | — |
| `project_name` | ✓ NOT NULL | ✓ NOT NULL | — |
| `business_unit_id` | ✓ NOT NULL FK | ✓ NOT NULL FK | — |
| `project_type` | ✓ TEXT | ✓ TEXT | — |
| `start_date` | DATE | DATE NOT NULL | Tighten template |
| `end_date` | DATE | DATE | — |
| `planned_progress` | REAL DEFAULT 0.0 | REAL NOT NULL | Tighten template |
| `project_risk_score` | REAL DEFAULT 0.0 | REAL | — |
| `project_manager_id` | **missing** | TEXT FK → dim_employee | ADD to template |
| `risk_category` | **missing** | TEXT | ADD to template |
| `schedule_delay_flag` | **missing** | INTEGER | ADD to template |
| `cost_overrun_flag` | **missing** | INTEGER | ADD to template |

### 3.2 `dim_contract`

| Column | Template | Production | Action |
|---|---|---|---|
| `contract_id` | ✓ PK | ✓ | — |
| `contract_name` | ✓ | ✓ | — |
| `project_id` | NOT NULL FK | FK (nullable) | Relax template |
| `customer_id` | NOT NULL FK | FK (nullable) | Relax template |
| `signed_date` | DATE | DATE NOT NULL | Tighten template |
| `contract_value` | REAL DEFAULT 0.0 | REAL NOT NULL | Tighten template |
| `currency` | TEXT DEFAULT 'VND' | (renamed) | RENAME → `contract_currency` |
| `payment_terms` | TEXT | **missing in prod** | DROP from template |
| `contract_risk_score` | REAL DEFAULT 0.0 | REAL | — |
| `currency_usd_exposure` | REAL DEFAULT 0.0 | REAL | — |
| `service_type_id` | **missing** | TEXT FK → dim_service_type | ADD |
| `contract_type` | **missing** | TEXT | ADD |
| `status` | **missing** | TEXT NOT NULL | ADD |
| `risk_category` | **missing** | TEXT | ADD |
| `schedule_risk_level` | **missing** | TEXT | ADD |
| `financial_risk_level` | **missing** | TEXT | ADD |
| `performance_risk_level` | **missing** | TEXT | ADD |
| `billing_deviation_flag` | **missing** | INTEGER | ADD |

### 3.3 `dim_customer`

Production has rich risk-scoring columns the template lacks:

| Column | Template | Production | Action |
|---|---|---|---|
| `customer_id`, `customer_name`, `customer_type`, `industry_segment`, `country` | ✓ | ✓ | — |
| `customer_revenue_risk_score` | ✓ REAL DEFAULT 0.0 | ✓ REAL | — |
| `risk_tier` | **missing** | TEXT | ADD |
| `revenue_concentration_risk` | **missing** | TEXT | ADD |
| `revenue_loss_probability` | **missing** | REAL | ADD |
| `customer_financial_health` | **missing** | TEXT | ADD |
| `contract_payment_performance` | **missing** | REAL | ADD |

### 3.4 `fact_contract_billing` — biggest drift

| Column | Template | Production | Action |
|---|---|---|---|
| `id` | PK | PK | — |
| `contract_id` | NOT NULL FK | FK | — |
| `billing_date` | DATE NOT NULL | DATE NOT NULL | — |
| `billed_value` | REAL NOT NULL DEFAULT 0.0 | REAL NOT NULL | — |
| `contract_value` | REAL NOT NULL DEFAULT 0.0 | **missing** | DROP from template |
| `status` | TEXT DEFAULT 'invoiced' | **missing** | DROP from template |
| `invoice_number` | **missing** | TEXT | ADD |
| `billing_currency` | **missing** | TEXT | ADD |
| `exchange_rate_on_date` | **missing** | REAL | ADD |

Impact: metrics that use `fact_contract_billing.contract_value` (e.g. `contract_progress` in current `metrics.yml`) are reading a non-existent column. **They likely fall back to `dim_contract.contract_value` through join** but this needs verification.

### 3.5 `fact_work_progress`

| Column | Template | Production | Action |
|---|---|---|---|
| `id` | PK | PK | — |
| `work_package_id` | TEXT NOT NULL | TEXT FK → dim_work_package | Tighten FK |
| `project_id` | TEXT NOT NULL FK | **missing** | DROP from template — project linkage now via dim_work_package |
| `period_month` | DATE NOT NULL | DATE NOT NULL | — |
| `earned_value` | REAL DEFAULT 0.0 | REAL NOT NULL | Tighten |
| `planned_value_to_date` | REAL DEFAULT 0.0 | REAL NOT NULL | Tighten |
| `percent_complete` | REAL DEFAULT 0.0 | REAL NOT NULL | Tighten |

**SQL impact:** any KPI doing `fact_work_progress.project_id` directly will fail. EVM KPIs must JOIN `dim_work_package` first to get `project_id`.

### 3.6 `fact_asset_utilization`

| Column | Template | Production | Notes |
|---|---|---|---|
| All match | ✓ | ✓ | NULL constraints differ but acceptable |

### 3.7 `fact_project_finance`

| Column | Template | Production | Notes |
|---|---|---|---|
| All match (matching NULL constraints) | ✓ | ✓ | OK |

---

## 4. Multi-tenant `orgs` table — already production-ready

Critical insight: the `orgs` table already has **VN tax compliance fields**:

```sql
orgs.vn_company_legal_name   -- Tên DN theo ĐKKD
orgs.vn_tax_code             -- Mã số thuế (MST)
orgs.vn_tax_address          -- Địa chỉ đăng ký thuế
orgs.vn_vat_rate             -- Default VAT rate (10 = 10%)
orgs.vn_invoice_email        -- Email xuất HĐ điện tử
orgs.industry                -- Template slug (heavy_industry / commerce_logistics / real_estate_services)
orgs.active_sqlite_db_path   -- Per-tenant DB
orgs.semantic_version        -- Version of semantic config
```

Plus:
- `audit_retention_days` for compliance retention
- `billing_status`, `stripe_subscription_id` for SaaS plumbing
- `active_import_batch_id` for Excel import tracking

**Revised VAS overlay design (replaces `vas-overlay-spec.md` §2.1):** the proposed `dim_organization` table is redundant. Use `orgs` directly. Add only:

```sql
ALTER TABLE orgs ADD COLUMN vsic_code TEXT;           -- VSIC 2018 industry code
ALTER TABLE orgs ADD COLUMN ke_toan_chuan TEXT NOT NULL DEFAULT 'TT200';  -- 'TT200' or 'TT133'
ALTER TABLE orgs ADD COLUMN fiscal_year_start TEXT NOT NULL DEFAULT '01-01';
ALTER TABLE orgs ADD COLUMN base_currency TEXT NOT NULL DEFAULT 'VND';
```

---

## 5. Recommended actions

### 5.1 Sync template files to production (must do before enrichment)

1. Rewrite `templates/heavy_industry/schema.sql` to match production. Source of truth = `mock_data.py` (which is what actually runs).
2. Decide on `fact_ar_aging`: either drop from template (production doesn't use it) or seed in `mock_data.py` (if we want DSO KPIs).
3. Run `pytest tests/backend -q` after sync — should still pass since this is a documentation correction.

### 5.2 Audit commerce_logistics and real_estate_services template schemas

The current `ptsc_demo.db` is heavy_industry-only. No production DB exists yet for the other two templates. The drift problem might be **latent** — when a tenant signs up with `commerce_logistics`, what gets created?

Check `backend/tenant_provisioner.py` to confirm:
- Does it use `templates/commerce_logistics/schema.sql` verbatim?
- Or does it run a richer `mock_data.py`-equivalent?

If the latter, those template files are also stale.

### 5.3 Lock Phase A KPI list

Phase A must use only fields confirmed to exist in production. See `phase-a-kpi-lock.md` (new doc).

### 5.4 Update few-shot examples

Rewrite the 5 existing heavy examples in `appendix-few-shot-heavy.jsonl` to use production schema (not template schema). Then author 20 more using prod schema.

---

## 6. Implication for migration plan

`migration-plan.md` Phase P0 should add a **Phase -1: Schema reconciliation** before anything else:

> **Phase -1 — Schema sync** (1 day)
> - Update `templates/heavy_industry/schema.sql` to match production.
> - Audit `templates/commerce_logistics/schema.sql` and `templates/real_estate_services/schema.sql` against `tenant_provisioner.py` output.
> - Document the source-of-truth: `mock_data.py` or `schema.sql`?
> - Decide go-forward: `mock_data.py` continues to generate, but it must read from `schema.sql` (single source of truth).

This phase is fully on `v7-fast-track`. v6 demo is unaffected.
