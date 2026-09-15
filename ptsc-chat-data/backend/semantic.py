from pathlib import Path
import re

# KPI expressions used by the SQL engine. Loaded from templates/heavy_industry/metrics.yml
# if pyyaml is available; otherwise falls back to the hardcoded dict below so the
# demo continues to work without extra dependencies.
_KPI_HARDCODED: dict[str, str] = {
  "revenue": "SUM(f.revenue) FROM fact_project_finance f",
  "project_value": "SUM(c.contract_value) FROM dim_contract c",
  "cost": "SUM(f.cost) FROM fact_project_finance f",
  "profit": "SUM(f.revenue - f.cost) FROM fact_project_finance f",
  "margin": "ROUND(SUM(f.revenue - f.cost) / NULLIF(SUM(f.revenue), 0), 4)",
  "contract_progress": "ROUND(SUM(b.billed_value) / NULLIF(MAX(c.contract_value), 0), 4)",
  "project_progress": "AVG(f.actual_progress)",
  "duration_vs_plan": "estimated_duration_months_actual = elapsed_months / NULLIF(AVG(f.actual_progress), 0); estimated_duration_months_plan = elapsed_months / NULLIF(MAX(p.planned_progress), 0)",
  "delay_flag": "AVG(f.actual_progress) < MAX(p.planned_progress)",
  "billing_gap": "MAX(c.contract_value) - SUM(b.billed_value)",
  "earned_value": "SUM(wp.earned_value) FROM fact_work_progress wp",
  "spi": "ROUND(SUM(wp.earned_value) / NULLIF(SUM(wp.planned_value_to_date), 0), 4)",
  "procurement_value": "SUM(po.po_value) FROM fact_purchase_order po",
  "total_man_days": "SUM(mp.man_days) FROM fact_manpower mp",
  "asset_utilization_rate": "ROUND(SUM(au.utilization_hours) / NULLIF(SUM(au.utilization_hours + au.downtime_hours), 0), 4)",
  "asset_downtime_hours": "SUM(au.downtime_hours) FROM fact_asset_utilization au",
  "contract_risk_score": "AVG(c.contract_risk_score) FROM dim_contract c",
  "project_risk_score": "AVG(p.project_risk_score) FROM dim_project p",
  "customer_revenue_risk_score": "AVG(cu.customer_revenue_risk_score) FROM dim_customer cu",
  "currency_usd_exposure": "SUM(c.currency_usd_exposure) FROM dim_contract c",
  "fx_impact_5pct": "SUM(c.currency_usd_exposure) * 0.05 FROM dim_contract c",
}


def _load_kpi_definitions() -> dict[str, str]:
    try:
        from metric_registry import get_current_org_template, load_template_metrics
        from_yaml = load_template_metrics(get_current_org_template())
    except Exception:
        from_yaml = {}
    # Merge: YAML additions extend the hardcoded set; conflicts resolved by hardcoded
    # (preserves exact SQL expressions the SQL engine relies on for the demo).
    return {**from_yaml, **_KPI_HARDCODED}


KPI_DEFINITIONS = _load_kpi_definitions()

ALLOWED_TABLES = [
  "dim_business_unit",
  "dim_customer",
  "dim_service_type",
  "dim_employee",
  "dim_vendor",
  "dim_asset",
  "dim_project",
  "dim_contract",
  "dim_work_package",
  "fact_project_finance",
  "fact_contract_billing",
  "fact_work_progress",
  "fact_purchase_order",
  "fact_manpower",
  "fact_asset_utilization",
  "fact_ar_aging",
  # commerce_logistics tables
  "dim_product",
  "dim_warehouse",
  "dim_route",
  "dim_driver",
  "fact_inventory",
  "fact_sales",
  "fact_shipment",
  "fact_delivery",
  # real_estate_services tables
  "dim_property",
  "dim_unit",
  "dim_agent",
  "dim_service_line",
  "fact_booking",
  "fact_commission",
  "fact_occupancy",
  "fact_revenue",
  # mechanical_manufacturing tables
  "dim_machine",
  "dim_bom",
  "fact_production_run",
  "fact_downtime",
  "fact_inventory_on_hand",
  "fact_sales_order",
  "fact_invoice",
  # pmo_task_tracking tables
  "fact_dtl_obt_task",
  "fact_dtl_obt_task_deadline",
  # VAS overlay (Phase 2) — shared across all templates when ENABLE_VAS_OVERLAY=True
  "dim_account",
  "dim_date",
  "v_journal_entry_heavy_industry",
  "v_journal_entry_commerce_logistics",
  "v_journal_entry_real_estate_services",
  "v_journal_entry_mechanical_manufacturing",
  "v_journal_entry_active",
]

SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS dim_business_unit (
  business_unit_id   TEXT PRIMARY KEY,
  unit_code          TEXT NOT NULL UNIQUE,
  unit_name          TEXT NOT NULL,
  operation_zone     TEXT NOT NULL,
  manager_name       TEXT,
  established_date   DATE
);

