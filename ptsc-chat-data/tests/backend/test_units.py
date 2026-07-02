import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import insight
from insight import _sanitize_insight_text_payload
from semantic import field_labels
from units import build_metric_unit, build_unit_metadata, format_value_for_column


def test_unit_metadata_covers_currency_ratio_and_count() -> None:
    rows = [
        {
            "revenue": 50_490_000,
            "progress_gap": 0.15,
            "project_count": 7,
            "contract_id": "CT-001",
            "revenue_share_pct": 5.89,
        }
    ]
    metadata = build_unit_metadata(rows, ["revenue", "progress_gap", "project_count", "contract_id", "revenue_share_pct"])

    assert metadata["revenue"].family == "currency_vnd"
    assert metadata["revenue"].display_value == "50,49 triệu đồng"
    assert metadata["revenue"].raw_display_value == "50,490,000"
    assert metadata["progress_gap"].family == "ratio"
    assert metadata["progress_gap"].display_value == "15,00%"
    assert metadata["progress_gap"].raw_display_value == "15%"
    assert metadata["project_count"].family == "count"
    assert metadata["contract_id"].family == "identifier"
    assert metadata["contract_id"].raw_text == "CT-001"
    assert metadata["revenue_share_pct"].family == "percentage"
    assert metadata["revenue_share_pct"].display_value == "5,89%"
    assert metadata["revenue_share_pct"].already_scaled is True


def test_unit_formatting_handles_percentage_points_and_real_estate_currency_metrics() -> None:
    otd = build_metric_unit("otd_pct", 75.0)
    delivery = build_metric_unit("on_time_delivery_pct", 92.3)
    oee = build_metric_unit("oee", 0.87)
    revpar = build_metric_unit("revpar", 1_200_000)

    assert otd.family == "percentage"
    assert otd.display_value == "75,00%"
    assert otd.already_scaled is True

    assert delivery.family == "percentage"
    assert delivery.display_value == "92,30%"
    assert delivery.already_scaled is True

    assert oee.family == "ratio"
    assert oee.display_value == "87,00%"
    assert oee.already_scaled is False

    assert revpar.family == "currency_vnd"
    assert revpar.display_value == "1,20 triệu đồng"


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


def test_insight_sanitizer_formats_raw_currency_and_ratio_text() -> None:
    rows = [
        {"customer_name": "PTSC Marine 8", "revenue": 275_585_930.83, "margin": 0.1849, "revenue_share_pct": 5.89},
        {"customer_name": "PTSC Marine 28", "revenue": 265_598_045.04, "margin": 0.215, "revenue_share_pct": 5.68},
        {"customer_name": "PVEP 15", "revenue": 257_995_959.49, "margin": 0.2168, "revenue_share_pct": 5.52},
    ]
    payload = {
        "summary": "PTSC Marine 8 đạt 275585930.83, PTSC Marine 28 đạt 265598045.04; tỷ trọng 5.89%.",
        "trends": ["Biên độ chênh lệch nhỏ: từ 257995959.49 đến 275585930.83."],
        "anomalies": [],
        "causes": ["Biên lợi nhuận 0.215 và 0.2168 cao hơn 0.1849; thấp hơn 17589971.34."],
        "actions": [],
    }

    sanitized = _sanitize_insight_text_payload(
        payload,
        {"customer_name": "khách hàng", "revenue": "doanh thu", "margin": "biên lợi nhuận", "revenue_share_pct": "tỷ trọng doanh thu"},
        rows,
        ["customer_name", "revenue", "margin", "revenue_share_pct"],
    )

    assert "275,585,930.83" in sanitized["summary"]
    assert "265,598,045.04" in sanitized["summary"]
    assert "5.89%" in sanitized["summary"]
    assert "257,995,959.49 đến 275,585,930.83" in sanitized["trends"][0]
    assert "21.5%" in sanitized["causes"][0]
    assert "21.68%" in sanitized["causes"][0]
    assert "18.49%" in sanitized["causes"][0]
    assert "17,589,971.34" in sanitized["causes"][0]


def test_insight_sanitizer_formats_localized_ratio_and_currency_text() -> None:
    rows = [
        {"customer_name": "PTSC Marine 8", "revenue": 275_585_930.83, "margin": 0.1849},
    ]
    payload = {
        "summary": "PTSC Marine 8 đạt 275.585.930,83 và biên lợi nhuận 0,1849.",
        "trends": [],
        "anomalies": [],
        "causes": [],
        "actions": [],
    }

    sanitized = _sanitize_insight_text_payload(
        payload,
        {"customer_name": "khách hàng", "revenue": "doanh thu", "margin": "biên lợi nhuận"},
        rows,
        ["customer_name", "revenue", "margin"],
    )

    assert "275,585,930.83" in sanitized["summary"]
    assert "18.49%" in sanitized["summary"]
    assert "275.585.930,83" not in sanitized["summary"]
    assert "0,1849" not in sanitized["summary"]


