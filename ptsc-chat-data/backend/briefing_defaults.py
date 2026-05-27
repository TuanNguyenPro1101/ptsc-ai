from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any


@dataclass(frozen=True)
class BriefingMetricSpec:
    name: str
    label: str
    source_tables: tuple[str, ...]
    cadence: str
    value_sql: str
    data_as_of_sql: str
    target: float | None = None
    target_mode: str | None = None  # min | max
    delta_warn_pct: float = 0.2
    higher_is_better: bool | None = None


DEFAULT_SEND_TIME = "07:30"
DEFAULT_TIMEZONE = "Asia/Ho_Chi_Minh"

DEFAULT_SECTIONS = {
    "headline": True,
    "kpi_table": True,
    "anomalies": True,
    "data_quality": True,
    "evidence_link": True,
    "cta": True,
}

STALE_THRESHOLD_DAYS = {
    "commerce_logistics": 2,
    "mechanical_manufacturing": 2,
    "real_estate_services": 3,
    "heavy_industry": 7,
}

DEFAULT_METRIC_NAMES = {
    "heavy_industry": [
        "revenue_recognized",
        "margin",
        "billing_realization_rate",
        "cpi",
        "projects_high_risk",
    ],
    "commerce_logistics": [
        "revenue_net",
        "gross_margin_pct",
        "stockout_rate",
        "on_time_delivery_pct",
        "aov",
    ],
    "real_estate_services": [
        "units_sold",
        "sell_through_rate",
        "revpar",
        "sss_growth",
        "conversion_rate",
    ],
    "mechanical_manufacturing": [
        "oee",
        "defect_rate",
        "production_yield",
        "sales_revenue",
        "ar_days_outstanding",
    ],
}


