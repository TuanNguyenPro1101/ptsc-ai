KPI_DEFINITIONS = {
  "revenue":           "SUM(f.revenue) FROM fact_project_finance f",
  "project_value":     "SUM(c.contract_value) FROM dim_contract c",
  "cost":              "SUM(f.cost) FROM fact_project_finance f",
  "profit":            "SUM(f.revenue - f.cost) FROM fact_project_finance f",
  "margin":            "ROUND(SUM(f.revenue - f.cost) / NULLIF(SUM(f.revenue), 0), 4)",
  "contract_progress": "ROUND(SUM(b.billed_value) / NULLIF(MAX(c.contract_value), 0), 4)",
  "project_progress":  "AVG(f.actual_progress)",
  "duration_vs_plan":  "estimated_duration_months_actual = elapsed_months / NULLIF(AVG(f.actual_progress), 0); estimated_duration_months_plan = elapsed_months / NULLIF(MAX(p.planned_progress), 0)",
  "delay_flag":        "AVG(f.actual_progress) < MAX(p.planned_progress)",
  "billing_gap":       "MAX(c.contract_value) - SUM(b.billed_value)"
}


def _humanize_field_name(field: str) -> str:
  raw = str(field or "").strip().lower()
  if not raw:
    return str(field or "")

  token_map = {
    "project": "dự án",
    "contract": "hợp đồng",
    "customer": "khách hàng",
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
  }

  if "_" not in raw:
    return token_map.get(raw, raw)

  tokens = [token for token in raw.split("_") if token]
  if not tokens:
    return raw

  if len(tokens) == 2 and tokens[1] == "name" and tokens[0] in {"project", "contract", "customer"}:
    return f"tên {token_map[tokens[0]]}"

  if len(tokens) >= 2 and tokens[-1] in {"avg", "average"}:
    base_tokens = tokens[:-1]
    if base_tokens == ["actual", "progress"]:
      return "tiến độ thực tế trung bình"
    translated = [token_map.get(token, token) for token in base_tokens]
    return f"{' '.join(translated)} trung bình".strip()

  if len(tokens) >= 2 and tokens[-1] == "count":
    base_tokens = tokens[:-1]
    translated = [token_map.get(token, token) for token in base_tokens]
    return f"số lượng {' '.join(translated)}".strip()

  if "progress" in tokens:
    if tokens == ["actual", "progress"]:
      return "tiến độ thực tế"
    if tokens == ["planned", "progress"]:
      return "tiến độ kế hoạch"

  if len(tokens) == 2 and tokens[1] == "value":
    noun = token_map.get(tokens[0], tokens[0])
    return f"giá trị {noun}"

  translated_tokens = [token_map.get(token, token) for token in tokens]
  return " ".join(translated_tokens).strip()

FIELD_METADATA = {
  "contract_name": {
    "label": "tên hợp đồng",
    "aliases": ["hợp đồng", "tên HĐ", "tên hợp đồng"],
  },
  "project_name": {
    "label": "tên dự án",
    "aliases": ["dự án", "tên dự án"],
  },
  "customer_name": {
    "label": "tên khách hàng",
    "aliases": ["khách hàng", "tên khách hàng"],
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
    "label": "tiến độ hợp đồng",
    "aliases": ["tiến độ hợp đồng", "tỷ lệ thanh toán"],
  },
  "billing_gap": {
    "label": "giá trị chưa thanh toán",
    "aliases": ["công nợ", "phần chưa thanh toán", "billing gap"],
  },
}


def field_label(field: str) -> str:
  known = FIELD_METADATA.get(field, {}).get("label")
  if known:
    return known
  return _humanize_field_name(field)


def field_labels(fields: list[str]) -> dict[str, str]:
  return {field: field_label(field) for field in fields}

ALLOWED_TABLES = [
  "dim_project", "fact_project_finance",
  "dim_contract", "fact_contract_billing", "dim_customer"
]

SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS dim_project (
  project_id     TEXT PRIMARY KEY,
  project_name   TEXT NOT NULL,
  business_unit  TEXT NOT NULL,           -- e.g. "Offshore", "Onshore", "Marine"
  start_date     DATE NOT NULL,
  end_date       DATE,
  planned_progress REAL NOT NULL          -- 0.0 to 1.0
);

CREATE TABLE IF NOT EXISTS fact_project_finance (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id     TEXT REFERENCES dim_project,
  date           DATE NOT NULL,           -- monthly grain
  revenue        REAL NOT NULL,
  cost           REAL NOT NULL,
  actual_progress REAL NOT NULL           -- 0.0 to 1.0
);

CREATE TABLE IF NOT EXISTS dim_contract (
  contract_id    TEXT PRIMARY KEY,
  contract_name  TEXT NOT NULL,
  project_id     TEXT REFERENCES dim_project,
  customer_id    TEXT REFERENCES dim_customer,
  contract_value REAL NOT NULL,
  signed_date    DATE NOT NULL,
  status         TEXT NOT NULL            -- "active", "completed", "pending"
);

CREATE TABLE IF NOT EXISTS fact_contract_billing (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  contract_id    TEXT REFERENCES dim_contract,
  billing_date   DATE NOT NULL,
  billed_value   REAL NOT NULL,
  invoice_number TEXT
);

CREATE TABLE IF NOT EXISTS dim_customer (
  customer_id    TEXT PRIMARY KEY,
  customer_name  TEXT NOT NULL,
  customer_type  TEXT NOT NULL            -- "internal", "external"
);
"""


FIELD_LABELS = {
  "project_id": "mã dự án",
  "project_name": "tên dự án",
  "business_unit": "đơn vị kinh doanh",
  "customer_id": "mã khách hàng",
  "customer_name": "khách hàng",
  "contract_id": "mã hợp đồng",
  "contract_name": "hợp đồng",
  "project_value": "giá trị dự án",
  "contract_value": "giá trị hợp đồng",
  "revenue": "doanh thu",
  "cost": "chi phí",
  "profit": "lợi nhuận",
  "margin": "biên lợi nhuận",
  "billing_gap": "công nợ",
  "contract_progress": "tiến độ billing",
  "project_progress": "tiến độ dự án",
  "actual_progress_avg": "tiến độ thực tế trung bình",
  "planned_progress": "tiến độ kế hoạch",
  "period": "kỳ",
}


def field_labels(columns: list[str]) -> dict[str, str]:
  labels: dict[str, str] = {}
  for col in columns:
    key = str(col).strip()
    if not key:
      continue
    if key in FIELD_LABELS:
      labels[key] = FIELD_LABELS[key]
      continue
    labels[key] = key.replace("_", " ")
  return labels
