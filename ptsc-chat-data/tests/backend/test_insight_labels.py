import sys
import re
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
    # case-insensitive: a categorical bar description now sentence-cases the
    # leading label ("Giá trị chưa thanh toán ...").
    assert "tên hợp đồng" in description.lower()
    assert "giá trị chưa thanh toán" in description.lower()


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


def test_sanitize_chart_promotes_mixed_unit_bar_to_combo() -> None:
    rows = [
        {"project_name": "Dự án A", "margin": 0.2047, "revenue": 51_059_650.11},
        {"project_name": "Dự án B", "margin": 0.2628, "revenue": 40_791_155.03},
    ]
    labels_map = field_labels(["project_name", "margin", "revenue"])

    chart = insight._sanitize_chart(
        {
            "type": "bar",
            "x_key": "project_name",
            "y_keys": ["margin", "revenue"],
            "title": "So sánh margin và revenue",
            "description": "Biểu đồ margin theo revenue",
            "colors": ["#1E3A5F", "#F59E0B"],
        },
        columns=["project_name", "margin", "revenue"],
        numeric_cols=["margin", "revenue"],
        rows=rows,
        labels_map=labels_map,
    )

    assert chart is not None
    assert chart.type == "combo"
    assert chart.y_keys == ["margin", "revenue"]


def test_sanitize_chart_rejects_unknown_metric_unit_series() -> None:
    rows = [
        {"project_name": "Dự án A", "mystery_metric": 123.0},
        {"project_name": "Dự án B", "mystery_metric": 95.0},
    ]
    labels_map = field_labels(["project_name", "mystery_metric"])

    chart = insight._sanitize_chart(
        {
            "type": "bar",
            "x_key": "project_name",
            "y_keys": ["mystery_metric"],
            "title": "Metric không rõ unit",
            "description": "Không nên render",
            "colors": ["#1E3A5F"],
        },
        columns=["project_name", "mystery_metric"],
        numeric_cols=["mystery_metric"],
        rows=rows,
        labels_map=labels_map,
    )

    assert chart is None


def test_fallback_charts_keep_known_ratio_metrics() -> None:
    rows = [
        {"project_name": "Dự án A", "margin": 0.2047, "revenue_share_pct": 5.89},
        {"project_name": "Dự án B", "margin": 0.2628, "revenue_share_pct": 4.23},
    ]
    labels_map = field_labels(["project_name", "margin", "revenue_share_pct"])

    charts = insight._fallback_chart_configs(
        question="so sánh biên lợi nhuận và tỷ trọng doanh thu",
        rows=rows,
        columns=["project_name", "margin", "revenue_share_pct"],
        labels_map=labels_map,
    )

    assert charts
    assert any("margin" in chart.y_keys or "revenue_share_pct" in chart.y_keys for chart in charts)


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
    # case-insensitive: the categorical bar branch sentence-cases the leading label.
    assert "giá trị dự án" in description_1.lower()
    assert "số lượng hợp đồng" in description_1.lower()
    assert "tiến độ thực tế trung bình" in description_2.lower()
    assert "tiến độ kế hoạch" in description_2.lower()


def test_field_labels_stay_consistent_with_metadata_for_named_dimensions() -> None:
    labels_map = field_labels(["customer_name", "vendor_name", "asset_name", "contract_progress"])

    assert labels_map["customer_name"] == FIELD_METADATA["customer_name"]["label"]
    assert labels_map["vendor_name"] == FIELD_METADATA["vendor_name"]["label"]
    assert labels_map["asset_name"] == FIELD_METADATA["asset_name"]["label"]
    assert labels_map["contract_progress"] == FIELD_METADATA["contract_progress"]["label"]


def test_ratio_sanitize_does_not_corrupt_decimal_numbers() -> None:
    rows = [
        {
            "project_name": "Thi công Lô B 24",
            "planned_progress": 0.5642,
            "actual_progress_avg": 0.3128,
            "progress_gap": 0.2514,
        }
    ]
    columns = ["project_name", "planned_progress", "actual_progress_avg", "progress_gap"]
    labels_map = field_labels(columns)
    payload = {
        "summary": (
            "Thi công Lô B 24 lệch tiến độ với progress_gap 0.2514 khi "
            "planned_progress 0.5642 và actual_progress_avg 0.3128."
        ),
        "trends": ["progress_gap dao động từ 0.0077 đến 0.2514"],
        "anomalies": [],
        "causes": [],
        "actions": [{"title": "Theo dõi progress_gap 0.2514", "type": "task", "priority": "high"}],
        "confidence": 0.8,
        "data_sources": ["fact_project_finance"],
    }

    sanitized = insight._sanitize_insight_text_payload(payload, labels_map, rows, columns)
    text = " ".join(
        [
            sanitized["summary"],
            *sanitized["trends"],
            *(item.get("title", "") for item in sanitized["actions"]),
        ]
    )

    assert "25.14%" in text
    assert "56.42%" in text
    assert "31.28%" in text
    assert re.search(r"0\.\d+%", text) is None
    assert re.search(r"%\.\d", text) is None


