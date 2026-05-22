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


def _example_values(
    *,
    column_name: str,
    data_type: str,
    enum_values: tuple[str, ...],
    pk_column: str | None,
) -> tuple[Any, Any]:
    if enum_values:
        first = enum_values[0]
        second = enum_values[1] if len(enum_values) > 1 else enum_values[0]
        return first, second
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
    return ("Ví dụ A", "Ví dụ B")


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
            foreign_keys = _normalize_fk_map(meta_for_table.get("foreign_keys"))
        else:
            inferred_fk: list[ImportForeignKeySpec] = []
            for schema_column in schema.get(table_name, []):
                if (
                    schema_column.references_table
                    and schema_column.references_column
                    and schema_column.name in column_order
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

            example_1, example_2 = _example_values(
                column_name=column_name,
                data_type=data_type,
                enum_values=enum_values,
                pk_column=pk_column,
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

        specs.append(
            ImportTableSpec(
                table_name=table_name,
                grain=str(getattr(item, "grain", "") or ""),
                purpose=str(getattr(item, "purpose", "") or getattr(item, "description", "") or ""),
                key_columns=key_columns,
                columns=tuple(columns),
                foreign_keys=foreign_keys,
            )
        )

    return tuple(specs)
