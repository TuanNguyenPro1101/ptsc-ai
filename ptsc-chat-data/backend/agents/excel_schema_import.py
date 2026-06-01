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
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from config import settings
from data_uploader import import_excel, import_excel_to_postgres
from import_mapping_store import (
    create_mapping_plan,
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

_HEADER_SCAN_ROWS = 10
_TABLE_SCORE_THRESHOLD = 0.42
_TABLE_CONFIDENCE_THRESHOLD = 0.72
_COLUMN_CONFIDENCE_THRESHOLD = 0.6
_COLUMN_REQUIRED_THRESHOLD = 0.5

_GENERAL_COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "machine_code": ("mc", "machine", "ma may", "may", "machine code", "machine id"),
    "defect_qty": ("ng", "defect", "so loi", "loi", "scrap", "reject"),
    "actual_qty": ("actual qty", "output", "sl thuc te", "thuc te", "actual output"),
    "planned_qty": ("plan qty", "target", "sl ke hoach", "ke hoach", "plan output"),
    "downtime_minutes": ("downtime", "stop min", "thoi gian dung", "stop minutes"),
    "duration_minutes": ("downtime", "stop min", "thoi gian dung", "duration"),
    "reason_desc": ("reason", "stop reason", "ly do dung", "ly do", "mo ta su co"),
    "reason_code": ("reason code", "ma nguyen nhan", "stop code"),
    "sku": ("sku", "product", "ma hang", "ma san pham", "item code"),
    "customer_code": ("customer", "ma khach hang", "customer code", "client"),
    "order_id": ("order", "so", "ma don hang", "sales order", "so don"),
    "invoice_id": ("invoice", "hoa don", "ma hoa don"),
    "run_date": ("run date", "ngay san xuat", "production date", "ngay"),
    "incident_date": ("incident date", "ngay su co", "downtime date", "ngay"),
    "snapshot_date": ("snapshot date", "ngay snapshot", "as of date", "ngay chup"),
    "order_date": ("order date", "ngay dat hang", "sales date"),
}