def test_ratio_sanitize_is_idempotent() -> None:
    rows = [
        {
            "project_name": "Thi công Lô B 24",
            "planned_progress": 0.5642,
            "actual_progress_avg": 0.3128,
            "progress_gap": 0.2514,
        }
    ]
    columns = ["project_name", "planned_progress", "actual_progress_avg", "progress_gap"]
    labels_map = field_labels(columns)
    payload = {
        "summary": "progress_gap 0.2514; planned_progress 0.5642; actual_progress_avg 0.3128",
        "trends": ["progress_gap 0.2514"],
        "anomalies": [],
        "causes": [],
        "actions": [{"title": "Kiểm tra progress_gap 0.2514", "type": "task", "priority": "high"}],
        "confidence": 0.8,
        "data_sources": ["fact_project_finance"],
    }

    once = insight._sanitize_insight_text_payload(payload, labels_map, rows, columns)
    twice = insight._sanitize_insight_text_payload(once, labels_map, rows, columns)
    assert once == twice


def test_build_deterministic_insight_no_revenue_boilerplate_for_oee() -> None:
    """P2 (Batch 3): the fallback causes text must NOT mention 'doanh thu/biên lợi nhuận'
    when the primary metric is OEE, downtime, or production qty (count family).
    Uses the real build_deterministic_insight_payload — no function stub."""
    oee_rows = [
        {"machine_name": "Máy A", "oee": 0.82},
        {"machine_name": "Máy B", "oee": 0.65},
        {"machine_name": "Máy C", "oee": 0.71},
    ]
    result = insight.build_deterministic_insight_payload(
        question="OEE theo máy tháng này là bao nhiêu?",
        rows=oee_rows,
        columns=["machine_name", "oee"],
        tables=["fact_production_run"],
    )
    causes_text = " ".join(result.causes).lower()
    assert "doanh thu" not in causes_text, f"Revenue boilerplate leaked into OEE causes: {result.causes}"
    assert "biên lợi nhuận" not in causes_text, f"Margin boilerplate leaked into OEE causes: {result.causes}"

    downtime_rows = [
        {"machine_name": "Máy A", "downtime_hours": 12.5},
        {"machine_name": "Máy B", "downtime_hours": 3.2},
    ]
    result2 = insight.build_deterministic_insight_payload(
        question="Thời gian dừng máy theo thiết bị tháng này?",
        rows=downtime_rows,
        columns=["machine_name", "downtime_hours"],
        tables=["fact_production_run"],
    )
    causes_text2 = " ".join(result2.causes).lower()
    assert "doanh thu" not in causes_text2, f"Revenue boilerplate leaked into downtime causes: {result2.causes}"


def test_build_deterministic_insight_mechanical_revenue_avoids_heavy_margin_boilerplate(monkeypatch) -> None:
    monkeypatch.setattr(insight, "get_current_org_template", lambda: "mechanical_manufacturing")
    rows = [
        {"product_name": "Truc inox 12mm", "sales_revenue": 26_000_000},
        {"product_name": "Vo hop so", "sales_revenue": 25_000_000},
        {"product_name": "Bac dan", "sales_revenue": 24_000_000},
        {"product_name": "Gia do", "sales_revenue": 23_000_000},
    ]

    result = insight.build_deterministic_insight_payload(
        question="Top sản phẩm theo doanh thu tháng này?",
        rows=rows,
        columns=["product_name", "sales_revenue"],
        tables=["fact_sales_order"],
    )

    causes_text = " ".join(result.causes).lower()
    assert "biên lợi nhuận" not in causes_text
    assert "mix sản phẩm" in causes_text


def test_oee_chart_title_no_label_duplication() -> None:
    """Batch 4: _build_chart_config must NOT double-apply _replace_technical_field_names
    to the title — previously line 1213 + 1223 both ran, which could expand
    'OEE (hiệu suất thiết bị)' label a second time on an already-humanized title."""
    from semantic import field_labels as fl

    rows = [
        {"machine_name": "Máy A", "oee": 0.82},
        {"machine_name": "Máy B", "oee": 0.71},
    ]
    cols = ["machine_name", "oee"]
    labels = fl(cols)
    oee_label = labels.get("oee", "oee")

    # LLM provided a title that already uses the raw field name
    raw_chart = {"type": "bar", "x_key": "machine_name", "y_keys": ["oee"],
                 "title": "OEE theo máy", "description": ""}
    chart = insight._sanitize_chart(raw_chart, rows=rows, columns=cols,
                                    numeric_cols=["oee"], labels_map=labels)

    assert chart is not None
    # The label must appear exactly once — not "OEE (hiệu suất thiết bị) (hiệu suất thiết bị)"
    title = chart.title
    assert title.count(oee_label) <= 1, f"OEE label duplicated in title: {title!r}"
    # And the raw field name should be gone
    assert "oee" not in title.lower().replace(oee_label.lower(), ""), \
        f"Raw 'oee' still present in title after label: {title!r}"


