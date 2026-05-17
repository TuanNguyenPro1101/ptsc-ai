# Database

ORCA runs **per-tenant SQLite databases** by default (one DB per organization) plus optional Postgres for multi-tenant production. Demo DB lives at `ptsc-chat-data/ptsc_demo.db` (legacy path — preserved for `verify_demo_*` scripts).

Schema is defined per industry template; runtime allowlist is in code:

- Authoritative per-template schema: `templates/{heavy_industry,commerce_logistics,real_estate_services}/schema.sql`
- Runtime allowlist + SCHEMA_DDL mirror: [backend/semantic.py](../backend/semantic.py) (`ALLOWED_TABLES`, `SCHEMA_DDL`, `APP_SCHEMA_DDL`)
- Schema drift guard: `python scripts/check_schema_sync.py` reconciles template SQL against `semantic.py`
- Seed/mock data generator: [backend/mock_data.py](../backend/mock_data.py) (heavy_industry only)
- Migration history (orgs, RBAC, VAS overlay): [backend/sqlite_migrations.py](../backend/sqlite_migrations.py)

## Tables — heavy_industry template (demo + first-tenant)

Dimensions (10):

- `dim_business_unit` — Offshore / Onshore / Marine units
- `dim_customer` — customers + risk fields (`customer_revenue_risk_score`, `revenue_loss_probability`)
- `dim_service_type`
- `dim_employee`
- `dim_vendor`
- `dim_asset`
- `dim_project` — projects + planned_progress + risk fields (`risk_category`, `schedule_delay_flag`, `cost_overrun_flag`)
- `dim_contract` — contracts + `currency_usd_exposure` + risk-level fields + `billing_deviation_flag`
- `dim_work_package` — EVM grain; `fact_work_progress` is keyed here, JOIN via this to attribute progress to a project

Facts (7):

- `fact_project_finance` — monthly revenue / cost / actual_progress per project
- `fact_contract_billing` — billing installments (NĐ 123 invoice_number + multi-currency)
- `fact_work_progress` — EV / PV per work package per month (PMI EVM)
- `fact_purchase_order` — vendor commitments (open / partial / closed)
- `fact_manpower` — man-days per employee × project × month
- `fact_asset_utilization` — asset hours / downtime / operating cost
- `fact_ar_aging` — optional, populated by Excel importer (`0-30 / 31-60 / 61-90 / 91-180 / 180+`)

## VAS Accounting Overlay (Phase 2 — applied per tenant)

When `ENABLE_VAS_OVERLAY=true` and migration 011 runs, every tenant DB gets:

- `dim_account` — TT200 chart of accounts (54 accounts seeded from `templates/_shared/seed/tt200_accounts.csv`)
- `dim_date` — calendar 2020–2030 with VN statutory holidays + Tết flags (`templates/_shared/seed/dim_date_2020_2030.csv`)
- `v_journal_entry_<industry>` — view that synthesizes a TT200-conformant `fact_journal_entry` from domain tables (TK 511 revenue, TK 632 COGS, TK 131 AR, TK 3331 VAT)
- `v_journal_entry_active` — alias to the per-tenant view above

VAS metrics that read these views live in `templates/_shared/vas_metrics.yml`: `doanh_thu_tk511_total`, `gia_von_tk632_total`, `cong_no_phai_thu_tk131`, `thue_gtgt_phai_nop_ky`, `doanh_thu_vas_vs_dieu_hanh`.

See [template-enrichment/vas-overlay-spec.md](template-enrichment/vas-overlay-spec.md) for the full design.

## Reset / Reseed

`mock_data.init_db` only seeds when the DB file does not exist. To pick up changes to `mock_data.py`, delete the DB and restart the backend:

```powershell
# PowerShell
Remove-Item ptsc-chat-data\ptsc_demo.db -Force
Set-Location ptsc-chat-data\backend
..\.venv\Scripts\python -c "import asyncio; from mock_data import init_db; asyncio.run(init_db('../ptsc_demo.db'))"
```

```bash
# bash
rm ptsc-chat-data/ptsc_demo.db
cd ptsc-chat-data/backend && python -c "import asyncio; from mock_data import init_db; asyncio.run(init_db('../ptsc_demo.db'))"
```

## SQL Guardrails

Enforced in [backend/sql_engine.py](../backend/sql_engine.py) `validate_sql_or_raise`:

- Only `SELECT` / `WITH` allowed — DDL/DML rejected
- All referenced tables must be in `ALLOWED_TABLES` (CTE names auto-extracted from `WITH x AS (...)`)
- All referenced columns validated against the schema
- Query timeout via `SQL_TIMEOUT_SECONDS` (default 30s)
- Result row cap via `MAX_RESULT_ROWS` (default 100)

## KPI Catalog

Per-template `metrics.yml` is the source of truth. Runtime loader: [backend/metric_registry.py](../backend/metric_registry.py) — merges template YAML with shared VAS overlay (template-level wins on name collision).

- **heavy_industry** — 21 KPIs (revenue/profit/margin core + EVM SPI/CPI/percent_complete_weighted + procurement po_*/manpower/risk monitoring)
- **commerce_logistics** — 18 KPIs (gross/net revenue, AOV/basket, OTD, fleet, channel mix, driver OTD)
- **real_estate_services** — 15 KPIs (units_sold, sell_through, occupancy/RevPAR/ADR, IFRS 15 recognized revenue, agent productivity)
- **shared VAS overlay** — 5 KPIs (TT200 511/632/131, VAT payable, vas-vs-operational reconciliation)

Phase A lock + formulas: [template-enrichment/phase-a-kpi-lock.md](template-enrichment/phase-a-kpi-lock.md). Full Phase A+B superset: [template-enrichment/kpi-catalog.md](template-enrichment/kpi-catalog.md).

## Production DB

SQLite is demo-only. For production, set:

- `DB_PATH` to a persistent file path (not `:memory:`)
- `PRODUCTION_MODE=true` rejects in-memory DB at startup

See [DEPLOYMENT.md](DEPLOYMENT.md) for the full production gating list.

## Related

- [troubleshooting/database.md](troubleshooting/database.md) — fixing seed/schema drift
- [API.md](API.md) — how SQL flows back to the client
