import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from insight import _sanitize_insight_text_payload
from units import build_unit_metadata, format_value_for_column


def test_unit_metadata_covers_currency_ratio_and_count() -> None:
    rows = [
        {
            "revenue": 50_490_000,
            "progress_gap": 0.15,
            "project_count": 7,
        }
    ]
    metadata = build_unit_metadata(rows, ["revenue", "progress_gap", "project_count"])

    assert metadata["revenue"].family == "currency_vnd"
    assert metadata["revenue"].display_value == "50,49 triệu đồng"
    assert metadata["progress_gap"].family == "ratio"
    assert metadata["progress_gap"].display_value == "15,00%"
    assert metadata["project_count"].family == "count"


def test_insight_sanitizer_rewrites_wrong_currency_unit() -> None:
    rows = [{"project_name": "A", "revenue": 50_490_000}]
    payload = {
        "summary": "A đạt 50.49 tỷ doanh thu.",
        "trends": ["Doanh thu 50,49 tỷ là cao nhất."],
        "anomalies": [],
        "causes": [],
        "actions": [{"title": "Kiểm tra mốc 50.49 tỷ", "type": "task", "priority": "low"}],
    }

    sanitized = _sanitize_insight_text_payload(payload, {"revenue": "doanh thu"}, rows, ["project_name", "revenue"])

    assert "50,49 triệu đồng" in sanitized["summary"]
    assert "50,49 triệu đồng" in sanitized["trends"][0]
    assert "50,49 triệu đồng" in sanitized["actions"][0]["title"]
    assert format_value_for_column("revenue", 50_490_000) == "50,49 triệu đồng"
