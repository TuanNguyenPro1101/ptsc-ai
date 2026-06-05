from __future__ import annotations

import importlib.util
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_TEMPLATES_DIR = _PROJECT_ROOT / "templates"
EXAMPLE_ROW_SENTINEL = "__VD__"

_TABLE_RE = re.compile(
    r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\((.*?)\);",
    flags=re.IGNORECASE | re.DOTALL,
)
_TYPE_PREFIXES = {
    "TEXT": "text",
    "VARCHAR": "text",
    "CHAR": "text",
    "DATE": "date",
    "TIMESTAMP": "date",
    "DATETIME": "date",
    "REAL": "number",
    "DOUBLE": "number",
    "FLOAT": "number",
    "NUMERIC": "number",
    "DECIMAL": "number",
    "INTEGER": "integer",
    "INT": "integer",
    "BIGINT": "integer",
    "SMALLINT": "integer",
    "BOOLEAN": "integer",
}
_DEFAULT_VI_LABELS = {
    "id": "mã",
    "code": "mã",
    "name": "tên",
    "date": "ngày",
    "time": "giờ",
    "status": "trạng thái",
    "type": "loại",
    "amount": "giá trị",
    "value": "giá trị",
    "price": "giá",
    "cost": "chi phí",
    "revenue": "doanh thu",
    "profit": "lợi nhuận",
    "qty": "số lượng",
    "bucket": "nhóm tuổi nợ",
    "customer": "khách hàng",
    "project": "dự án",
    "contract": "hợp đồng",
    "property": "bất động sản",
    "unit": "đơn vị",
    "warehouse": "kho",
    "route": "tuyến",
    "driver": "tài xế",
    "machine": "máy",
    "invoice": "hóa đơn",
    "booking": "booking",
    "agent": "môi giới",
    "channel": "kênh",
    "segment": "phân khúc",
    "region": "khu vực",
    "industry": "ngành",
    "currency": "tiền tệ",
    "shift": "ca làm",
}
_DEFAULT_TEXT_EXAMPLES = {
    "country": ("VN", "SG"),
    "region": ("Miền Nam", "Miền Bắc"),
    "channel": ("direct", "distributor"),
    "segment": ("B2B", "retail"),
    "status": ("active", "pending"),
    "bucket": ("0-30", "31-60"),
}
_CONTEXTUAL_COLUMN_EXAMPLES: dict[str, dict[str, dict[str, tuple[Any, Any]]]] = {
    "heavy_industry": {
        "dim_business_unit": {
            "manager_name": ("Nguyen Van Hung", "Tran Minh Hai"),
        },
        "dim_customer": {
            "revenue_concentration_risk": ("medium", "high"),
            "customer_financial_health": ("stable", "watchlist"),
            "revenue_loss_probability": (0.08, 0.22),
            "contract_payment_performance": (0.94, 0.71),
            "customer_revenue_risk_score": (28, 74),
        },
        "dim_project": {
            "project_manager_id": ("PM_NGUYEN_HUNG", "PM_TRAN_HAI"),
            "project_risk_score": (34, 79),
            "cost_overrun_flag": (0, 1),
        },
        "dim_contract": {
            "schedule_risk_level": ("amber", "red"),
            "financial_risk_level": ("green", "amber"),
            "performance_risk_level": ("green", "amber"),
            "service_type_id": ("SV_OFFSHORE_OM", "SV_EPC_FLOATING"),
            "contract_value": (12500000, 28400000),
            "currency_usd_exposure": (0.65, 0.2),
            "contract_risk_score": (42, 83),
        },
        "fact_contract_billing": {
            "invoice_number": ("INV-EPC-A-001", "INV-OM-B-002"),
            "exchange_rate_on_date": (25350, 25420),
        },
    },
    "commerce_logistics": {
        "dim_product": {
            "product_name": ("Găng tay chống cắt cấp 5", "TV LED 55 inch"),
            "brand": ("SafePro", "OrcaVision"),
            "unit_cost": (85000, 4200000),
            "unit_price": (150000, 6750000),
        },
        "dim_customer": {
            "customer_name": ("Chuỗi cửa hàng An Phát", "Siêu thị Đà Nẵng"),
        },
        "dim_warehouse": {
            "warehouse_name": ("Kho trung tâm Thủ Đức", "Kho cross-dock Đà Nẵng"),
            "location": ("KCN Cát Lái, TP.HCM", "QL1A, Hòa Cầm, Đà Nẵng"),
            "capacity_sqm": (12000, 4500),
        },
        "fact_inventory": {
            "qty_on_hand": (520, 88),
            "qty_reserved": (120, 24),
            "reorder_point": (150, 30),
        },
        "fact_shipment": {
            "delivery_cost": (180000, 950000),
            "route_code": ("RT_HCM_Q7", "RT_DN_HUE"),
            "driver_code": ("DRV_NGUYEN_HOA", "DRV_TRAN_LOC"),
        },
    },
    "real_estate_services": {
        "dim_property": {
            "property_name": ("Căn hộ Sông Xanh Quận 7", "Resort Biển Ngọc Phú Quốc"),
            "location": ("Nguyễn Lương Bằng, Quận 7", "Bãi Trường, Phú Quốc"),
            "city": ("TP.HCM", "Phú Quốc"),
            "area_sqm": (18500, 42000),
            "total_units": (320, 84),
        },
        "dim_unit": {
            "floor": (12, 1),
            "area_sqm": (68, 240),
            "list_price": (3200000000, 11800000000),
        },
        "dim_customer": {
            "customer_name": ("Nguyễn Hoàng An", "Công ty Tân Thành SG"),
        },
        "dim_agent": {
            "agent_name": ("Saigon Homes Premium", "Phu Quoc Resort Partners"),
            "team": ("Team South", "Hospitality Partners"),
        },
        "fact_sales": {
            "list_price": (3350000000, 12500000000),
        },
        "fact_occupancy": {
            "available_rooms": (120, 84),
            "occupied_rooms": (96, 71),
            "adr": (1850000, 2650000),
            "room_revenue": (177600000, 188150000),
        },
        "fact_revenue": {
            "amount": (450000000, 920000000),
            "cogs": (180000000, 340000000),
        },
    },
    "mechanical_manufacturing": {
        "dim_machine": {
            "machine_name": ("Máy tiện CNC Mazak QT-200", "Máy dập servo AIDA 110T"),
            "production_line": ("LINE-CNC-A", "LINE-PRESS-B"),
            "capacity_per_hour": (120, 260),
            "maintenance_cycle_days": (30, 21),
        },
        "dim_product": {
            "product_name": ("Trục inox 12mm", "Vỏ hộp số nhôm"),
            "unit_cost": (82000, 245000),
            "unit_price": (135000, 390000),
            "unit_of_measure": ("piece", "piece"),
            "standard_cycle_min": (4.5, 2.8),
        },
        "dim_bom": {
            "component_sku": ("__VD__SKU_PHOI_INOX", "__VD__SKU_THAN_HOP_SO"),
            "qty_per_unit": (1.2, 2.0),
            "unit_cost": (28000, 64000),
        },
        "dim_customer": {
            "customer_name": ("Honda Việt Nam", "An Phát Distribution"),
            "credit_limit": (5000000000, 2500000000),
        },
        "fact_production_run": {
            "planned_qty": (1200, 900),
            "actual_qty": (1140, 860),
            "defect_qty": (18, 12),
            "defect_reason": ("tooling", "dimension"),
            "downtime_minutes": (35, 48),
            "setup_minutes": (20, 30),
            "run_time_minutes": (480, 450),
        },
        "fact_downtime": {
            "duration_minutes": (42, 75),
            "reason_desc": ("Gãy dao cắt, cần chỉnh lại offset", "Bảo trì PM theo kế hoạch"),
        },
        "fact_inventory_on_hand": {
            "qty_on_hand": (680, 240),
            "qty_wip": (95, 60),
            "qty_reserved": (210, 120),
            "unit_cost": (82000, 245000),
        },
        "fact_sales_order": {
            "qty": (400, 250),
            "actual_ship_date": ("2026-05-06", "2026-05-10"),
            "unit_price": (135000, 390000),
            "discount_pct": (0.03, 0.08),
            "revenue": (52380000, 89700000),
            "cogs": (32800000, 61250000),
        },
        "fact_invoice": {
            "gross_amount": (52380000, 89700000),
            "vat_amount": (5238000, 8970000),
            "net_amount": (57618000, 98670000),
            "paid_amount": (30000000, 45000000),
        },
        "fact_ar_aging": {
            "days_outstanding": (22, 67),
            "outstanding_amount": (27618000, 53670000),
        },
    },
}