def test_mechanical_production_line_columns_are_translated() -> None:
    """F7 (dev brief 2026-07-11, J1): the mechanical production-line/ranking
    builders' columns had no Vietnamese override and fell through to an
    untranslated (or partially-translated) English/mixed label — QA saw a raw
    "production yield" column header in chat (C6)."""
    assert field_label("production_yield") == "sản lượng thực xuất"
    assert "yield" not in field_label("yield_pct")
    assert "output" not in field_label("output_actual")
    assert "output" not in field_label("output_planned")
    assert "attainment" not in field_label("attainment_pct")
    assert "variance" not in field_label("variance_qty")


def test_a_categorical_axis_is_never_drawn_or_described_as_a_series() -> None:
    """Departments have no order in time: a line between them slopes for no
    reason, and "so với điểm đầu … giảm 88,9%" describes the alphabet."""
    rows = [
        {"lead_department": "Ban Quản trị Nguồn nhân lực", "so_luong_count": 27},
        {"lead_department": "Ban Tài chính Kế toán", "so_luong_count": 12},
        {"lead_department": "PV Security", "so_luong_count": 3},
    ]
    labels_map = field_labels(["lead_department", "so_luong_count"])

    chart = insight._sanitize_chart(
        {
            "type": "line",
            "x_key": "lead_department",
            "y_keys": ["so_luong_count"],
            "title": "Diễn tiến theo ban",
            "description": "",
        },
        columns=["lead_department", "so_luong_count"],
        numeric_cols=["so_luong_count"],
        rows=rows,
        labels_map=labels_map,
    )

    assert chart is not None
    assert chart.type == "bar"
    assert "điểm đầu" not in chart.description
    assert "cao nhất" in chart.description


def test_the_cumulative_area_chart_needs_a_time_axis_not_the_word_tien_do() -> None:
    rows = [
        {"lead_department": "Ban Công nghiệp", "reported_task_ratio": 0.8},
        {"lead_department": "PTSC GS", "reported_task_ratio": 0.5},
    ]
    charts = insight._fallback_chart_configs(
        "tỷ lệ cập nhật tiến độ theo ban",
        rows,
        ["lead_department", "reported_task_ratio"],
        field_labels(["lead_department", "reported_task_ratio"]),
    )
    assert charts
    assert all(chart.type != "area" for chart in charts)


def test_an_all_equal_column_is_not_described_as_a_ranking() -> None:
    """No task in the snapshot is marked "Hoàn thành", so tỷ lệ hoàn thành is 0
    everywhere — and the description named the same unit as both the highest and
    the lowest."""
    rows = [
        {"unit_type": "Cơ quan Tổng công ty", "done_ratio": 0.0},
        {"unit_type": "Đơn vị thành viên", "done_ratio": 0.0},
    ]
    labels_map = field_labels(["unit_type", "done_ratio"])
    description = insight._build_chart_description(
        "bar", "unit_type", ["done_ratio"], rows, labels_map
    )
    assert "cao nhất" not in description and "thấp nhất" not in description
    assert "Chưa có" in description

    flat = [dict(row, done_ratio=0.25) for row in rows]
    description = insight._build_chart_description(
        "bar", "unit_type", ["done_ratio"], flat, labels_map
    )
    assert "không có chênh lệch để xếp hạng" in description


def test_a_share_of_total_is_never_taken_over_a_column_of_rates() -> None:
    """Adding percentages together gives no quantity, so nothing may claim a
    group "chiếm X% tổng tỷ lệ"."""
    rows = [
        {"task_group_name": "Quản trị rủi ro", "reported_task_ratio": 1.0},
        {"task_group_name": "Đầu tư", "reported_task_ratio": 0.4},
        {"task_group_name": "Nhân sự", "reported_task_ratio": 0.3},
    ]
    labels_map = field_labels(["task_group_name", "reported_task_ratio"])
    description = insight._build_chart_description(
        "bar", "task_group_name", ["reported_task_ratio"], rows, labels_map
    )
    assert "trên tổng" not in description


def test_the_gap_between_two_rates_is_stated_in_percentage_points() -> None:
    """"Khoảng cách … là 100,00%" between a 100% group and a 0% group reads as a
    hundredfold difference; the distance between rates is measured in points."""
    rows = [
        {"task_group_name": "Quản trị rủi ro", "reported_task_ratio": 1.0},
        {"task_group_name": "Bảo hiểm", "reported_task_ratio": 0.0},
    ]
    insight_response = insight.build_deterministic_insight_payload(
        "Tỷ lệ đã báo cáo kết quả theo nhóm công việc",
        rows,
        ["task_group_name", "reported_task_ratio"],
        ["fact_dtl_obt_task"],
    )
    assert "điểm %" in insight_response.summary
