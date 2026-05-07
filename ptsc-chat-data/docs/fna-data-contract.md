# F&A Pilot Data Contract

Ngay tao: 2026-05-07
Pham vi: Phase 2 limited pilot cho Finance & Accounting.

## Runtime Contract

- Data source runtime duoc chon bang `DATA_CONNECTOR=sqlite|duckdb`.
- Local/demo mac dinh `sqlite`; pilot dung `duckdb` doc file DB/Parquet export nightly.
- Tat ca truy van production phai read-only, co row limit, timeout, audit log, va RBAC filter khi `RBAC_ENABLED=true`.
- Metric formula that chi duoc enable sau khi F&A Business Owner ky dictionary KPI.

## Minimum Mart Tables

| Table | Grain | Required fields | Purpose |
|---|---|---|---|
| `fact_project_finance` | project-period | `project_id`, `date`, `revenue`, `cost`, `profit` | Revenue/cost/profit/margin |
| `fact_contract_billing` | contract-billing-period | `contract_id`, `billing_date`, `billed_value`, `contract_value` | Billing progress/gap |
| `fact_ar_aging` | customer/project-period | `customer_id`, `project_id`, `as_of_date`, `bucket`, `amount` | AR aging |
| `dim_project` | project | `project_id`, `project_name`, `business_unit_id` | Project drill-down and RBAC |
| `dim_contract` | contract | `contract_id`, `contract_name`, `project_id`, `customer_id` | Contract drill-down |
| `dim_customer` | customer | `customer_id`, `customer_name` | Customer analysis |
| `dim_business_unit` | business unit | `business_unit_id`, `unit_name` | BU analysis and RBAC |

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

- `user_id`: pilot user id from `X-PTSC-User`.
- `role`: one of `Finance Viewer`, `Finance Analyst`, `Admin`.
- `scope_type`: `business_unit`, `customer`, or `project`.
- `scope_value`: matching id value from the mart.

When `RBAC_ENABLED=true`, non-admin users with no matching policy get deny-all (`1 = 0`).

## Reconciliation Output

Weekly reconciliation should compare:

- PTSC AI answer SQL and row count from `audit_log`.
- KPI/date/source report chosen by F&A.
- Expected value, actual value, variance, accepted tolerance, and reviewer.