_TABLE_ALIASES: dict[str, tuple[str, ...]] = {
    "fact_production_run": ("production run", "production runs", "output", "san xuat", "ca san xuat"),
    "fact_downtime": ("downtime", "downtime export", "stop time", "su co", "dung may"),
    "fact_inventory_on_hand": ("inventory", "inventory on hand", "ton kho", "stock on hand"),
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


def _detect_header_row(rows: list[list[Any]], *, template_specs: tuple[ImportTableSpec, ...]) -> int:
    known_aliases: set[str] = set()
    for spec in template_specs:
        known_aliases.update(_table_aliases(spec))
        for column in spec.columns:
            known_aliases.update(_column_aliases(spec.table_name, column.column_name, column.label_vi))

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
    template_specs: tuple[ImportTableSpec, ...],
) -> dict[str, Any]:
    header_row_index = _detect_header_row(rows, template_specs=template_specs)
    header_row = rows[header_row_index - 1] if len(rows) >= header_row_index else []
    headers = [_normalize(cell) for cell in header_row]
    normalized_headers = [header for header in headers if header]

    sample_rows: list[dict[str, Any]] = []
    primitive_types: dict[str, str] = {header: "text" for header in normalized_headers}
    values_by_header: dict[str, list[Any]] = {header: [] for header in normalized_headers}
    data_row_count = 0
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
        if len(sample_rows) < 3:
            sample_rows.append(
                {
                    key: (value.isoformat() if hasattr(value, "isoformat") and not isinstance(value, str) else value)
                    for key, value in mapped.items()
                }
            )
    for header, values in values_by_header.items():
        primitive_types[header] = _infer_type(values[:20])

    return {
        "source_sheet": source_sheet,
        "header_row_index": header_row_index,
        "row_count": data_row_count,
        "headers": normalized_headers,
        "sample_rows": sample_rows,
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


def _column_aliases(table_name: str, column_name: str, label_vi: str) -> set[str]:
    aliases = {
        _normalize(column_name),
        _normalize(column_name.replace("_", " ")),
        _normalize(label_vi),
    }
    aliases.update(_normalize(value) for value in _GENERAL_COLUMN_ALIASES.get(column_name, ()))
    if table_name == "fact_sales_order" and column_name == "status":
        aliases.update({_normalize("order status"), _normalize("trang thai don hang")})
    return {alias for alias in aliases if alias}


def _table_aliases(spec: ImportTableSpec) -> set[str]:
    aliases = {
        _normalize(spec.table_name),
        _normalize(spec.table_name.replace("_", " ")),
        _normalize(spec.purpose),
        _normalize(spec.grain),
    }
    aliases.update(_normalize(value) for value in _TABLE_ALIASES.get(spec.table_name, ()))
    return {alias for alias in aliases if alias}


def _best_column_candidates(header: str, primitive_type: str, spec: ImportTableSpec) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for column in spec.columns:
        alias_score = max(
            (_string_similarity(header, alias) for alias in _column_aliases(spec.table_name, column.column_name, column.label_vi)),
            default=0.0,
        )
        type_boost = 0.0
        if primitive_type == column.data_type:
            type_boost = 0.12
        elif primitive_type in {"integer", "number"} and column.data_type in {"integer", "number"}:
            type_boost = 0.08
        score = min(alias_score + type_boost, 1.0)
        candidates.append(
            {
                "target_column": column.column_name,
                "label_vi": column.label_vi,
                "confidence": round(score, 4),
                "required": bool(column.required),
                "data_type": column.data_type,
            }
        )
    return sorted(candidates, key=lambda item: item["confidence"], reverse=True)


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
        candidates = _best_column_candidates(header, primitive_type, spec)
        header_scores.append(candidates[0]["confidence"] if candidates else 0.0)
    matched = [score for score in header_scores if score >= 0.45]
    avg_match = sum(matched) / len(matched) if matched else 0.0
    coverage = len(matched) / max(min(len(headers), len(spec.columns)), 1)
    confidence = min(sheet_score * 0.35 + avg_match * 0.45 + coverage * 0.2, 1.0)
    return {"table_name": spec.table_name, "confidence": round(confidence, 4)}


def _run_llm_resolution(
    *,
    template: str,
    description: str,
    sheet_profile: dict[str, Any],
    table_candidates: list[dict[str, Any]],
    column_candidates: dict[str, list[dict[str, Any]]],
) -> dict[str, Any] | None:
    if len(table_candidates) < 1:
        return None
    payload = {
        "template": template,
        "description": description,
        "sheet": sheet_profile,
        "candidate_tables": table_candidates[:3],
        "candidate_columns": {
            key: value[:5]
            for key, value in column_candidates.items()
        },
    }
    try:
        raw = generate_text_sync(
            kind="import_mapping",
            system_prompt=IMPORT_SCHEMA_MAPPING_SYSTEM_PROMPT,
            user_prompt=build_import_schema_mapping_prompt(json.dumps(payload, ensure_ascii=False)),
            temperature=0,
            force_model=str(settings.SAVING_MODEL or settings.MODEL),
            max_output_tokens=800,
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


def _build_sheet_plan(
    *,
    template: str,
    description: str,
    sheet_profile: dict[str, Any],
    specs_by_table: dict[str, ImportTableSpec],
    forced_target_table: str | None = None,
    edited_column_targets: dict[str, str | None] | None = None,
    confirmation_override: bool | None = None,
) -> dict[str, Any]:
    table_candidates = sorted(
        (_score_table(sheet_profile, spec) for spec in specs_by_table.values()),
        key=lambda item: item["confidence"],
        reverse=True,
    )
    best_table = table_candidates[0] if table_candidates else {"table_name": "", "confidence": 0.0}
    if forced_target_table and forced_target_table in specs_by_table:
        best_table = next(
            (candidate for candidate in table_candidates if candidate["table_name"] == forced_target_table),
            {"table_name": forced_target_table, "confidence": 0.0},
        )
    target_table = str(best_table["table_name"] or "")
    spec = specs_by_table.get(target_table)
    headers = list(sheet_profile.get("headers") or [])

    column_candidates: dict[str, list[dict[str, Any]]] = {}
    column_mappings: list[dict[str, Any]] = []
    for header in headers:
        primitive_type = str((sheet_profile.get("primitive_types") or {}).get(header) or "text")
        candidates = _best_column_candidates(header, primitive_type, spec) if spec else []
        column_candidates[header] = candidates
        best = candidates[0] if candidates else None
        forced_target = str((edited_column_targets or {}).get(header) or "").strip()
        valid_targets = {candidate["target_column"] for candidate in candidates}
        resolved_target = forced_target if forced_target in valid_targets else None
        mapping = {
            "source_column": header,
            "target_column": (
                resolved_target
                if resolved_target is not None
                else best["target_column"] if best and best["confidence"] >= _COLUMN_REQUIRED_THRESHOLD else None
            ),
            "confidence": round(float(max(best["confidence"] if best else 0.0, 0.78) if resolved_target else (best["confidence"] if best else 0.0)), 4),
            "transform_type": primitive_type,
            "required": bool(best["required"]) if best else False,
            "decision_status": (
                "confirmed"
                if resolved_target is not None or confirmation_override is False
                else "suggested" if best and best["confidence"] >= _COLUMN_CONFIDENCE_THRESHOLD else "needs_confirmation"
            ),
            "candidate_target_columns": candidates[:5],
        }
        column_mappings.append(mapping)

    table_ambiguous = (
        (best_table["confidence"] < _TABLE_CONFIDENCE_THRESHOLD and not forced_target_table)
        or (
            not forced_target_table
            and len(table_candidates) > 1
            and best_table["confidence"] - table_candidates[1]["confidence"] < 0.08
        )
    )
    missing_required = []
    if spec:
        mapped_targets = {item["target_column"] for item in column_mappings if item["target_column"]}
        missing_required = [column.column_name for column in spec.columns if column.required and column.column_name not in mapped_targets]

    if spec and (table_ambiguous or missing_required):
        llm_resolution = _run_llm_resolution(
            template=template,
            description=description,
            sheet_profile=sheet_profile,
            table_candidates=table_candidates,
            column_candidates=column_candidates,
        )
        if isinstance(llm_resolution, dict):
            llm_table = str(llm_resolution.get("target_table") or "").strip()
            if llm_table in specs_by_table:
                target_table = llm_table
                spec = specs_by_table[target_table]
            resolved_by_source = {
                str(item.get("source_column") or "").strip(): str(item.get("target_column") or "").strip()
                for item in (llm_resolution.get("column_mappings") or [])
                if isinstance(item, dict)
            }
            for item in column_mappings:
                resolved_target = resolved_by_source.get(item["source_column"])
                valid_targets = {candidate["target_column"] for candidate in item.get("candidate_target_columns") or []}
                if resolved_target and resolved_target in valid_targets:
                    item["target_column"] = resolved_target
                    item["decision_status"] = "suggested"
                    item["confidence"] = max(float(item["confidence"] or 0.0), 0.74)

    issues: list[dict[str, Any]] = []
    ignored_columns = [item["source_column"] for item in column_mappings if not item["target_column"]]
    if table_ambiguous:
        issues.append(
            _mapping_issue(
                sheet=str(sheet_profile.get("source_sheet") or ""),
                code="table_mapping_low_confidence",
                severity="warn",
                message="ORCA chưa chắc sheet này thuộc bảng đích nào.",
                fix="Chọn lại bảng đích phù hợp trước khi commit import.",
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

    return {
        "source_sheet": str(sheet_profile.get("source_sheet") or ""),
        "target_table": target_table or None,
        "confidence": round(float(best_table["confidence"] or 0.0), 4),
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


def _canonical_tables_from_plan(plan: dict[str, Any], sources: list[SourceFile], template: str) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    tables: dict[str, list[dict[str, Any]]] = {}
    issues: list[dict[str, Any]] = []
    source_by_hash = {source.sha256: source for source in sources}
    specs_by_table = {spec.table_name: spec for spec in build_import_table_specs(template)}

    for file_plan in plan.get("files") or []:
        source = source_by_hash.get(str(file_plan.get("file_sha256") or ""))
        if source is None:
            issues.append(
                _mapping_issue(
                    sheet=str(file_plan.get("file_name") or ""),
                    code="file_checksum_missing",
                    severity="block",
                    message="Không tìm thấy file tương ứng với mapping plan đã lưu.",
                    fix="Tải lại đúng bộ file đã preview hoặc tạo preview mới.",
                )
            )
            continue
        for sheet_plan in file_plan.get("sheets") or []:
            target_table = str(sheet_plan.get("target_table") or "").strip()
            if not target_table:
                issues.append(
                    _mapping_issue(
                        sheet=str(sheet_plan.get("source_sheet") or ""),
                        code="target_table_unresolved",
                        severity="block",
                        message="Sheet này chưa được gán bảng đích.",
                        fix="Chọn bảng đích trước khi import.",
                    )
                )
                continue
            spec = specs_by_table.get(target_table)
            if spec is None:
                issues.append(
                    _mapping_issue(
                        sheet=str(sheet_plan.get("source_sheet") or ""),
                        code="target_table_invalid",
                        severity="block",
                        message=f"Bảng đích '{target_table}' không hợp lệ cho template này.",
                        fix="Chọn lại bảng đích hợp lệ.",
                    )
                )
                continue
            raw_rows = _rows_from_sheet(source, sheet_plan)
            target_rows = tables.setdefault(target_table, [])
            for row in raw_rows:
                mapped_row: dict[str, Any] = {}
                for mapping in sheet_plan.get("column_mappings") or []:
                    source_column = str(mapping.get("source_column") or "").strip()
                    target_column = str(mapping.get("target_column") or "").strip()
                    if not source_column or not target_column:
                        continue
                    if source_column in row:
                        mapped_row[target_column] = row[source_column]
                if any(value not in {None, ""} for value in mapped_row.values()):
                    target_rows.append(mapped_row)

    for spec in build_import_table_specs(template):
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
            issues.append(
                _mapping_issue(
                    sheet=spec.table_name,
                    code="duplicate_business_key_across_files",
                    severity="block",
                    message=f"Có {duplicates} dòng trùng business key trong bảng '{spec.table_name}'.",
                    fix="Tách hoặc làm sạch các dòng trùng trước khi commit import.",
                )
            )
    return tables, issues


def _write_canonical_dir(base_dir: Path, tables: dict[str, list[dict[str, Any]]], template: str) -> Path:
    specs_by_table = {spec.table_name: spec for spec in build_import_table_specs(template)}
    base_dir.mkdir(parents=True, exist_ok=True)
    for table_name, spec in specs_by_table.items():
        rows = tables.get(table_name) or []
        csv_path = base_dir / f"{table_name}.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=[column.column_name for column in spec.columns])
            writer.writeheader()
            for row in rows:
                writer.writerow({field: row.get(field, "") for field in writer.fieldnames})
    return base_dir


def _build_plan_payload(
    *,
    template: str,
    description: str,
    org_id: str,
    profiles: list[dict[str, Any]],
    edited_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    specs = build_import_table_specs(template)
    specs_by_table = {spec.table_name: spec for spec in specs}
    files_payload = []
    requires_confirmation = (
        bool(edited_plan.get("requires_mapping_confirmation"))
        if isinstance(edited_plan, dict) and "requires_mapping_confirmation" in edited_plan
        else len(profiles) > 1 or bool(description.strip())
    )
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
            )
            if sheet_plan["confidence"] < 0.95:
                requires_confirmation = True
            if any(item.get("decision_status") == "needs_confirmation" for item in sheet_plan.get("column_mappings") or []):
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
        "prompt_version": IMPORT_SCHEMA_MAPPING_PROMPT_VERSION,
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


def build_preview_payload(
    *,
    file_entries: list[dict[str, Any]],
    template: str,
    org_id: str,
    plan: str,
    description: str = "",
    provided_plan_id: str | None = None,
    edited_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    sources = _load_sources(file_entries)
    profiles = _profile_sources(sources, template)
    if provided_plan_id:
        stored = get_mapping_plan(provided_plan_id, org_id=org_id)
        if stored and not is_mapping_plan_expired(stored):
            plan_payload = _build_plan_payload(
                template=template,
                description=description or str((edited_plan or {}).get("description") or (stored["plan_json"] or {}).get("description") or ""),
                org_id=org_id,
                profiles=profiles,
                edited_plan=edited_plan or stored["plan_json"] or {},
            )
        else:
            plan_payload = _build_plan_payload(
                template=template,
                description=description,
                org_id=org_id,
                profiles=profiles,
                edited_plan=edited_plan,
            )
    else:
        plan_payload = _build_plan_payload(
            template=template,
            description=description,
            org_id=org_id,
            profiles=profiles,
            edited_plan=edited_plan,
        )

    tables, mapping_issues = _canonical_tables_from_plan(plan_payload, sources, template)
    preview_dir = _write_canonical_dir(Path(file_entries[0]["path"]).parent / "canonical_preview", tables, template)
    display_name = sources[0].file_name if len(sources) == 1 else f"{len(sources)} files"
    preview_payload = preview_import_source(
        source_path=preview_dir,
        template=template,
        file_name=display_name,
        file_size_bytes=sum(source.file_size_bytes for source in sources),
        plan=plan,
    )

    file_hashes = [
        {"file_name": source.file_name, "file_sha256": source.sha256, "file_size_bytes": source.file_size_bytes}
        for source in sources
    ]
    requires_confirmation = bool(plan_payload.get("requires_mapping_confirmation"))
    if mapping_issues:
        requires_confirmation = True

    if provided_plan_id and get_mapping_plan(provided_plan_id, org_id=org_id):
        stored = update_mapping_plan(
            provided_plan_id,
            org_id=org_id,
            plan_json=plan_payload,
            file_hashes=file_hashes,
            status="draft",
        )
    else:
        stored = create_mapping_plan(
            template_slug=template,
            file_hashes=file_hashes,
            plan_json=plan_payload,
            org_id=org_id,
            status="draft",
        )
    plan_payload["plan_id"] = stored["id"]
    update_mapping_plan(stored["id"], org_id=org_id, plan_json=plan_payload, file_hashes=file_hashes, status="draft")

    preview_payload["errors"] = _merge_preview_errors(
        mapping_issues=mapping_issues,
        preview_payload=preview_payload,
        requires_confirmation=requires_confirmation,
    )
    block_count = sum(1 for item in preview_payload["errors"] if str(item.get("severity") or "") == "block")
    warn_count = sum(1 for item in preview_payload["errors"] if str(item.get("severity") or "") != "block")
    preview_payload["summary"] = {
        "block_count": block_count,
        "warn_count": warn_count,
        "can_commit": block_count == 0 and not requires_confirmation,
    }
    preview_payload["mapping_plan_id"] = stored["id"]
    preview_payload["mapping_plan"] = plan_payload
    preview_payload["requires_mapping_confirmation"] = requires_confirmation
    preview_payload["notes"] = [
        *list(preview_payload.get("notes") or []),
        "Mapping plan được lưu theo checksum file để chống stale preview.",
    ]
    return preview_payload


def load_commit_plan(
    *,
    file_entries: list[dict[str, Any]],
    template: str,
    org_id: str,
    plan: str,
    mapping_plan_id: str | None = None,
    mapping_plan_json: dict[str, Any] | None = None,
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
        )
        plan_payload = dict(preview_payload.get("mapping_plan") or {})
        mapping_plan_id = str(preview_payload.get("mapping_plan_id") or "")
        plan_payload["plan_id"] = mapping_plan_id
    return plan_payload, sources


def materialize_canonical_dir(plan_payload: dict[str, Any], sources: list[SourceFile], template: str, base_dir: Path) -> tuple[Path, list[dict[str, Any]]]:
    tables, issues = _canonical_tables_from_plan(plan_payload, sources, template)
    return _write_canonical_dir(base_dir, tables, template), issues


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
) -> tuple[Any, dict[str, Any]]:
    plan_payload, sources = load_commit_plan(
        file_entries=file_entries,
        template=template,
        org_id=org_id,
        plan=plan,
        mapping_plan_id=mapping_plan_id,
        mapping_plan_json=mapping_plan_json,
    )
    staging_dir = Path(file_entries[0]["path"]).parent / "canonical_commit"
    canonical_dir, mapping_issues = materialize_canonical_dir(plan_payload, sources, template, staging_dir)
    if mapping_issues:
        raise ValueError(json.dumps({"mapping_errors": mapping_issues}, ensure_ascii=False))

    if connector == "postgres":
        result = import_excel_to_postgres(
            canonical_dir,
            database_url=database_url,
            org_id=org_id,
            template=template,
            replace=True,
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
        )
    if plan_payload.get("plan_id"):
        update_mapping_plan(
            str(plan_payload["plan_id"]),
            org_id=org_id,
            plan_json=plan_payload,
            status="applied",
            applied=True,
        )
    return result, plan_payload