def test_insight_sanitizer_does_not_inject_ratio_into_currency_prefix() -> None:
    rows = [
        {
            "project_name": "Phát triển Lô B 29",
            "profit": 1_876_763.30,
            "margin": 0.9604,
        }
    ]
    payload = {
        "summary": "Phát triển Lô B 29 (1,876,763.30; 24.39%).",
        "trends": ["Biên lợi nhuận đạt 0.9604 ở nhóm này."],
        "anomalies": [],
        "causes": [],
        "actions": [],
    }

    sanitized = _sanitize_insight_text_payload(
        payload,
        {"project_name": "dự án", "profit": "lợi nhuận", "margin": "biên lợi nhuận"},
        rows,
        ["project_name", "profit", "margin"],
    )

    assert "96.04%,876,763.30" not in sanitized["summary"]
    assert "1,876,763.30" in sanitized["summary"]
    assert "96.04%" in sanitized["trends"][0]


def test_insight_sanitizer_does_not_format_plain_identifier_numbers() -> None:
    rows = [{"contract_name": "HD 10000", "billing_gap": 17_589_971.34}]
    payload = {
        "summary": "Hợp đồng HD 10000 thấp hơn 17589971.34 về billing_gap.",
        "trends": [],
        "anomalies": [],
        "causes": [],
        "actions": [],
    }

    sanitized = _sanitize_insight_text_payload(
        payload,
        {"contract_name": "hợp đồng", "billing_gap": "giá trị chưa thanh toán"},
        rows,
        ["contract_name", "billing_gap"],
    )

    assert "HD 10000" in sanitized["summary"]
    assert "HD 10,000" not in sanitized["summary"]
    assert "17,589,971.34" in sanitized["summary"]


def test_insight_prompt_unit_metadata_guides_numeric_rendering() -> None:
    rows = [
        {
            "customer_name": "PTSC Marine 8",
            "revenue": 275_585_930.83,
            "margin": 0.215,
            "project_count": 7,
        }
    ]
    columns = ["customer_name", "revenue", "margin", "project_count"]
    labels_map = field_labels(columns)

    payload = insight._build_insight_user_payload(
        question="tốp khách hàng theo doanh thu",
        sql="SELECT customer_name, revenue, margin, project_count FROM demo",
        rows=rows,
        tables=["dim_customer"],
        labels_map=labels_map,
        force_mode="standard",
        computed_metrics={},
        evidence_facts=[],
        typed_facts=insight._build_typed_facts(rows, columns, labels_map),
        derived_facts=[],
    )

    unit_metadata = payload["unit_metadata"]
    assert unit_metadata["revenue"]["family"] == "currency_vnd"
    assert unit_metadata["revenue"]["display_example"] == "275,59 triệu đồng"
    assert unit_metadata["revenue"]["raw_display_example"] == "275,585,930.83"
    assert "không thêm %" in unit_metadata["revenue"]["render_rule"]
    assert unit_metadata["margin"]["family"] == "ratio"
    assert unit_metadata["margin"]["display_example"] == "21,50%"
    assert unit_metadata["margin"]["raw_display_example"] == "21.5%"
    assert "nhân 100 và thêm %" in unit_metadata["margin"]["render_rule"]
    assert unit_metadata["project_count"]["family"] == "count"
    assert unit_metadata["project_count"]["display_example"] == "7"
    assert payload["typed_facts"]


def test_fallback_insight_prompt_includes_unit_metadata_examples() -> None:
    rows = [{"contract_name": "HD 10000", "billing_gap": 17_589_971.34, "margin": 0.1849}]
    labels_map = field_labels(["contract_name", "billing_gap", "margin"])

    prompt = insight._build_fallback_insight_prompt(
        question="vì sao hợp đồng này chậm thanh toán",
        sql="SELECT contract_name, billing_gap, margin FROM demo",
        rows=rows,
        labels_map=labels_map,
        typed_facts=insight._build_typed_facts(rows, ["contract_name", "billing_gap", "margin"], labels_map),
        derived_facts=insight._build_derived_facts(
            "vì sao hợp đồng này chậm thanh toán",
            rows,
            ["contract_name", "billing_gap", "margin"],
            labels_map,
            {},
        ),
    )

    assert "UNIT_METADATA:" in prompt
    assert "TYPED_FACTS:" in prompt
    assert "DERIVED_FACTS:" in prompt
    assert "17,59 triệu đồng" in prompt
    assert "18,49%" in prompt
    assert "HD 10000" in prompt