METRIC_SPECS: dict[str, BriefingMetricSpec] = {
    "revenue_recognized": BriefingMetricSpec(
        name="revenue_recognized",
        label="Doanh thu ghi nhận",
        source_tables=("fact_project_finance", "dim_project"),
        cadence="mtd_prev_month",
        value_sql=(
            "SELECT COALESCE(SUM(f.revenue), 0) AS value "
            "FROM fact_project_finance f "
            "JOIN dim_project ON dim_project.project_id = f.project_id "
            "WHERE f.date >= '{start_date}' AND f.date < '{end_date}'"
        ),
        data_as_of_sql=(
            "SELECT MAX(f.date) AS data_as_of "
            "FROM fact_project_finance f "
            "JOIN dim_project ON dim_project.project_id = f.project_id"
        ),
        delta_warn_pct=0.15,
        higher_is_better=True,
    ),
    "margin": BriefingMetricSpec(
        name="margin",
        label="Biên lợi nhuận gộp",
        source_tables=("fact_project_finance", "dim_project"),
        cadence="mtd_prev_month",
        value_sql=(
            "SELECT ROUND(COALESCE(SUM(f.revenue - f.cost) / NULLIF(SUM(f.revenue), 0), 0)::numeric, 4) AS value "
            "FROM fact_project_finance f "
            "JOIN dim_project ON dim_project.project_id = f.project_id "
            "WHERE f.date >= '{start_date}' AND f.date < '{end_date}'"
        ),
        data_as_of_sql=(
            "SELECT MAX(f.date) AS data_as_of "
            "FROM fact_project_finance f "
            "JOIN dim_project ON dim_project.project_id = f.project_id"
        ),
        target=0.12,
        target_mode="min",
        delta_warn_pct=0.1,
        higher_is_better=True,
    ),
    "billing_realization_rate": BriefingMetricSpec(
        name="billing_realization_rate",
        label="Tỷ lệ thu tiền trên doanh thu ghi nhận",
        source_tables=("fact_contract_billing", "fact_project_finance"),
        cadence="mtd_prev_month",
        value_sql=(
            "WITH revenue_by_project AS ("
            "SELECT f.project_id, SUM(f.revenue) AS revenue "
            "FROM fact_project_finance f "
            "WHERE f.date >= '{start_date}' AND f.date < '{end_date}' "
            "GROUP BY f.project_id"
            "), billing_by_project AS ("
            "SELECT c.project_id, SUM(b.billed_value) AS billed_value "
            "FROM fact_contract_billing b "
            "JOIN dim_contract c ON c.contract_id = b.contract_id "
            "WHERE b.billing_date >= '{start_date}' AND b.billing_date < '{end_date}' "
            "GROUP BY c.project_id"
            ") "
            "SELECT ROUND(COALESCE(SUM(COALESCE(bp.billed_value, 0)) / NULLIF(SUM(rp.revenue), 0), 0)::numeric, 4) AS value "
            "FROM revenue_by_project rp "
            "JOIN dim_project ON dim_project.project_id = rp.project_id "
            "LEFT JOIN billing_by_project bp ON bp.project_id = rp.project_id"
        ),
        data_as_of_sql=(
            "WITH data_points AS ("
            "SELECT f.project_id, MAX(f.date) AS data_as_of "
            "FROM fact_project_finance f "
            "GROUP BY f.project_id "
            "UNION ALL "
            "SELECT c.project_id, MAX(b.billing_date) AS data_as_of "
            "FROM fact_contract_billing b "
            "JOIN dim_contract c ON c.contract_id = b.contract_id "
            "GROUP BY c.project_id"
            ") "
            "SELECT MAX(data_points.data_as_of) AS data_as_of "
            "FROM data_points "
            "JOIN dim_project ON dim_project.project_id = data_points.project_id"
        ),
        target=0.95,
        target_mode="min",
        delta_warn_pct=0.1,
        higher_is_better=True,
    ),
    "cpi": BriefingMetricSpec(
        name="cpi",
        label="Cost Performance Index (CPI)",
        source_tables=("fact_work_progress", "fact_project_finance", "dim_work_package"),
        cadence="wow_7d",
        value_sql=(
            "WITH earned_value_by_project AS ("
            "SELECT dwp.project_id, SUM(wp.earned_value) AS earned_value "
            "FROM fact_work_progress wp "
            "JOIN dim_work_package dwp ON dwp.work_package_id = wp.work_package_id "
            "WHERE wp.period_month >= '{start_date}' AND wp.period_month < '{end_date}' "
            "GROUP BY dwp.project_id"
            "), cost_by_project AS ("
            "SELECT f.project_id, SUM(f.cost) AS cost "
            "FROM fact_project_finance f "
            "WHERE f.date >= '{start_date}' AND f.date < '{end_date}' "
            "GROUP BY f.project_id"
            ") "
            "SELECT ROUND(COALESCE(SUM(COALESCE(ev.earned_value, 0)) / NULLIF(SUM(cp.cost), 0), 0)::numeric, 4) AS value "
            "FROM cost_by_project cp "
            "JOIN dim_project ON dim_project.project_id = cp.project_id "
            "LEFT JOIN earned_value_by_project ev ON ev.project_id = cp.project_id"
        ),
        data_as_of_sql=(
            "WITH data_points AS ("
            "SELECT f.project_id, MAX(f.date) AS data_as_of "
            "FROM fact_project_finance f "
            "GROUP BY f.project_id "
            "UNION ALL "
            "SELECT dwp.project_id, MAX(wp.period_month) AS data_as_of "
            "FROM fact_work_progress wp "
            "JOIN dim_work_package dwp ON dwp.work_package_id = wp.work_package_id "
            "GROUP BY dwp.project_id"
            ") "
            "SELECT MAX(data_points.data_as_of) AS data_as_of "
            "FROM data_points "
            "JOIN dim_project ON dim_project.project_id = data_points.project_id"
        ),
        target=1.0,
        target_mode="min",
        delta_warn_pct=0.08,
        higher_is_better=True,
    ),
    "projects_high_risk": BriefingMetricSpec(
        name="projects_high_risk",
        label="Dự án rủi ro cao",
        source_tables=("dim_project", "fact_project_finance"),
        cadence="wow_7d",
        value_sql=(
            "SELECT COUNT(DISTINCT dim_project.project_id) AS value "
            "FROM dim_project "
            "WHERE dim_project.start_date <= '{anchor_date}' "
            "AND (dim_project.end_date IS NULL OR dim_project.end_date >= '{anchor_date}') "
            "AND (dim_project.risk_category IN ('high', 'critical') OR dim_project.schedule_delay_flag = 1 OR dim_project.cost_overrun_flag = 1)"
        ),
        data_as_of_sql=(
            "SELECT MAX(f.date) AS data_as_of "
            "FROM fact_project_finance f "
            "JOIN dim_project ON dim_project.project_id = f.project_id"
        ),
        target=0,
        target_mode="max",
        delta_warn_pct=0.25,
        higher_is_better=False,
    ),
    "revenue_net": BriefingMetricSpec(
        name="revenue_net",
        label="Doanh thu thuần",
        source_tables=("fact_sales",),
        cadence="wow_7d",
        value_sql=(
            "SELECT ROUND(COALESCE(SUM(s.revenue * (1 - COALESCE(s.discount_pct, 0)) "
            "* CASE WHEN s.is_returned = 1 THEN 0 ELSE 1 END), 0)::numeric, 0) AS value "
            "FROM fact_sales s "
            "WHERE s.order_date >= '{start_date}' AND s.order_date < '{end_date}'"
        ),
        data_as_of_sql="SELECT MAX(s.order_date) AS data_as_of FROM fact_sales s",
        delta_warn_pct=0.15,
        higher_is_better=True,
    ),
    "gross_margin_pct": BriefingMetricSpec(
        name="gross_margin_pct",
        label="Tỷ suất lợi nhuận gộp",
        source_tables=("fact_sales",),
        cadence="wow_7d",
        value_sql=(
            "SELECT ROUND(COALESCE((SUM(s.revenue) - SUM(s.cogs)) / NULLIF(SUM(s.revenue), 0), 0)::numeric, 4) AS value "
            "FROM fact_sales s "
            "WHERE s.order_date >= '{start_date}' AND s.order_date < '{end_date}'"
        ),
        data_as_of_sql="SELECT MAX(s.order_date) AS data_as_of FROM fact_sales s",
        target=0.2,
        target_mode="min",
        delta_warn_pct=0.1,
        higher_is_better=True,
    ),
    "stockout_rate": BriefingMetricSpec(
        name="stockout_rate",
        label="Tỷ lệ hết hàng",
        source_tables=("fact_inventory",),
        cadence="wow_7d",
        value_sql=(
            "SELECT ROUND(COALESCE(SUM(CASE WHEN i.qty_available = 0 THEN 1 ELSE 0 END) * 1.0 / NULLIF(COUNT(*), 0), 0)::numeric, 4) AS value "
            "FROM fact_inventory i "
            "WHERE i.snapshot_date >= '{start_date}' AND i.snapshot_date < '{end_date}'"
        ),
        data_as_of_sql="SELECT MAX(i.snapshot_date) AS data_as_of FROM fact_inventory i",
        target=0.02,
        target_mode="max",
        delta_warn_pct=0.25,
        higher_is_better=False,
    ),
    "on_time_delivery_pct": BriefingMetricSpec(
        name="on_time_delivery_pct",
        label="Tỷ lệ giao hàng đúng hạn",
        source_tables=("fact_delivery",),
        cadence="wow_7d",
        value_sql=(
            "SELECT ROUND(COALESCE(SUM(d.is_on_time) * 1.0 / NULLIF(COUNT(d.delivery_id), 0), 0)::numeric, 4) AS value "
            "FROM fact_delivery d "
            "WHERE d.delivered_at >= '{start_date}' AND d.delivered_at < '{end_date}'"
        ),
        data_as_of_sql="SELECT MAX(d.delivered_at) AS data_as_of FROM fact_delivery d",
        target=0.95,
        target_mode="min",
        delta_warn_pct=0.08,
        higher_is_better=True,
    ),
    "aov": BriefingMetricSpec(
        name="aov",
        label="Giá trị đơn hàng trung bình",
        source_tables=("fact_sales",),
        cadence="wow_7d",
        value_sql=(
            "SELECT ROUND(COALESCE(SUM(s.revenue) / NULLIF(COUNT(DISTINCT s.order_id), 0), 0)::numeric, 0) AS value "
            "FROM fact_sales s "
            "WHERE s.order_date >= '{start_date}' AND s.order_date < '{end_date}'"
        ),
        data_as_of_sql="SELECT MAX(s.order_date) AS data_as_of FROM fact_sales s",
        delta_warn_pct=0.12,
        higher_is_better=True,
    ),
    "units_sold": BriefingMetricSpec(
        name="units_sold",
        label="Số căn / phòng / hợp đồng đã bán",
        source_tables=("fact_sales",),
        cadence="wow_7d",
        value_sql=(
            "SELECT COUNT(DISTINCT s.sale_id) AS value "
            "FROM fact_sales s "
            "WHERE s.contract_date >= '{start_date}' AND s.contract_date < '{end_date}'"
        ),
        data_as_of_sql="SELECT MAX(s.contract_date) AS data_as_of FROM fact_sales s",
        delta_warn_pct=0.2,
        higher_is_better=True,
    ),
    "sell_through_rate": BriefingMetricSpec(
        name="sell_through_rate",
        label="Tỷ lệ hấp thụ",
        source_tables=("fact_sales", "dim_unit"),
        cadence="wow_7d",
        value_sql=(
            "SELECT ROUND(COALESCE(("
            "SELECT COUNT(DISTINCT s.unit_id) FROM fact_sales s WHERE s.contract_date <= '{anchor_date}'"
            ") * 1.0 / NULLIF((SELECT COUNT(*) FROM dim_unit), 0), 0)::numeric, 4) AS value"
        ),
        data_as_of_sql="SELECT MAX(s.contract_date) AS data_as_of FROM fact_sales s",
        target=0.7,
        target_mode="min",
        delta_warn_pct=0.1,
        higher_is_better=True,
    ),
    "revpar": BriefingMetricSpec(
        name="revpar",
        label="RevPAR",
        source_tables=("fact_occupancy",),
        cadence="wow_7d",
        value_sql=(
            "SELECT ROUND(COALESCE(SUM(o.room_revenue) / NULLIF(SUM(o.available_rooms), 0), 0)::numeric, 0) AS value "
            "FROM fact_occupancy o "
            "WHERE o.date >= '{start_date}' AND o.date < '{end_date}'"
        ),
        data_as_of_sql="SELECT MAX(o.date) AS data_as_of FROM fact_occupancy o",
        delta_warn_pct=0.15,
        higher_is_better=True,
    ),
    "sss_growth": BriefingMetricSpec(
        name="sss_growth",
        label="SSS Growth",
        source_tables=("fact_revenue",),
        cadence="wow_7d",
        value_sql=(
            "SELECT ROUND(COALESCE(("
            "SELECT SUM(r.amount) FROM fact_revenue r "
            "WHERE r.is_same_store = 1 AND r.period_date >= '{start_date}' AND r.period_date < '{end_date}'"
            ") - ("
            "SELECT SUM(r.amount) FROM fact_revenue r "
            "WHERE r.is_same_store = 1 AND r.period_date >= '{comparison_start}' AND r.period_date < '{comparison_end}'"
            "), 0) / NULLIF(("
            "SELECT SUM(r.amount) FROM fact_revenue r "
            "WHERE r.is_same_store = 1 AND r.period_date >= '{comparison_start}' AND r.period_date < '{comparison_end}'"
            "), 0), 0)::numeric, 4) AS value"
        ),
        data_as_of_sql="SELECT MAX(r.period_date) AS data_as_of FROM fact_revenue r",
        target=0.05,
        target_mode="min",
        delta_warn_pct=0.1,
        higher_is_better=True,
    ),
    "conversion_rate": BriefingMetricSpec(
        name="conversion_rate",
        label="Tỷ lệ chuyển đổi",
        source_tables=("fact_booking", "fact_sales"),
        cadence="wow_7d",
        value_sql=(
            "SELECT ROUND(COALESCE(COUNT(DISTINCT s.sale_id) * 1.0 / NULLIF(COUNT(DISTINCT b.booking_id), 0), 0)::numeric, 4) AS value "
            "FROM fact_booking b "
            "LEFT JOIN fact_sales s ON b.booking_id = s.booking_id "
            "WHERE b.booking_date >= '{start_date}' AND b.booking_date < '{end_date}' "
            "AND b.status IN ('confirmed', 'cancelled')"
        ),
        data_as_of_sql="SELECT MAX(b.booking_date) AS data_as_of FROM fact_booking b",
        target=0.2,
        target_mode="min",
        delta_warn_pct=0.15,
        higher_is_better=True,
    ),
    "oee": BriefingMetricSpec(
        name="oee",
        label="OEE",
        source_tables=("fact_production_run", "dim_machine"),
        cadence="wow_7d",
        value_sql=(
            "SELECT ROUND(COALESCE(AVG("
            "CASE WHEN r.run_time_minutes > 0 AND m.capacity_per_hour > 0 THEN "
            "((r.run_time_minutes - r.downtime_minutes) / NULLIF(r.run_time_minutes, 0)) * "
            "(r.actual_qty / NULLIF(m.capacity_per_hour * r.run_time_minutes / 60.0, 0)) * "
            "((r.actual_qty - r.defect_qty) / NULLIF(r.actual_qty, 0)) "
            "END"
            "), 0)::numeric, 4) AS value "
            "FROM fact_production_run r "
            "JOIN dim_machine m ON m.machine_id = r.machine_id "
            "WHERE r.run_date >= '{start_date}' AND r.run_date < '{end_date}'"
        ),
        data_as_of_sql="SELECT MAX(r.run_date) AS data_as_of FROM fact_production_run r",
        target=0.85,
        target_mode="min",
        delta_warn_pct=0.1,
        higher_is_better=True,
    ),
    "defect_rate": BriefingMetricSpec(
        name="defect_rate",
        label="Tỷ lệ sản phẩm lỗi",
        source_tables=("fact_production_run",),
        cadence="wow_7d",
        value_sql=(
            "SELECT ROUND(COALESCE(CAST(SUM(r.defect_qty) AS REAL) / NULLIF(SUM(r.actual_qty), 0), 0)::numeric, 4) AS value "
            "FROM fact_production_run r "
            "WHERE r.run_date >= '{start_date}' AND r.run_date < '{end_date}'"
        ),
        data_as_of_sql="SELECT MAX(r.run_date) AS data_as_of FROM fact_production_run r",
        target=0.03,
        target_mode="max",
        delta_warn_pct=0.2,
        higher_is_better=False,
    ),
    "production_yield": BriefingMetricSpec(
        name="production_yield",
        label="Sản lượng thực xuất",
        source_tables=("fact_production_run",),
        cadence="wow_7d",
        value_sql=(
            "SELECT COALESCE(SUM(r.actual_qty - r.defect_qty), 0) AS value "
            "FROM fact_production_run r "
            "WHERE r.run_date >= '{start_date}' AND r.run_date < '{end_date}'"
        ),
        data_as_of_sql="SELECT MAX(r.run_date) AS data_as_of FROM fact_production_run r",
        delta_warn_pct=0.18,
        higher_is_better=True,
    ),
    "sales_revenue": BriefingMetricSpec(
        name="sales_revenue",
        label="Doanh thu bán hàng",
        source_tables=("fact_sales_order",),
        cadence="wow_7d",
        value_sql=(
            "SELECT COALESCE(SUM(o.revenue), 0) AS value "
            "FROM fact_sales_order o "
            "WHERE o.status NOT IN ('cancelled', 'draft') "
            "AND o.order_date >= '{start_date}' AND o.order_date < '{end_date}'"
        ),
        data_as_of_sql="SELECT MAX(o.order_date) AS data_as_of FROM fact_sales_order o",
        delta_warn_pct=0.15,
        higher_is_better=True,
    ),
    "ar_days_outstanding": BriefingMetricSpec(
        name="ar_days_outstanding",
        label="Số ngày công nợ phải thu",
        source_tables=("fact_ar_aging",),
        cadence="wow_7d",
        value_sql=(
            "SELECT ROUND(COALESCE(AVG(a.days_outstanding), 0)::numeric, 1) AS value "
            "FROM fact_ar_aging a "
            "WHERE a.outstanding_amount > 0 "
            "AND a.snapshot_date >= '{start_date}' AND a.snapshot_date < '{end_date}'"
        ),
        data_as_of_sql="SELECT MAX(a.snapshot_date) AS data_as_of FROM fact_ar_aging a",
        target=60.0,
        target_mode="max",
        delta_warn_pct=0.15,
        higher_is_better=False,
    ),
}