@dataclass(frozen=True)
class SchemaColumnSpec:
    name: str
    sql_type: str
    data_type: str
    nullable: bool
    has_default: bool
    is_primary_key: bool
    is_generated_key: bool
    references_table: str | None = None
    references_column: str | None = None
    enum_values: tuple[str, ...] = ()
    comment: str = ""


@dataclass(frozen=True)
class ImportForeignKeySpec:
    column_name: str
    target_table: str
    target_column: str


@dataclass(frozen=True)
class ImportColumnSpec:
    table_name: str
    column_name: str
    label_vi: str
    data_type: str
    required: bool
    format_hint: str = ""
    enum_values: tuple[str, ...] = ()
    enum_strict: bool = False
    example_1: Any = ""
    example_2: Any = ""
    comment: str = ""


@dataclass(frozen=True)
class ImportTableSpec:
    table_name: str
    grain: str = ""
    purpose: str = ""
    key_columns: tuple[str, ...] = ()
    columns: tuple[ImportColumnSpec, ...] = ()
    foreign_keys: tuple[ImportForeignKeySpec, ...] = ()
    tier: str = "optional"

    @property
    def example_key_column(self) -> str | None:
        return self.key_columns[0] if self.key_columns else None


def _load_jsonish_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return {}
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}


def load_import_meta(template: str) -> dict[str, Any]:
    return _load_jsonish_yaml(_TEMPLATES_DIR / template / "import_meta.yml")


