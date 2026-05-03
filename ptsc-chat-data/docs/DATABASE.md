# Database

SQLite demo database at `ptsc-chat-data/ptsc_demo.db`. Schema and seed data are defined in code:

- Schema DDL + KPI definitions: [backend/semantic.py](../backend/semantic.py)
- Seed/mock data generator: [backend/mock_data.py](../backend/mock_data.py)
- Allowlist (only these tables are queryable): `ALLOWED_TABLES` in `semantic.py`

## Tables

Dimension tables:

- `dim_business_unit` — Offshore / Onshore / Marine units
- `dim_customer` — customers + risk fields (`customer_revenue_risk_score`, `revenue_loss_probability`)
- `dim_service_type`
- `dim_employee`
- `dim_vendor`
- `dim_asset`
- `dim_project` — projects + planned_progress + risk fields
- `dim_contract` — contracts + `currency_usd_exposure` (FX exposure)
- `dim_work_package`

Fact tables:

- `fact_project_finance` — monthly revenue / cost / actual_progress per project
- `fact_contract_billing` — billing installments
- `fact_work_progress` — earned value vs planned value
- `fact_purchase_order`
- `fact_manpower`
- `fact_asset_utilization`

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

`KPI_DEFINITIONS` in `semantic.py` documents the canonical formula for each metric (revenue, profit, margin, billing_gap, SPI, risk scores, FX exposure). The planner uses this when picking deterministic SQL templates.

## Production DB

SQLite is demo-only. For production, set:

- `DB_PATH` to a persistent file path (not `:memory:`)
- `PRODUCTION_MODE=true` rejects in-memory DB at startup

See [DEPLOYMENT.md](DEPLOYMENT.md) for the full production gating list.

## Related

- [troubleshooting/database.md](troubleshooting/database.md) — fixing seed/schema drift
- [API.md](API.md) — how SQL flows back to the client
