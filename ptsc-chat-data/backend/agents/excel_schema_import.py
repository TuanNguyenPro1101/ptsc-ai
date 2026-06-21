"""Excel Schema Import Agent.

Maps messy customer spreadsheets into ORCA's canonical import schema, persists
the proposed mapping plan, and reuses the existing deterministic
preview/import pipeline against the materialized canonical CSVs.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from append_import import SourceFileProfile, build_append_preview, commit_append_import
from config import settings
from data_uploader import _resolve_mechanical_reason_code, import_excel, import_excel_to_postgres
from dims_upsert_import import build_dims_upsert_preview, commit_dims_upsert
from import_mapping_store import (
    create_mapping_plan,
    find_reusable_mapping_plan,
    get_mapping_plan,
    is_mapping_plan_expired,
    update_mapping_plan,
)
from import_preview import preview_import_source
from import_specs import ImportTableSpec, build_import_table_specs
from llm import generate_text_sync
from observability import utcnow
from prompts.import_mapping import (
    IMPORT_SCHEMA_MAPPING_PROMPT_VERSION,
    IMPORT_SCHEMA_MAPPING_SYSTEM_PROMPT,
    build_import_schema_mapping_prompt,
)
from replace_period_import import build_replace_period_preview, commit_replace_period_import

_HEADER_SCAN_ROWS = 10
_TABLE_SCORE_THRESHOLD = 0.42
_CONFIDENCE_AUTOSUGGEST_THRESHOLD = 0.85
_CONFIDENCE_REVIEW_THRESHOLD = 0.60
_TABLE_AMBIGUITY_GAP_THRESHOLD = 0.08
_DEFAULT_UI_SAMPLE_ROWS = 3

# Version stamp for deterministic (non-AI) mapping plans. Bump this whenever the
# deterministic matcher's behaviour changes (alias tables, anti-collision scoring,
# candidate generation) so that cached plans from an older matcher are invalidated
# instead of being replayed as forced edits. Mirrors IMPORT_SCHEMA_MAPPING_PROMPT_VERSION
# for the AI path. v3: R2 mechanical alias coverage + anti-collision scoring.
DETERMINISTIC_IMPORT_PROMPT_VERSION = "import-deterministic-v3"

_EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", flags=re.IGNORECASE)
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d[\d\s().-]{7,}\d)(?!\d)")
_LONG_DIGIT_RE = re.compile(r"\b\d{9,}\b")

_GENERAL_COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "machine_code": ("mc", "machine", "ma may", "may", "machine code", "machine id"),
    "defect_qty": ("ng", "defect", "so loi", "loi", "scrap", "reject"),
    "actual_qty": ("actual qty", "output", "sl thuc te", "thuc te", "actual output"),
    "planned_qty": ("plan qty", "target", "sl ke hoach", "ke hoach", "plan output"),
    "downtime_minutes": ("downtime", "stop min", "thoi gian dung", "stop minutes"),
    "duration_minutes": ("downtime", "stop min", "thoi gian dung", "duration"),
    "reason_desc": ("reason", "stop reason", "ly do dung", "ly do", "mo ta su co"),
    "reason_code": ("reason code", "ma nguyen nhan", "stop code"),
    "sku": ("sku", "ma hang", "ma san pham", "item code", "sp", "ma sp", "product code", "item sku"),
    "customer_code": ("customer", "ma khach hang", "customer code", "client", "ma kh", "khach hang", "kh"),
    "order_id": ("order", "so", "ma don hang", "sales order", "so don", "ma don", "so hd", "invoice no"),
    "invoice_id": ("invoice", "hoa don", "ma hoa don"),
    "run_date": ("run date", "ngay san xuat", "production date", "ngay"),
    "incident_date": ("incident date", "ngay su co", "downtime date", "ngay"),
    "snapshot_date": ("snapshot date", "ngay snapshot", "as of date", "ngay chup"),
    "order_date": ("order date", "ngay dat hang", "sales date", "ngay ban", "ngay", "date", "ngay giao dich"),
    # fact_sales — commerce / retail
    "revenue": ("revenue", "doanh thu", "thanh tien", "tong tien", "net amount", "so tien", "gia tri don hang"),
    "cogs": ("cogs", "gia von", "chi phi von", "cost of goods", "gia tri von", "gia nhap", "cost"),
    "unit_price": ("unit price", "don gia", "gia ban", "price", "don gia ban"),
    "discount_pct": ("discount", "chiet khau", "ck", "discount pct", "phan tram ck"),
    "qty": ("qty", "so luong", "sl", "quantity", "so sp", "don vi"),
    "channel": ("channel", "kenh", "kenh ban hang", "kenh phan phoi", "sales channel"),
    # dim_product — shared
    "product_name": ("product name", "ten san pham", "ten hang hoa", "item name", "ten sp", "ten hang", "san pham"),
    "category": ("category", "nhom", "phan loai", "loai hang", "danh muc"),
    "brand": ("brand", "thuong hieu", "nha san xuat", "hang sx"),
    "unit_cost": ("unit cost", "gia nhap", "chi phi don vi", "import price", "cost price", "gia von"),
    # dim_customer — shared
    "customer_name": ("customer name", "ten khach hang", "ten kh", "client name", "ten cong ty"),
    "segment": ("segment", "phan khuc", "phan khuc thi truong", "nhom kh"),
    "region": ("region", "vung", "khu vuc", "tinh thanh"),
}

_TEMPLATE_COLUMN_ALIASES: dict[str, dict[str, tuple[str, ...]]] = {
    "mechanical_manufacturing": {
        "machine_code": ("ma may", "ky hieu may", "mc", "may sx"),
        "production_line": ("chuyen", "line", "day chuyen", "production line"),
        "capacity_per_hour": ("cong suat gio", "cong suat/gio", "san luong gio", "capacity per hour"),
        "maintenance_cycle_days": ("chu ky bt", "chu ky bt ngay", "chu ky bao tri", "bao tri ngay", "maintenance cycle"),
        "run_date": ("ngay sx", "ngay san xuat", "ngay chay", "ngay"),
        "incident_date": ("ngay su co", "ngay dung may", "ngay dung", "ngay"),
        "shift": ("ca", "kip", "ca lam", "ca sx"),
        "run_id": ("ma lenh", "ma lenh sx", "lenh sx", "ma ca", "run id"),
        "planned_qty": ("kh", "ke hoach", "sl ke hoach", "san luong ke hoach", "target"),
        "actual_qty": ("sl", "sl thuc te", "thuc xuat", "san luong thuc te", "output"),
        "defect_qty": ("phe", "hang loi", "hang hong", "sl loi", "loi", "ng"),
        "defect_reason": ("nguyen nhan loi", "ly do loi", "nhom loi", "loi cong doan", "defect reason"),
        "downtime_minutes": ("tg dung", "tg dung may", "phut dung", "thoi gian dung", "stop min"),
        "duration_minutes": ("tg dung", "tg dung may", "phut dung", "thoi gian dung", "thoi gian phut", "stop min"),
        "reason_code": ("ma nguyen nhan", "nhom nguyen nhan", "code su co"),
        "product_name": ("ten sp", "ten san pham", "san pham", "ten hang"),
        "reason_desc": ("nguyen nhan", "ly do su co", "ly do dung", "nguyen nhan dung", "mo ta su co", "ghi chu su co", "ghi chu loi"),
        "sku": ("ma sp", "sp", "ma hang", "ma ban thanh pham", "sku"),
        "unit_cost": ("gia von", "gia thanh", "chi phi don vi"),
        "unit_of_measure": ("dvt", "don vi tinh", "don vi"),
        "customer_code": ("ma kh", "kh", "ma khach hang"),
        "customer_name": ("ten kh", "ten khach hang"),
        "unit_price": ("don gia", "gia ban"),
        "revenue": ("thanh tien", "tong tien", "doanh thu", "gia tri"),
        "cogs": ("gia von", "chi phi von"),
        "promised_date": ("ngay hen giao", "han giao", "ngay giao du kien", "promised date"),
        "actual_ship_date": ("ngay giao thuc te", "ngay giao thuc", "giao thuc te", "actual ship date"),
        "order_date": ("ngay dat", "ngay dat hang", "order date"),
        "setup_minutes": ("setup", "setup phut", "tg setup", "thoi gian setup"),
        "run_time_minutes": ("tg chay", "tg chay phut", "thoi gian chay", "run time", "runtime"),
    },
}

_TABLE_ALIASES: dict[str, tuple[str, ...]] = {
    "fact_production_run": ("production run", "production runs", "output", "san xuat", "ca san xuat"),
    "fact_downtime": ("downtime", "downtime export", "stop time", "su co", "dung may"),
    "fact_inventory_on_hand": ("inventory", "inventory on hand", "ton kho", "stock on hand"),
    "fact_sales": ("sales", "ban hang", "doanh so", "don hang ban", "sales data", "ket qua ban hang"),
    "fact_sales_order": ("sales order", "orders", "don hang", "ban hang"),
    "fact_invoice": ("invoice", "hoa don", "billing"),
    "fact_ar_aging": ("ar aging", "cong no", "aging", "accounts receivable"),
    "dim_machine": ("machine master", "machines", "danh muc may"),
    "dim_product": ("product master", "products", "sku master", "danh muc san pham"),
    "dim_customer": ("customer master", "customers", "khach hang"),
    "dim_bom": ("bom", "bill of materials", "dinh muc"),
}


@dataclass(frozen=True)
class SourceFile:
    file_name: str
    path: Path
    file_size_bytes: int
    sha256: str


def _serialize_cell(value: Any) -> Any:
    if isinstance(value, str):
        return value
    # Serialize date/datetime to YYYY-MM-DD so the canonical CSV inspector validates correctly
    try:
        from datetime import datetime as _dt, date as _date
        if isinstance(value, _dt):
            return value.date().isoformat()
        if isinstance(value, _date):
            return value.isoformat()
    except Exception:
        pass
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _redact_obvious_pii(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text:
        return value
    text = _EMAIL_RE.sub("[redacted_email]", text)
    text = _PHONE_RE.sub("[redacted_phone]", text)
    text = _LONG_DIGIT_RE.sub("[redacted_id]", text)
    return text


def _confidence_band(score: float) -> str:
    if score >= _CONFIDENCE_AUTOSUGGEST_THRESHOLD:
        return "high"
    if score >= _CONFIDENCE_REVIEW_THRESHOLD:
        return "medium"
    return "low"


def _column_status_from_confidence(score: float, *, confirmed: bool = False, resolved: bool = True) -> str:
    if confirmed:
        return "confirmed"
    if not resolved or score < _CONFIDENCE_REVIEW_THRESHOLD:
        return "unresolved"
    if score < _CONFIDENCE_AUTOSUGGEST_THRESHOLD:
        return "needs_confirmation"
    return "suggested"


def _is_numeric_string(text: str) -> bool:
    """Return True if text represents a parseable number (int or float, with optional commas)."""
    cleaned = text.strip().replace(",", "")
    if not cleaned:
        return False
    try:
        float(cleaned)
        return True
    except (ValueError, TypeError):
        return False


def _normalize(value: Any) -> str:
    text = str(value or "").strip().lower()
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    stripped = stripped.replace("đ", "d")
    stripped = re.sub(r"[^a-z0-9]+", " ", stripped)
    return re.sub(r"\s+", " ", stripped).strip()


def _token_set(value: Any) -> set[str]:
    normalized = _normalize(value)
    return {token for token in normalized.split(" ") if token}


def _string_similarity(left: Any, right: Any) -> float:
    a = _normalize(left)
    b = _normalize(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        return 0.92
    left_tokens = _token_set(a)
    right_tokens = _token_set(b)
    jaccard = len(left_tokens & right_tokens) / max(len(left_tokens | right_tokens), 1)
    seq = SequenceMatcher(None, a, b).ratio()
    return max(seq, jaccard)


def _infer_type(values: list[Any]) -> str:
    non_empty = [value for value in values if value not in {None, ""}]
    if not non_empty:
        return "text"
    date_like = 0
    int_like = 0
    num_like = 0
    for value in non_empty:
        if hasattr(value, "isoformat") and not isinstance(value, str):
            date_like += 1
            continue
        text = str(value).strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            date_like += 1
        elif re.fullmatch(r"-?\d+", text):
            int_like += 1
            num_like += 1
        elif re.fullmatch(r"-?\d+(?:\.\d+)?", text):
            num_like += 1
    total = len(non_empty)
    if date_like / total >= 0.6:
        return "date"
    if int_like == total:
        return "integer"
    if num_like / total >= 0.7:
        return "number"
    return "text"


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_sources(file_entries: list[dict[str, Any]]) -> list[SourceFile]:
    sources: list[SourceFile] = []
    for item in file_entries:
        path = Path(item["path"])
        sources.append(
            SourceFile(
                file_name=str(item["file_name"] or path.name),
                path=path,
                file_size_bytes=int(item.get("file_size_bytes") or path.stat().st_size),
                sha256=_file_sha256(path),
            )
        )
    return sources


def _quote_ident(name: str) -> str:
    return '"' + str(name or "").replace('"', '""') + '"'


def _composite_reference_key(row: dict[str, Any], columns: tuple[str, ...]) -> str:
    return "|".join(str(row.get(column) or "").strip() for column in columns)


def _workspace_reference_values(*, org_id: str, template: str) -> dict[str, set[str]]:
    """Read existing workspace business keys for merge-aware FK preview.

    Partial imports commonly upload facts after dimensions were already loaded.
    Preview should validate FK references against current workspace dimensions
    plus the newly uploaded sheets, while commit still decides which tables to
    replace.
    """
    specs = [spec for spec in build_import_table_specs(template) if spec.key_columns]
    if not specs:
        return {}

    connector = str(settings.DATA_CONNECTOR or "").strip().lower()
    out: dict[str, set[str]] = {}

    if connector == "postgres":
        database_url = str(settings.DATABASE_URL or "").strip()
        if not database_url:
            return out
        try:
            from postgres_pool import acquire

            with acquire(database_url, org_id=org_id, include_public=False) as conn:
                for spec in specs:
                    table_exists = conn.execute("SELECT to_regclass(%s)", (spec.table_name,)).fetchone()
                    if not table_exists or not next(iter(table_exists.values()), None):
                        continue
                    columns_sql = ", ".join(_quote_ident(column) for column in spec.key_columns)
                    rows = conn.execute(f"SELECT {columns_sql} FROM {_quote_ident(spec.table_name)}").fetchall()
                    values = {
                        _composite_reference_key(dict(row), spec.key_columns)
                        for row in rows
                    }
                    out[spec.table_name] = {value for value in values if value.strip()}
        except Exception:
            return out
        return out

    try:
        from org_store import get_org

        org = get_org(org_id, include_trial_count=False) or {}
    except TypeError:
        try:
            from org_store import get_org

            org = get_org(org_id) or {}
        except Exception:
            org = {}
    except Exception:
        org = {}
    db_path_raw = str((org or {}).get("active_sqlite_db_path") or "").strip()
    if not db_path_raw:
        return out
    db_path = Path(db_path_raw)
    if not db_path.exists():
        return out

    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            for spec in specs:
                exists = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                    (spec.table_name,),
                ).fetchone()
                if not exists:
                    continue
                columns_sql = ", ".join(_quote_ident(column) for column in spec.key_columns)
                rows = conn.execute(f"SELECT {columns_sql} FROM {_quote_ident(spec.table_name)}").fetchall()
                values = {
                    _composite_reference_key(dict(row), spec.key_columns)
                    for row in rows
                }
                out[spec.table_name] = {value for value in values if value.strip()}
        finally:
            conn.close()
    except Exception:
        return out
    return out


def _read_csv_profile(source: SourceFile) -> list[dict[str, Any]]:
    with source.path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))
    return [{"source_sheet": source.path.stem, "rows": rows}]


def _sheet_rows(source: SourceFile) -> list[dict[str, Any]]:
    suffix = source.path.suffix.lower()
    if suffix == ".csv":
        return _read_csv_profile(source)

    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - dependency baseline
        raise RuntimeError("Excel import requires openpyxl") from exc

    workbook = load_workbook(source.path, read_only=True, data_only=True)
    sheets: list[dict[str, Any]] = []
    try:
        for sheet_name in workbook.sheetnames:
            rows = [list(row) for row in workbook[sheet_name].iter_rows(values_only=True)]
            sheets.append({"source_sheet": sheet_name, "rows": rows})
    finally:
        workbook.close()
    return sheets


def _detect_header_row(rows: list[list[Any]], *, template: str, template_specs: tuple[ImportTableSpec, ...]) -> int:
    known_aliases: set[str] = set()
    for spec in template_specs:
        known_aliases.update(_table_aliases(spec))
        for column in spec.columns:
            known_aliases.update(_column_aliases(spec.table_name, column.column_name, column.label_vi, template=template))

    best_index = 1
    best_score = -1.0
    for index, row in enumerate(rows[:_HEADER_SCAN_ROWS], start=1):
        normalized_cells = [_normalize(cell) for cell in row if _normalize(cell)]
        if not normalized_cells:
            continue
        unique_cells = set(normalized_cells)
        alias_hits = sum(1 for cell in unique_cells if cell in known_aliases)
        fuzzy_hits = sum(
            1
            for cell in unique_cells
            if any(_string_similarity(cell, alias) >= 0.9 for alias in known_aliases)
        )
        numeric_penalty = sum(1 for cell in normalized_cells if re.fullmatch(r"-?\d+(?:\.\d+)?", cell))
        score = alias_hits * 3 + fuzzy_hits * 1.5 + len(unique_cells) * 0.2 - numeric_penalty
        if score > best_score:
            best_score = score
            best_index = index
    return best_index


def _profile_sheet(
    *,
    rows: list[list[Any]],
    source_sheet: str,
    template: str,
    template_specs: tuple[ImportTableSpec, ...],
) -> dict[str, Any]:
    header_row_index = _detect_header_row(rows, template=template, template_specs=template_specs)
    header_row = rows[header_row_index - 1] if len(rows) >= header_row_index else []
    headers = [_normalize(cell) for cell in header_row]
    normalized_headers = [header for header in headers if header]

    sample_rows: list[dict[str, Any]] = []
    ai_sample_rows: list[dict[str, Any]] = []
    primitive_types: dict[str, str] = {header: "text" for header in normalized_headers}
    values_by_header: dict[str, list[Any]] = {header: [] for header in normalized_headers}
    data_row_count = 0
    max_ai_sample_rows = max(int(settings.AI_EXCEL_IMPORT_MAX_ROWS_PER_SHEET_SAMPLE or 50), 1)
    for values in rows[header_row_index:]:
        mapped = {
            normalized_headers[idx]: values[idx]
            for idx in range(min(len(normalized_headers), len(values)))
            if normalized_headers[idx]
        }
        if not any(value not in {None, ""} for value in mapped.values()):
            continue
        data_row_count += 1
        for key, value in mapped.items():
            values_by_header.setdefault(key, []).append(value)
        serialized_row = {
            key: _serialize_cell(value)
            for key, value in mapped.items()
        }
        if len(sample_rows) < _DEFAULT_UI_SAMPLE_ROWS:
            sample_rows.append(serialized_row)
        if len(ai_sample_rows) < max_ai_sample_rows:
            ai_sample_rows.append(serialized_row)
    for header, values in values_by_header.items():
        primitive_types[header] = _infer_type(values[:20])

    return {
        "template_slug": template,
        "source_sheet": source_sheet,
        "header_row_index": header_row_index,
        "row_count": data_row_count,
        "headers": normalized_headers,
        "sample_rows": sample_rows,
        "ai_sample_rows": ai_sample_rows,
        "primitive_types": primitive_types,
    }


def _profile_sources(sources: list[SourceFile], template: str) -> list[dict[str, Any]]:
    specs = build_import_table_specs(template)
    profiles: list[dict[str, Any]] = []
    for source in sources:
        sheets = []
        for raw_sheet in _sheet_rows(source):
            prof = _profile_sheet(
                rows=raw_sheet["rows"],
                source_sheet=str(raw_sheet["source_sheet"]),
                template=template,
                template_specs=specs,
            )
            if prof["headers"] or prof["row_count"] > 0:
                sheets.append(prof)
        profiles.append(
            {
                "file_name": source.file_name,
                "file_sha256": source.sha256,
                "file_size_bytes": source.file_size_bytes,
                "sheets": sheets,
            }
        )
    return profiles


def _source_signature(profiles: list[dict[str, Any]]) -> str:
    signature_payload = []
    for file_profile in profiles:
        signature_payload.append(
            {
                "sheet_count": len(file_profile.get("sheets") or []),
                "sheets": [
                    {
                        "source_sheet": str(sheet.get("source_sheet") or ""),
                        "header_row_index": int(sheet.get("header_row_index") or 1),
                        "headers": list(sheet.get("headers") or []),
                        "primitive_types": dict(sheet.get("primitive_types") or {}),
                    }
                    for sheet in (file_profile.get("sheets") or [])
                ],
            }
        )
    raw = json.dumps(signature_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _column_aliases(table_name: str, column_name: str, label_vi: str, *, template: str = "") -> set[str]:
    aliases = {
        _normalize(column_name),
        _normalize(column_name.replace("_", " ")),
        _normalize(label_vi),
    }
    aliases.update(_normalize(value) for value in _GENERAL_COLUMN_ALIASES.get(column_name, ()))
    aliases.update(
        _normalize(value)
        for value in (_TEMPLATE_COLUMN_ALIASES.get(template, {}) or {}).get(column_name, ())
    )
    if table_name == "fact_sales_order" and column_name == "status":
        aliases.update({_normalize("order status"), _normalize("trang thai don hang")})
    return {alias for alias in aliases if alias}


def _column_alias_priority(
    header: str,
    *,
    column_name: str,
    label_vi: str,
    template: str,
) -> tuple[int, int]:
    normalized_header = _normalize(header)
    if not normalized_header:
        return (0, 0)

    template_aliases = {
        _normalize(value)
        for value in (_TEMPLATE_COLUMN_ALIASES.get(template, {}) or {}).get(column_name, ())
        if _normalize(value)
    }
    if normalized_header in template_aliases:
        return (2, 1)

    exact_aliases = {
        _normalize(column_name),
        _normalize(column_name.replace("_", " ")),
        _normalize(label_vi),
    }
    exact_aliases.update(_normalize(value) for value in _GENERAL_COLUMN_ALIASES.get(column_name, ()))
    if normalized_header in {alias for alias in exact_aliases if alias}:
        return (1, 1)

    return (0, 0)


def _header_contains_phrase(header: str, *phrases: str) -> bool:
    normalized_header = _normalize(header)
    if not normalized_header:
        return False
    for phrase in phrases:
        normalized_phrase = _normalize(phrase)
        if normalized_phrase and normalized_phrase in normalized_header:
            return True
    return False


def _is_identity_column(column_name: str) -> bool:
    normalized = str(column_name or "").strip().lower()
    return (
        normalized == "sku"
        or normalized.endswith("_id")
        or normalized.endswith("_code")
    )


def _is_name_column(column_name: str) -> bool:
    normalized = str(column_name or "").strip().lower()
    return normalized.endswith("_name") or normalized in {"product_name", "customer_name", "machine_name"}


def _semantic_score_adjustment(
    header: str,
    *,
    table_name: str,
    column_name: str,
) -> float:
    normalized_header = _normalize(header)
    tokens = _token_set(header)
    if not normalized_header:
        return 0.0

    adjustment = 0.0

    header_is_name = bool({"ten", "name"} & tokens)
    header_is_identity = bool({"ma", "code", "id"} & tokens) or normalized_header == "sku" or "sku" in tokens
    header_is_dateish = bool({"ngay", "date"} & tokens)

    if header_is_name:
        if _is_identity_column(column_name):
            adjustment -= 0.55
        if _is_name_column(column_name):
            adjustment += 0.22

    if header_is_identity:
        if _is_name_column(column_name):
            adjustment -= 0.3
        if _is_identity_column(column_name):
            adjustment += 0.18

    if "lenh" in tokens:
        if column_name == "run_id":
            adjustment += 0.46
        elif column_name.endswith("_id"):
            adjustment += 0.18

    if ("order" in tokens or "don" in tokens) and header_is_identity:
        if column_name == "order_id":
            adjustment += 0.42
        if column_name == "order_date":
            adjustment -= 0.35

    if "invoice" in tokens and header_is_identity:
        if column_name == "invoice_id":
            adjustment += 0.38
        if column_name == "invoice_date":
            adjustment -= 0.28

    if header_is_dateish and not header_is_identity:
        if column_name.endswith("_date"):
            adjustment += 0.12
        if _is_identity_column(column_name):
            adjustment -= 0.1

    if "chuyen" in tokens or "line" in tokens:
        if column_name == "production_line":
            adjustment += 0.5
        elif _is_identity_column(column_name):
            adjustment -= 0.15

    if _header_contains_phrase(header, "cong suat", "capacity per hour"):
        if column_name == "capacity_per_hour":
            adjustment += 0.48
        elif column_name == "production_line":
            adjustment -= 0.12

    if _header_contains_phrase(header, "chu ky", "bao tri", "maintenance cycle"):
        if column_name == "maintenance_cycle_days":
            adjustment += 0.48

    if normalized_header == "dvt" or _header_contains_phrase(header, "don vi tinh"):
        if column_name == "unit_of_measure":
            adjustment += 0.55
        elif column_name in {"unit_price", "unit_cost"}:
            adjustment -= 0.18

    if _header_contains_phrase(header, "gia von", "cost price", "unit cost"):
        if column_name in {"unit_cost", "cogs"}:
            adjustment += 0.34
        if column_name == "unit_price":
            adjustment -= 0.24

    if _header_contains_phrase(header, "don gia", "unit price"):
        if column_name == "unit_price":
            adjustment += 0.3
        if column_name in {"unit_cost", "cogs"}:
            adjustment -= 0.12

    if "giao" in tokens or "ship" in tokens:
        if column_name == "actual_ship_date":
            adjustment += 0.28
        if column_name == "promised_date":
            adjustment += 0.16
        if column_name == "order_date":
            adjustment -= 0.28

    if "hen" in tokens or "promised" in tokens:
        if column_name == "promised_date":
            adjustment += 0.24
        if column_name == "actual_ship_date":
            adjustment -= 0.08

    if "thuc" in tokens or "actual" in tokens:
        if column_name == "actual_ship_date":
            adjustment += 0.24
        if column_name == "promised_date":
            adjustment -= 0.16

    if "dat" in tokens or "order" in tokens:
        if column_name == "order_date":
            adjustment += 0.26
        if column_name in {"actual_ship_date", "promised_date"}:
            adjustment -= 0.14

    if "setup" in tokens:
        if column_name == "setup_minutes":
            adjustment += 0.45

    if "chay" in tokens or _header_contains_phrase(header, "run time", "runtime"):
        if column_name == "run_time_minutes":
            adjustment += 0.4
        if column_name == "run_date":
            adjustment -= 0.1

    if "dung" in tokens or "downtime" in tokens or "stop" in tokens:
        if column_name in {"downtime_minutes", "duration_minutes"}:
            adjustment += 0.3
        if column_name.endswith("_qty"):
            adjustment -= 0.24

    if "phut" in tokens or "minute" in tokens or "minutes" in tokens:
        if column_name in {"downtime_minutes", "duration_minutes", "setup_minutes", "run_time_minutes"}:
            adjustment += 0.12
        if column_name.endswith("_qty"):
            adjustment -= 0.12

    if table_name == "fact_production_run" and column_name == "run_id" and _header_contains_phrase(header, "ma lenh", "run id"):
        adjustment += 0.2

    return adjustment


def _table_aliases(spec: ImportTableSpec) -> set[str]:
    aliases = {
        _normalize(spec.table_name),
        _normalize(spec.table_name.replace("_", " ")),
        _normalize(spec.purpose),
        _normalize(spec.grain),
    }
    aliases.update(_normalize(value) for value in _TABLE_ALIASES.get(spec.table_name, ()))
    return {alias for alias in aliases if alias}


def _best_column_candidates(header: str, primitive_type: str, spec: ImportTableSpec, *, template: str) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for column in spec.columns:
        alias_score = max(
            (_string_similarity(header, alias) for alias in _column_aliases(spec.table_name, column.column_name, column.label_vi, template=template)),
            default=0.0,
        )
        alias_origin_rank, exact_alias_rank = _column_alias_priority(
            header,
            column_name=column.column_name,
            label_vi=column.label_vi,
            template=template,
        )
        type_boost = 0.0
        if primitive_type == column.data_type:
            type_boost = 0.12
        elif primitive_type in {"integer", "number"} and column.data_type in {"integer", "number"}:
            type_boost = 0.08
        semantic_adjustment = _semantic_score_adjustment(
            header,
            table_name=spec.table_name,
            column_name=column.column_name,
        )
        score = alias_score if alias_score >= 0.99 else alias_score + type_boost
        score = min(max(score + semantic_adjustment, 0.0), 1.0)
        candidates.append(
            {
                "target_column": column.column_name,
                "label_vi": column.label_vi,
                "confidence": round(score, 4),
                "required": bool(column.required),
                "data_type": column.data_type,
                "comment": str(column.comment or ""),
                "_semantic_rank": round(semantic_adjustment, 4),
                "_alias_origin_rank": alias_origin_rank,
                "_exact_alias_rank": exact_alias_rank,
            }
        )
    ordered = sorted(
        candidates,
        key=lambda item: (
            item["confidence"],
            item["_semantic_rank"],
            item["_alias_origin_rank"],
            item["_exact_alias_rank"],
        ),
        reverse=True,
    )
    for item in ordered:
        item.pop("_semantic_rank", None)
        item.pop("_alias_origin_rank", None)
        item.pop("_exact_alias_rank", None)
    return ordered


def _score_table(sheet_profile: dict[str, Any], spec: ImportTableSpec) -> dict[str, Any]:
    headers = list(sheet_profile.get("headers") or [])
    sheet_name = str(sheet_profile.get("source_sheet") or "")
    if not headers:
        return {"table_name": spec.table_name, "confidence": 0.0}

    if _normalize(sheet_name) == _normalize(spec.table_name):
        return {"table_name": spec.table_name, "confidence": 1.0}

    sheet_score = max((_string_similarity(sheet_name, alias) for alias in _table_aliases(spec)), default=0.0)
    header_scores = []
    for header in headers:
        primitive_type = str((sheet_profile.get("primitive_types") or {}).get(header) or "text")
        candidates = _best_column_candidates(header, primitive_type, spec, template=str(sheet_profile.get("template_slug") or ""))
        header_scores.append(candidates[0]["confidence"] if candidates else 0.0)
    matched = [score for score in header_scores if score >= 0.45]
    avg_match = sum(matched) / len(matched) if matched else 0.0
    coverage = len(matched) / max(min(len(headers), len(spec.columns)), 1)
    confidence = min(sheet_score * 0.35 + avg_match * 0.45 + coverage * 0.2, 1.0)
    return {"table_name": spec.table_name, "confidence": round(confidence, 4)}


def _template_schema_prompt_payload(specs_by_table: dict[str, ImportTableSpec]) -> list[dict[str, Any]]:
    payload: list[dict[str, Any]] = []
    for spec in specs_by_table.values():
        payload.append(
            {
                "table_name": spec.table_name,
                "purpose": spec.purpose,
                "grain": spec.grain,
                "tier": spec.tier,
                "columns": [
                    {
                        "column_name": column.column_name,
                        "label_vi": column.label_vi,
                        "data_type": column.data_type,
                        "required": bool(column.required),
                        "comment": str(column.comment or ""),
                    }
                    for column in spec.columns
                ],
            }
        )
    return payload


def _sheet_prompt_payload(sheet_profile: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_sheet": str(sheet_profile.get("source_sheet") or ""),
        "header_row_index": int(sheet_profile.get("header_row_index") or 1),
        "row_count": int(sheet_profile.get("row_count") or 0),
        "headers": list(sheet_profile.get("headers") or []),
        "primitive_types": dict(sheet_profile.get("primitive_types") or {}),
        "sample_rows": [
            {
                key: _redact_obvious_pii(value)
                for key, value in row.items()
            }
            for row in list(sheet_profile.get("ai_sample_rows") or [])[: max(int(settings.AI_EXCEL_IMPORT_MAX_ROWS_PER_SHEET_SAMPLE or 50), 1)]
            if isinstance(row, dict)
        ],
    }


def _run_llm_resolution(
    *,
    template: str,
    description: str,
    sheet_profile: dict[str, Any],
    table_candidates: list[dict[str, Any]],
    column_candidates: dict[str, list[dict[str, Any]]],
    specs_by_table: dict[str, ImportTableSpec],
    markdown_sidecar: str = "",
) -> dict[str, Any] | None:
    if len(table_candidates) < 1:
        return None
    payload = {
        "template": template,
        "description": description,
        "schema": _template_schema_prompt_payload(specs_by_table),
        "sheet": _sheet_prompt_payload(sheet_profile),
        "candidate_tables": [
            {
                **candidate,
                "purpose": str((specs_by_table.get(str(candidate.get("table_name") or "")) or ImportTableSpec(table_name="")).purpose or ""),
                "grain": str((specs_by_table.get(str(candidate.get("table_name") or "")) or ImportTableSpec(table_name="")).grain or ""),
            }
            for candidate in table_candidates[:5]
        ],
        "candidate_columns": {
            key: value[:5]
            for key, value in column_candidates.items()
        },
    }
    try:
        raw = generate_text_sync(
            kind="import_mapping",
            system_prompt=IMPORT_SCHEMA_MAPPING_SYSTEM_PROMPT,
            user_prompt=build_import_schema_mapping_prompt(
                json.dumps(payload, ensure_ascii=False),
                markdown_sidecar=markdown_sidecar,
            ),
            temperature=0,
            force_model=str(settings.AI_EXCEL_IMPORT_MODEL or settings.MODEL),
            max_output_tokens=800,
            timeout=float(settings.AI_EXCEL_IMPORT_TIMEOUT_SECONDS or 45.0),
        ).strip()
        if not raw:
            return None
        start = raw.find("{")
        end = raw.rfind("}")
        if start == -1 or end == -1:
            return None
        parsed = json.loads(raw[start : end + 1])
        if not isinstance(parsed, dict):
            return None
        return parsed
    except Exception:
        return None


def _mapping_issue(*, sheet: str, code: str, severity: str, message: str, fix: str, row: int | None = None, column: str | None = None) -> dict[str, Any]:
    return {
        "sheet": sheet,
        "row": row,
        "column": column,
        "code": code,
        "severity": severity,
        "message_vi": message,
        "fix_vi": fix,
    }


def _target_column_required(spec: ImportTableSpec | None, target_column: str | None, fallback_required: bool) -> bool:
    if spec is None or not target_column:
        return fallback_required
    target = str(target_column or "").strip()
    return any(column.column_name == target and column.required for column in spec.columns)


def _build_column_mappings(
    *,
    template: str,
    headers: list[str],
    primitive_types: dict[str, str],
    spec: ImportTableSpec | None,
    edited_column_targets: dict[str, str | None] | None,
    confirmation_override: bool | None,
    ai_column_targets: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    column_candidates: dict[str, list[dict[str, Any]]] = {}
    column_mappings: list[dict[str, Any]] = []

    for header in headers:
        primitive_type = str(primitive_types.get(header) or "text")
        candidates = _best_column_candidates(header, primitive_type, spec, template=template) if spec else []
        column_candidates[header] = candidates
        best = candidates[0] if candidates else None
        valid_targets = {candidate["target_column"] for candidate in candidates}
        forced_target = str((edited_column_targets or {}).get(header) or "").strip()
        ai_payload = dict((ai_column_targets or {}).get(header) or {})
        ai_target = str(ai_payload.get("target_column") or "").strip()
        ai_confidence = float(ai_payload.get("confidence") or 0.0)
        resolved_target = forced_target if forced_target in valid_targets else None
        suggested_target = ai_target if ai_target in valid_targets else None

        confidence = float(best["confidence"] if best else 0.0)
        target_column: str | None = None
        if resolved_target is not None:
            target_column = resolved_target
            confidence = max(confidence, 0.98)
        elif suggested_target is not None:
            target_column = suggested_target
            confidence = max(confidence, ai_confidence)
        elif best and confidence >= _CONFIDENCE_REVIEW_THRESHOLD:
            target_column = str(best["target_column"] or "")

        required = _target_column_required(spec, target_column, bool(best["required"]) if best else False)
        decision_status = _column_status_from_confidence(
            confidence,
            confirmed=bool(resolved_target is not None or (confirmation_override is False and target_column)),
            resolved=bool(target_column),
        )

        column_mappings.append(
            {
                "source_column": header,
                "target_column": target_column or None,
                "confidence": round(confidence, 4),
                "transform_type": primitive_type,
                "required": required,
                "decision_status": decision_status,
                "candidate_target_columns": candidates[:5],
            }
        )

    return column_candidates, column_mappings


def _build_sheet_plan(
    *,
    template: str,
    description: str,
    sheet_profile: dict[str, Any],
    specs_by_table: dict[str, ImportTableSpec],
    forced_target_table: str | None = None,
    edited_column_targets: dict[str, str | None] | None = None,
    confirmation_override: bool | None = None,
    enable_ai_mapping: bool = False,
    explicit_ai_request: bool = False,
    markdown_sidecar: str = "",
) -> dict[str, Any]:
    table_candidates = sorted(
        (_score_table(sheet_profile, spec) for spec in specs_by_table.values()),
        key=lambda item: item["confidence"],
        reverse=True,
    )
    headers = list(sheet_profile.get("headers") or [])
    primitive_types = {
        str(key): str(value or "text")
        for key, value in (sheet_profile.get("primitive_types") or {}).items()
    }
    best_table = table_candidates[0] if table_candidates else {"table_name": "", "confidence": 0.0}
    second_table = table_candidates[1] if len(table_candidates) > 1 else {"table_name": "", "confidence": 0.0}
    if forced_target_table and forced_target_table in specs_by_table:
        best_table = next(
            (candidate for candidate in table_candidates if candidate["table_name"] == forced_target_table),
            {"table_name": forced_target_table, "confidence": 1.0},
        )
    best_table_name = str(best_table.get("table_name") or "")
    best_table_confidence = float(best_table.get("confidence") or 0.0)
    table_gap = float(best_table_confidence - float(second_table.get("confidence") or 0.0))
    table_needs_review = (
        not forced_target_table
        and (
            _confidence_band(best_table_confidence) != "high"
            or (len(table_candidates) > 1 and table_gap < _TABLE_AMBIGUITY_GAP_THRESHOLD)
        )
    )

    initial_target_table = (
        str(forced_target_table or "").strip()
        if forced_target_table and forced_target_table in specs_by_table
        else best_table_name if best_table_confidence >= _CONFIDENCE_REVIEW_THRESHOLD else ""
    )
    spec = specs_by_table.get(initial_target_table or best_table_name)
    column_candidates, column_mappings = _build_column_mappings(
        template=template,
        headers=headers,
        primitive_types=primitive_types,
        spec=spec,
        edited_column_targets=edited_column_targets,
        confirmation_override=confirmation_override,
    )

    missing_required = []
    if spec:
        mapped_targets = {item["target_column"] for item in column_mappings if item["target_column"]}
        missing_required = [column.column_name for column in spec.columns if column.required and column.column_name not in mapped_targets]

    needs_ai_resolution = bool(
        enable_ai_mapping and spec and (
            explicit_ai_request
            or table_needs_review
            or bool(missing_required)
            or any(item.get("decision_status") in {"needs_confirmation", "unresolved"} for item in column_mappings)
        )
    )
    if needs_ai_resolution:
        llm_resolution = _run_llm_resolution(
            template=template,
            description=description,
            sheet_profile=sheet_profile,
            table_candidates=table_candidates,
            column_candidates=column_candidates,
            specs_by_table=specs_by_table,
            markdown_sidecar=markdown_sidecar,
        )
        if isinstance(llm_resolution, dict):
            llm_table = str(llm_resolution.get("target_table") or "").strip()
            llm_table_confidence = float(llm_resolution.get("target_table_confidence") or 0.0)
            previous_best_table_name = best_table_name
            if llm_table in specs_by_table and not forced_target_table:
                best_table_name = llm_table
                best_table_confidence = (
                    max(best_table_confidence, llm_table_confidence)
                    if llm_table == previous_best_table_name
                    else llm_table_confidence
                )
                spec = specs_by_table.get(llm_table)
            ai_targets = {
                str(item.get("source_column") or "").strip(): {
                    "target_column": str(item.get("target_column") or "").strip() or None,
                    "confidence": float(item.get("confidence") or 0.0),
                }
                for item in (llm_resolution.get("column_mappings") or [])
                if isinstance(item, dict)
            }
            final_spec = specs_by_table.get((forced_target_table or best_table_name) if (forced_target_table or best_table_name) in specs_by_table else best_table_name)
            column_candidates, column_mappings = _build_column_mappings(
                template=template,
                headers=headers,
                primitive_types=primitive_types,
                spec=final_spec,
                edited_column_targets=edited_column_targets,
                confirmation_override=confirmation_override,
                ai_column_targets=ai_targets,
            )
            spec = final_spec

    table_needs_review = (
        not forced_target_table
        and (
            _confidence_band(best_table_confidence) != "high"
            or (len(table_candidates) > 1 and table_gap < _TABLE_AMBIGUITY_GAP_THRESHOLD)
        )
    )

    target_table = (
        str(forced_target_table or "").strip()
        if forced_target_table and forced_target_table in specs_by_table
        else best_table_name if best_table_confidence >= _CONFIDENCE_REVIEW_THRESHOLD else ""
    )
    spec = specs_by_table.get(target_table) if target_table else None
    if spec:
        mapped_targets = {item["target_column"] for item in column_mappings if item["target_column"]}
        missing_required = [column.column_name for column in spec.columns if column.required and column.column_name not in mapped_targets]

    issues: list[dict[str, Any]] = []
    ignored_columns = [item["source_column"] for item in column_mappings if not item["target_column"]]
    if not target_table:
        issues.append(
            _mapping_issue(
                sheet=str(sheet_profile.get("source_sheet") or ""),
                code="target_table_unresolved",
                severity="block",
                message="ORCA chưa resolve được bảng đích cho sheet này.",
                fix="Chọn lại bảng đích phù hợp hoặc dùng AI để đề xuất mapping.",
            )
        )
    elif table_needs_review:
        issues.append(
            _mapping_issue(
                sheet=str(sheet_profile.get("source_sheet") or ""),
                code="table_mapping_needs_review",
                severity="warn",
                message="ORCA cần admin rà lại bảng đích của sheet này trước khi commit.",
                fix="Kiểm tra lại bảng đích hoặc dùng AI để đề xuất mapping rõ hơn.",
            )
        )

    if spec:
        mapped_targets = {item["target_column"] for item in column_mappings if item["target_column"]}
        for required_column in (column.column_name for column in spec.columns if column.required):
            if required_column not in mapped_targets:
                issues.append(
                    _mapping_issue(
                        sheet=str(sheet_profile.get("source_sheet") or ""),
                        code="required_target_column_missing",
                        severity="block",
                        message=f"Thiếu cột bắt buộc để nạp vào bảng '{target_table}': '{required_column}'.",
                        fix="Map thêm source column phù hợp hoặc đổi lại bảng đích.",
                    )
                )
        seen_targets: set[str] = set()
        for item in column_mappings:
            target_column = str(item.get("target_column") or "").strip()
            if not target_column:
                continue
            if target_column in seen_targets:
                issues.append(
                    _mapping_issue(
                        sheet=str(sheet_profile.get("source_sheet") or ""),
                        code="duplicate_target_column_mapping",
                        severity="block",
                        column=target_column,
                        message=f"Nhiều source column đang cùng map vào '{target_column}'.",
                        fix="Giữ lại đúng 1 source column cho mỗi cột đích.",
                    )
                )
            seen_targets.add(target_column)
        for item in column_mappings:
            if str(item.get("decision_status") or "") != "unresolved":
                continue
            issues.append(
                _mapping_issue(
                    sheet=str(sheet_profile.get("source_sheet") or ""),
                    code="column_mapping_unresolved",
                    severity="warn",
                    column=str(item.get("source_column") or ""),
                    message=f"Chưa resolve được cột nguồn '{item.get('source_column')}' sang cột đích phù hợp.",
                    fix="Chọn cột đích thủ công hoặc dùng AI để đề xuất mapping.",
                )
            )

    return {
        "source_sheet": str(sheet_profile.get("source_sheet") or ""),
        "target_table": target_table or None,
        "confidence": round(float(best_table_confidence or 0.0), 4),
        "header_row_index": int(sheet_profile.get("header_row_index") or 1),
        "row_count": int(sheet_profile.get("row_count") or 0),
        "sample_rows": list(sheet_profile.get("sample_rows") or []),
        "source_headers": headers,
        "column_mappings": column_mappings,
        "ignored_columns": ignored_columns,
        "issues": issues,
        "candidate_target_tables": table_candidates[:5],
    }


def _rows_from_sheet(source: SourceFile, sheet_plan: dict[str, Any]) -> list[dict[str, Any]]:
    sheet_name = str(sheet_plan.get("source_sheet") or "")
    header_row_index = int(sheet_plan.get("header_row_index") or 1)
    target_headers = [item["source_column"] for item in (sheet_plan.get("column_mappings") or [])]

    for raw_sheet in _sheet_rows(source):
        if str(raw_sheet.get("source_sheet") or "") != sheet_name:
            continue
        rows = raw_sheet["rows"]
        header_row = rows[header_row_index - 1] if len(rows) >= header_row_index else []
        headers = [_normalize(cell) for cell in header_row]
        parsed_rows: list[dict[str, Any]] = []
        for values in rows[header_row_index:]:
            mapped = {
                headers[idx]: values[idx]
                for idx in range(min(len(headers), len(values)))
                if headers[idx] and headers[idx] in target_headers
            }
            if any(value not in {None, ""} for value in mapped.values()):
                parsed_rows.append(mapped)
        return parsed_rows
    return []


_NOTE_ONLY_SHEET_TOKENS = {
    "readme",
    "read me",
    "huong dan",
    "guide",
    "notes",
    "note",
    "instruction",
    "instructions",
}


def _is_note_only_sheet_plan(sheet_plan: dict[str, Any]) -> bool:
    """Return True for README/instruction sheets that should never become data tables."""
    sheet_name = _normalize(sheet_plan.get("source_sheet") or "")
    if sheet_name in _NOTE_ONLY_SHEET_TOKENS:
        return True
    if any(token in sheet_name.split() for token in {"readme", "guide", "notes", "note"}):
        return True

    headers = [_normalize(h) for h in (sheet_plan.get("source_headers") or [])]
    if not headers:
        return False
    note_headers = {"note", "notes", "ghi chu", "huong dan", "noi dung", "description", "mo ta"}
    data_like_headers = {
        "machine code", "sku", "customer code", "run date", "incident date", "quantity",
        "actual qty", "planned qty", "duration minutes", "revenue", "order id",
    }
    noteish = sum(1 for header in headers if header in note_headers or "huong dan" in header)
    dataish = sum(1 for header in headers if header in data_like_headers)
    return noteish >= 1 and dataish == 0


_MECHANICAL_SYNTHETIC_KEYS: dict[str, dict[str, Any]] = {
    "fact_production_run": {
        "column": "run_id",
        "prefix": "RUN",
        "required_inputs": ("machine_code", "run_date"),
        "parts": ("machine_code", "run_date", "shift", "sku", "planned_qty", "actual_qty"),
    },
    "fact_downtime": {
        "column": "downtime_id",
        "prefix": "DT",
        "required_inputs": ("machine_code", "incident_date", "duration_minutes"),
        "parts": ("machine_code", "incident_date", "duration_minutes", "reason_code", "reason_desc", "shift"),
    },
}


def _synthesizable_key_columns(template: str, target_table: str, mapped_targets: set[str]) -> set[str]:
    if template != "mechanical_manufacturing":
        return set()
    config = _MECHANICAL_SYNTHETIC_KEYS.get(target_table)
    if not config:
        return set()
    key_column = str(config["column"])
    if key_column in mapped_targets:
        return set()
    required_inputs = {str(item) for item in config["required_inputs"]}
    if not required_inputs.issubset(mapped_targets):
        return set()
    return {key_column}


def _derived_required_columns(template: str, target_table: str, mapped_targets: set[str]) -> set[str]:
    if template != "mechanical_manufacturing":
        return set()
    if target_table == "fact_downtime" and "reason_code" not in mapped_targets and "reason_desc" in mapped_targets:
        return {"reason_code"}
    return set()


def _fill_derived_import_defaults(template: str, target_table: str, row: dict[str, Any]) -> None:
    if template != "mechanical_manufacturing":
        return
    if target_table == "fact_downtime" and not str(row.get("reason_code") or "").strip():
        reason_desc = str(row.get("reason_desc") or "").strip()
        if reason_desc:
            reason_code, normalized_desc = _resolve_mechanical_reason_code("", reason_desc)
            row["reason_code"] = reason_code
            if normalized_desc and not str(row.get("reason_desc") or "").strip():
                row["reason_desc"] = normalized_desc


def _fill_synthetic_import_keys(template: str, target_table: str, row: dict[str, Any], row_number: int) -> None:
    if template != "mechanical_manufacturing":
        return
    config = _MECHANICAL_SYNTHETIC_KEYS.get(target_table)
    if not config:
        return
    key_column = str(config["column"])
    if str(row.get(key_column) or "").strip():
        return
    required_inputs = tuple(str(item) for item in config["required_inputs"])
    if any(not str(row.get(column) or "").strip() for column in required_inputs):
        return
    parts = [str(row.get(column) or "").strip() for column in config["parts"]]
    parts.append(str(row_number))
    digest = hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:12]
    row[key_column] = f"{config['prefix']}-{digest}"


def _canonical_tables_from_plan(
    plan: dict[str, Any], sources: list[SourceFile], template: str
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]], set[str], list[dict[str, Any]]]:
    """Parse plan_payload into importable rows per table.

    Returns:
        tables              — {table_name: [row_dict, ...]} for all processed sheets
        block_issues        — file-level block issues (file_checksum_missing only)
        committable_tables  — table names that pass all required+key column checks
        skipped_tables      — [{table, reason, missing_columns}] for sheets that can't commit
    """
    tables: dict[str, list[dict[str, Any]]] = {}
    block_issues: list[dict[str, Any]] = []
    committable_tables: set[str] = set()
    skipped_tables: list[dict[str, Any]] = []

    source_by_hash = {source.sha256: source for source in sources}
    specs_by_table = {spec.table_name: spec for spec in build_import_table_specs(template)}

    for file_plan in plan.get("files") or []:
        source = source_by_hash.get(str(file_plan.get("file_sha256") or ""))
        if source is None:
            block_issues.append(
                _mapping_issue(
                    sheet=str(file_plan.get("file_name") or ""),
                    code="file_checksum_missing",
                    severity="block",
                    message="Không tìm thấy file tương ứng với mapping plan đã lưu.",
                    fix="Tải lại đúng bộ file đã preview hoặc tạo preview mới.",
                )
            )
            for sheet_plan in file_plan.get("sheets") or []:
                tbl = str(sheet_plan.get("target_table") or "").strip()
                if tbl:
                    skipped_tables.append({"table": tbl, "reason": "file_checksum_missing", "missing_columns": []})
            continue

        for sheet_plan in file_plan.get("sheets") or []:
            target_table = str(sheet_plan.get("target_table") or "").strip()
            source_sheet = str(sheet_plan.get("source_sheet") or "").strip()

            if _is_note_only_sheet_plan(sheet_plan):
                skipped_tables.append({"table": source_sheet or "?", "reason": "note_only_sheet", "missing_columns": []})
                continue

            if not target_table:
                skipped_tables.append({"table": source_sheet or "?", "reason": "target_table_unresolved", "missing_columns": []})
                continue

            spec = specs_by_table.get(target_table)
            if spec is None:
                skipped_tables.append({"table": target_table, "reason": "target_table_invalid", "missing_columns": []})
                continue

            # Committable = all required columns AND key_columns are present in the mapping plan.
            mapped_targets: set[str] = {
                str(m.get("target_column") or "").strip()
                for m in (sheet_plan.get("column_mappings") or [])
                if str(m.get("target_column") or "").strip()
            }
            synthetic_keys = _synthesizable_key_columns(template, target_table, mapped_targets)
            derived_required = _derived_required_columns(template, target_table, mapped_targets)
            missing_required = [
                c.column_name
                for c in spec.columns
                if c.required
                and c.column_name not in mapped_targets
                and c.column_name not in synthetic_keys
                and c.column_name not in derived_required
            ]
            missing_key = [k for k in spec.key_columns if k not in mapped_targets and k not in synthetic_keys]
            all_missing = list(dict.fromkeys(missing_required + missing_key))

            if all_missing:
                skipped_tables.append({"table": target_table, "reason": "missing_required_columns", "missing_columns": all_missing})
                continue

            # Table is committable — materialise rows
            committable_tables.add(target_table)
            raw_rows = _rows_from_sheet(source, sheet_plan)
            target_rows = tables.setdefault(target_table, [])
            required_col_names = {c.column_name for c in spec.columns if c.required} | set(spec.key_columns)
            for row in raw_rows:
                mapped_row: dict[str, Any] = {}
                for mapping in sheet_plan.get("column_mappings") or []:
                    source_column = str(mapping.get("source_column") or "").strip()
                    target_column = str(mapping.get("target_column") or "").strip()
                    if not source_column or not target_column:
                        continue
                    if source_column in row:
                        mapped_row[target_column] = row[source_column]
                _fill_derived_import_defaults(template, target_table, mapped_row)
                _fill_synthetic_import_keys(template, target_table, mapped_row, len(target_rows) + 1)
                if any(value not in {None, ""} for value in mapped_row.values()):
                    target_rows.append(mapped_row)

            # Data-level filter: drop individual rows that are missing a required-column value
            # (e.g. summary/total rows in messy spreadsheets). Keep the valid rows; only skip
            # the entire table when NO valid rows survive.
            valid_rows = [
                trow for trow in target_rows
                if all(
                    trow.get(col) is not None and str(trow.get(col)).strip() != ""
                    for col in required_col_names
                )
            ]
            dropped = len(target_rows) - len(valid_rows)
            if dropped:
                tables[target_table] = valid_rows
                target_rows = valid_rows
            if not valid_rows:
                committable_tables.discard(target_table)
                tables.pop(target_table, None)
                skipped_tables.append({
                    "table": target_table,
                    "reason": "empty_required_values",
                    "missing_columns": list(required_col_names),
                })
                continue

            # M1 (brief): measurement-column guard — detect AI mapper mapping a text column
            # onto a numeric (float/int) column. Silent zero-fill is forbidden; skip the
            # entire table and report a block issue so the user can fix the mapping.
            # data_type values: "number"/"integer" from schema inference; "float"/"int" from contract dtype
            numeric_col_names = {
                c.column_name for c in spec.columns
                if c.data_type in {"number", "integer", "float", "int"}
            }
            bad_numeric: dict[str, list[str]] = {}
            for col in numeric_col_names:
                bad_vals = [
                    str(row.get(col, ""))
                    for row in valid_rows
                    if row.get(col) not in {None, ""}
                    and not isinstance(row.get(col), (int, float))
                    and not _is_numeric_string(str(row.get(col, "")))
                ]
                if bad_vals:
                    bad_numeric[col] = bad_vals[:3]  # keep up to 3 examples for the message
            if bad_numeric:
                bad_cols_str = ", ".join(sorted(bad_numeric.keys()))
                committable_tables.discard(target_table)
                tables.pop(target_table, None)
                skipped_tables.append({
                    "table": target_table,
                    "reason": "numeric_column_bad_values",
                    "missing_columns": sorted(bad_numeric.keys()),
                })
                block_issues.append(_mapping_issue(
                    sheet=target_table,
                    code="numeric_column_mapping_error",
                    severity="block",
                    message=(
                        f"Bảng '{target_table}' có cột đo lường nhận giá trị phi số "
                        f"({bad_cols_str}) — mapping nghi sai."
                    ),
                    fix=f"Kiểm tra lại cột nguồn được map sang '{bad_cols_str}'.",
                ))
                continue

    # Duplicate business-key check on committable DIM tables only.
    # M5 (brief): fact line-level tables (fact_*) use surrogate PKs — a file can
    # legitimately have multiple rows sharing the same order_id (different SKUs).
    # Applying dup-check there would demote the entire table for normal multi-line orders.
    # Only dim master tables (dim_*) require business-key uniqueness (e.g. dim_product.sku).
    for spec in build_import_table_specs(template):
        if spec.table_name not in committable_tables:
            continue
        if spec.table_name.startswith("fact_"):
            continue  # surrogate PK handles storage; no dup-block for line-level facts
        rows = tables.get(spec.table_name) or []
        if not rows or not spec.key_columns:
            continue
        seen: set[tuple[Any, ...]] = set()
        duplicates = 0
        for row in rows:
            key = tuple(str(row.get(column) or "").strip() for column in spec.key_columns)
            if not any(key):
                continue
            if key in seen:
                duplicates += 1
            seen.add(key)
        if duplicates > 0:
            # Demote from committable — entire table is skipped, data integrity preserved
            committable_tables.discard(spec.table_name)
            tables.pop(spec.table_name, None)
            skipped_tables.append({
                "table": spec.table_name,
                "reason": "duplicate_business_key",
                "missing_columns": [],
                "duplicates": duplicates,
            })
            block_issues.append(
                _mapping_issue(
                    sheet=spec.table_name,
                    code="duplicate_business_key_across_files",
                    severity="block",
                    message=f"Có {duplicates} dòng trùng business key trong bảng '{spec.table_name}'.",
                    fix="Tách hoặc làm sạch các dòng trùng trước khi commit import.",
                )
            )

    return tables, block_issues, committable_tables, skipped_tables


def _write_canonical_dir(
    base_dir: Path,
    tables: dict[str, list[dict[str, Any]]],
    template: str,
    *,
    only_tables: set[str] | None = None,
) -> Path:
    """Write CSV files for all template tables (or only `only_tables` if provided)."""
    specs_by_table = {spec.table_name: spec for spec in build_import_table_specs(template)}
    base_dir.mkdir(parents=True, exist_ok=True)
    for table_name, spec in specs_by_table.items():
        if only_tables is not None and table_name not in only_tables:
            continue
        rows = tables.get(table_name) or []
        csv_path = base_dir / f"{table_name}.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=[column.column_name for column in spec.columns])
            writer.writeheader()
            for row in rows:
                writer.writerow({
                    field: _serialize_cell(row.get(field, "")) if row.get(field, "") not in {None, ""}
                    else ""
                    for field in writer.fieldnames
                })
    return base_dir


def _plan_requires_ai_mapping(plan_payload: dict[str, Any], preview_payload: dict[str, Any]) -> bool:
    if list(preview_payload.get("missing_tables") or []):
        return True

    for file_plan in plan_payload.get("files") or []:
        for sheet_plan in file_plan.get("sheets") or []:
            target_table = str(sheet_plan.get("target_table") or "").strip()
            if not target_table:
                return True
            confidence = float(sheet_plan.get("confidence") or 0.0)
            if _confidence_band(confidence) != "high":
                return True
            for mapping in sheet_plan.get("column_mappings") or []:
                status = str(mapping.get("decision_status") or "")
                if status in {"needs_confirmation", "unresolved"}:
                    return True
            issue_codes = {str(item.get("code") or "") for item in (sheet_plan.get("issues") or [])}
            if issue_codes & {
                "target_table_unresolved",
                "table_mapping_needs_review",
                "required_target_column_missing",
                "duplicate_target_column_mapping",
                "column_mapping_unresolved",
            }:
                return True

    return False


def _suggested_action(*, requires_ai_mapping: bool, requires_confirmation: bool, can_commit: bool) -> str:
    if requires_ai_mapping:
        return "ai_mapping_review"
    if requires_confirmation:
        return "manual_mapping_review"
    if can_commit:
        return "ready_for_commit"
    return "review"


def _build_plan_payload(
    *,
    template: str,
    description: str,
    org_id: str,
    profiles: list[dict[str, Any]],
    edited_plan: dict[str, Any] | None = None,
    enable_ai_mapping: bool = False,
    explicit_ai_request: bool = False,
    markdown_sidecar: str = "",
) -> dict[str, Any]:
    specs = build_import_table_specs(template)
    specs_by_table = {spec.table_name: spec for spec in specs}
    files_payload = []
    requires_confirmation = False
    edited_files_by_hash = {
        str(item.get("file_sha256") or ""): item
        for item in (edited_plan.get("files") or [])
        if isinstance(item, dict)
    } if isinstance(edited_plan, dict) else {}
    for file_profile in profiles:
        edited_file = edited_files_by_hash.get(str(file_profile.get("file_sha256") or ""))
        edited_sheets_by_name = {
            str(item.get("source_sheet") or ""): item
            for item in (edited_file.get("sheets") or [])
            if isinstance(item, dict)
        } if isinstance(edited_file, dict) else {}
        sheet_payloads = []
        for sheet_profile in file_profile.get("sheets") or []:
            edited_sheet = edited_sheets_by_name.get(str(sheet_profile.get("source_sheet") or ""))
            sheet_plan = _build_sheet_plan(
                template=template,
                description=description,
                sheet_profile=sheet_profile,
                specs_by_table=specs_by_table,
                forced_target_table=str((edited_sheet or {}).get("target_table") or "").strip() or None,
                edited_column_targets={
                    str(item.get("source_column") or ""): (
                        str(item.get("target_column") or "").strip() or None
                    )
                    for item in ((edited_sheet or {}).get("column_mappings") or [])
                    if isinstance(item, dict)
                },
                confirmation_override=(
                    False if isinstance(edited_plan, dict) and edited_plan.get("requires_mapping_confirmation") is False else None
                ),
                enable_ai_mapping=enable_ai_mapping,
                explicit_ai_request=explicit_ai_request,
                markdown_sidecar=markdown_sidecar,
            )
            if _confidence_band(float(sheet_plan.get("confidence") or 0.0)) != "high":
                requires_confirmation = True
            if any(str(item.get("decision_status") or "") in {"needs_confirmation", "unresolved"} for item in sheet_plan.get("column_mappings") or []):
                requires_confirmation = True
            if sheet_plan.get("issues"):
                requires_confirmation = True
            sheet_payloads.append(sheet_plan)
        files_payload.append(
            {
                "file_name": file_profile["file_name"],
                "file_sha256": file_profile["file_sha256"],
                "file_size_bytes": file_profile["file_size_bytes"],
                "description": description,
                "sheets": sheet_payloads,
            }
        )
    return {
        "plan_id": "",
        "org_id": org_id,
        "template_slug": template,
        "description": description,
        "requires_mapping_confirmation": requires_confirmation,
        "generated_at": utcnow().isoformat(),
        "prompt_version": IMPORT_SCHEMA_MAPPING_PROMPT_VERSION if enable_ai_mapping else DETERMINISTIC_IMPORT_PROMPT_VERSION,
        "files": files_payload,
    }


def _merge_preview_errors(*, mapping_issues: list[dict[str, Any]], preview_payload: dict[str, Any], requires_confirmation: bool) -> list[dict[str, Any]]:
    errors = list(mapping_issues)
    errors.extend(list(preview_payload.get("errors") or []))
    if requires_confirmation:
        errors.append(
            _mapping_issue(
                sheet="mapping_plan",
                code="mapping_confirmation_required",
                severity="warn",
                message="ORCA cần admin xác nhận mapping trước khi commit import.",
                fix="Rà soát mapping preview, chỉnh các cột/bảng đích còn mơ hồ rồi mới commit.",
            )
        )
    return errors


def _normalize_import_mode(mode: str) -> str:
    resolved = str(mode or "replace").strip().lower() or "replace"
    if resolved not in {"replace", "append", "replace_period", "dims_upsert"}:
        raise ValueError(f"Unsupported import mode: {mode}")
    return resolved


def build_preview_payload(
    *,
    file_entries: list[dict[str, Any]],
    template: str,
    org_id: str,
    plan: str,
    description: str = "",
    provided_plan_id: str | None = None,
    edited_plan: dict[str, Any] | None = None,
    enable_ai_mapping: bool = False,
    explicit_ai_request: bool = False,
    markdown_sidecar: str = "",
    mode: str = "replace",
    sqlite_db_path: str | Path | None = None,
    database_url: str = "",
) -> dict[str, Any]:
    resolved_mode = _normalize_import_mode(mode)
    sources = _load_sources(file_entries)
    profiles = _profile_sources(sources, template)
    source_signature = _source_signature(profiles)
    reused_plan = False
    if provided_plan_id:
        stored = get_mapping_plan(provided_plan_id, org_id=org_id)
        if stored and not is_mapping_plan_expired(stored):
            plan_payload = _build_plan_payload(
                template=template,
                description=description or str((edited_plan or {}).get("description") or (stored["plan_json"] or {}).get("description") or ""),
                org_id=org_id,
                profiles=profiles,
                edited_plan=edited_plan or stored["plan_json"] or {},
                enable_ai_mapping=enable_ai_mapping,
                explicit_ai_request=explicit_ai_request,
                markdown_sidecar=markdown_sidecar,
            )
        else:
            plan_payload = _build_plan_payload(
                template=template,
                description=description,
                org_id=org_id,
                profiles=profiles,
                edited_plan=edited_plan,
                enable_ai_mapping=enable_ai_mapping,
                explicit_ai_request=explicit_ai_request,
                markdown_sidecar=markdown_sidecar,
            )
    else:
        cached = (
            find_reusable_mapping_plan(
                template_slug=template,
                source_signature=source_signature,
                org_id=org_id,
            )
            if edited_plan is None
            else None
        )
        cached_prompt_version = str((cached or {}).get("plan_json", {}).get("prompt_version") or "")
        # Only reuse a cached plan whose matcher version matches what we'd generate now.
        # A stale plan (older alias/scoring version) must be discarded and recomputed —
        # otherwise its column_mappings get replayed as forced edits and silently override
        # the current matcher. This applies to BOTH the deterministic and AI paths.
        expected_prompt_version = (
            IMPORT_SCHEMA_MAPPING_PROMPT_VERSION if enable_ai_mapping else DETERMINISTIC_IMPORT_PROMPT_VERSION
        )
        can_reuse_cached_plan = bool(cached) and cached_prompt_version == expected_prompt_version
        if can_reuse_cached_plan:
            reused_plan = True
            plan_payload = _build_plan_payload(
                template=template,
                description=description or str((cached.get("plan_json") or {}).get("description") or ""),
                org_id=org_id,
                profiles=profiles,
                edited_plan=cached.get("plan_json") or {},
                enable_ai_mapping=False,
                explicit_ai_request=False,
                markdown_sidecar=markdown_sidecar,
            )
        else:
            plan_payload = _build_plan_payload(
                template=template,
                description=description,
                org_id=org_id,
                profiles=profiles,
                edited_plan=edited_plan,
                enable_ai_mapping=enable_ai_mapping,
                explicit_ai_request=explicit_ai_request,
                markdown_sidecar=markdown_sidecar,
            )

    tables, block_issues, committable_tables, skipped_tables = _canonical_tables_from_plan(plan_payload, sources, template)
    display_name = sources[0].file_name if len(sources) == 1 else f"{len(sources)} files"
    if resolved_mode == "append":
        preview_payload = build_append_preview(
            source_files=[
                SourceFileProfile(
                    file_name=source.file_name,
                    file_sha256=source.sha256,
                    file_size_bytes=source.file_size_bytes,
                    path=str(source.path),
                )
                for source in sources
            ],
            tables=tables,
            template=template,
            org_id=org_id,
            plan=plan,
            file_name=display_name,
            file_size_bytes=sum(source.file_size_bytes for source in sources),
            committable_tables=committable_tables,
            skipped_tables=skipped_tables,
            sqlite_db_path=sqlite_db_path,
            database_url=database_url,
        )
    elif resolved_mode == "replace_period":
        preview_payload = build_replace_period_preview(
            source_files=[
                SourceFileProfile(
                    file_name=source.file_name,
                    file_sha256=source.sha256,
                    file_size_bytes=source.file_size_bytes,
                    path=str(source.path),
                )
                for source in sources
            ],
            tables=tables,
            template=template,
            org_id=org_id,
            plan=plan,
            file_name=display_name,
            file_size_bytes=sum(source.file_size_bytes for source in sources),
            committable_tables=committable_tables,
            skipped_tables=skipped_tables,
            sqlite_db_path=sqlite_db_path,
            database_url=database_url,
        )
    elif resolved_mode == "dims_upsert":
        preview_payload = build_dims_upsert_preview(
            tables=tables,
            template=template,
            org_id=org_id,
            plan=plan,
            file_name=display_name,
            file_size_bytes=sum(source.file_size_bytes for source in sources),
            committable_tables=committable_tables,
            skipped_tables=skipped_tables,
            sqlite_db_path=sqlite_db_path,
            database_url=database_url,
        )
    else:
        # Preview always writes all tables (for visual inspection); commit writes only committable ones
        preview_dir = _write_canonical_dir(Path(file_entries[0]["path"]).parent / "canonical_preview", tables, template)
        preview_payload = preview_import_source(
            source_path=preview_dir,
            template=template,
            file_name=display_name,
            file_size_bytes=sum(source.file_size_bytes for source in sources),
            plan=plan,
            existing_reference_values=_workspace_reference_values(org_id=org_id, template=template),
        )

    file_hashes = [
        {"file_name": source.file_name, "file_sha256": source.sha256, "file_size_bytes": source.file_size_bytes}
        for source in sources
    ]
    requires_confirmation = bool(plan_payload.get("requires_mapping_confirmation"))
    if block_issues:
        requires_confirmation = True

    if provided_plan_id and get_mapping_plan(provided_plan_id, org_id=org_id):
        stored = update_mapping_plan(
            provided_plan_id,
            org_id=org_id,
            source_signature=source_signature,
            plan_json=plan_payload,
            file_hashes=file_hashes,
            status="draft",
        )
    else:
        stored = create_mapping_plan(
            template_slug=template,
            source_signature=source_signature,
            file_hashes=file_hashes,
            plan_json=plan_payload,
            org_id=org_id,
            status="draft",
        )
    plan_payload["plan_id"] = stored["id"]
    update_mapping_plan(
        stored["id"],
        org_id=org_id,
        source_signature=source_signature,
        plan_json=plan_payload,
        file_hashes=file_hashes,
        status="draft",
    )

    effective_skipped_tables = list(
        preview_payload.get("append_skipped_tables")
        or preview_payload.get("replace_period_skipped_tables")
        or preview_payload.get("dims_upsert_skipped_tables")
        or skipped_tables
    )

    # Merge all issues (block_issues + skipped-table messages) into the error list
    all_mapping_issues = list(block_issues)
    for skipped in effective_skipped_tables:
        reason = str(skipped.get("reason") or "")
        tbl = str(skipped.get("table") or "")
        missing = ", ".join(skipped.get("missing_columns") or [])
        if reason == "target_table_unresolved":
            all_mapping_issues.append(_mapping_issue(sheet=tbl, code="target_table_unresolved", severity="block", message="Sheet này chưa được gán bảng đích.", fix="Chọn bảng đích trước khi import."))
        elif reason == "target_table_invalid":
            all_mapping_issues.append(_mapping_issue(sheet=tbl, code="target_table_invalid", severity="block", message=f"Bảng đích '{tbl}' không hợp lệ cho template này.", fix="Chọn lại bảng đích hợp lệ."))
        elif reason == "missing_required_columns":
            all_mapping_issues.append(_mapping_issue(sheet=tbl, code="required_column_missing", severity="block", message=f"Bảng '{tbl}' thiếu cột bắt buộc: {missing}. Sẽ được bỏ qua khi import.", fix="Bổ sung cột còn thiếu để import đầy đủ."))
        elif reason == "append_facts_only":
            all_mapping_issues.append(_mapping_issue(sheet=tbl, code="append_facts_only", severity="warn", message=f"Bảng '{tbl}' là dimension/master table nên append mode sẽ bỏ qua.", fix="Dùng replace mode nếu cần nạp lại master data."))
        elif reason == "replace_period_facts_only":
            all_mapping_issues.append(_mapping_issue(sheet=tbl, code="replace_period_facts_only", severity="warn", message=f"Bảng '{tbl}' là dimension/master table nên replace_period mode sẽ bỏ qua.", fix="Dùng replace mode hoặc dims_upsert nếu cần cập nhật master data."))
        elif reason == "dims_upsert_facts_rejected":
            all_mapping_issues.append(_mapping_issue(sheet=tbl, code="dims_upsert_facts_rejected", severity="warn", message=f"Bảng '{tbl}' là fact table nên dims_upsert mode sẽ bỏ qua.", fix="Dùng replace hoặc replace_period cho bảng fact."))

    preview_payload["errors"] = _merge_preview_errors(
        mapping_issues=all_mapping_issues,
        preview_payload=preview_payload,
        requires_confirmation=requires_confirmation,
    )
    block_count = sum(1 for item in preview_payload["errors"] if str(item.get("severity") or "") == "block")
    warn_count = sum(1 for item in preview_payload["errors"] if str(item.get("severity") or "") != "block")

    # can_commit: replace mode follows the existing partial-import rule; append mode
    # requires at least one truly insertable row after dedup/FK checks.
    can_commit = (
        bool((preview_payload.get("append_preview") or {}).get("can_commit"))
        if resolved_mode == "append"
        else bool((preview_payload.get("replace_period_preview") or {}).get("can_commit"))
        if resolved_mode == "replace_period"
        else bool((preview_payload.get("dims_upsert_preview") or {}).get("can_commit"))
        if resolved_mode == "dims_upsert"
        else len(committable_tables) > 0
    )
    effective_committable_count = (
        len([table_name for table_name in committable_tables if table_name.startswith("fact_")])
        if resolved_mode in {"append", "replace_period"}
        else len([table_name for table_name in committable_tables if table_name.startswith("dim_")])
        if resolved_mode == "dims_upsert"
        else len(committable_tables)
    )

    preview_payload["summary"] = {
        "block_count": block_count,
        "warn_count": warn_count,
        "can_commit": can_commit,
        "committable_tables_count": effective_committable_count,
        "skipped_tables_count": len(effective_skipped_tables),
    }
    preview_payload["committable_tables"] = (
        sorted(table_name for table_name in committable_tables if table_name.startswith("fact_"))
        if resolved_mode in {"append", "replace_period"}
        else sorted(table_name for table_name in committable_tables if table_name.startswith("dim_"))
        if resolved_mode == "dims_upsert"
        else sorted(committable_tables)
    )
    preview_payload["skipped_tables"] = effective_skipped_tables
    preview_payload["mapping_plan_id"] = stored["id"]
    preview_payload["mapping_plan"] = plan_payload
    preview_payload["requires_mapping_confirmation"] = requires_confirmation
    preview_payload["requires_ai_mapping"] = _plan_requires_ai_mapping(plan_payload, preview_payload)
    preview_payload["mapping_plan_reused"] = reused_plan
    preview_payload["ai_mapping_available"] = False
    preview_payload["ai_mapping_locked_reason"] = None
    preview_payload["suggested_action"] = _suggested_action(
        requires_ai_mapping=bool(preview_payload["requires_ai_mapping"]),
        requires_confirmation=requires_confirmation,
        can_commit=can_commit,
    )
    preview_payload["import_mode"] = resolved_mode
    preview_payload["notes"] = [
        *list(preview_payload.get("notes") or []),
        "Mapping plan được lưu theo checksum file để chống stale preview.",
    ]
    if reused_plan:
        preview_payload["notes"].append("Đã tái sử dụng mapping plan theo chữ ký header/sheet, không cần gọi lại AI mapping.")
    if effective_skipped_tables:
        skipped_names = ", ".join(str(s.get("table") or "") for s in effective_skipped_tables if s.get("table"))
        preview_payload["notes"].append(
            f"Import một phần: {effective_committable_count} bảng đủ điều kiện, {len(effective_skipped_tables)} bảng bị bỏ qua ({skipped_names})."
        )
    return preview_payload


def load_commit_plan(
    *,
    file_entries: list[dict[str, Any]],
    template: str,
    org_id: str,
    plan: str,
    mapping_plan_id: str | None = None,
    mapping_plan_json: dict[str, Any] | None = None,
    mode: str = "replace",
    sqlite_db_path: str | Path | None = None,
    database_url: str = "",
) -> tuple[dict[str, Any], list[SourceFile]]:
    sources = _load_sources(file_entries)
    file_hashes = [
        {"file_name": source.file_name, "file_sha256": source.sha256, "file_size_bytes": source.file_size_bytes}
        for source in sources
    ]
    if mapping_plan_id:
        stored = get_mapping_plan(mapping_plan_id, org_id=org_id)
        if stored is None:
            raise ValueError("Mapping plan không tồn tại cho workspace này.")
        if is_mapping_plan_expired(stored):
            raise ValueError("Mapping plan đã hết hạn. Vui lòng preview lại trước khi import.")
        if stored["template_slug"] != template:
            raise ValueError("Mapping plan không khớp template hiện tại của workspace.")
        if stored["file_hashes"] != file_hashes:
            raise ValueError("Checksum file không khớp mapping plan đã lưu. Vui lòng preview lại.")
        plan_payload = dict(mapping_plan_json or stored["plan_json"] or {})
        plan_payload["plan_id"] = mapping_plan_id
    else:
        preview_payload = build_preview_payload(
            file_entries=file_entries,
            template=template,
            org_id=org_id,
            plan=plan,
            description="",
            mode=mode,
            sqlite_db_path=sqlite_db_path,
            database_url=database_url,
        )
        plan_payload = dict(preview_payload.get("mapping_plan") or {})
        mapping_plan_id = str(preview_payload.get("mapping_plan_id") or "")
        plan_payload["plan_id"] = mapping_plan_id
    return plan_payload, sources


def materialize_canonical_dir(
    plan_payload: dict[str, Any],
    sources: list[SourceFile],
    template: str,
    base_dir: Path,
    *,
    allow_partial: bool = False,
) -> tuple[Path, list[dict[str, Any]], set[str], list[dict[str, Any]]]:
    """Materialise canonical CSV files from the mapping plan.

    Returns:
        (canonical_dir, block_issues, committable_tables, skipped_tables)

    When allow_partial=False (legacy): writes all tables, includes all block_issues.
    When allow_partial=True:          writes only committable tables' CSVs; block_issues
                                      is the list of file-level issues (not table-skips).
    """
    tables, block_issues, committable_tables, skipped = _canonical_tables_from_plan(plan_payload, sources, template)
    only = committable_tables if allow_partial else None
    canonical_dir = _write_canonical_dir(base_dir, tables, template, only_tables=only)
    # In legacy (non-partial) mode, surface all issues as block_issues for backward compat
    if not allow_partial:
        legacy_issues = list(block_issues)
        # Translate skipped-table reasons back into legacy block_issues format
        for skipped_entry in skipped:
            reason = str(skipped_entry.get("reason") or "")
            tbl = str(skipped_entry.get("table") or "")
            if reason == "target_table_unresolved":
                legacy_issues.append(_mapping_issue(sheet=tbl, code="target_table_unresolved", severity="block", message="Sheet này chưa được gán bảng đích.", fix="Chọn bảng đích trước khi import."))
            elif reason == "target_table_invalid":
                legacy_issues.append(_mapping_issue(sheet=tbl, code="target_table_invalid", severity="block", message=f"Bảng đích '{tbl}' không hợp lệ cho template này.", fix="Chọn lại bảng đích hợp lệ."))
            elif reason == "missing_required_columns":
                missing = ", ".join(skipped_entry.get("missing_columns") or [])
                legacy_issues.append(_mapping_issue(sheet=tbl, code="required_column_missing", severity="block", message=f"Bảng '{tbl}' thiếu cột bắt buộc: {missing}.", fix="Bổ sung mapping cột còn thiếu trước khi import."))
        return canonical_dir, legacy_issues, committable_tables, skipped
    return canonical_dir, block_issues, committable_tables, skipped


def commit_with_mapping(
    *,
    file_entries: list[dict[str, Any]],
    template: str,
    org_id: str,
    plan: str,
    connector: str,
    mapping_plan_id: str | None = None,
    mapping_plan_json: dict[str, Any] | None = None,
    database_url: str = "",
    sqlite_db_path: str | Path | None = None,
    allow_partial: bool = True,
    mode: str = "replace",
) -> tuple[Any, dict[str, Any]]:
    """Commit mapped data to the database.

    allow_partial=True (default): import all committable tables (those with all required
    columns mapped); skip tables with missing required/key columns without raising.
    allow_partial=False (legacy): raise ValueError on any mapping issue.
    """
    resolved_mode = _normalize_import_mode(mode)
    plan_payload, sources = load_commit_plan(
        file_entries=file_entries,
        template=template,
        org_id=org_id,
        plan=plan,
        mapping_plan_id=mapping_plan_id,
        mapping_plan_json=mapping_plan_json,
        mode=resolved_mode,
        sqlite_db_path=sqlite_db_path,
        database_url=database_url,
    )
    if resolved_mode == "append":
        tables, block_issues, committable_tables, skipped_tables = _canonical_tables_from_plan(plan_payload, sources, template)
        if block_issues:
            raise ValueError(json.dumps({"mapping_errors": block_issues}, ensure_ascii=False))
        result = commit_append_import(
            source_files=[
                SourceFileProfile(
                    file_name=source.file_name,
                    file_sha256=source.sha256,
                    file_size_bytes=source.file_size_bytes,
                    path=str(source.path),
                )
                for source in sources
            ],
            tables=tables,
            template=template,
            org_id=org_id,
            sqlite_db_path=sqlite_db_path,
            database_url=database_url,
            committable_tables=committable_tables,
            skipped_tables=skipped_tables,
        )
        if plan_payload.get("plan_id"):
            update_mapping_plan(
                str(plan_payload["plan_id"]),
                org_id=org_id,
                plan_json=plan_payload,
                status="applied",
                applied=True,
            )
        plan_payload["imported_tables"] = sorted((result.tables or {}).keys())
        plan_payload["skipped_tables"] = result.skipped_tables
        return result, plan_payload
    if resolved_mode == "replace_period":
        tables, block_issues, committable_tables, skipped_tables = _canonical_tables_from_plan(plan_payload, sources, template)
        if block_issues:
            raise ValueError(json.dumps({"mapping_errors": block_issues}, ensure_ascii=False))
        result = commit_replace_period_import(
            source_files=[
                SourceFileProfile(
                    file_name=source.file_name,
                    file_sha256=source.sha256,
                    file_size_bytes=source.file_size_bytes,
                    path=str(source.path),
                )
                for source in sources
            ],
            tables=tables,
            template=template,
            org_id=org_id,
            sqlite_db_path=sqlite_db_path,
            database_url=database_url,
            committable_tables=committable_tables,
            skipped_tables=skipped_tables,
        )
        if plan_payload.get("plan_id"):
            update_mapping_plan(
                str(plan_payload["plan_id"]),
                org_id=org_id,
                plan_json=plan_payload,
                status="applied",
                applied=True,
            )
        plan_payload["imported_tables"] = sorted((result.tables or {}).keys())
        plan_payload["skipped_tables"] = result.skipped_tables
        return result, plan_payload
    if resolved_mode == "dims_upsert":
        tables, block_issues, committable_tables, skipped_tables = _canonical_tables_from_plan(plan_payload, sources, template)
        if block_issues:
            raise ValueError(json.dumps({"mapping_errors": block_issues}, ensure_ascii=False))
        result = commit_dims_upsert(
            source_files=[
                SourceFileProfile(
                    file_name=source.file_name,
                    file_sha256=source.sha256,
                    file_size_bytes=source.file_size_bytes,
                    path=str(source.path),
                )
                for source in sources
            ],
            tables=tables,
            template=template,
            org_id=org_id,
            sqlite_db_path=sqlite_db_path,
            database_url=database_url,
            committable_tables=committable_tables,
            skipped_tables=skipped_tables,
        )
        if plan_payload.get("plan_id"):
            update_mapping_plan(
                str(plan_payload["plan_id"]),
                org_id=org_id,
                plan_json=plan_payload,
                status="applied",
                applied=True,
            )
        plan_payload["imported_tables"] = sorted((result.tables or {}).keys())
        plan_payload["skipped_tables"] = result.skipped_tables
        return result, plan_payload

    staging_dir = Path(file_entries[0]["path"]).parent / "canonical_commit"
    canonical_dir, block_issues, committable_tables, skipped_tables = materialize_canonical_dir(
        plan_payload, sources, template, staging_dir, allow_partial=allow_partial
    )

    if not allow_partial and block_issues:
        raise ValueError(json.dumps({"mapping_errors": block_issues}, ensure_ascii=False))

    if not committable_tables:
        raise ValueError(json.dumps({
            "mapping_errors": block_issues,
            "skipped_tables": skipped_tables,
            "error": "Không có bảng nào đủ điều kiện import. Bổ sung cột bắt buộc còn thiếu.",
        }, ensure_ascii=False))

    if connector == "postgres":
        result = import_excel_to_postgres(
            canonical_dir,
            database_url=database_url,
            org_id=org_id,
            template=template,
            replace=True,
            tables_to_replace=committable_tables if allow_partial else None,
        )
    else:
        if sqlite_db_path is None:
            raise ValueError("sqlite_db_path is required for SQLite import")
        result = import_excel(
            canonical_dir,
            sqlite_db_path,
            template=template,
            replace=True,
            backup=False,
            tables_to_replace=committable_tables if allow_partial else None,
        )
    if plan_payload.get("plan_id"):
        update_mapping_plan(
            str(plan_payload["plan_id"]),
            org_id=org_id,
            plan_json=plan_payload,
            status="applied",
            applied=True,
        )
    plan_payload["imported_tables"] = sorted(committable_tables)
    plan_payload["skipped_tables"] = skipped_tables
    return result, plan_payload