def load_import_contract(template: str):
    contract_path = _TEMPLATES_DIR / template / "data_contract.py"
    if not contract_path.exists():
        raise FileNotFoundError(f"Missing data contract for template '{template}'")

    module_name = f"import_contract_{template}"
    spec = importlib.util.spec_from_file_location(module_name, contract_path)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules[module_name] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]

    for attr in (
        "HEAVY_INDUSTRY_IMPORT_CONTRACT",
        "COMMERCE_LOGISTICS_IMPORT_CONTRACT",
        "REAL_ESTATE_SERVICES_IMPORT_CONTRACT",
        "MECHANICAL_MANUFACTURING_IMPORT_CONTRACT",
        "IMPORT_CONTRACT",
        "FNA_EXCEL_IMPORT_CONTRACT",
    ):
        if hasattr(module, attr):
            return getattr(module, attr)
    raise AttributeError(f"Template '{template}' has no import contract constant")


def _parse_enum_values(comment: str) -> tuple[str, ...]:
    raw = str(comment or "").strip()
    if not raw:
        return ()
    normalized = raw.replace("'", "").replace('"', "")
    if " / " not in normalized and "0/1" not in normalized:
        return ()
    if "0/1" in normalized:
        return ("0", "1")
    parts = [part.strip(" ,.;") for part in normalized.split("/") if part.strip(" ,.;")]
    cleaned = tuple(part for part in parts if part and " " not in part[:1])
    return cleaned if len(cleaned) >= 2 else ()


def _infer_data_type(sql_type: str) -> str:
    upper = str(sql_type or "").strip().upper()
    for prefix, data_type in _TYPE_PREFIXES.items():
        if upper.startswith(prefix):
            return data_type
    return "text"