def default_metric_names_for_industry(industry: str) -> list[str]:
    return list(DEFAULT_METRIC_NAMES.get(str(industry or "").strip(), DEFAULT_METRIC_NAMES["heavy_industry"]))


def stale_threshold_days_for_industry(industry: str) -> int:
    return int(STALE_THRESHOLD_DAYS.get(str(industry or "").strip(), 7))


def shift_window(start: date, end: date, cadence: str) -> tuple[date, date]:
    if cadence == "mtd_prev_month":
        current_days = max((end - start).days, 1)
        current_month_start = start.replace(day=1)
        prior_month_end = current_month_start
        prior_month_start = (current_month_start - timedelta(days=1)).replace(day=1)
        prior_end = min(prior_month_start + timedelta(days=current_days), prior_month_end)
        return prior_month_start, prior_end
    days = max((end - start).days, 1)
    return start - timedelta(days=days), end - timedelta(days=days)


def window_for_data_as_of(data_as_of: date, cadence: str) -> tuple[date, date]:
    end = data_as_of + timedelta(days=1)
    if cadence == "mtd_prev_month":
        start = data_as_of.replace(day=1)
        return start, end
    start = data_as_of - timedelta(days=6)
    return start, end


def render_sql(template: str, payload: dict[str, Any]) -> str:
    rendered = template
    for key, value in payload.items():
        if isinstance(value, date):
            rendered = rendered.replace(f"{{{key}}}", value.isoformat())
        else:
            rendered = rendered.replace(f"{{{key}}}", str(value))
    # Strip Postgres-specific casts when running on SQLite
    try:
        from config import settings
        if str(getattr(settings, "DATA_CONNECTOR", "sqlite")).strip().lower() == "sqlite":
            rendered = rendered.replace("::numeric", "")
    except Exception:
        pass
    return rendered
