import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import insight
from semantic import FIELD_METADATA, field_label, field_labels


def test_chart_description_uses_business_labels() -> None:
    rows = [
        {"contract_name": "HD-01", "billing_gap": 1200},
        {"contract_name": "HD-02", "billing_gap": 2200},
    ]
    labels_map = field_labels(["contract_name", "billing_gap"])

    description = insight._build_chart_description(
        chart_type="bar",
        x_key="contract_name",
        y_keys=["billing_gap"],
        rows=rows,
        labels_map=labels_map,
    )

    assert "contract_name" not in description
    assert "billing_gap" not in description
    assert "tên hợp đồng" in description
    assert "giá trị chưa thanh toán" in description


def test_sanitize_chart_replaces_technical_names_in_title_and_description() -> None:
    rows = [
        {"contract_name": "HD-01", "billing_gap": 1200},
        {"contract_name": "HD-02", "billing_gap": 2200},
    ]
    labels_map = field_labels(["contract_name", "billing_gap"])

    chart = insight._sanitize_chart(
        {
            "type": "bar",
            "x_key": "contract_name",
            "y_keys": ["billing_gap"],
            "title": "So sánh contract_name theo billing_gap",
            "description": "Biểu đồ billing_gap theo contract_name",
            "colors": ["#1E3A5F"],
        },
        columns=["contract_name", "billing_gap"],
        numeric_cols=["billing_gap"],
        rows=rows,
        labels_map=labels_map,
    )

    assert chart is not None
    assert "contract_name" not in chart.title
    assert "billing_gap" not in chart.title
    assert "contract_name" not in chart.description
    assert "billing_gap" not in chart.description


def test_insight_text_payload_replaces_technical_names() -> None:
    labels_map = field_labels(["contract_name", "billing_gap"])
    payload = {
        "summary": "contract_name có billing_gap cao",
        "trends": ["billing_gap tăng ở contract_name"],
        "anomalies": ["contract_name vượt ngưỡng billing_gap"],
        "causes": ["billing_gap dồn vào contract_name"],
        "actions": [{"title": "Theo dõi billing_gap của contract_name", "type": "task", "priority": "high"}],
        "confidence": 0.8,
        "data_sources": ["dim_contract"],
    }

    sanitized = insight._sanitize_insight_text_payload(payload, labels_map)

    text_fields = [
        sanitized["summary"],
        *sanitized["trends"],
        *sanitized["anomalies"],
        *sanitized["causes"],
        sanitized["actions"][0]["title"],
    ]

    assert all("contract_name" not in text for text in text_fields)
    assert all("billing_gap" not in text for text in text_fields)


def test_field_label_humanizes_unknown_snake_case_fields() -> None:
    assert field_label("project_value") == "giá trị dự án"
    assert field_label("contract_count") == "số lượng hợp đồng"
    assert field_label("actual_progress_avg") == "tiến độ thực tế trung bình"
    assert field_label("planned_progress") == "tiến độ kế hoạch"


def test_chart_description_uses_generalized_labels_for_unknown_fields() -> None:
    rows = [
        {
            "project_name": "Dự án A",
            "project_value": 36_950_000,
            "contract_count": 6,
            "actual_progress_avg": 0.58,
            "planned_progress": 0.95,
        },
        {
            "project_name": "Dự án B",
            "project_value": 45_460_000,
            "contract_count": 7,
            "actual_progress_avg": 0.96,
            "planned_progress": 0.58,
        },
    ]
    labels_map = field_labels(["project_name", "project_value", "contract_count", "actual_progress_avg", "planned_progress"])

    description_1 = insight._build_chart_description(
        chart_type="bar",
        x_key="project_name",
        y_keys=["project_value", "contract_count"],
        rows=rows,
        labels_map=labels_map,
    )
    description_2 = insight._build_chart_description(
        chart_type="line",
        x_key="project_name",
        y_keys=["actual_progress_avg", "planned_progress"],
        rows=rows,
        labels_map=labels_map,
    )

    assert "project_value" not in description_1
    assert "contract_count" not in description_1
    assert "actual_progress_avg" not in description_2
    assert "planned_progress" not in description_2
    assert "giá trị dự án" in description_1
    assert "số lượng hợp đồng" in description_1
    assert "tiến độ thực tế trung bình" in description_2
    assert "tiến độ kế hoạch" in description_2


def test_field_labels_stay_consistent_with_metadata_for_named_dimensions() -> None:
    labels_map = field_labels(["customer_name", "vendor_name", "asset_name", "contract_progress"])

    assert labels_map["customer_name"] == FIELD_METADATA["customer_name"]["label"]
    assert labels_map["vendor_name"] == FIELD_METADATA["vendor_name"]["label"]
    assert labels_map["asset_name"] == FIELD_METADATA["asset_name"]["label"]
    assert labels_map["contract_progress"] == FIELD_METADATA["contract_progress"]["label"]