def parse_template_schema(template: str) -> dict[str, list[SchemaColumnSpec]]:
    schema_path = _TEMPLATES_DIR / template / "schema.sql"
    ddl = schema_path.read_text(encoding="utf-8")
    parsed: dict[str, list[SchemaColumnSpec]] = {}

    for table_name, body in _TABLE_RE.findall(ddl):
        columns: list[SchemaColumnSpec] = []
        for raw_line in body.splitlines():
            line = raw_line.strip().rstrip(",")
            if not line:
                continue
            definition, _, comment = line.partition("--")
            definition = definition.strip().rstrip(",")
            lowered = definition.lower()
            if lowered.startswith(("primary key", "foreign key", "constraint", "unique", "check")):
                continue
            match = re.match(r"([a-zA-Z_][a-zA-Z0-9_]*)\s+(.+)", definition)
            if not match:
                continue
            column_name = match.group(1).strip().lower()
            remainder = match.group(2).strip()
            sql_type = remainder.split()[0].strip()
            ref_match = re.search(
                r"REFERENCES\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:\(\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\))?",
                remainder,
                flags=re.IGNORECASE,
            )
            is_primary = "PRIMARY KEY" in remainder.upper()
            columns.append(
                SchemaColumnSpec(
                    name=column_name,
                    sql_type=sql_type,
                    data_type=_infer_data_type(sql_type),
                    nullable="NOT NULL" not in remainder.upper(),
                    has_default="DEFAULT" in remainder.upper(),
                    is_primary_key=is_primary,
                    is_generated_key=is_primary and "AUTOINCREMENT" in remainder.upper(),
                    references_table=str(ref_match.group(1)).lower() if ref_match else None,
                    references_column=str(ref_match.group(2)).lower() if ref_match and ref_match.group(2) else None,
                    enum_values=_parse_enum_values(comment),
                    comment=str(comment or "").strip(),
                )
            )
        parsed[table_name.lower()] = columns
    return parsed


def _humanize_label(name: str) -> str:
    parts = [part for part in str(name or "").strip().lower().split("_") if part]
    if not parts:
        return ""
    translated = [_DEFAULT_VI_LABELS.get(part, part) for part in parts]
    label = " ".join(translated).strip()
    return label[:1].upper() + label[1:] if label else ""


def _contextual_example_values(
    template_name: str,
    table_name: str,
    column_name: str,
) -> tuple[Any, Any] | None:
    return (
        _CONTEXTUAL_COLUMN_EXAMPLES.get(template_name, {})
        .get(table_name, {})
        .get(column_name)
    )


def _is_identity_example_column(column_name: str) -> bool:
    normalized = str(column_name or "").strip().lower()
    return (
        normalized.endswith("_id")
        or normalized.endswith("_code")
        or normalized in {"sku", "order_id", "invoice_id", "run_id", "sale_id", "shipment_id", "downtime_id"}
    )


def _example_values(
    *,
    template_name: str,
    table_name: str,
    column_name: str,
    data_type: str,
    enum_values: tuple[str, ...],
    pk_column: str | None,
    referenced_examples: tuple[Any, Any] | None = None,
) -> tuple[Any, Any]:
    if enum_values:
        first = enum_values[0]
        second = enum_values[1] if len(enum_values) > 1 else enum_values[0]
        return first, second
    contextual_examples = _contextual_example_values(template_name, table_name, column_name)
    if contextual_examples is not None:
        return contextual_examples
    if referenced_examples is not None:
        return referenced_examples
    if pk_column and column_name == pk_column:
        return f"{EXAMPLE_ROW_SENTINEL}001", f"{EXAMPLE_ROW_SENTINEL}002"
    if column_name.endswith("_id") or column_name.endswith("_code") or column_name == "sku":
        stem = re.sub(r"[^A-Z0-9]+", "", column_name.upper())[:6] or "CODE"
        return f"{stem}-001", f"{stem}-002"
    if data_type == "date":
        return "2026-01-31", "2026-02-28"
    if data_type == "integer":
        return 10, 20
    if data_type == "number":
        if "pct" in column_name or "progress" in column_name:
            return 0.35, 0.6
        return 1000, 2500
    if column_name in _DEFAULT_TEXT_EXAMPLES:
        return _DEFAULT_TEXT_EXAMPLES[column_name]
    label = _humanize_label(column_name) or "Giá trị"
    return (f"{label} mẫu 1", f"{label} mẫu 2")


def _format_hint(data_type: str, column_name: str, enum_values: tuple[str, ...]) -> str:
    if enum_values:
        return " / ".join(enum_values)
    if data_type == "date":
        return "YYYY-MM-DD"
    if data_type in {"number", "integer"}:
        return "Số thuần, dùng dấu chấm cho thập phân"
    if column_name.endswith("_currency"):
        return "Mã tiền tệ, ví dụ VND hoặc USD"
    return ""


