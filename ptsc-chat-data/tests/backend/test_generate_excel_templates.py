from __future__ import annotations

import sys
from pathlib import Path

from openpyxl import load_workbook

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from import_specs import EXAMPLE_ROW_SENTINEL, build_import_table_specs
from scripts.generate_excel_templates import generate_template_workbook


def test_generate_excel_template_matches_import_specs(tmp_path) -> None:
    output_path = tmp_path / "heavy_template.xlsx"
    generated = generate_template_workbook("heavy_industry", output_path=output_path)
    specs = build_import_table_specs("heavy_industry")

    workbook = load_workbook(generated)
    try:
        assert workbook.sheetnames[0] == "📖 Hướng dẫn"
        readme = workbook["📖 Hướng dẫn"]
        readme_values = [str(readme["B7"].value or ""), str(readme["B8"].value or "")]
        assert "XOÁ và THAY TOÀN BỘ" in readme_values[0]
        assert EXAMPLE_ROW_SENTINEL in readme_values[1]

        for spec in specs:
            sheet = workbook[spec.table_name]
            headers = [str(sheet.cell(row=1, column=index).value or "") for index in range(1, len(spec.columns) + 1)]
            assert headers == [column.column_name for column in spec.columns]
            assert sheet["A1"].comment is not None
            if spec.example_key_column:
                assert str(sheet["A2"].value).startswith(EXAMPLE_ROW_SENTINEL)
    finally:
        workbook.close()


def test_template_examples_use_industry_specific_sentinel_values() -> None:
    for template in (
        "heavy_industry",
        "commerce_logistics",
        "real_estate_services",
        "mechanical_manufacturing",
    ):
        specs = build_import_table_specs(template)
        sentinel_examples = [
            str(spec.columns[0].example_1)
            for spec in specs
            if spec.columns and str(spec.columns[0].example_1).startswith(EXAMPLE_ROW_SENTINEL)
        ]
        assert sentinel_examples
        assert all(example not in {"__VD__001", "__VD__002"} for example in sentinel_examples)
