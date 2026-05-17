# F&A Pilot Data Contract

Ngay tao: 2026-05-07
Pham vi: Phase 2 limited pilot cho Finance & Accounting.

## Runtime Contract

- Data source runtime duoc chon bang `DATA_CONNECTOR=sqlite|duckdb`.
- Local/demo mac dinh `sqlite`.
- **Pilot gan nhat dung Excel import, khong connect truc tiep F&A mart.** Tech import workbook/CSV vao SQLite runtime DB bang `scripts/import_fna_excel.py`, sau do tro `DB_PATH` toi DB output.
- Tat ca truy van production phai read-only, co row limit, timeout, audit log, va RBAC filter khi `RBAC_ENABLED=true`.
- Metric formula that chi duoc enable sau khi F&A Business Owner ky dictionary KPI.
- Contract nay co scaffold testable trong `backend/fna_data_contract.py`; Tech co the validate schema export truoc khi source F&A that duoc chot.

## Excel Import Quick Start

Workbook `.xlsx` can table-name sheets exactly as listed below, or Tech can import a directory of CSV files named `<table>.csv`.
CSV templates live in `docs/templates/fna-excel-import/`.

```bash
cd ptsc-chat-data
.venv/bin/python scripts/import_fna_excel.py --source ./pilot-excel/fna-pilot.xlsx --db-path ./ptsc_pilot_fna.db
```

Then set:

```env
DB_PATH=./ptsc_pilot_fna.db
DATA_CONNECTOR=sqlite
```

`--append` appends rows; default behavior replaces pilot import tables and creates a timestamped backup when the DB already exists.

## Switch Excel Import To Mart

If the mart keeps the same logical table/column contract, switch is env-only plus validation:

```bash
cd ptsc-chat-data
.venv/bin/python scripts/validate_fna_source.py --connector sqlite --db-path ./ptsc_pilot_fna.db --contract excel
.venv/bin/python scripts/validate_fna_source.py --connector postgres --database-url postgresql://user:pass@host:5432/db --contract excel
```

Excel runtime:

```env
DATA_CONNECTOR=sqlite
DB_PATH=./ptsc_pilot_fna.db
```

Mart runtime:

```env
DATA_CONNECTOR=postgres
DATABASE_URL=postgresql://user:pass@host:5432/db
```

The Postgres connector adapts common SQLite date functions such as `strftime('%Y-%m', date)` to Postgres `to_char(date::date, 'YYYY-MM')`, so existing SQL templates can move first and be optimized later.

## Local Postgres Mock Seed

For Phase 2 readiness testing before a real Excel file or mart exists:

```bash
cd ptsc-chat-data
docker compose up -d redis postgres
.venv/bin/python scripts/seed_postgres_fna.py --database-url postgresql://orca:orca@localhost:5432/orca_ai
.venv/bin/python scripts/validate_fna_source.py --connector postgres --database-url postgresql://orca:orca@localhost:5432/orca_ai --contract mart
```

Then run the app against seeded Postgres:

```env
DATA_CONNECTOR=postgres
DATABASE_URL=postgresql://orca:orca@localhost:5432/orca_ai
```

## Minimum Excel Import Tables

| Table | Grain | Required fields | Purpose |
|---|---|---|---|
| `dim_business_unit` | business unit | `business_unit_id`, `unit_name` | BU analysis and RBAC |
| `dim_customer` | customer | `customer_id`, `customer_name` | Customer analysis |
| `dim_project` | project | `project_id`, `project_name`, `business_unit_id` | Project drill-down and RBAC |
| `dim_contract` | contract | `contract_id`, `contract_name`, `project_id`, `customer_id`, `contract_value` | Contract drill-down |
| `fact_project_finance` | project-period | `project_id`, `date`, `revenue`, `cost` | Revenue/cost/profit/margin |
| `fact_contract_billing` | contract-billing-period | `contract_id`, `billing_date`, `billed_value` | Billing progress/gap |
| `fact_ar_aging` | customer/project-period | `customer_id`, `project_id`, `as_of_date`, `bucket`, `amount` | AR aging |

Optional columns are accepted when present: `unit_code`, `operation_zone`, `customer_type`, `project_type`, `start_date`, `end_date`, `planned_progress`, `contract_currency`, `signed_date`, `status`, `invoice_number`, `billing_currency`, `exchange_rate_on_date`, `actual_progress`.

## KPI Placeholders

| KPI | Draft expression | Owner sign-off |
|---|---|---|
| Revenue | `SUM(revenue)` | F&A Business Owner |
| Cost | `SUM(cost)` | F&A Business Owner |
| Profit | `SUM(profit)` or `SUM(revenue) - SUM(cost)` | F&A Business Owner |
| Margin | `profit / revenue` | F&A Business Owner |
| Billing gap | `contract_value - billed_value` | F&A Business Owner |
| AR aging | `SUM(amount)` by aging bucket | F&A Business Owner |

## RBAC Policy Contract

`pilot_user_policy` stores row scopes:

- `user_id`: pilot user id from the configured auth-user header (default `X-PTSC-User`, set via `AUTH_USER_HEADER` in `backend/config.py`).
- `role`: one of `Finance Viewer`, `Finance Analyst`, `Admin`.
- `scope_type`: `business_unit`, `customer`, or `project`.
- `scope_value`: matching id value from the mart.

When `RBAC_ENABLED=true`, non-admin users with no matching policy get deny-all (`1 = 0`).

## Reconciliation Output

Weekly reconciliation should compare:

- ORCA answer SQL and row count from `audit_log`.
- KPI/date/source report chosen by F&A.
- Expected value, actual value, variance, accepted tolerance, and reviewer.