def _schema_required(schema_column: SchemaColumnSpec | None, required_fields: set[str]) -> bool:
    if schema_column and not schema_column.nullable and not schema_column.has_default and not schema_column.is_generated_key:
        return True
    return schema_column.name in required_fields if schema_column else False


def _normalize_fk_map(value: Any) -> tuple[ImportForeignKeySpec, ...]:
    if not isinstance(value, dict):
        return ()
    items: list[ImportForeignKeySpec] = []
    for column_name, target in value.items():
        target_text = str(target or "").strip()
        if "." not in target_text:
            continue
        target_table, target_column = target_text.split(".", 1)
        items.append(
            ImportForeignKeySpec(
                column_name=str(column_name or "").strip().lower(),
                target_table=target_table.strip().lower(),
                target_column=target_column.strip().lower(),
            )
        )
    return tuple(items)


def build_import_table_specs(template: str) -> tuple[ImportTableSpec, ...]:
    contract = load_import_contract(template)
    meta = load_import_meta(template)
    schema = parse_template_schema(template)
    table_meta = meta.get("tables") or {}
    column_meta = meta.get("columns") or {}
    specs: list[ImportTableSpec] = []
    resolved_examples: dict[str, tuple[Any, Any]] = {}
    resolved_examples_by_column: dict[str, tuple[Any, Any]] = {}
    # FK validation/soft-drop only applies to references whose target is itself an
    # import sheet. References to non-imported dimensions (e.g. dim_employee,
    # dim_service_type in heavy_industry) must NOT be flagged as fk_missing — those
    # columns aren't even persisted at commit, so flagging them produces false
    # preview warnings and a preview/commit row-count mismatch.
    import_table_names = {
        str(getattr(item, "name", "") or getattr(item, "table_name", "")).strip().lower()
        for item in contract
    }
    import_table_names.discard("")

    for item in contract:
        table_name = str(getattr(item, "name", "") or getattr(item, "table_name", "")).strip().lower()
        if not table_name:
            continue
        meta_for_table = table_meta.get(table_name) if isinstance(table_meta, dict) else {}
        schema_columns = {column.name: column for column in schema.get(table_name, [])}
        contract_columns = list(getattr(item, "columns", []) or [])
        required_fields = {
            str(name).strip().lower()
            for name in getattr(item, "required_fields", ()) or ()
        }
        if contract_columns:
            column_order = [str(column.name).strip().lower() for column in contract_columns]
        else:
            column_order = [
                column.name
                for column in schema.get(table_name, [])
                if not column.is_generated_key
            ]
        meta_columns = meta_for_table.get("columns") if isinstance(meta_for_table, dict) else None
        if isinstance(meta_columns, list) and meta_columns:
            column_order = [str(value).strip().lower() for value in meta_columns if str(value).strip()]

        contract_map = {
            str(column.name).strip().lower(): column
            for column in contract_columns
        }
        pk_column = None
        key_columns: tuple[str, ...] = ()
        if isinstance(meta_for_table, dict) and meta_for_table.get("pk"):
            pk_meta = meta_for_table.get("pk")
            if isinstance(pk_meta, list):
                key_columns = tuple(str(value).strip().lower() for value in pk_meta if str(value).strip())
            else:
                key_columns = (str(pk_meta or "").strip().lower(),) if str(pk_meta or "").strip() else ()
        else:
            for schema_column in schema.get(table_name, []):
                if schema_column.is_primary_key and not schema_column.is_generated_key:
                    key_columns = (schema_column.name,)
                    break
        pk_column = key_columns[0] if key_columns else None
        foreign_keys = ()
        if isinstance(meta_for_table, dict) and meta_for_table.get("foreign_keys"):
            foreign_keys = tuple(
                fk
                for fk in _normalize_fk_map(meta_for_table.get("foreign_keys"))
                if fk.target_table in import_table_names
            )
        else:
            inferred_fk: list[ImportForeignKeySpec] = []
            for schema_column in schema.get(table_name, []):
                if (
                    schema_column.references_table
                    and schema_column.references_column
                    and schema_column.name in column_order
                    and schema_column.references_table in import_table_names
                ):
                    inferred_fk.append(
                        ImportForeignKeySpec(
                            column_name=schema_column.name,
                            target_table=schema_column.references_table,
                            target_column=schema_column.references_column,
                        )
                    )
            foreign_keys = tuple(inferred_fk)

        columns: list[ImportColumnSpec] = []
        for column_name in column_order:
            meta_key = f"{table_name}.{column_name}"
            per_column_meta = column_meta.get(meta_key) if isinstance(column_meta, dict) else {}
            schema_column = schema_columns.get(column_name)
            contract_column = contract_map.get(column_name)
            has_explicit_examples = (
                isinstance(per_column_meta, dict)
                and (
                    per_column_meta.get("example_1") not in {None, ""}
                    or per_column_meta.get("example_2") not in {None, ""}
                )
            )
            enum_values = ()
            if isinstance(per_column_meta, dict) and per_column_meta.get("enum_values"):
                enum_values = tuple(str(value) for value in per_column_meta.get("enum_values") or [] if str(value).strip())
            elif contract_column and getattr(contract_column, "description", ""):
                enum_values = _parse_enum_values(str(getattr(contract_column, "description", "")))
            elif schema_column:
                enum_values = schema_column.enum_values

            if contract_column and getattr(contract_column, "dtype", None):
                data_type = str(getattr(contract_column, "dtype") or "").strip().lower()
            elif schema_column:
                data_type = schema_column.data_type
            else:
                data_type = "text"

            required = False
            if contract_column and getattr(contract_column, "required", None) is not None:
                required = bool(getattr(contract_column, "required"))
            elif schema_column:
                required = _schema_required(schema_column, required_fields)
            if isinstance(per_column_meta, dict) and per_column_meta.get("required_override") is not None:
                required = bool(per_column_meta.get("required_override"))

            referenced_examples = None
            if (
                not has_explicit_examples
                and schema_column
                and schema_column.references_table
                and schema_column.references_column
            ):
                referenced_examples = resolved_examples.get(
                    f"{schema_column.references_table}.{schema_column.references_column}"
                )
            if (
                referenced_examples is None
                and not has_explicit_examples
                and _is_identity_example_column(column_name)
            ):
                referenced_examples = resolved_examples_by_column.get(column_name)

            example_1, example_2 = _example_values(
                template_name=template,
                table_name=table_name,
                column_name=column_name,
                data_type=data_type,
                enum_values=enum_values,
                pk_column=pk_column,
                referenced_examples=referenced_examples,
            )
            if isinstance(per_column_meta, dict):
                if per_column_meta.get("example_1") not in {None, ""}:
                    example_1 = per_column_meta.get("example_1")
                if per_column_meta.get("example_2") not in {None, ""}:
                    example_2 = per_column_meta.get("example_2")

            columns.append(
                ImportColumnSpec(
                    table_name=table_name,
                    column_name=column_name,
                    label_vi=str((per_column_meta or {}).get("label_vi") or _humanize_label(column_name)),
                    data_type=data_type,
                    required=required,
                    format_hint=str((per_column_meta or {}).get("format") or _format_hint(data_type, column_name, enum_values)),
                    enum_values=enum_values,
                    enum_strict=bool((per_column_meta or {}).get("enum_strict")),
                    example_1=example_1,
                    example_2=example_2,
                    comment=str((per_column_meta or {}).get("comment") or getattr(contract_column, "description", "") or (schema_column.comment if schema_column else "")),
                )
            )
            resolved_examples[f"{table_name}.{column_name}"] = (example_1, example_2)
            resolved_examples_by_column.setdefault(column_name, (example_1, example_2))

        tier = "optional"
        if isinstance(meta_for_table, dict):
            raw_tier = str(meta_for_table.get("tier") or "").strip().lower()
            if raw_tier in {"core", "optional"}:
                tier = raw_tier

        specs.append(
            ImportTableSpec(
                table_name=table_name,
                grain=str(getattr(item, "grain", "") or ""),
                purpose=str(getattr(item, "purpose", "") or getattr(item, "description", "") or ""),
                key_columns=key_columns,
                columns=tuple(columns),
                foreign_keys=foreign_keys,
                tier=tier,
            )
        )

    return tuple(specs)