def test_insight_payload_includes_derived_facts_for_pair_comparison() -> None:
    rows = [
        {"customer_name": "PTSC Marine 8", "revenue": 275_585_930.83, "margin": 0.1849},
        {"customer_name": "PTSC Marine 28", "revenue": 265_598_045.04, "margin": 0.215},
        {"customer_name": "PVEP 15", "revenue": 257_995_959.49, "margin": 0.2168},
    ]
    columns = ["customer_name", "revenue", "margin"]
    labels_map = field_labels(columns)
    computed_metrics = {"top_item_name": "PTSC Marine 8", "top_item_share_percent": 5.89}
    derived_facts = insight._build_derived_facts("tốp khách hàng theo doanh thu", rows, columns, labels_map, computed_metrics)

    comparison_fact = next(fact for fact in derived_facts if fact["fact_type"] == "pair_comparison")
    share_fact = next(fact for fact in derived_facts if fact["fact_type"] == "share")

    assert comparison_fact["left_subject"] == "PTSC Marine 8"
    assert comparison_fact["right_subject"] == "PTSC Marine 28"
    assert comparison_fact["delta_display"] == "9,987,885.79"
    assert comparison_fact["delta_pct_display"] == "3.76%"
    assert share_fact["display_value"] == "5.89%"


def test_insight_linter_appends_verified_comparison_delta() -> None:
    payload = {
        "summary": "PTSC Marine 8 cao hơn PTSC Marine 28 10000000 về doanh thu.",
        "trends": [],
        "anomalies": [],
        "causes": [],
        "actions": [],
    }
    derived_facts = [
        {
            "fact_type": "pair_comparison",
            "metric_family": "currency_vnd",
            "left_subject": "PTSC Marine 8",
            "right_subject": "PTSC Marine 28",
            "delta_raw": 9_987_885.79,
            "delta_display": "9,987,885.79",
            "delta_pct_raw": 3.76,
            "delta_pct_display": "3.76%",
        }
    ]

    linted = insight._lint_insight_text_payload(payload, typed_facts=[], derived_facts=derived_facts)

    assert "9,987,885.79" in linted["summary"]
    assert "10,000,000" not in linted["summary"]
    assert "Chênh lệch xác nhận" not in linted["summary"]


def test_insight_linter_preserves_period_tokens_when_replacing_delta() -> None:
    payload = {
        "summary": "",
        "trends": [],
        "anomalies": [
            "Tháng 2024-02 cao hơn tháng 2024-01 là 1,347,128.81.",
        ],
        "causes": [],
        "actions": [],
    }
    derived_facts = [
        {
            "fact_type": "period_delta",
            "metric_family": "currency_vnd",
            "left_subject": "2024-02",
            "right_subject": "2024-01",
            "delta_raw": 4_592_021.08,
            "delta_display": "4,592,021.08",
            "delta_pct_raw": 12.4,
            "delta_pct_display": "12.40%",
        }
    ]

    linted = insight._lint_insight_text_payload(payload, typed_facts=[], derived_facts=derived_facts)
    anomaly_text = " ".join(linted["anomalies"])

    assert "2024-01" in anomaly_text
    assert "2024-02" in anomaly_text
    assert "4,592,021.08-01" not in anomaly_text
    assert "4,592,021.08" in anomaly_text


def test_insight_sanitizer_scrubs_sql_style_snake_case_tokens() -> None:
    rows = [{"project_name": "PRJ-043", "actual_progress_avg": 0.9853, "planned_progress": 0.92}]
    payload = {
        "summary": "PRJ-043 đạt 98.53% (AVG actual_progress) so với planned_progress 0.92.",
        "trends": [],
        "anomalies": [],
        "causes": [],
        "actions": [],
    }

    sanitized = _sanitize_insight_text_payload(
        payload,
        {"project_name": "dự án", "actual_progress_avg": "tiến độ thực tế trung bình", "planned_progress": "tiến độ kế hoạch"},
        rows,
        ["project_name", "actual_progress_avg", "planned_progress"],
    )

    assert "actual_progress" not in sanitized["summary"]
    assert "planned_progress" not in sanitized["summary"]
    assert "trung bình tiến độ thực tế" in sanitized["summary"] or "tiến độ thực tế" in sanitized["summary"]
    assert "92%" in sanitized["summary"]