CREATE TABLE IF NOT EXISTS dim_customer (
  customer_id        TEXT PRIMARY KEY,
  customer_name      TEXT NOT NULL,
  customer_type      TEXT NOT NULL,
  industry_segment   TEXT,
  country            TEXT,
  risk_tier          TEXT,
  revenue_concentration_risk TEXT,
  revenue_loss_probability REAL,
  customer_financial_health TEXT,
  contract_payment_performance REAL,
  customer_revenue_risk_score REAL
);

CREATE TABLE IF NOT EXISTS dim_service_type (
  service_type_id    TEXT PRIMARY KEY,
  service_code       TEXT NOT NULL UNIQUE,
  service_name       TEXT NOT NULL,
  category           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_employee (
  employee_id        TEXT PRIMARY KEY,
  full_name          TEXT NOT NULL,
  title              TEXT NOT NULL,
  department         TEXT NOT NULL,
  hire_date          DATE,
  skill_band         TEXT
);

CREATE TABLE IF NOT EXISTS dim_vendor (
  vendor_id          TEXT PRIMARY KEY,
  vendor_name        TEXT NOT NULL,
  vendor_type        TEXT NOT NULL,
  country            TEXT,
  rating             REAL
);

CREATE TABLE IF NOT EXISTS dim_asset (
  asset_id           TEXT PRIMARY KEY,
  asset_name         TEXT NOT NULL,
  asset_type         TEXT NOT NULL,
  business_unit_id   TEXT REFERENCES dim_business_unit,
  commissioning_date DATE,
  status             TEXT NOT NULL,
  owner_department   TEXT
);

CREATE TABLE IF NOT EXISTS dim_project (
  project_id         TEXT PRIMARY KEY,
  project_name       TEXT NOT NULL,
  business_unit_id   TEXT NOT NULL REFERENCES dim_business_unit,
  project_manager_id TEXT REFERENCES dim_employee,
  project_type       TEXT,
  start_date         DATE NOT NULL,
  end_date           DATE,
  planned_progress   REAL NOT NULL,
  project_risk_score REAL,
  risk_category      TEXT,
  schedule_delay_flag INTEGER,
  cost_overrun_flag  INTEGER
);

CREATE TABLE IF NOT EXISTS dim_contract (
  contract_id        TEXT PRIMARY KEY,
  contract_name      TEXT NOT NULL,
  project_id         TEXT REFERENCES dim_project,
  customer_id        TEXT REFERENCES dim_customer,
  service_type_id    TEXT REFERENCES dim_service_type,
  contract_type      TEXT,
  contract_value     REAL NOT NULL,
  signed_date        DATE NOT NULL,
  status             TEXT NOT NULL,
  contract_currency  TEXT,
  currency_usd_exposure REAL,
  contract_risk_score REAL,
  risk_category      TEXT,
  schedule_risk_level TEXT,
  financial_risk_level TEXT,
  performance_risk_level TEXT,
  billing_deviation_flag INTEGER
);

CREATE TABLE IF NOT EXISTS dim_work_package (
  work_package_id    TEXT PRIMARY KEY,
  work_package_name  TEXT NOT NULL,
  contract_id        TEXT REFERENCES dim_contract,
  project_id         TEXT REFERENCES dim_project,
  wp_owner_id        TEXT REFERENCES dim_employee,
  planned_start_date DATE,
  planned_end_date   DATE,
  weight             REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_project_finance (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id         TEXT REFERENCES dim_project,
  date               DATE NOT NULL,
  revenue            REAL NOT NULL,
  cost               REAL NOT NULL,
  actual_progress    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_contract_billing (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  contract_id        TEXT REFERENCES dim_contract,
  billing_date       DATE NOT NULL,
  billed_value       REAL NOT NULL,
  invoice_number     TEXT,
  billing_currency   TEXT,
  exchange_rate_on_date REAL
);

CREATE TABLE IF NOT EXISTS fact_work_progress (
  id                   INTEGER PRIMARY KEY AUTOINCREMENT,
  work_package_id      TEXT REFERENCES dim_work_package,
  period_month         DATE NOT NULL,
  percent_complete     REAL NOT NULL,
  earned_value         REAL NOT NULL,
  planned_value_to_date REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_purchase_order (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  po_number          TEXT NOT NULL UNIQUE,
  contract_id        TEXT REFERENCES dim_contract,
  vendor_id          TEXT REFERENCES dim_vendor,
  po_date            DATE NOT NULL,
  po_value           REAL NOT NULL,
  po_status          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_manpower (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id         TEXT REFERENCES dim_project,
  employee_id        TEXT REFERENCES dim_employee,
  period_month       DATE NOT NULL,
  man_days           REAL NOT NULL,
  role_on_project    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_asset_utilization (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  asset_id           TEXT REFERENCES dim_asset,
  project_id         TEXT REFERENCES dim_project,
  period_month       DATE NOT NULL,
  utilization_hours  REAL NOT NULL,
  downtime_hours     REAL NOT NULL,
  operating_cost     REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_ar_aging (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id        TEXT REFERENCES dim_customer,
  project_id         TEXT REFERENCES dim_project,
  as_of_date         DATE NOT NULL,
  bucket             TEXT NOT NULL,
  amount             REAL NOT NULL
);
"""

# Application-tier schema (not part of any tenant template).
# Tables here are app-level concerns (chat history, sessions) that exist in every
# tenant DB but are not domain analytics tables. They are intentionally NOT mirrored
# in templates/<slug>/schema.sql.
APP_SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS chat_sessions (
  org_id             TEXT NOT NULL,
  user_id            TEXT NOT NULL,
  id                 TEXT NOT NULL,
  title              TEXT NOT NULL,
  first_question     TEXT,
  messages           TEXT NOT NULL,
  created_at         TEXT NOT NULL,
  updated_at         TEXT NOT NULL,
  message_count      INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (org_id, user_id, id)
);
"""


def _parse_schema_columns(schema_ddl: str) -> dict[str, set[str]]:
  schema_columns: dict[str, set[str]] = {}
  table_pattern = re.compile(
    r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\((.*?)\);",
    flags=re.IGNORECASE | re.DOTALL,
  )
  for table_name, body in table_pattern.findall(schema_ddl):
    columns: set[str] = set()
    for raw_line in body.splitlines():
      line = raw_line.strip().rstrip(",")
      if not line:
        continue
      lowered = line.lower()
      if lowered.startswith(("primary key", "foreign key", "constraint", "unique", "check")):
        continue
      match = re.match(r"([a-zA-Z_][a-zA-Z0-9_]*)\s+", line)
      if match:
        columns.add(match.group(1))
    schema_columns[table_name.lower()] = columns
  return schema_columns


SCHEMA_COLUMNS = _parse_schema_columns(SCHEMA_DDL)
_TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"


def load_template_schema_ddl(template_name: str) -> str:
  path = _TEMPLATES_DIR / str(template_name or "").strip() / "schema.sql"
  try:
    content = path.read_text(encoding="utf-8").strip()
  except Exception:
    content = ""
  return content or SCHEMA_DDL


def load_current_schema_ddl() -> str:
  try:
    from metric_registry import get_current_org_template

    return load_template_schema_ddl(get_current_org_template())
  except Exception:
    return SCHEMA_DDL

TABLE_METADATA = {
  "dim_business_unit": {
    "table_type": "entity",
    "primary_key": "business_unit_id",
    "label": "đơn vị kinh doanh",
  },
  "dim_customer": {
    "table_type": "entity",
    "primary_key": "customer_id",
    "label": "khách hàng",
  },
  "dim_service_type": {
    "table_type": "entity",
    "primary_key": "service_type_id",
    "label": "loại dịch vụ",
  },
  "dim_employee": {
    "table_type": "entity",
    "primary_key": "employee_id",
    "label": "nhân sự",
  },
  "dim_vendor": {
    "table_type": "entity",
    "primary_key": "vendor_id",
    "label": "nhà thầu",
  },
  "dim_asset": {
    "table_type": "entity",
    "primary_key": "asset_id",
    "label": "tài sản",
  },
  "dim_project": {
    "table_type": "entity",
    "primary_key": "project_id",
    "label": "dự án",
  },
  "dim_contract": {
    "table_type": "entity",
    "primary_key": "contract_id",
    "label": "hợp đồng",
  },
  "dim_work_package": {
    "table_type": "entity",
    "primary_key": "work_package_id",
    "label": "gói công việc",
  },
  "fact_project_finance": {
    "table_type": "fact",
    "primary_key": "id",
    "label": "tài chính dự án theo tháng",
  },
  "fact_contract_billing": {
    "table_type": "fact",
    "primary_key": "id",
    "label": "thanh toán hợp đồng",
  },
  "fact_work_progress": {
    "table_type": "fact",
    "primary_key": "id",
    "label": "tiến độ gói công việc",
  },
  "fact_purchase_order": {
    "table_type": "fact",
    "primary_key": "id",
    "label": "đơn mua hàng",
  },
  "fact_manpower": {
    "table_type": "fact",
    "primary_key": "id",
    "label": "nhân lực dự án",
  },
  "fact_asset_utilization": {
    "table_type": "fact",
    "primary_key": "id",
    "label": "hiệu suất sử dụng tài sản",
  },
}

JOIN_PATHS = [
  {
    "left_table": "dim_project",
    "right_table": "dim_business_unit",
    "join_condition": "dim_project.business_unit_id = dim_business_unit.business_unit_id",
    "relationship": "many-to-one",
    "reverse_relationship": "one-to-many",
  },
  {
    "left_table": "dim_contract",
    "right_table": "dim_project",
    "join_condition": "dim_contract.project_id = dim_project.project_id",
    "relationship": "many-to-one",
    "reverse_relationship": "one-to-many",
  },
  {
    "left_table": "dim_contract",
    "right_table": "dim_customer",
    "join_condition": "dim_contract.customer_id = dim_customer.customer_id",
    "relationship": "many-to-one",
    "reverse_relationship": "one-to-many",
  },
  {
    "left_table": "dim_contract",
    "right_table": "dim_service_type",
    "join_condition": "dim_contract.service_type_id = dim_service_type.service_type_id",
    "relationship": "many-to-one",
    "reverse_relationship": "one-to-many",
  },
  {
    "left_table": "dim_work_package",
    "right_table": "dim_contract",
    "join_condition": "dim_work_package.contract_id = dim_contract.contract_id",
    "relationship": "many-to-one",
    "reverse_relationship": "one-to-many",
  },
  {
    "left_table": "fact_project_finance",
    "right_table": "dim_project",
    "join_condition": "fact_project_finance.project_id = dim_project.project_id",
    "relationship": "many-to-one",
    "reverse_relationship": "one-to-many",
  },
  {
    "left_table": "fact_contract_billing",
    "right_table": "dim_contract",
    "join_condition": "fact_contract_billing.contract_id = dim_contract.contract_id",
    "relationship": "many-to-one",
    "reverse_relationship": "one-to-many",
  },
  {
    "left_table": "fact_work_progress",
    "right_table": "dim_work_package",
    "join_condition": "fact_work_progress.work_package_id = dim_work_package.work_package_id",
    "relationship": "many-to-one",
    "reverse_relationship": "one-to-many",
  },
  {
    "left_table": "fact_purchase_order",
    "right_table": "dim_contract",
    "join_condition": "fact_purchase_order.contract_id = dim_contract.contract_id",
    "relationship": "many-to-one",
    "reverse_relationship": "one-to-many",
  },
  {
    "left_table": "fact_purchase_order",
    "right_table": "dim_vendor",
    "join_condition": "fact_purchase_order.vendor_id = dim_vendor.vendor_id",
    "relationship": "many-to-one",
    "reverse_relationship": "one-to-many",
  },
  {
    "left_table": "fact_manpower",
    "right_table": "dim_project",
    "join_condition": "fact_manpower.project_id = dim_project.project_id",
    "relationship": "many-to-one",
    "reverse_relationship": "one-to-many",
  },
  {
    "left_table": "fact_manpower",
    "right_table": "dim_employee",
    "join_condition": "fact_manpower.employee_id = dim_employee.employee_id",
    "relationship": "many-to-one",
    "reverse_relationship": "one-to-many",
  },
  {
    "left_table": "fact_asset_utilization",
    "right_table": "dim_asset",
    "join_condition": "fact_asset_utilization.asset_id = dim_asset.asset_id",
    "relationship": "many-to-one",
    "reverse_relationship": "one-to-many",
  },
  {
    "left_table": "fact_asset_utilization",
    "right_table": "dim_project",
    "join_condition": "fact_asset_utilization.project_id = dim_project.project_id",
    "relationship": "many-to-one",
    "reverse_relationship": "one-to-many",
  },
  {
    "left_table": "dim_project",
    "right_table": "dim_employee",
    "join_condition": "dim_project.project_manager_id = dim_employee.employee_id",
    "relationship": "many-to-one",
    "reverse_relationship": "one-to-many",
  },
]

MANY_TO_MANY_RELATIONSHIPS = [
  {
    "left_entity": "dim_project",
    "right_entity": "dim_employee",
    "bridge_table": "fact_manpower",
    "description": "Một dự án có nhiều nhân sự và một nhân sự có thể tham gia nhiều dự án",
  },
  {
    "left_entity": "dim_contract",
    "right_entity": "dim_vendor",
    "bridge_table": "fact_purchase_order",
    "description": "Một hợp đồng có nhiều nhà thầu và một nhà thầu có thể tham gia nhiều hợp đồng",
  },
  {
    "left_entity": "dim_project",
    "right_entity": "dim_asset",
    "bridge_table": "fact_asset_utilization",
    "description": "Một dự án dùng nhiều tài sản và một tài sản có thể phục vụ nhiều dự án theo thời gian",
  },
]

METRIC_SOURCES = {
  "revenue": {
    "source_table": "fact_project_finance",
    "formula": "SUM(revenue)",
    "join_path": ["fact_project_finance -> dim_project"],
  },
  "cost": {
    "source_table": "fact_project_finance",
    "formula": "SUM(cost)",
    "join_path": ["fact_project_finance -> dim_project"],
  },
  "profit": {
    "source_table": "fact_project_finance",
    "formula": "SUM(revenue - cost)",
    "join_path": ["fact_project_finance -> dim_project"],
  },
  "contract_progress": {
    "source_table": "fact_contract_billing",
    "formula": "SUM(billed_value) / MAX(dim_contract.contract_value)",
    "join_path": ["fact_contract_billing -> dim_contract"],
  },
  "billing_gap": {
    "source_table": "fact_contract_billing",
    "formula": "MAX(dim_contract.contract_value) - SUM(billed_value)",
    "join_path": ["fact_contract_billing -> dim_contract"],
  },
  "contract_risk_score": {
    "source_table": "dim_contract",
    "formula": "AVG(contract_risk_score)",
    "join_path": ["dim_contract"],
  },
  "project_risk_score": {
    "source_table": "dim_project",
    "formula": "AVG(project_risk_score)",
    "join_path": ["dim_project"],
  },
  "customer_revenue_risk_score": {
    "source_table": "dim_customer",
    "formula": "AVG(customer_revenue_risk_score)",
    "join_path": ["dim_customer"],
  },
  "currency_usd_exposure": {
    "source_table": "dim_contract",
    "formula": "SUM(currency_usd_exposure)",
    "join_path": ["dim_contract"],
  },
  "fx_impact_5pct": {
    "source_table": "dim_contract",
    "formula": "SUM(currency_usd_exposure) * 0.05",
    "join_path": ["dim_contract"],
  },
  "earned_value": {
    "source_table": "fact_work_progress",
    "formula": "SUM(earned_value)",
    "join_path": ["fact_work_progress -> dim_work_package -> dim_contract -> dim_project"],
  },
  "spi": {
    "source_table": "fact_work_progress",
    "formula": "SUM(earned_value) / SUM(planned_value_to_date)",
    "join_path": ["fact_work_progress -> dim_work_package"],
  },
  "procurement_value": {
    "source_table": "fact_purchase_order",
    "formula": "SUM(po_value)",
    "join_path": ["fact_purchase_order -> dim_contract", "fact_purchase_order -> dim_vendor"],
  },
  "total_man_days": {
    "source_table": "fact_manpower",
    "formula": "SUM(man_days)",
    "join_path": ["fact_manpower -> dim_project", "fact_manpower -> dim_employee"],
  },
  "asset_utilization_rate": {
    "source_table": "fact_asset_utilization",
    "formula": "SUM(utilization_hours) / SUM(utilization_hours + downtime_hours)",
    "join_path": ["fact_asset_utilization -> dim_asset", "fact_asset_utilization -> dim_project"],
  },
  "asset_downtime_hours": {
    "source_table": "fact_asset_utilization",
    "formula": "SUM(downtime_hours)",
    "join_path": ["fact_asset_utilization -> dim_asset"],
  },
}

FIELD_METADATA = {
  "project_name": {
    "label": "tên dự án",
    "aliases": ["dự án", "tên dự án"],
  },
  "contract_name": {
    "label": "tên hợp đồng",
    "aliases": ["hợp đồng", "tên hợp đồng"],
  },
  "customer_name": {
    "label": "tên khách hàng",
    "aliases": ["khách hàng", "tên khách hàng"],
  },
  "vendor_name": {
    "label": "tên nhà thầu",
    "aliases": ["nhà thầu", "vendor"],
  },
  "asset_name": {
    "label": "tên tài sản",
    "aliases": ["tài sản", "asset"],
  },
  "revenue": {
    "label": "doanh thu",
    "aliases": ["doanh thu", "doanh số"],
  },
  "cost": {
    "label": "chi phí",
    "aliases": ["chi phí", "giá vốn"],
  },
  "profit": {
    "label": "lợi nhuận",
    "aliases": ["lợi nhuận", "lãi"],
  },
  "margin": {
    "label": "biên lợi nhuận",
    "aliases": ["tỷ suất lợi nhuận", "biên lợi nhuận"],
  },
  "contract_progress": {
    "label": "tiến độ billing",
    "aliases": ["tiến độ hợp đồng", "tỷ lệ thanh toán"],
  },
  "billing_gap": {
    "label": "giá trị chưa thanh toán",
    "aliases": ["công nợ", "phần chưa thanh toán", "billing gap"],
  },
  "earned_value": {
    "label": "giá trị hoàn thành",
    "aliases": ["earned value", "EV"],
  },
  "spi": {
    "label": "chỉ số hiệu suất tiến độ",
    "aliases": ["SPI", "hiệu suất tiến độ"],
  },
  "total_man_days": {
    "label": "tổng công lao động",
    "aliases": ["man-days", "ngày công"],
  },
  "asset_utilization_rate": {
    "label": "tỷ lệ sử dụng tài sản",
    "aliases": ["hiệu suất tài sản", "utilization"],
  },
  "contract_risk_score": {
    "label": "điểm rủi ro hợp đồng",
    "aliases": ["rủi ro hợp đồng", "contract risk"],
  },
  "project_risk_score": {
    "label": "điểm rủi ro dự án",
    "aliases": ["rủi ro dự án", "project risk"],
  },
  "customer_revenue_risk_score": {
    "label": "điểm rủi ro mất doanh thu khách hàng",
    "aliases": ["rủi ro mất doanh thu", "revenue risk"],
  },
  "currency_usd_exposure": {
    "label": "giá trị phơi nhiễm USD",
    "aliases": ["phơi nhiễm usd", "usd exposure"],
  },
  "fx_impact_5pct": {
    "label": "tác động tỷ giá USD tăng 5%",
    "aliases": ["tác động tỷ giá", "fx impact"],
  },
}


FIELD_LABEL_OVERRIDES = {
  "business_unit_id": "mã đơn vị kinh doanh",
  "unit_name": "đơn vị kinh doanh",
  "service_type_id": "mã loại dịch vụ",
  "service_name": "loại dịch vụ",
  "employee_id": "mã nhân sự",
  "full_name": "nhân sự",
  "vendor_id": "mã nhà thầu",
  "asset_id": "mã tài sản",
  "project_id": "mã dự án",
  "business_unit": "đơn vị kinh doanh",
  "project_type": "loại dự án",
  "customer_id": "mã khách hàng",
  "contract_id": "mã hợp đồng",
  "service_type": "dịch vụ",
  "work_package_id": "mã gói công việc",
  "work_package_name": "gói công việc",
  "project_value": "giá trị dự án",
  "contract_value": "giá trị hợp đồng",
  "project_progress": "tiến độ dự án",
  "actual_progress_avg": "tiến độ thực tế trung bình",
  "planned_progress": "tiến độ kế hoạch",
  "period": "kỳ",
  "period_month": "tháng",
  "planned_value_to_date": "giá trị kế hoạch lũy kế",
  "percent_complete": "phần trăm hoàn thành",
  "po_value": "giá trị đơn mua",
  "man_days": "ngày công",
  "utilization_hours": "giờ sử dụng",
  "downtime_hours": "giờ dừng máy",
  "revenue_concentration_risk": "rủi ro tập trung doanh thu",
  "revenue_loss_probability": "xác suất mất doanh thu",
  "customer_financial_health": "sức khỏe tài chính khách hàng",
  "contract_payment_performance": "hiệu suất thanh toán hợp đồng",
  "contract_currency": "đồng tiền hợp đồng",
  "risk_category": "nhóm rủi ro",
  "schedule_delay_flag": "cờ chậm tiến độ",
  "cost_overrun_flag": "cờ vượt chi phí",
  "schedule_risk_level": "mức rủi ro tiến độ",
  "financial_risk_level": "mức rủi ro tài chính",
  "performance_risk_level": "mức rủi ro thực thi",
  "billing_deviation_flag": "cờ lệch billing",
  "billing_currency": "đồng tiền thanh toán",
  "exchange_rate_on_date": "tỷ giá tại ngày thanh toán",
  # mechanical_manufacturing fields
  "sales_revenue": "doanh thu bán hàng",
  "sales_by_customer": "doanh thu theo khách hàng",
  "sales_by_channel": "doanh thu theo kênh",
  "downtime_hours_by_reason": "giờ dừng máy theo nguyên nhân",
  "gross_margin_by_sku": "biên lợi nhuận theo SKU",
  "gross_margin_pct": "biên lợi nhuận (%)",
  "gross_profit": "lợi nhuận gộp",
  "machine_name": "máy",
  "machine_code": "mã máy",
  "machine_type": "loại máy",
  "production_line": "dây chuyền sản xuất",
  "product_name": "sản phẩm",
  "sku": "mã SKU",
  "category": "nhóm sản phẩm",
  # customer_name intentionally NOT overridden — FIELD_METADATA already labels it
  # "tên khách hàng"; an override here breaks the metadata-consistency guard.
  "customer_code": "mã khách hàng",
  "channel": "kênh bán hàng",
  "region": "khu vực",
  "actual_qty": "sản lượng thực",
  "planned_qty": "sản lượng kế hoạch",
  "defect_qty": "sản lượng lỗi",
  "defect_reason": "nhóm nguyên nhân lỗi",
  "defect_rate_pct": "tỷ lệ lỗi (%)",
  "yield_rate": "tỷ lệ đạt",
  "oee": "OEE (hiệu suất thiết bị)",
  "runtime_hours": "giờ chạy máy",
  "incident_count": "số sự cố",
  "reason_code": "nguyên nhân dừng máy",
  "order_count": "số đơn hàng",
  "total_qty": "tổng số lượng",
  "qty_on_hand": "tồn kho",
  "qty_wip": "hàng dở dang (WIP)",
  "qty_reserved": "tồn kho đặt trước",
  "inventory_on_hand_days": "số ngày tồn kho",
  "inventory_value": "giá trị tồn kho",
  "wip_value": "giá trị WIP",
  "outstanding_amount": "công nợ phải thu",
  "max_days_outstanding": "số ngày nợ tối đa",
  "bucket": "nhóm tuổi nợ",
  "ar_days_outstanding": "số ngày công nợ phải thu",
  "otd_pct": "tỷ lệ giao hàng đúng hạn (%)",
  "snapshot_date": "ngày chụp",
  "run_date": "ngày sản xuất",
  "order_date": "ngày đặt hàng",
  "inventory_days": "số ngày tồn kho",
  "actual_ship_date": "ngày giao thực tế",
  "shift": "ca làm việc",
  # F7 (dev brief 2026-07-11, J1): "production yield" showed untranslated as a
  # chat column header — these mechanical production-line/ranking columns had
  # no Vietnamese override and fell through to a raw token-by-token humanize.
  "production_yield": "sản lượng thực xuất",
  "yield_pct": "tỷ lệ đạt (%)",
  "output_actual": "sản lượng thực",
  "output_planned": "sản lượng kế hoạch",
  "attainment_pct": "tỷ lệ đạt kế hoạch (%)",
  "variance_qty": "chênh lệch sản lượng",
  # pmo_task_tracking — dimension columns projected by the LLM SQL path
  "lead_department": "ban chủ trì",
  "cooperating_department": "đơn vị phối hợp",
  "task_group_name": "nhóm công việc",
  "task_type_name": "loại nhiệm vụ",
  "subtask_name": "tên nhiệm vụ",
  "task_code": "mã nhiệm vụ",
  "subtask_code": "mã hạng mục",
  "is_overdue": "quá hạn",
  "due_date": "hạn hoàn thành",
  "task_force_status": "trạng thái (tổ công tác)",
  "task_status": "trạng thái nhiệm vụ",
  "subtask_name_display": "tên nhiệm vụ",
  # deterministic pmo builder output aliases
  "ma_danh_muc": "mã danh mục",
  "so_luong_count": "số lượng nhiệm vụ",
  "so_hang_muc_count": "số nhiệm vụ thành phần",
  "tong_so_nhiem_vu": "tổng số nhiệm vụ",
  "so_don_vi_count": "số ban chủ trì",
  "so_nhom_count": "số nhóm công việc",
  "so_loai_count": "số loại nhiệm vụ",
  "tinh_trang_han": "tình trạng hạn",
}

FIELD_LABELS = {
  **{key: value["label"] for key, value in FIELD_METADATA.items()},
  **FIELD_LABEL_OVERRIDES,
}

# Per-template display-label overrides. Consulted BEFORE the global maps so a
# heavy-industry alias the LLM SQL path sometimes reaches for (e.g. aliasing
# lead_department AS unit_name) still renders in the template's own vocabulary.
_TEMPLATE_FIELD_LABEL_OVERRIDES: dict[str, dict[str, str]] = {
  "pmo_task_tracking": {
    "unit_name": "ban chủ trì",
    "business_unit": "ban chủ trì",
    "business_unit_id": "ban chủ trì",
    "project_progress": "tiến triển",
    "task_result": "kết quả thực hiện",
    "next_plan": "kế hoạch tiếp theo",
    "overdue_reason": "lý do quá hạn",
    "execution_summary": "tóm lược thực hiện",
    "task_force_comments": "ý kiến Tổ công tác",
    "proposed_recommendation": "đề xuất, kiến nghị",
    "so_thoa_dieu_kien_count": "số nhiệm vụ thỏa điều kiện",
    "focus_task_ratio": "tỷ lệ nhiệm vụ trọng tâm",
    "routine_task_ratio": "tỷ lệ nhiệm vụ thường xuyên",
    "overdue_ratio": "tỷ lệ nhiệm vụ quá hạn",
    "explained_ratio": "tỷ lệ đã giải trình lý do",
    "unexplained_ratio": "tỷ lệ chưa giải trình lý do",
    "reported_task_ratio": "tỷ lệ đã báo cáo kết quả",
    "no_status_ratio": "tỷ lệ chưa cập nhật trạng thái",
    "done_ratio": "tỷ lệ hoàn thành",
    "unfinished_ratio": "tỷ lệ chưa hoàn thành",
    "stalled_ratio": "tỷ lệ chưa có tiến triển",
    "unit_type": "khối",
    "overdue_since": "quá hạn từ ngày",
    "days_overdue": "số ngày quá hạn",
    "origin_period": "có từ kỳ giao ban",
    "origin_age_months": "số tháng tồn đọng",
    "ngay_cap_nhat": "ngày cập nhật",
    "updated_at": "ngày cập nhật",
    "incurred_period": "phát sinh",
  },
}


def _template_field_label(key: str) -> str | None:
  try:
    from metric_registry import get_current_org_template
    return _TEMPLATE_FIELD_LABEL_OVERRIDES.get(get_current_org_template(), {}).get(key)
  except Exception:
    return None


# pmo_task_tracking deterministic-builder count columns are aliased
# "so_nhiem_vu_<qualifier1>_..._count" / "so_hang_muc_<qualifier1>_..._count"
# (built by planner_sql_nonheavy._pmo_count_alias)
# so the active filter (quá hạn / trọng tâm / chậm tiến độ / …) survives into the
# displayed label. Without this, every count_by_dim/scalar_count answer showed the
# generic "số lượng nhiệm vụ" label regardless of WHERE clause — a "quá hạn theo ban"
# breakdown read exactly like an unfiltered "tổng số nhiệm vụ theo ban" one (table
# header, chart title/description and narrative all silent on the filter actually
# applied), which a customer reasonably reads as the wrong number, not a mislabeled one.
_PMO_COUNT_QUALIFIER_LABELS: dict[str, str] = {
  "trong_tam": "trọng tâm",
  "thuong_xuyen": "thường xuyên",
  "dung_tien_do": "đúng tiến độ",
  "cham_tien_do": "chậm tiến độ",
  "hoan_thanh": "hoàn thành",
  "chua_hoan_thanh": "chưa hoàn thành",
  "chua_thuc_hien": "chưa thực hiện",
  "vuong_mac": "vướng mắc",
  "chua_cap_nhat": "chưa cập nhật trạng thái",
  "chua_tien_trien": "chưa có tiến triển",
  "qua_han": "quá hạn",
  "chua_giai_trinh": "chưa giải trình lý do",
  "da_bao_cao_ket_qua": "đã báo cáo kết quả",
  "chua_bao_cao_ket_qua": "chưa báo cáo kết quả",
  "da_giai_trinh": "đã giải trình lý do",
  "co_quan_tct": "của khối cơ quan TCT",
  "don_vi_thanh_vien": "của đơn vị thành viên",
}
# Must match the fixed order planner_sql_nonheavy._pmo_count_alias emits qualifiers
# in — the parse below walks tokens in this same order so a disjoint qualifier set
# (at most one type + one status + overdue) round-trips unambiguously.
_PMO_COUNT_QUALIFIER_ORDER = list(_PMO_COUNT_QUALIFIER_LABELS.keys())
_PMO_COUNT_ALIAS_PATTERN = re.compile(r"^(so_nhiem_vu|so_hang_muc)_(.+)_count$")
_PMO_COUNT_BASE_LABELS = {
  "so_nhiem_vu": "số nhiệm vụ",
  "so_hang_muc": "số nhiệm vụ thành phần",
}


def _pmo_dynamic_count_label(key: str) -> str | None:
  match = _PMO_COUNT_ALIAS_PATTERN.match(key)
  if not match:
    return None
  base_label = _PMO_COUNT_BASE_LABELS[match.group(1)]
  remaining = match.group(2)
  labels: list[str] = []
  for token in _PMO_COUNT_QUALIFIER_ORDER:
    if remaining == token:
      labels.append(_PMO_COUNT_QUALIFIER_LABELS[token])
      remaining = ""
      break
    prefix = f"{token}_"
    if remaining.startswith(prefix):
      labels.append(_PMO_COUNT_QUALIFIER_LABELS[token])
      remaining = remaining[len(prefix):]
  if remaining or not labels:
    return None  # unrecognized qualifier — don't guess, fall through to humanize
  return base_label + " " + " ".join(labels)


def _humanize_field_name(field: str) -> str:
  raw = str(field or "").strip().lower()
  if not raw:
    return str(field or "")

  token_map = {
    "project": "dự án",
    "contract": "hợp đồng",
    "customer": "khách hàng",
    "vendor": "nhà thầu",
    "employee": "nhân sự",
    "asset": "tài sản",
    "work": "công việc",
    "package": "gói",
    "value": "giá trị",
    "count": "số lượng",
    "actual": "thực tế",
    "planned": "kế hoạch",
    "progress": "tiến độ",
    "avg": "trung bình",
    "average": "trung bình",
    "sum": "tổng",
    "total": "tổng",
    "revenue": "doanh thu",
    "cost": "chi phí",
    "profit": "lợi nhuận",
    "margin": "biên lợi nhuận",
    "duration": "thời lượng",
    "delay": "trễ",
    "flag": "cờ",
    "gap": "chênh lệch",
    "billed": "đã thanh toán",
    "billing": "thanh toán",
    "name": "tên",
    "month": "tháng",
    "year": "năm",
    "period": "kỳ",
    "utilization": "sử dụng",
    "downtime": "dừng máy",
    "hours": "giờ",
    "man": "lao động",
    "days": "ngày",
    "risk": "rủi ro",
    "currency": "đồng tiền",
    "exposure": "phơi nhiễm",
    "exchange": "tỷ giá",
    "rate": "tỷ lệ",
    "deviation": "lệch",
    "financial": "tài chính",
    "performance": "thực thi",
    "category": "nhóm",
  }

  if "_" not in raw:
    return token_map.get(raw, raw)

  tokens = [token for token in raw.split("_") if token]
  if not tokens:
    return raw

  if len(tokens) == 2 and tokens[1] == "name" and tokens[0] in {"project", "contract", "customer", "vendor", "asset"}:
    return f"tên {token_map[tokens[0]]}"

  if len(tokens) >= 2 and tokens[-1] in {"avg", "average"}:
    base_tokens = tokens[:-1]
    translated = [token_map.get(token, token) for token in base_tokens]
    return f"{' '.join(translated)} trung bình".strip()

  if len(tokens) >= 2 and tokens[-1] == "count":
    base_tokens = tokens[:-1]
    translated = [token_map.get(token, token) for token in base_tokens]
    return f"số lượng {' '.join(translated)}".strip()

  translated_tokens = [token_map.get(token, token) for token in tokens]
  return " ".join(translated_tokens).strip()


def field_label(field: str) -> str:
  key = str(field or "").strip()
  if not key:
    return ""
  tmpl_override = _template_field_label(key)
  if tmpl_override:
    return tmpl_override
  pmo_dynamic = _pmo_dynamic_count_label(key)
  if pmo_dynamic:
    return pmo_dynamic
  if key in FIELD_LABELS:
    return FIELD_LABELS[key]
  known = FIELD_METADATA.get(key, {}).get("label")
  if known:
    return known
  try:
    from metric_registry import template_metric_labels
    tmpl_label = template_metric_labels().get(key)
    if tmpl_label:
      return tmpl_label
  except Exception:
    pass
  return _humanize_field_name(key)


def field_labels(columns: list[str]) -> dict[str, str]:
  labels: dict[str, str] = {}
  for col in columns:
    key = str(col).strip()
    if not key:
      continue
    labels[key] = field_label(key)
  return labels
