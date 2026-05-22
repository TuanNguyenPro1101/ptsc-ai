from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from import_specs import EXAMPLE_ROW_SENTINEL, ImportTableSpec, build_import_table_specs

TEMPLATES_DIR = ROOT / "templates"
TEMPLATE_NAMES = (
    "heavy_industry",
    "commerce_logistics",
    "real_estate_services",
    "mechanical_manufacturing",
)


def _readme_lines(template: str, specs: tuple[ImportTableSpec, ...]) -> list[list[str]]:
    fk_lines = []
    for spec in specs:
        for fk in spec.foreign_keys:
            fk_lines.append(f"- {spec.table_name}.{fk.column_name} -> {fk.target_table}.{fk.target_column}")
    if not fk_lines:
        fk_lines.append("- Không có FK trực tiếp trong mẫu import.")

    table_rows = [
        ["", ""],
        ["Mục", "Nội dung"],
        ["Mục đích", f"Mẫu nhập dữ liệu cho workspace {template}."],
        ["Thứ tự điền", "Nhập bảng dimension trước, sau đó đến fact. Điền lần lượt từ trên xuống theo thứ tự các sheet."],
        ["Định dạng ngày", "YYYY-MM-DD. Có thể dùng ô Excel kiểu ngày, hệ thống sẽ chuẩn hoá về YYYY-MM-DD."],
        ["Định dạng số", "Nhập số thuần. Dùng dấu chấm cho thập phân. Không dùng dấu phẩy, ký hiệu tiền tệ hay dấu tách nghìn."],
        ["Cảnh báo", "Tải lên sẽ XOÁ và THAY TOÀN BỘ dữ liệu hiện có của workspace. Hãy tải lên file đầy đủ."],
        ["Dòng ví dụ", f"Các dòng có mã bắt đầu bằng {EXAMPLE_ROW_SENTINEL} chỉ là ví dụ và sẽ bị bỏ qua khi import."],
        ["Sơ đồ FK", ""],
    ]
    table_rows.extend([["", line] for line in fk_lines])
    return table_rows


def _header_comment(column) -> str:
    required_text = "Bắt buộc" if column.required else "Tuỳ chọn"
    parts = [column.label_vi or column.column_name, required_text]
    if column.format_hint:
        parts.append(column.format_hint)
    elif column.enum_values:
        parts.append(" / ".join(column.enum_values))
    return " · ".join(part for part in parts if part)


def _apply_data_validation(ws, table: ImportTableSpec) -> None:
    from openpyxl.worksheet.datavalidation import DataValidation

    for index, column in enumerate(table.columns, start=1):
        column_letter = ws.cell(row=1, column=index).column_letter
        target_range = f"{column_letter}2:{column_letter}500"
        if column.enum_values:
            options = ",".join(str(value) for value in column.enum_values)
            if len(options) <= 255:
                validation = DataValidation(type="list", formula1=f'"{options}"', allow_blank=not column.required)
                validation.error = "Giá trị không nằm trong danh sách hợp lệ."
                validation.prompt = _header_comment(column)
                ws.add_data_validation(validation)
                validation.add(target_range)
        elif column.data_type == "date":
            validation = DataValidation(type="date", operator="between", formula1="DATE(2000,1,1)", formula2="DATE(2100,12,31)", allow_blank=not column.required)
            validation.error = "Nhập ngày theo định dạng YYYY-MM-DD."
            validation.prompt = _header_comment(column)
            ws.add_data_validation(validation)
            validation.add(target_range)


def _write_data_sheet(ws, table: ImportTableSpec) -> None:
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Font, PatternFill

    header_fill = PatternFill(start_color="0F4C5C", end_color="0F4C5C", fill_type="solid")
    required_fill = PatternFill(start_color="0B6E4F", end_color="0B6E4F", fill_type="solid")
    example_fill = PatternFill(start_color="FFF7D6", end_color="FFF7D6", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")
    example_font = Font(color="7C5E10", italic=True)

    for index, column in enumerate(table.columns, start=1):
        cell = ws.cell(row=1, column=index, value=column.column_name)
        cell.fill = required_fill if column.required else header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.comment = Comment(_header_comment(column), "ORCA")
        ws.column_dimensions[cell.column_letter].width = max(len(column.column_name) + 2, 18)

        first_example = ws.cell(row=2, column=index, value=column.example_1)
        second_example = ws.cell(row=3, column=index, value=column.example_2)
        for example_cell in (first_example, second_example):
            example_cell.fill = example_fill
            example_cell.font = example_font
    ws["A2"].comment = Comment("Xoa cac dong vi du truoc khi nhap du lieu thuc.", "ORCA")
    ws.freeze_panes = "A2"
    _apply_data_validation(ws, table)


def generate_template_workbook(template: str, output_path: Path | None = None) -> Path:
    try:
        from openpyxl import Workbook
    except ImportError as exc:
        raise RuntimeError("openpyxl is required to generate templates.") from exc

    specs = build_import_table_specs(template)
    destination = output_path or (TEMPLATES_DIR / template / "excel_template.xlsx")
    destination.parent.mkdir(parents=True, exist_ok=True)

    workbook = Workbook()
    workbook.remove(workbook.active)

    readme = workbook.create_sheet(title="📖 Hướng dẫn")
    for row_index, row in enumerate(_readme_lines(template, specs), start=1):
        for column_index, value in enumerate(row, start=1):
            readme.cell(row=row_index, column=column_index, value=value)
    readme.column_dimensions["A"].width = 18
    readme.column_dimensions["B"].width = 110
    readme.freeze_panes = "A2"

    for spec in specs:
        ws = workbook.create_sheet(title=spec.table_name)
        _write_data_sheet(ws, spec)

    workbook.save(destination)
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate schema-driven Excel templates for onboarding.")
    parser.add_argument("--template", choices=TEMPLATE_NAMES, help="Generate only one template.")
    args = parser.parse_args()

    targets = (args.template,) if args.template else TEMPLATE_NAMES
    for template in targets:
        path = generate_template_workbook(template)
        print(f"Generated: {path}")


if __name__ == "__main__":
    main()
