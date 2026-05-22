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
            assert "Ý nghĩa:" in str(sheet["A1"].comment.text or "")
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


def test_template_examples_have_no_generic_vi_du_placeholders() -> None:
    for template in (
        "heavy_industry",
        "commerce_logistics",
        "real_estate_services",
        "mechanical_manufacturing",
    ):
        specs = build_import_table_specs(template)
        for spec in specs:
            for column in spec.columns:
                assert column.example_1 != "Ví dụ A"
                assert column.example_2 != "Ví dụ B"


def test_mechanical_fact_examples_follow_dimension_examples() -> None:
    specs = {spec.table_name: spec for spec in build_import_table_specs("mechanical_manufacturing")}
    machine_examples = {
        column.column_name: (column.example_1, column.example_2)
        for column in specs["dim_machine"].columns
    }
    product_examples = {
        column.column_name: (column.example_1, column.example_2)
        for column in specs["dim_product"].columns
    }
    customer_examples = {
        column.column_name: (column.example_1, column.example_2)
        for column in specs["dim_customer"].columns
    }
    run_examples = {
        column.column_name: (column.example_1, column.example_2)
        for column in specs["fact_production_run"].columns
    }
    order_examples = {
        column.column_name: (column.example_1, column.example_2)
        for column in specs["fact_sales_order"].columns
    }

    assert run_examples["machine_code"] == machine_examples["machine_code"]
    assert run_examples["sku"] == product_examples["sku"]
    assert order_examples["sku"] == product_examples["sku"]
    assert order_examples["customer_code"] == customer_examples["customer_code"]
