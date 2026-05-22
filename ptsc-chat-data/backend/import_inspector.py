from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from typing import Any

from config import settings
from import_reader import ReadImportSourceResult, read_import_source_details
from import_specs import ImportColumnSpec, ImportForeignKeySpec, ImportTableSpec, build_import_table_specs
from llm import generate_text_sync

_CURRENCY_MARKERS = {"đ", "₫", "$", "usd", "vnd", "eur"}
_STRICT_NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_THOUSANDS_DOT_RE = re.compile(r"^-?\d{1,3}(?:\.\d{3})+(?:,\d+)?$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_AI_SUMMARY_CACHE: dict[str, str] = {}


def upload_limit_bytes(plan: str) -> int | None:
    normalized = str(plan or "").strip().lower()
    if normalized in {"trial", "starter"}:
        return 50 * 1024 * 1024
    if normalized == "growth":
        return 500 * 1024 * 1024
    return None


def _issue(
    *,
    sheet: str,
    row: int | None,
    column: str | None,
    code: str,
    severity: str,
    message_vi: str,
    fix_vi: str,
) -> dict[str, Any]:
    return {
        "sheet": sheet,
        "row": row,
        "column": column,
        "code": code,
        "severity": severity,
        "message_vi": message_vi,
        "fix_vi": fix_vi,
    }


def _cell_has_value(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return True


def _normalize_date_value(value: Any) -> str | None:
    if value in {None, ""}:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if not _DATE_RE.match(text):
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def _validate_number_value(value: Any, *, integer_only: bool) -> tuple[bool, str]:
    if value in {None, ""}:
        return True, ""
    if isinstance(value, bool):
        return False, "Giá trị boolean không hợp lệ cho cột số."
    if isinstance(value, (int, float)):
        if integer_only and float(value) != int(float(value)):
            return False, "Giá trị phải là số nguyên."
        return True, ""

    text = str(value).strip()
    lowered = text.lower()
    if any(marker in lowered for marker in _CURRENCY_MARKERS) or "," in text or _THOUSANDS_DOT_RE.match(text) or " " in text:
        return False, "Dùng dấu chấm cho thập phân, không dùng dấu phẩy/ký hiệu tiền."
    if not _STRICT_NUMBER_RE.match(text):
        return False, "Giá trị phải là số thuần, không chứa ký tự khác."
    if integer_only and "." in text:
        return False, "Giá trị phải là số nguyên."
    return True, ""


def _validate_date_value(value: Any) -> tuple[bool, str]:
    if value in {None, ""}:
        return True, ""
    if _normalize_date_value(value):
        return True, ""
    text = str(value).strip()
    if "/" in text:
        return False, "Ngày phải theo định dạng YYYY-MM-DD, không dùng dd/mm hoặc mm/dd."
    return False, "Ngày phải theo định dạng YYYY-MM-DD hoặc là ô Excel kiểu ngày."


def _validate_enum_value(value: Any, column: ImportColumnSpec) -> tuple[bool, str]:
    if value in {None, ""} or not column.enum_values:
        return True, ""
    text = str(value).strip()
    if text in set(column.enum_values):
        return True, ""
    if column.enum_strict:
        return False, f"Giá trị phải thuộc tập cho phép: {', '.join(column.enum_values)}."
    return False, f"Giá trị chưa nằm trong danh sách gợi ý: {', '.join(column.enum_values)}."


def _validate_column_value(value: Any, column: ImportColumnSpec) -> tuple[bool, str]:
    enum_ok, enum_message = _validate_enum_value(value, column)
    if column.enum_values and column.enum_strict and not enum_ok:
        return False, enum_message
    if column.data_type == "date":
        return _validate_date_value(value)
    if column.data_type == "number":
        return _validate_number_value(value, integer_only=False)
    if column.data_type == "integer":
        return _validate_number_value(value, integer_only=True)
    return True, enum_message


def _summarize_tables(parsed: ReadImportSourceResult, specs: tuple[ImportTableSpec, ...]) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for spec in specs:
        parsed_table = parsed.parsed_tables.get(spec.table_name)
        rows = parsed.tables.get(spec.table_name, [])
        columns = list(parsed_table.headers) if parsed_table else [column.column_name for column in spec.columns]
        summaries.append(
            {
                "table_name": spec.table_name,
                "row_count": len(rows),
                "columns": columns,
            }
        )
    return summaries


def _issue_signature(issues: list[dict[str, Any]]) -> str:
    payload = [
        {
            "sheet": item.get("sheet"),
            "row": item.get("row"),
            "column": item.get("column"),
            "code": item.get("code"),
            "severity": item.get("severity"),
        }
        for item in issues
    ]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _build_ai_summary(issues: list[dict[str, Any]]) -> str | None:
    if not settings.IMPORT_AI_SUMMARY_ENABLED or not issues:
        return None
    signature = _issue_signature(issues)
    if signature in _AI_SUMMARY_CACHE:
        return _AI_SUMMARY_CACHE[signature]

    counts_by_sheet: dict[str, dict[str, int]] = {}
    for issue in issues:
        sheet = str(issue.get("sheet") or "")
        severity = str(issue.get("severity") or "warn")
        counts_by_sheet.setdefault(sheet, {"block": 0, "warn": 0})
        counts_by_sheet[sheet][severity] = counts_by_sheet[sheet].get(severity, 0) + 1

    user_prompt = (
        "Tom tat ngan gon bang tieng Viet trong 1-2 cau cho bao cao kiem tra file import Excel.\n"
        "Chi duoc tom tat muc do va vi tri loi, khong duoc sua lai noi dung loi, khong dua cach sua chi tiet.\n"
        f"Du lieu quyet dinh:\n{json.dumps(counts_by_sheet, ensure_ascii=False, sort_keys=True)}"
    )
    try:
        summary = generate_text_sync(
            kind="import_summary",
            system_prompt="Ban chi tom tat than thien, trung lap toi thieu, giu nguyen y nghia bao cao deterministic.",
            user_prompt=user_prompt,
            temperature=0,
            force_model=settings.MODEL,
            max_output_tokens=120,
        ).strip()
    except Exception:
        return None
    if not summary:
        return None
    _AI_SUMMARY_CACHE[signature] = summary
    return summary


def _composite_key(values: dict[str, Any], columns: tuple[str, ...]) -> str:
    return "|".join(str(values.get(column) or "").strip() for column in columns)


def inspect_import_source(
    *,
    source_path: str | Any,
    template: str,
    file_name: str,
    file_size_bytes: int,
    plan: str,
) -> dict[str, Any]:
    limit = upload_limit_bytes(plan)
    if limit is not None and int(file_size_bytes or 0) > limit:
        raise ValueError(
            f"Uploaded file exceeds the {limit // (1024 * 1024)} MB limit for plan '{plan}'."
        )

    specs = build_import_table_specs(template)
    parsed = read_import_source_details(source_path, template=template)
    spec_map = {spec.table_name: spec for spec in specs}
    issues: list[dict[str, Any]] = []

    pk_sets: dict[str, set[str]] = {}
    for spec in specs:
        values = set()
        if spec.key_columns:
            for row in parsed.tables.get(spec.table_name, []):
                cell = _composite_key(row, spec.key_columns)
                if cell:
                    values.add(cell)
        pk_sets[spec.table_name] = values

    for spec in specs:
        parsed_table = parsed.parsed_tables.get(spec.table_name)
        headers = set(parsed_table.headers) if parsed_table else set()
        if parsed_table is None or not parsed_table.rows:
            issues.append(
                _issue(
                    sheet=spec.table_name,
                    row=None,
                    column=None,
                    code="sheet_empty",
                    severity="warn",
                    message_vi="Sheet chưa có dòng dữ liệu thực.",
                    fix_vi="Điền dữ liệu thật hoặc giữ sheet trống nếu chưa import bảng này.",
                )
            )
            continue

        for unknown_column in parsed_table.unknown_columns:
            issues.append(
                _issue(
                    sheet=parsed_table.sheet_name,
                    row=1,
                    column=unknown_column,
                    code="unknown_column",
                    severity="warn",
                    message_vi=f"Cột '{unknown_column}' không nằm trong mẫu import và sẽ bị bỏ qua.",
                    fix_vi="Xóa cột này hoặc đổi tên cột theo đúng header của mẫu.",
                )
            )

        seen_pk: set[str] = set()
        columns_by_name = {column.column_name: column for column in spec.columns}
        for row in parsed_table.rows:
            if row.is_example:
                issues.append(
                    _issue(
                        sheet=parsed_table.sheet_name,
                        row=row.row_number,
                        column=spec.example_key_column,
                        code="example_row_present",
                        severity="warn",
                        message_vi="File vẫn còn dòng ví dụ của mẫu.",
                        fix_vi="Xóa toàn bộ dòng ví dụ có mã bắt đầu bằng __VD__ trước khi import.",
                    )
                )
                continue

            row_has_data = any(_cell_has_value(value) for value in row.values.values())
            if not row_has_data:
                continue

            if spec.key_columns:
                pk_value = _composite_key(row.values, spec.key_columns)
                if pk_value:
                    if pk_value in seen_pk:
                        issues.append(
                            _issue(
                                sheet=parsed_table.sheet_name,
                                row=row.row_number,
                                column=spec.example_key_column,
                                code="duplicate_pk",
                                severity="block",
                                message_vi=f"Trùng khóa chính '{pk_value}' trong cùng sheet.",
                                fix_vi="Đảm bảo mỗi dòng có mã duy nhất ở cột khóa chính.",
                            )
                        )
                    seen_pk.add(pk_value)

            for column in spec.columns:
                value = row.values.get(column.column_name)
                if column.required and not _cell_has_value(value):
                    issues.append(
                        _issue(
                            sheet=parsed_table.sheet_name,
                            row=row.row_number,
                            column=column.column_name,
                            code="required_missing",
                            severity="block",
                            message_vi=f"Thiếu dữ liệu bắt buộc ở cột '{column.column_name}'.",
                            fix_vi="Điền giá trị cho ô bắt buộc này hoặc xóa cả dòng nếu không dùng.",
                        )
                    )
                    continue
                valid, message = _validate_column_value(value, column)
                if not valid:
                    severity = "block" if column.enum_strict or column.data_type in {"date", "number", "integer"} else "warn"
                    issues.append(
                        _issue(
                            sheet=parsed_table.sheet_name,
                            row=row.row_number,
                            column=column.column_name,
                            code="invalid_value",
                            severity=severity,
                            message_vi=message or f"Giá trị không hợp lệ ở cột '{column.column_name}'.",
                            fix_vi=(
                                f"Nhập lại theo định dạng: {column.format_hint}."
                                if column.format_hint
                                else "Sửa lại giá trị theo đúng định dạng của cột."
                            ),
                        )
                    )

            for fk in spec.foreign_keys:
                value = str(row.values.get(fk.column_name) or "").strip()
                if not value:
                    continue
                if value not in pk_sets.get(fk.target_table, set()):
                    issues.append(
                        _issue(
                            sheet=parsed_table.sheet_name,
                            row=row.row_number,
                            column=fk.column_name,
                            code="fk_missing",
                            severity="block",
                            message_vi=(
                                f"Giá trị '{value}' không tìm thấy trong sheet '{fk.target_table}' "
                                f"(cột '{fk.target_column}')."
                            ),
                            fix_vi="Điền đúng mã tham chiếu hoặc thêm dòng tương ứng ở sheet dimension liên quan.",
                        )
                    )

        missing_headers = [
            column.column_name
            for column in spec.columns
            if column.required and column.column_name not in headers
        ]
        for column_name in missing_headers:
            issues.append(
                _issue(
                    sheet=parsed_table.sheet_name,
                    row=1,
                    column=column_name,
                    code="missing_header",
                    severity="block",
                    message_vi=f"Thiếu cột bắt buộc '{column_name}' trên header.",
                    fix_vi="Tải lại file mẫu mới nhất hoặc thêm lại đúng tên cột ở hàng header.",
                )
            )

    for sheet_name in parsed.unknown_sheets:
        issues.append(
            _issue(
                sheet=sheet_name,
                row=None,
                column=None,
                code="unknown_sheet",
                severity="warn",
                message_vi=f"Sheet '{sheet_name}' không nằm trong mẫu import và sẽ bị bỏ qua.",
                fix_vi="Xóa sheet này hoặc chuyển dữ liệu vào đúng sheet của mẫu.",
            )
        )

    block_count = sum(1 for issue in issues if issue["severity"] == "block")
    warn_count = sum(1 for issue in issues if issue["severity"] == "warn")
    ai_summary = _build_ai_summary(issues)
    notes = [
        "Preview mode chỉ kiểm tra file, chưa ghi dữ liệu vào workspace.",
        "Upload sẽ xóa và thay toàn bộ dữ liệu hiện có của workspace khi commit.",
    ]
    if warn_count:
        notes.append("Cảnh báo không chặn import, nhưng nên xử lý trước để tránh dữ liệu thiếu hoặc bị bỏ qua.")
    return {
        "file_name": file_name,
        "file_size_bytes": int(file_size_bytes or 0),
        "template_slug": template,
        "plan": plan,
        "supported": True,
        "table_summaries": _summarize_tables(parsed, specs),
        "missing_tables": [spec.table_name for spec in specs if spec.table_name not in parsed.parsed_tables],
        "errors": issues,
        "notes": notes,
        "ai_summary": ai_summary,
        "summary": {
            "block_count": block_count,
            "warn_count": warn_count,
            "can_commit": block_count == 0,
        },
    }
