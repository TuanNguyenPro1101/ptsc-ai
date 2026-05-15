from __future__ import annotations

from pathlib import Path
from typing import Any

from data_uploader import _get_contract, _source_schema, read_import_source


def upload_limit_bytes(plan: str) -> int | None:
    normalized = str(plan or "").strip().lower()
    if normalized in {"trial", "starter"}:
        return 50 * 1024 * 1024
    if normalized == "growth":
        return 500 * 1024 * 1024
    return None


def _validate_schema(template: str, schema: dict[str, list[str]]) -> list[str]:
    try:
        contract = _get_contract(template)
        from fna_data_contract import validate_fna_excel_schema
        if template == "heavy_industry" or not hasattr(contract, "__iter__"):
            return validate_fna_excel_schema(schema)
    except Exception:
        return []
    return []


def preview_import_source(
    *,
    source_path: str | Path,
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

    tables = read_import_source(source_path, template=template)
    schema = _source_schema(tables)
    contract = _get_contract(template)
    expected_tables = [str(item.name) for item in contract] if hasattr(contract, "__iter__") else list(schema.keys())
    errors = _validate_schema(template, schema)

    table_summaries = []
    for table_name, rows in tables.items():
        columns = sorted({str(column) for row in rows for column in row.keys()})
        table_summaries.append(
            {
                "table_name": table_name,
                "row_count": len(rows),
                "columns": columns,
            }
        )

    missing_tables = [table for table in expected_tables if table not in tables]
    notes = [
        "Preview mode only validates shape and limits; it does not mutate tenant data.",
        "Full import wiring can later reuse the same template-aware parser.",
    ]
    if errors:
        notes.append("Full import would still require additional tables/fields: " + "; ".join(errors))
    if missing_tables:
        notes.append("Missing tables in preview: " + ", ".join(missing_tables))

    return {
        "file_name": file_name,
        "file_size_bytes": int(file_size_bytes or 0),
        "template_slug": template,
        "plan": plan,
        "supported": bool(table_summaries),
        "table_summaries": table_summaries,
        "missing_tables": missing_tables,
        "errors": errors,
        "notes": notes,
    }
