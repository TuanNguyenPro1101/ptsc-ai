from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from import_specs import EXAMPLE_ROW_SENTINEL, build_import_table_specs


@dataclass(frozen=True)
class ParsedImportRow:
    row_number: int
    values: dict[str, Any]
    is_example: bool = False


@dataclass(frozen=True)
class ParsedImportTable:
    table_name: str
    sheet_name: str
    headers: tuple[str, ...]
    rows: tuple[ParsedImportRow, ...]
    unknown_columns: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReadImportSourceResult:
    tables: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    parsed_tables: dict[str, ParsedImportTable] = field(default_factory=dict)
    unknown_sheets: tuple[str, ...] = ()


def _normalize_column(value: Any) -> str:
    return str(value or "").strip().lower().replace(" ", "_")


def _normalize_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        _normalize_column(key): value
        for key, value in row.items()
        if _normalize_column(key)
    }


def _is_example_row(pk_value: Any) -> bool:
    return str(pk_value or "").strip().upper().startswith(EXAMPLE_ROW_SENTINEL)


def _read_csv(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return [_normalize_row(row) for row in csv.DictReader(handle)]


def read_import_source_details(
    source_path: str | Path,
    *,
    template: str,
) -> ReadImportSourceResult:
    specs = {spec.table_name: spec for spec in build_import_table_specs(template)}
    supported_tables = tuple(specs.keys())
    path = Path(source_path)

    if path.is_dir():
        tables: dict[str, list[dict[str, Any]]] = {}
        parsed_tables: dict[str, ParsedImportTable] = {}
        for table_name, spec in specs.items():
            csv_path = path / f"{table_name}.csv"
            if not csv_path.exists():
                continue
            rows = _read_csv(csv_path)
            pk_column = spec.example_key_column
            parsed_rows = tuple(
                ParsedImportRow(
                    row_number=index + 2,
                    values=row,
                    is_example=_is_example_row(row.get(pk_column)) if pk_column else False,
                )
                for index, row in enumerate(rows)
                if any(value not in {None, ""} for value in row.values())
            )
            tables[table_name] = [dict(row.values) for row in parsed_rows if not row.is_example]
            parsed_tables[table_name] = ParsedImportTable(
                table_name=table_name,
                sheet_name=table_name,
                headers=tuple(rows[0].keys()) if rows else tuple(column.column_name for column in spec.columns),
                rows=parsed_rows,
            )
        return ReadImportSourceResult(tables=tables, parsed_tables=parsed_tables)

    suffix = path.suffix.lower()
    if suffix == ".csv":
        table_name = _normalize_column(path.stem)
        if table_name not in supported_tables:
            raise ValueError(f"CSV filename must be one of: {', '.join(supported_tables)}")
        rows = _read_csv(path)
        spec = specs[table_name]
        pk_column = spec.example_key_column
        parsed_rows = tuple(
            ParsedImportRow(
                row_number=index + 2,
                values=row,
                is_example=_is_example_row(row.get(pk_column)) if pk_column else False,
            )
            for index, row in enumerate(rows)
            if any(value not in {None, ""} for value in row.values())
        )
        return ReadImportSourceResult(
            tables={table_name: [dict(row.values) for row in parsed_rows if not row.is_example]},
            parsed_tables={
                table_name: ParsedImportTable(
                    table_name=table_name,
                    sheet_name=table_name,
                    headers=tuple(rows[0].keys()) if rows else tuple(column.column_name for column in spec.columns),
                    rows=parsed_rows,
                )
            },
        )

    if suffix not in {".xlsx", ".xlsm"}:
        raise ValueError("Import source must be a .xlsx/.xlsm file, a .csv file, or a directory of CSV files.")

    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise RuntimeError("Excel import requires openpyxl. Install backend requirements first.") from exc

    workbook = load_workbook(path, read_only=True, data_only=True)
    tables: dict[str, list[dict[str, Any]]] = {}
    parsed_tables: dict[str, ParsedImportTable] = {}
    unknown_sheets: list[str] = []
    try:
        for sheet_name in workbook.sheetnames:
            table_name = _normalize_column(sheet_name)
            if table_name not in supported_tables:
                unknown_sheets.append(sheet_name)
                continue
            spec = specs[table_name]
            sheet = workbook[sheet_name]
            rows = sheet.iter_rows(values_only=True)
            headers = tuple(_normalize_column(cell) for cell in next(rows, []))
            if not any(headers):
                parsed_tables[table_name] = ParsedImportTable(
                    table_name=table_name,
                    sheet_name=sheet_name,
                    headers=tuple(column.column_name for column in spec.columns),
                    rows=(),
                )
                tables[table_name] = []
                continue
            allowed_headers = {column.column_name for column in spec.columns}
            unknown_columns = tuple(header for header in headers if header and header not in allowed_headers)
            parsed_rows_list: list[ParsedImportRow] = []
            filtered_rows: list[dict[str, Any]] = []
            for row_offset, values in enumerate(rows, start=2):
                raw = {
                    headers[index]: value
                    for index, value in enumerate(values)
                    if index < len(headers) and headers[index]
                }
                if not any(value not in {None, ""} for value in raw.values()):
                    continue
                normalized = _normalize_row(raw)
                is_example = _is_example_row(normalized.get(spec.example_key_column)) if spec.example_key_column else False
                parsed = ParsedImportRow(
                    row_number=row_offset,
                    values=normalized,
                    is_example=is_example,
                )
                parsed_rows_list.append(parsed)
                if not is_example:
                    filtered_rows.append(normalized)
            parsed_tables[table_name] = ParsedImportTable(
                table_name=table_name,
                sheet_name=sheet_name,
                headers=headers,
                rows=tuple(parsed_rows_list),
                unknown_columns=unknown_columns,
            )
            tables[table_name] = filtered_rows
    finally:
        workbook.close()
    return ReadImportSourceResult(
        tables=tables,
        parsed_tables=parsed_tables,
        unknown_sheets=tuple(unknown_sheets),
    )
