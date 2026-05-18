"""Generate an empty Excel template workbook for a given industry template.

Usage:
    python scripts/generate_excel_template.py heavy_industry
    python scripts/generate_excel_template.py heavy_industry --output /tmp/my_template.xlsx

Output: templates/<name>/excel_template.xlsx (or --output path) with one sheet per
data table, each sheet having the required column headers (no data rows).

Requires: openpyxl  (already in backend requirements.txt)
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES_DIR = ROOT / "templates"
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _load_contract(template_name: str):
    contract_path = TEMPLATES_DIR / template_name / "data_contract.py"
    if not contract_path.exists():
        raise FileNotFoundError(f"No data_contract.py found at {contract_path}")

    mod_name = f"contract_{template_name}"
    spec = importlib.util.spec_from_file_location(mod_name, contract_path)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]

    for attr in ("HEAVY_INDUSTRY_IMPORT_CONTRACT", "IMPORT_CONTRACT", "FNA_EXCEL_IMPORT_CONTRACT", "MECHANICAL_MANUFACTURING_IMPORT_CONTRACT", "COMMERCE_LOGISTICS_IMPORT_CONTRACT", "REAL_ESTATE_SERVICES_IMPORT_CONTRACT"):
        if hasattr(module, attr):
            return getattr(module, attr)

    raise AttributeError(f"data_contract.py in '{template_name}' has no recognised contract attribute")


# Column hints — extra columns beyond required_fields that improve usability.
_EXTRA_COLUMNS: dict[str, list[str]] = {
    "dim_business_unit": ["unit_code", "operation_zone", "manager_name", "established_date"],
    "dim_customer": ["customer_type", "industry_segment", "country"],
    "dim_project": ["project_type", "start_date", "end_date", "planned_progress"],
    "dim_contract": ["contract_type", "contract_value", "signed_date", "status", "contract_currency"],
    "fact_project_finance": ["date", "revenue", "cost", "actual_progress"],
    "fact_contract_billing": ["billing_date", "billed_value", "contract_value", "invoice_number", "billing_currency"],
    "fact_ar_aging": ["as_of_date", "bucket", "amount"],
}


def generate_excel_template(template_name: str, output_path: Path | None = None) -> Path:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
    except ImportError:
        print("ERROR: openpyxl is required. Run: pip install openpyxl", file=sys.stderr)
        sys.exit(1)

    contract = _load_contract(template_name)
    dest = output_path or (TEMPLATES_DIR / template_name / "excel_template.xlsx")
    dest.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    wb.remove(wb.active)  # remove default empty sheet

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="2563EB", end_color="2563EB", fill_type="solid")
    required_fill = PatternFill(start_color="1E40AF", end_color="1E40AF", fill_type="solid")

    for table in contract:
        ws = wb.create_sheet(title=table.name)
        required = set(table.required_fields)
        extra = [c for c in _EXTRA_COLUMNS.get(table.name, []) if c not in required]
        all_cols = list(table.required_fields) + extra

        for col_idx, col_name in enumerate(all_cols, start=1):
            cell = ws.cell(row=1, column=col_idx, value=col_name)
            cell.font = header_font
            cell.fill = required_fill if col_name in required else header_fill
            cell.alignment = Alignment(horizontal="center")
            ws.column_dimensions[cell.column_letter].width = max(len(col_name) + 4, 14)

        # Add a comment row as a guide (row 2 = grey hint text)
        hint_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
        hint_font = Font(italic=True, color="64748B", size=9)
        for col_idx, col_name in enumerate(all_cols, start=1):
            hint = "(required)" if col_name in required else "(optional)"
            cell = ws.cell(row=2, column=col_idx, value=hint)
            cell.font = hint_font
            cell.fill = hint_fill
            cell.alignment = Alignment(horizontal="center")

        # Freeze the header row
        ws.freeze_panes = "A3"

    wb.save(dest)
    print(f"Generated: {dest}")
    return dest


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Excel import template for an industry template")
    parser.add_argument("template", help="Template name (e.g. heavy_industry)")
    parser.add_argument("--output", "-o", help="Output file path (default: templates/<name>/excel_template.xlsx)")
    args = parser.parse_args()

    output = Path(args.output) if args.output else None
    generate_excel_template(args.template, output)


if __name__ == "__main__":
    main()
