"""Deterministic SQL builders for non-heavy-industry templates.

These builders provide deterministic SQL for the top query patterns in each
non-heavy template. They reduce LLM dependency for common questions, improving:
1. Accuracy — handwritten SQL is tested against template schema
2. Speed — no LLM roundtrip needed
3. Cost — saves LLM tokens

Each builder returns str | None:
- str → valid SQL for the current template
- None → fall through to LLM path (unknown pattern or different template)

Priority order: accuracy > UX > speed/cost.
"""

from __future__ import annotations

from datetime import date
import re
from typing import Any

from metric_registry import get_current_org_template
from planner_sql import (
    apply_rank_direction_to_order,
    apply_where_clause,
    build_followup_where_clause,
)
from planner_text import sql_safe
from schemas import QueryPlan
from sql_dialect import date_cast, date_diff_days, day_bucket, month_bucket, month_offset


# ---------------------------------------------------------------------------
# Template detection helpers
# ---------------------------------------------------------------------------

def _is_commerce() -> bool:
    return get_current_org_template() == "commerce_logistics"


def _is_real_estate() -> bool:
    return get_current_org_template() == "real_estate_services"


def _relative_window_from_plan(plan: QueryPlan) -> tuple[str, int] | None:
    rationale = str(getattr(plan, "rationale", "") or "")
    match = re.search(r"relative_window=(\d+)_(month|day)", rationale, flags=re.IGNORECASE)
    if not match:
        return None
    return (match.group(2).lower(), max(1, int(match.group(1))))


def _is_mechanical() -> bool:
    return get_current_org_template() == "mechanical_manufacturing"


def _combine_where(*clauses: str | None) -> str | None:
    parts = [str(clause).strip() for clause in clauses if str(clause or "").strip()]
    return " AND ".join(parts) if parts else None


def _explicit_month_filter(plan: QueryPlan, column: str) -> str | None:
    match = re.search(r"(?:^|\|)explicit_month=((?:19|20)\d{2})-(\d{2})(?:\||$)", str(plan.rationale or ""))
    if not match:
        return None
    year = int(match.group(1))
    month = int(match.group(2))
    if month < 1 or month > 12:
        return None
    start = date(year, month, 1)
    end = date(year + (month // 12), 1 if month == 12 else month + 1, 1)
    return f"{date_cast(column)} >= '{start.isoformat()}' AND {date_cast(column)} < '{end.isoformat()}'"


# ---------------------------------------------------------------------------
# Commerce & Logistics builders
# ---------------------------------------------------------------------------

def _commerce_revenue_ranking(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """Revenue/profit ranking for commerce: products, channels, or customers."""
    dimension = plan.dimensions[0] if plan.dimensions else ""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")

    # Revenue by product (also the default for an unspecified dimension — keeps the
    # core "tổng doanh thu / doanh thu tháng này" questions on the deterministic path).
    # Uses LEFT JOIN so partial-import orgs (product_id NULL) still return rows;
    # COALESCE labels unmatched rows. When the question explicitly asks for a product
    # ranking but dim_product is absent, the M3 coverage guard (sql_engine) short-circuits
    # to a capability_gap before we get here — so this builder never silently lumps.
    if dimension in ("product_name", "") and metric in ("revenue_by_channel", "revenue", "gross_profit", "revenue_net", ""):
        actual_metric = metric if metric in ("gross_profit", "revenue_net") else "revenue"
        metric_exprs = {
            "revenue": "ROUND(SUM(s.revenue), 0)",
            "gross_profit": "ROUND(SUM(s.revenue - s.cogs), 0)",
            "revenue_net": "ROUND(SUM(s.revenue * (1 - COALESCE(s.discount_pct, 0)) * CASE WHEN s.is_returned = 1 THEN 0 ELSE 1 END), 0)",
        }
        metric_expr = metric_exprs.get(actual_metric, metric_exprs["revenue"])
        # M2: lock gross_margin_pct when cogs is all-zero (not imported).
        # SUM(cogs)=0 → formula would return 100%; return NULL instead.
        gross_margin_expr = (
            "CASE WHEN SUM(s.cogs) > 0 "
            "THEN ROUND(SUM(s.revenue - s.cogs) / NULLIF(SUM(s.revenue), 0) * 100, 1) "
            "ELSE NULL END AS gross_margin_pct"
        )

        sql = (
            f"SELECT COALESCE(p.product_name, 'Chưa phân loại') AS product_name, "
            f"{metric_expr} AS {actual_metric}, "
            f"{gross_margin_expr}, "
            "ROUND(SUM(s.cogs), 0) AS cogs, "
            "COUNT(DISTINCT s.order_id) AS order_count "
            "FROM fact_sales s "
            "LEFT JOIN dim_product p ON p.product_id = s.product_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {"product_name": "p.product_name", "channel": "s.channel", "customer_id": "s.customer_id"},
            ),
        )
        return (
            f"{sql} GROUP BY COALESCE(p.product_name, 'Chưa phân loại') "
            f"ORDER BY {actual_metric} DESC LIMIT {limit}"
        )

    # Revenue by channel
    if dimension == "channel" or (dimension == "" and metric == "revenue_by_channel"):
        sql = (
            "SELECT s.channel AS channel, "
            "ROUND(SUM(s.revenue), 0) AS revenue, "
            "ROUND(SUM(s.revenue - s.cogs), 0) AS gross_profit, "
            "COUNT(DISTINCT s.order_id) AS order_count, "
            "COUNT(DISTINCT s.customer_id) AS customer_count "
            "FROM fact_sales s"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(conversation_context, {"channel": "s.channel"}),
        )
        return f"{sql} GROUP BY s.channel ORDER BY revenue DESC LIMIT {limit}"

    # Revenue by customer
    if dimension == "customer_name":
        sql = (
            "SELECT c.customer_name AS customer_name, "
            "c.segment AS segment, "
            "ROUND(SUM(s.revenue), 0) AS revenue, "
            "ROUND(SUM(s.revenue - s.cogs), 0) AS gross_profit, "
            "COUNT(DISTINCT s.order_id) AS order_count "
            "FROM fact_sales s "
            "JOIN dim_customer c ON c.customer_id = s.customer_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {"customer_name": "c.customer_name", "segment": "c.segment"},
            ),
        )
        return f"{sql} GROUP BY c.customer_name, c.segment ORDER BY revenue DESC LIMIT {limit}"

    return None


def _commerce_delivery_performance(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """Delivery KPIs: on-time rate, cost per delivery, driver OTD."""
    dimension = plan.dimensions[0] if plan.dimensions else ""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")

    if metric in ("on_time_delivery_pct", "driver_otd", "") or (metric == "" and "giao" in str(plan.rationale or "").lower()):
        if dimension in ("driver_name", ""):
            sql = (
                "SELECT d.driver_name AS driver_name, "
                "COUNT(fd.delivery_id) AS total_deliveries, "
                "SUM(fd.is_on_time) AS on_time_count, "
                "ROUND(SUM(fd.is_on_time) * 100.0 / NULLIF(COUNT(fd.delivery_id), 0), 4) AS on_time_delivery_pct "
                "FROM fact_delivery fd "
                "JOIN fact_shipment fs ON fs.shipment_id = fd.shipment_id "
                "JOIN dim_driver d ON d.driver_id = fs.driver_id"
            )
            sql = apply_where_clause(
                sql,
                build_followup_where_clause(
                    conversation_context,
                    {"driver_name": "d.driver_name", "driver_id": "d.driver_id"},
                ),
            )
            return f"{sql} GROUP BY d.driver_name HAVING COUNT(fd.delivery_id) >= 5 ORDER BY on_time_delivery_pct ASC LIMIT {limit}"

        if dimension == "route_name":
            sql = (
                "SELECT r.route_name AS route_name, "
                "COUNT(fd.delivery_id) AS total_deliveries, "
                "ROUND(SUM(fd.is_on_time) * 100.0 / NULLIF(COUNT(fd.delivery_id), 0), 4) AS on_time_delivery_pct "
                "FROM fact_delivery fd "
                "JOIN fact_shipment fs ON fs.shipment_id = fd.shipment_id "
                "JOIN dim_route r ON r.route_id = fs.route_id"
            )
            sql = apply_where_clause(
                sql,
                build_followup_where_clause(
                    conversation_context,
                    {"route_name": "r.route_name", "route_id": "r.route_id"},
                ),
            )
            return f"{sql} GROUP BY r.route_name ORDER BY on_time_delivery_pct ASC LIMIT {limit}"

    if metric == "cost_per_delivery":
        sql = (
            "SELECT r.route_name AS route_name, "
            "COUNT(fs.shipment_id) AS shipment_count, "
            "ROUND(SUM(fs.delivery_cost), 0) AS total_cost, "
            "ROUND(SUM(fs.delivery_cost) / NULLIF(COUNT(fs.shipment_id), 0), 0) AS cost_per_delivery "
            "FROM fact_shipment fs "
            "JOIN dim_route r ON r.route_id = fs.route_id "
            "WHERE fs.status = 'delivered'"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {"route_name": "r.route_name"},
            ),
        )
        return f"{sql} GROUP BY r.route_name ORDER BY cost_per_delivery DESC LIMIT {limit}"

    return None


def _commerce_inventory_status(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """Inventory KPIs: stockout, low stock, turnover."""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")

    if metric in ("stockout_rate", "inventory_turnover", "dio", ""):
        # Low stock / stockout report
        sql = (
            "SELECT p.product_name AS product_name, "
            "p.category AS category, "
            "w.warehouse_name AS warehouse_name, "
            "i.qty_on_hand AS qty_on_hand, "
            "i.qty_available AS qty_available, "
            "i.reorder_point AS reorder_point "
            "FROM fact_inventory i "
            "JOIN dim_product p ON p.product_id = i.product_id "
            "JOIN dim_warehouse w ON w.warehouse_id = i.warehouse_id "
            "WHERE i.snapshot_date = (SELECT MAX(snapshot_date) FROM fact_inventory) "
            "AND i.qty_available <= COALESCE(i.reorder_point, 5)"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {"product_name": "p.product_name", "warehouse_name": "w.warehouse_name", "category": "p.category"},
            ),
        )
        return f"{sql} ORDER BY i.qty_available ASC LIMIT {limit}"

    return None


# ---------------------------------------------------------------------------
# Mechanical Manufacturing builders
# ---------------------------------------------------------------------------

def _mechanical_production_ranking(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """Production output and efficiency rankings."""
    dimension = plan.dimensions[0] if plan.dimensions else ""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")

    if dimension == "" and metric in ("sales_revenue", "revenue") and "total_aggregate" in str(plan.rationale or ""):
        sql = (
            "SELECT ROUND(SUM(so.revenue), 0) AS sales_revenue, "
            "ROUND(SUM(so.revenue - so.cogs), 0) AS gross_profit, "
            "COUNT(DISTINCT so.order_id) AS order_count "
            "FROM fact_sales_order so "
            "WHERE so.status NOT IN ('cancelled', 'draft')"
        )
        # F1 (dev brief 2026-07-11): apply an explicit-month filter ("tháng này"
        # resolves to the current calendar month in planner._extract_explicit_month)
        # so this query can actually return 0 rows on out-of-range data — that's what
        # lets run_pipeline's #7 current-period-empty→latest-period fallback fire an
        # honest notice instead of silently aggregating all-time data under a "this
        # month" question.
        month_filter = _explicit_month_filter(plan, "so.order_date")
        if month_filter:
            sql = apply_where_clause(sql, month_filter)
        return sql

    if metric == "oee" and {"defect_rate", "downtime_hours_by_reason"}.issubset(set(plan.kpis)):
        start_prev_month = month_offset("CURRENT_DATE", 1)
        start_this_month = month_offset("CURRENT_DATE", 0)
        return (
            "WITH oee_calc AS ("
            "SELECT pr.machine_id, "
            "ROUND(AVG(CASE WHEN pr.run_time_minutes > 0 AND m.capacity_per_hour > 0 THEN "
            "((pr.run_time_minutes - pr.downtime_minutes) / NULLIF(pr.run_time_minutes, 0)) "
            "* (CASE WHEN pr.actual_qty > (m.capacity_per_hour * pr.run_time_minutes / 60.0) THEN 1.0 ELSE pr.actual_qty / NULLIF(m.capacity_per_hour * pr.run_time_minutes / 60.0, 0) END) "
            "* ((pr.actual_qty - pr.defect_qty) / NULLIF(pr.actual_qty, 0)) END), 4) AS oee, "
            "ROUND(SUM(pr.defect_qty) * 1.0 / NULLIF(SUM(pr.actual_qty), 0), 4) AS defect_rate "
            "FROM fact_production_run pr "
            "JOIN dim_machine m ON m.machine_id = pr.machine_id "
            f"WHERE {date_cast('pr.run_date')} >= {start_prev_month} AND {date_cast('pr.run_date')} < {start_this_month} "
            "GROUP BY pr.machine_id ORDER BY oee ASC LIMIT 1"
            "), downtime_reasons AS ("
            "SELECT dt.machine_id, dt.reason_code, ROUND(SUM(dt.duration_minutes) / 60.0, 2) AS downtime_hours "
            "FROM fact_downtime dt "
            "WHERE dt.machine_id = (SELECT machine_id FROM oee_calc) "
            f"AND {date_cast('dt.incident_date')} >= {start_prev_month} AND {date_cast('dt.incident_date')} < {start_this_month} "
            "GROUP BY dt.machine_id, dt.reason_code ORDER BY downtime_hours DESC LIMIT 3"
            ") "
            "SELECT m.machine_name AS machine_name, oc.oee AS oee, oc.defect_rate AS defect_rate, "
            "dr.reason_code AS reason_code, dr.downtime_hours AS downtime_hours "
            "FROM oee_calc oc "
            "JOIN dim_machine m ON m.machine_id = oc.machine_id "
            "LEFT JOIN downtime_reasons dr ON dr.machine_id = oc.machine_id"
        )

    # OEE by machine — Availability × Performance × Quality per metrics.yml
    if dimension in ("machine_name", "") and metric == "oee":
        trailing_window = _relative_window_from_plan(plan)
        sql = (
            "SELECT m.machine_name AS machine_name, "
            "m.production_line AS production_line, "
            "ROUND(AVG("
            "  CASE WHEN pr.run_time_minutes > 0 AND m.capacity_per_hour > 0 THEN "
            "    ((pr.run_time_minutes - pr.downtime_minutes) / NULLIF(pr.run_time_minutes, 0)) "
            "    * (CASE WHEN pr.actual_qty > (m.capacity_per_hour * pr.run_time_minutes / 60.0) THEN 1.0 ELSE pr.actual_qty / NULLIF(m.capacity_per_hour * pr.run_time_minutes / 60.0, 0) END) "
            "    * ((pr.actual_qty - pr.defect_qty) / NULLIF(pr.actual_qty, 0)) "
            "  END"
            "), 4) AS oee, "
            "SUM(pr.actual_qty) AS actual_qty, "
            "SUM(pr.defect_qty) AS defect_qty "
            "FROM fact_production_run pr "
            "JOIN dim_machine m ON m.machine_id = pr.machine_id"
        )
        if trailing_window is not None:
            window_unit, window_count = trailing_window
            if window_unit == "month":
                sql = apply_where_clause(sql, f"{date_cast('pr.run_date')} >= {month_offset('CURRENT_DATE', window_count)}")
            elif window_unit == "day":
                sql = apply_where_clause(sql, f"{date_cast('pr.run_date')} >= date('now', '-{window_count} days')")
        # QA re-test 2026-07-12: honor an explicit month ("OEE tháng 5 2026") the same
        # way the OTD/revenue builders do — previously the OEE builder ignored the
        # period entirely, so a wrong-year period from the LLM path returned empty.
        sql = apply_where_clause(
            sql,
            _combine_where(
                _explicit_month_filter(plan, "pr.run_date"),
                build_followup_where_clause(
                    conversation_context,
                    {"machine_name": "m.machine_name", "production_line": "m.production_line"},
                ),
            ),
        )
        return apply_rank_direction_to_order(
            f"{sql} GROUP BY m.machine_name, m.production_line ORDER BY oee DESC LIMIT {limit}",
            plan,
        )

    # Production output / yield / defect by machine
    if dimension in ("machine_name", "") and metric == "defect_rate":
        sql = (
            "SELECT m.machine_name AS machine_name, "
            "m.production_line AS production_line, "
            "ROUND(SUM(pr.defect_qty) * 100.0 / NULLIF(SUM(pr.actual_qty), 0), 2) AS defect_rate_pct, "
            "SUM(pr.defect_qty) AS defect_qty, "
            "SUM(pr.actual_qty) AS actual_qty, "
            "ROUND((SUM(pr.actual_qty) - SUM(pr.defect_qty)) * 1.0 / NULLIF(SUM(pr.actual_qty), 0), 4) AS yield_rate "
            "FROM fact_production_run pr "
            "JOIN dim_machine m ON m.machine_id = pr.machine_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {"machine_name": "m.machine_name", "production_line": "m.production_line"},
            ),
        )
        return apply_rank_direction_to_order(
            f"{sql} GROUP BY m.machine_name, m.production_line ORDER BY defect_rate_pct DESC LIMIT {limit}",
            plan,
        )

    if dimension in ("machine_name", "") and metric in ("production_output", "yield_rate", "production_yield", ""):
        sql = (
            "SELECT m.machine_name AS machine_name, "
            "m.production_line AS production_line, "
            "SUM(pr.planned_qty) AS planned_qty, "
            "SUM(pr.actual_qty) AS actual_qty, "
            "SUM(pr.defect_qty) AS defect_qty, "
            "ROUND(SUM(pr.actual_qty) - SUM(pr.planned_qty), 0) AS variance_qty, "
            "ROUND(SUM(pr.actual_qty) * 100.0 / NULLIF(SUM(pr.planned_qty), 0), 1) AS attainment_pct, "
            "ROUND((SUM(pr.actual_qty) - SUM(pr.defect_qty)) * 1.0 / NULLIF(SUM(pr.actual_qty), 0), 4) AS yield_rate, "
            "ROUND(SUM(pr.run_time_minutes) / 60.0, 1) AS runtime_hours "
            "FROM fact_production_run pr "
            "JOIN dim_machine m ON m.machine_id = pr.machine_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {"machine_name": "m.machine_name", "production_line": "m.production_line"},
            ),
        )
        return apply_rank_direction_to_order(
            f"{sql} GROUP BY m.machine_name, m.production_line ORDER BY actual_qty DESC LIMIT {limit}",
            plan,
        )

    # Sales revenue / gross margin allocated by machine + product.
    #
    # Never join order lines directly to production runs and SUM revenue at that
    # grain: one SKU can have many production runs and many orders, which multiplies
    # revenue. Pre-aggregate sales by product, aggregate production by
    # machine/product, then allocate product revenue by actual production share.
    if dimension == "machine_name" and metric in ("sales_revenue", "revenue", "gross_margin_by_sku"):
        sql = (
            "WITH sales_by_product AS ("
            "SELECT so.product_id, "
            "ROUND(SUM(so.revenue), 0) AS product_sales_revenue, "
            "ROUND(SUM(so.revenue - so.cogs), 0) AS product_gross_profit, "
            "SUM(so.qty) AS product_sales_qty "
            "FROM fact_sales_order so "
            "WHERE so.status NOT IN ('cancelled', 'draft') "
            "GROUP BY so.product_id"
            "), production_by_machine_product AS ("
            "SELECT pr.machine_id, pr.product_id, "
            "SUM(pr.actual_qty) AS actual_qty, "
            "SUM(pr.planned_qty) AS planned_qty, "
            "ROUND(SUM(pr.downtime_minutes) / 60.0, 2) AS downtime_hours, "
            "COUNT(pr.id) AS run_count "
            "FROM fact_production_run pr "
            "WHERE pr.product_id IS NOT NULL "
            "GROUP BY pr.machine_id, pr.product_id"
            "), production_product_totals AS ("
            "SELECT product_id, SUM(actual_qty) AS product_actual_qty "
            "FROM production_by_machine_product "
            "GROUP BY product_id"
            ") "
            "SELECT m.machine_name AS machine_name, "
            "m.production_line AS production_line, "
            "p.product_name AS product_name, "
            "p.category AS category, "
            "ROUND(sbp.product_sales_revenue * pbmp.actual_qty / NULLIF(ppt.product_actual_qty, 0), 0) AS sales_revenue, "
            "ROUND(sbp.product_gross_profit * pbmp.actual_qty / NULLIF(ppt.product_actual_qty, 0), 0) AS gross_profit, "
            "CASE WHEN sbp.product_sales_revenue > 0 "
            "THEN ROUND(sbp.product_gross_profit * 100.0 / NULLIF(sbp.product_sales_revenue, 0), 1) "
            "ELSE NULL END AS gross_margin_pct, "
            "pbmp.actual_qty AS actual_qty, "
            "pbmp.planned_qty AS planned_qty, "
            "pbmp.downtime_hours AS downtime_hours, "
            "pbmp.run_count AS run_count "
            "FROM production_by_machine_product pbmp "
            "JOIN production_product_totals ppt ON ppt.product_id = pbmp.product_id "
            "JOIN sales_by_product sbp ON sbp.product_id = pbmp.product_id "
            "JOIN dim_machine m ON m.machine_id = pbmp.machine_id "
            "JOIN dim_product p ON p.product_id = pbmp.product_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {"machine_name": "m.machine_name", "production_line": "m.production_line", "product_name": "p.product_name", "category": "p.category"},
            ),
        )
        return f"{sql} ORDER BY sales_revenue DESC LIMIT {limit}"

    # Sales revenue / margin by product
    if dimension in ("product_name", "") and metric in ("sales_revenue", "revenue", "gross_margin_by_sku"):
        sql = (
            "SELECT p.product_name AS product_name, "
            "p.category AS category, "
            "ROUND(SUM(so.revenue), 0) AS sales_revenue, "
            "ROUND(SUM(so.revenue - so.cogs), 0) AS gross_profit, "
            "CASE WHEN SUM(so.cogs) > 0 THEN ROUND((SUM(so.revenue - so.cogs)) * 100.0 / NULLIF(SUM(so.revenue), 0), 1) ELSE NULL END AS gross_margin_pct, "
            "SUM(so.qty) AS total_qty "
            "FROM fact_sales_order so "
            "JOIN dim_product p ON p.product_id = so.product_id "
            "WHERE so.status NOT IN ('cancelled', 'draft')"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {"product_name": "p.product_name", "category": "p.category"},
            ),
        )
        return f"{sql} GROUP BY p.product_name, p.category ORDER BY sales_revenue DESC LIMIT {limit}"

    return None


def _mechanical_downtime(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """Downtime analysis by machine or reason."""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")

    if metric in ("downtime", "downtime_hours", "downtime_hours_by_reason", "mtbf", ""):
        sql = (
            "SELECT m.machine_name AS machine_name, "
            "m.production_line AS production_line, "
            "dt.reason_code AS reason_code, "
            "ROUND(SUM(dt.duration_minutes) / 60.0, 2) AS downtime_hours, "
            "COUNT(dt.id) AS incident_count "
            "FROM fact_downtime dt "
            "JOIN dim_machine m ON m.machine_id = dt.machine_id"
        )
        sql = apply_where_clause(
            sql,
            _combine_where(
                _explicit_month_filter(plan, "dt.incident_date"),
                build_followup_where_clause(
                    conversation_context,
                    {"machine_name": "m.machine_name", "reason_code": "dt.reason_code", "production_line": "m.production_line"},
                ),
            ),
        )
        return f"{sql} GROUP BY m.machine_name, m.production_line, dt.reason_code ORDER BY downtime_hours DESC LIMIT {limit}"

    return None


def _mechanical_mtbf_mttr(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """P1b: MTBF / MTTR from fact_production_run + fact_downtime without new tables."""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")
    dimension = plan.dimensions[0] if plan.dimensions else ""

    if metric not in ("mtbf_hours", "mttr_hours"):
        return None

    sort_clause = "mtbf_hours DESC" if metric == "mtbf_hours" else "mttr_hours DESC"

    if dimension in ("machine_name", "machine"):
        return (
            "WITH runtime AS ("
            "SELECT pr.machine_id, ROUND(SUM(pr.run_time_minutes) / 60.0, 2) AS runtime_hours "
            "FROM fact_production_run pr GROUP BY pr.machine_id"
            "), incidents AS ("
            "SELECT dt.machine_id, COUNT(*) AS unplanned_incident_count, "
            "ROUND(SUM(dt.duration_minutes) / 60.0, 2) AS repair_hours "
            "FROM fact_downtime dt "
            "WHERE dt.reason_code IS NOT NULL AND dt.reason_code <> 'planned_pm' "
            "GROUP BY dt.machine_id"
            ") "
            "SELECT m.machine_name AS machine_name, "
            "m.production_line AS production_line, "
            "rt.runtime_hours AS runtime_hours, "
            "inc.repair_hours AS repair_hours, "
            "inc.unplanned_incident_count AS unplanned_incident_count, "
            "ROUND(rt.runtime_hours / NULLIF(inc.unplanned_incident_count, 0), 2) AS mtbf_hours, "
            "ROUND(inc.repair_hours / NULLIF(inc.unplanned_incident_count, 0), 2) AS mttr_hours "
            "FROM incidents inc "
            "JOIN runtime rt ON rt.machine_id = inc.machine_id "
            "JOIN dim_machine m ON m.machine_id = inc.machine_id "
            f"ORDER BY {sort_clause} LIMIT {limit}"
        )

    if dimension == "production_line":
        sql = (
            "WITH runtime AS ("
            "SELECT m.production_line AS production_line, ROUND(SUM(pr.run_time_minutes) / 60.0, 2) AS runtime_hours "
            "FROM fact_production_run pr "
            "JOIN dim_machine m ON m.machine_id = pr.machine_id "
            "GROUP BY m.production_line"
            "), incidents AS ("
            "SELECT m.production_line AS production_line, COUNT(*) AS unplanned_incident_count, "
            "ROUND(SUM(dt.duration_minutes) / 60.0, 2) AS repair_hours "
            "FROM fact_downtime dt "
            "JOIN dim_machine m ON m.machine_id = dt.machine_id "
            "WHERE dt.reason_code IS NOT NULL AND dt.reason_code <> 'planned_pm' "
            "GROUP BY m.production_line"
            ") "
            "SELECT inc.production_line AS production_line, "
            "rt.runtime_hours AS runtime_hours, "
            "inc.repair_hours AS repair_hours, "
            "inc.unplanned_incident_count AS unplanned_incident_count, "
            "ROUND(rt.runtime_hours / NULLIF(inc.unplanned_incident_count, 0), 2) AS mtbf_hours, "
            "ROUND(inc.repair_hours / NULLIF(inc.unplanned_incident_count, 0), 2) AS mttr_hours "
            "FROM incidents inc "
            "JOIN runtime rt ON rt.production_line = inc.production_line"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(conversation_context, {"production_line": "inc.production_line"}),
        )
        return f"{sql} ORDER BY {sort_clause} LIMIT {limit}"

    return (
        "WITH runtime AS ("
        "SELECT ROUND(SUM(pr.run_time_minutes) / 60.0, 2) AS runtime_hours "
        "FROM fact_production_run pr"
        "), incidents AS ("
        "SELECT COUNT(*) AS unplanned_incident_count, "
        "ROUND(SUM(dt.duration_minutes) / 60.0, 2) AS repair_hours "
        "FROM fact_downtime dt "
        "WHERE dt.reason_code IS NOT NULL AND dt.reason_code <> 'planned_pm'"
        ") "
        "SELECT rt.runtime_hours AS runtime_hours, "
        "inc.repair_hours AS repair_hours, "
        "inc.unplanned_incident_count AS unplanned_incident_count, "
        "ROUND(rt.runtime_hours / NULLIF(inc.unplanned_incident_count, 0), 2) AS mtbf_hours, "
        "ROUND(inc.repair_hours / NULLIF(inc.unplanned_incident_count, 0), 2) AS mttr_hours "
        "FROM runtime rt CROSS JOIN incidents inc"
    )


# ---------------------------------------------------------------------------
# Real Estate & Services builders
# ---------------------------------------------------------------------------

def _real_estate_revenue(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """Revenue / commission by property, agent, or service line."""
    dimension = plan.dimensions[0] if plan.dimensions else ""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")

    # Revenue by property (project_name: "dự án" collapses to the heavy 'project'
    # intent, so accept it here and group by property for real estate)
    if dimension in ("property_name", "project_name", "") and metric in ("revenue", "booking_revenue", "recognized_revenue_pct_completion", ""):
        sql = (
            "SELECT prop.property_name AS property_name, "
            "prop.property_type AS property_type, "
            "prop.city AS city, "
            "ROUND(SUM(fr.amount), 0) AS revenue, "
            "ROUND(SUM(fr.amount - fr.cogs), 0) AS gross_profit "
            "FROM fact_revenue fr "
            "JOIN dim_property prop ON prop.property_id = fr.property_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {"property_name": "prop.property_name", "property_type": "prop.property_type", "city": "prop.city"},
            ),
        )
        return f"{sql} GROUP BY prop.property_name, prop.property_type, prop.city ORDER BY revenue DESC LIMIT {limit}"

    # Commission by agent (also "agent bán tốt nhất" → revenue proxy)
    if dimension == "agent_name" and metric in ("commission", "total_commission", "commission_payout", "agent_productivity", "revenue", "revenue_net", ""):
        sql = (
            "SELECT a.agent_name AS agent_name, "
            "a.team AS team, "
            "ROUND(SUM(fc.commission_amount), 0) AS total_commission, "
            "COUNT(DISTINCT fc.commission_id) AS deal_count "
            "FROM fact_commission fc "
            "JOIN dim_agent a ON a.agent_id = fc.agent_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {"agent_name": "a.agent_name", "team": "a.team"},
            ),
        )
        return f"{sql} GROUP BY a.agent_name, a.team ORDER BY total_commission DESC LIMIT {limit}"

    return None


def _real_estate_occupancy(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """Occupancy rate by property."""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")

    if metric in ("occupancy_rate", "occupancy", ""):
        sql = (
            "SELECT prop.property_name AS property_name, "
            "prop.property_type AS property_type, "
            "ROUND(SUM(fo.occupied_rooms) * 1.0 / NULLIF(SUM(fo.available_rooms), 0), 4) AS occupancy_rate, "
            "ROUND(AVG(fo.adr), 0) AS avg_daily_rate, "
            "ROUND(SUM(fo.room_revenue), 0) AS room_revenue "
            "FROM fact_occupancy fo "
            "JOIN dim_property prop ON prop.property_id = fo.property_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {"property_name": "prop.property_name", "property_type": "prop.property_type"},
            ),
        )
        return f"{sql} GROUP BY prop.property_name, prop.property_type ORDER BY occupancy_rate ASC LIMIT {limit}"

    return None


def _commerce_sales_metrics(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """Margin, AOV, order count, return rate (fact_sales-level metrics)."""
    dimension = plan.dimensions[0] if plan.dimensions else ""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")

    if metric in ("gross_margin_pct", "gross_profit") and dimension in ("product_name", ""):
        sql = (
            "SELECT p.product_name AS product_name, p.category AS category, "
            "ROUND(SUM(s.revenue), 0) AS revenue, "
            "ROUND(SUM(s.revenue - s.cogs), 0) AS gross_profit, "
            "CASE WHEN SUM(s.cogs) > 0 THEN ROUND(SUM(s.revenue - s.cogs) * 100.0 / NULLIF(SUM(s.revenue), 0), 1) ELSE NULL END AS gross_margin_pct "
            "FROM fact_sales s "
            "JOIN dim_product p ON p.product_id = s.product_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {"product_name": "p.product_name", "category": "p.category"},
            ),
        )
        return f"{sql} GROUP BY p.product_name, p.category ORDER BY gross_margin_pct DESC LIMIT {limit}"

    if metric == "aov":
        return (
            "SELECT ROUND(SUM(s.revenue) * 1.0 / NULLIF(COUNT(DISTINCT s.order_id), 0), 0) AS aov, "
            "COUNT(DISTINCT s.order_id) AS order_count, "
            "ROUND(SUM(s.revenue), 0) AS revenue "
            "FROM fact_sales s"
        )

    if metric == "order_count":
        return "SELECT COUNT(DISTINCT s.order_id) AS order_count FROM fact_sales s"

    if metric == "return_rate":
        return (
            "SELECT ROUND(SUM(s.is_returned) * 100.0 / NULLIF(COUNT(*), 0), 2) AS return_rate_pct, "
            "SUM(s.is_returned) AS returned_lines, COUNT(*) AS total_lines "
            "FROM fact_sales s"
        )

    return None


def _mechanical_customer_ar_defect(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """Customer revenue ranking, channel breakdown, AR aging, defect rate by product."""
    dimension = plan.dimensions[0] if plan.dimensions else ""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")

    # Revenue by customer
    if dimension == "customer_name" and metric in ("revenue", "revenue_net", "sales_revenue", ""):
        sql = (
            "SELECT c.customer_name AS customer_name, "
            "c.channel AS channel, "
            "ROUND(SUM(so.revenue), 0) AS sales_revenue, "
            "COUNT(DISTINCT so.order_id) AS order_count "
            "FROM fact_sales_order so "
            "JOIN dim_customer c ON c.customer_id = so.customer_id "
            "WHERE so.status NOT IN ('cancelled', 'draft')"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(conversation_context, {"customer_name": "c.customer_name", "channel": "c.channel"}),
        )
        return f"{sql} GROUP BY c.customer_name, c.channel ORDER BY sales_revenue DESC LIMIT {limit}"

    # Revenue by channel
    if dimension == "channel" and metric in ("sales_by_channel", "sales_revenue", "revenue", ""):
        sql = (
            "SELECT so.channel AS channel, "
            "ROUND(SUM(so.revenue), 0) AS sales_revenue, "
            "COUNT(DISTINCT so.order_id) AS order_count, "
            "COUNT(DISTINCT so.customer_id) AS customer_count "
            "FROM fact_sales_order so "
            "WHERE so.status NOT IN ('cancelled', 'draft')"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(conversation_context, {"channel": "so.channel"}),
        )
        return f"{sql} GROUP BY so.channel ORDER BY sales_revenue DESC LIMIT {limit}"

    # AR aging by customer
    if metric == "ar_days_outstanding":
        if dimension not in ("customer_name", "customer"):
            return (
                "SELECT ROUND(SUM(ar.outstanding_amount), 0) AS outstanding_amount, "
                "MAX(ar.days_outstanding) AS max_days_outstanding, "
                "COUNT(DISTINCT ar.invoice_id) AS invoice_count "
                "FROM fact_ar_aging ar "
                "WHERE ar.snapshot_date = (SELECT MAX(snapshot_date) FROM fact_ar_aging)"
            )
        sql = (
            "SELECT c.customer_name AS customer_name, "
            "ROUND(SUM(ar.outstanding_amount), 0) AS outstanding_amount, "
            "MAX(ar.days_outstanding) AS max_days_outstanding, "
            "ar.bucket AS bucket "
            "FROM fact_ar_aging ar "
            "JOIN dim_customer c ON c.customer_id = ar.customer_id "
            "WHERE ar.snapshot_date = (SELECT MAX(snapshot_date) FROM fact_ar_aging)"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(conversation_context, {"customer_name": "c.customer_name", "bucket": "ar.bucket"}),
        )
        return f"{sql} GROUP BY c.customer_name, ar.bucket ORDER BY outstanding_amount DESC LIMIT {limit}"

    # Defect rate by product
    if dimension == "product_name" and metric == "defect_rate":
        sql = (
            "SELECT p.product_name AS product_name, "
            "SUM(pr.actual_qty) AS actual_qty, "
            "SUM(pr.defect_qty) AS defect_qty, "
            "ROUND(SUM(pr.defect_qty) * 100.0 / NULLIF(SUM(pr.actual_qty), 0), 2) AS defect_rate_pct "
            "FROM fact_production_run pr "
            "JOIN dim_product p ON p.product_id = pr.product_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(conversation_context, {"product_name": "p.product_name"}),
        )
        return f"{sql} GROUP BY p.product_name ORDER BY defect_rate_pct DESC LIMIT {limit}"

    return None


def _mechanical_defect_pareto(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """P1a: defect Pareto by defect_reason."""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")
    dimension = plan.dimensions[0] if plan.dimensions else ""

    if metric != "defect_by_reason" and dimension not in ("defect_reason", "reason_code"):
        return None

    return (
        "WITH defect_agg AS ("
        "SELECT COALESCE(NULLIF(TRIM(pr.defect_reason), ''), 'unknown') AS defect_reason, "
        "SUM(pr.defect_qty) AS defect_qty, "
        "SUM(pr.actual_qty) AS actual_qty "
        "FROM fact_production_run pr "
        "WHERE pr.defect_qty IS NOT NULL AND pr.defect_qty > 0 "
        "GROUP BY COALESCE(NULLIF(TRIM(pr.defect_reason), ''), 'unknown')"
        ") "
        "SELECT defect_reason AS defect_reason, "
        "defect_qty AS defect_qty, "
        "actual_qty AS actual_qty, "
        "ROUND(defect_qty * 100.0 / NULLIF(SUM(defect_qty) OVER (), 0), 2) AS defect_share_pct, "
        "ROUND(SUM(defect_qty) OVER (ORDER BY defect_qty DESC ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) "
        "* 100.0 / NULLIF(SUM(defect_qty) OVER (), 0), 2) AS cumulative_share_pct, "
        "ROW_NUMBER() OVER (ORDER BY defect_qty DESC) AS reason_rank "
        "FROM defect_agg "
        f"ORDER BY defect_qty DESC LIMIT {limit}"
    )


def _mechanical_inventory(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """Inventory on-hand and WIP value by product."""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")

    if metric == "wip_value":
        sql = (
            "SELECT p.product_name AS product_name, "
            "p.category AS category, "
            "ROUND(SUM(i.qty_wip * i.unit_cost), 0) AS wip_value, "
            "SUM(i.qty_wip) AS qty_wip "
            "FROM fact_inventory_on_hand i "
            "JOIN dim_product p ON p.product_id = i.product_id "
            "WHERE i.snapshot_date = (SELECT MAX(snapshot_date) FROM fact_inventory_on_hand)"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(conversation_context, {"product_name": "p.product_name", "category": "p.category"}),
        )
        return f"{sql} GROUP BY p.product_name, p.category ORDER BY wip_value DESC LIMIT {limit}"

    if metric in ("inventory_on_hand_days", "inventory", ""):
        # Only match explicit inventory metric — empty metric handled by production builder
        if metric == "":
            return None
        sql = (
            "WITH latest_snapshot AS ("
            "SELECT MAX(snapshot_date) AS snapshot_date FROM fact_inventory_on_hand"
            "), sales_90d AS ("
            "SELECT so.product_id AS product_id, SUM(so.qty) AS sold_qty_90d "
            "FROM fact_sales_order so "
            "CROSS JOIN latest_snapshot ls "
            "WHERE so.status NOT IN ('cancelled', 'draft') "
            "AND date(so.order_date) >= date(ls.snapshot_date, '-90 days') "
            "AND date(so.order_date) <= date(ls.snapshot_date) "
            "GROUP BY so.product_id"
            ") "
            "SELECT p.product_name AS product_name, "
            "p.category AS category, "
            "ROUND(SUM(i.qty_on_hand) * 90.0 / NULLIF(MAX(s90.sold_qty_90d), 0), 2) AS inventory_days, "
            "SUM(i.qty_on_hand) AS qty_on_hand, "
            "SUM(i.qty_wip) AS qty_wip, "
            "SUM(i.qty_reserved) AS qty_reserved, "
            "ROUND(SUM(i.qty_on_hand * i.unit_cost), 0) AS inventory_value "
            "FROM fact_inventory_on_hand i "
            "JOIN dim_product p ON p.product_id = i.product_id "
            "LEFT JOIN sales_90d s90 ON s90.product_id = i.product_id "
            "WHERE i.snapshot_date = (SELECT snapshot_date FROM latest_snapshot)"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(conversation_context, {"product_name": "p.product_name", "category": "p.category"}),
        )
        # NULLS LAST keeps no-recent-sales SKUs (inventory_days IS NULL) at the
        # bottom. A bare alias in ORDER BY is legal on both dialects; a SELECT
        # alias INSIDE an expression (e.g. CASE WHEN inventory_days …) is NOT —
        # Postgres raises "column inventory_days does not exist" while SQLite
        # allows it, so the builder silently fell back to the LLM path on prod.
        return (
            f"{sql} GROUP BY p.product_name, p.category "
            f"ORDER BY inventory_days DESC NULLS LAST LIMIT {limit}"
        )

    return None


# ---------------------------------------------------------------------------
# B1 — production_lead_time_days
# ---------------------------------------------------------------------------

def _mechanical_lead_time(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """B1: Lead time sản xuất trung bình per metrics.yml formula.

    Formula (source of truth — metrics.yml):
        AVG((run_time_minutes + setup_minutes) / 60.0 / 8.0)
        FROM fact_production_run WHERE actual_qty > 0

    Dimensions: product_name, customer_name, or aggregate.
    """
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")
    dimension = plan.dimensions[0] if plan.dimensions else ""

    if metric not in ("production_lead_time_days", "lead_time", "cycle_time"):
        return None

    lead_time_expr = "ROUND(AVG((pr.run_time_minutes + pr.setup_minutes) / 60.0 / 8.0), 2)"

    if dimension == "product_name":
        sql = (
            "SELECT p.product_name AS product_name, "
            "p.category AS category, "
            f"{lead_time_expr} AS lead_time_days, "
            "COUNT(pr.id) AS run_count "
            "FROM fact_production_run pr "
            "JOIN dim_product p ON p.product_id = pr.product_id "
            "WHERE pr.actual_qty > 0"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(conversation_context, {"product_name": "p.product_name", "category": "p.category"}),
        )
        return f"{sql} GROUP BY p.product_name, p.category ORDER BY lead_time_days DESC LIMIT {limit}"

    if dimension == "customer_name":
        sql = (
            "WITH product_lead_time AS ("
            "SELECT pr.product_id, "
            f"{lead_time_expr} AS lead_time_days, "
            "COUNT(pr.id) AS run_count "
            "FROM fact_production_run pr "
            "WHERE pr.actual_qty > 0 AND pr.product_id IS NOT NULL "
            "GROUP BY pr.product_id"
            "), customer_products AS ("
            "SELECT DISTINCT so.customer_id, so.product_id "
            "FROM fact_sales_order so "
            "WHERE so.status NOT IN ('cancelled', 'draft')"
            ") "
            "SELECT c.customer_name AS customer_name, "
            "ROUND(AVG(plt.lead_time_days), 2) AS lead_time_days, "
            "SUM(plt.run_count) AS run_count "
            "FROM customer_products cp "
            "JOIN product_lead_time plt ON plt.product_id = cp.product_id "
            "JOIN dim_customer c ON c.customer_id = cp.customer_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(conversation_context, {"customer_name": "c.customer_name"}),
        )
        return f"{sql} GROUP BY c.customer_name ORDER BY lead_time_days DESC LIMIT {limit}"

    # Aggregate (no dimension)
    return (
        f"SELECT {lead_time_expr} AS lead_time_days, "
        "COUNT(pr.id) AS run_count, "
        "SUM(pr.actual_qty) AS total_qty "
        "FROM fact_production_run pr "
        "WHERE pr.actual_qty > 0"
    )


# ---------------------------------------------------------------------------
# OTD / actual order lead time / late-order
# ---------------------------------------------------------------------------

def _mechanical_otd(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """P0: on-time delivery / late-order / actual lead-time from fact_sales_order."""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")
    dimension = plan.dimensions[0] if plan.dimensions else ""

    if metric not in ("otd_pct", "late_order_rate", "order_lead_time_days"):
        return None

    shipped_where = (
        "so.status = 'shipped' "
        "AND so.actual_ship_date IS NOT NULL "
        "AND so.promised_date IS NOT NULL "
        "AND so.order_date IS NOT NULL"
    )
    on_time_case = (
        "CASE WHEN "
        f"{date_cast('so.actual_ship_date')} <= {date_cast('so.promised_date')} "
        "THEN 1 ELSE 0 END"
    )
    late_case = (
        "CASE WHEN "
        f"{date_cast('so.actual_ship_date')} > {date_cast('so.promised_date')} "
        "THEN 1 ELSE 0 END"
    )
    # `_pct` columns are percentage points (0–100) on this path so they align with
    # the rest of the KPI surface and the percentage formatter does not rescale them.
    otd_expr = f"ROUND(SUM({on_time_case}) * 100.0 / NULLIF(COUNT(DISTINCT so.order_id), 0), 4)"
    late_expr = f"ROUND(SUM({late_case}) * 1.0 / NULLIF(COUNT(DISTINCT so.order_id), 0), 4)"
    lead_expr = f"ROUND(AVG({date_diff_days('so.actual_ship_date', 'so.order_date')}), 2)"
    order_clause = {
        "otd_pct": "otd_pct DESC",
        "late_order_rate": "late_order_rate DESC",
        "order_lead_time_days": "order_lead_time_days DESC",
    }.get(metric, "otd_pct DESC")

    if dimension in ("customer_name", "customer"):
        sql = (
            "SELECT c.customer_name AS customer_name, "
            "c.channel AS channel, "
            "COUNT(DISTINCT so.order_id) AS shipped_order_count, "
            f"SUM({on_time_case}) AS on_time_order_count, "
            f"{otd_expr} AS otd_pct, "
            f"{late_expr} AS late_order_rate, "
            f"{lead_expr} AS order_lead_time_days "
            "FROM fact_sales_order so "
            "JOIN dim_customer c ON c.customer_id = so.customer_id "
            f"WHERE {shipped_where}"
        )
        sql = apply_where_clause(
            sql,
            _combine_where(
                _explicit_month_filter(plan, "so.promised_date"),
                build_followup_where_clause(conversation_context, {"customer_name": "c.customer_name", "channel": "c.channel"}),
            ),
        )
        return f"{sql} GROUP BY c.customer_name, c.channel ORDER BY {order_clause} LIMIT {limit}"

    if dimension in ("product_name", "product", "sku"):
        sql = (
            "SELECT p.sku AS sku, "
            "p.product_name AS product_name, "
            "p.category AS category, "
            "COUNT(DISTINCT so.order_id) AS shipped_order_count, "
            f"SUM({on_time_case}) AS on_time_order_count, "
            f"{otd_expr} AS otd_pct, "
            f"{late_expr} AS late_order_rate, "
            f"{lead_expr} AS order_lead_time_days "
            "FROM fact_sales_order so "
            "JOIN dim_product p ON p.product_id = so.product_id "
            f"WHERE {shipped_where}"
        )
        sql = apply_where_clause(
            sql,
            _combine_where(
                _explicit_month_filter(plan, "so.promised_date"),
                build_followup_where_clause(conversation_context, {"product_name": "p.product_name", "sku": "p.sku", "category": "p.category"}),
            ),
        )
        return f"{sql} GROUP BY p.sku, p.product_name, p.category ORDER BY {order_clause} LIMIT {limit}"

    if dimension == "channel":
        sql = (
            "SELECT so.channel AS channel, "
            "COUNT(DISTINCT so.order_id) AS shipped_order_count, "
            f"SUM({on_time_case}) AS on_time_order_count, "
            f"{otd_expr} AS otd_pct, "
            f"{late_expr} AS late_order_rate, "
            f"{lead_expr} AS order_lead_time_days "
            "FROM fact_sales_order so "
            f"WHERE {shipped_where}"
        )
        sql = apply_where_clause(
            sql,
            _combine_where(
                _explicit_month_filter(plan, "so.promised_date"),
                build_followup_where_clause(conversation_context, {"channel": "so.channel"}),
            ),
        )
        return f"{sql} GROUP BY so.channel ORDER BY {order_clause} LIMIT {limit}"

    sql = (
        "SELECT "
        "COUNT(DISTINCT so.order_id) AS shipped_order_count, "
        f"SUM({on_time_case}) AS on_time_order_count, "
        f"{otd_expr} AS otd_pct, "
        f"{late_expr} AS late_order_rate, "
        f"{lead_expr} AS order_lead_time_days "
        "FROM fact_sales_order so "
        f"WHERE {shipped_where}"
    )
    month_filter = _explicit_month_filter(plan, "so.promised_date")
    if month_filter:
        sql = apply_where_clause(sql, month_filter)
    return sql


# ---------------------------------------------------------------------------
# B2 — MoM channel revenue comparison
# ---------------------------------------------------------------------------

def _mechanical_channel_mom(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """B2: Doanh thu kênh tháng này vs tháng trước (MoM growth).

    Uses date_cast() on order_date (TEXT column) for Postgres safety.
    month_offset returns start-of-month date; filter: [start, start+1month).
    """
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")
    dimension = plan.dimensions[0] if plan.dimensions else ""

    if metric not in ("sales_by_channel", "sales_revenue", "revenue", "") or dimension != "channel":
        return None
    # Only trigger MoM variant when time_grain is month or query_mode is comparison/trend
    if plan.query_mode not in ("comparison", "trend") and plan.time_grain not in ("month",):
        return None

    this_start = month_offset("CURRENT_DATE", 0)
    prev_start = month_offset("CURRENT_DATE", 1)
    next_start = month_offset("CURRENT_DATE", -1)  # start of NEXT month — upper bound of "this month"
    dc = date_cast("so.order_date")

    return (
        "WITH this_month AS ("
        "SELECT so.channel AS channel, ROUND(SUM(so.revenue), 0) AS revenue "
        "FROM fact_sales_order so "
        f"WHERE {dc} >= {this_start} AND {dc} < {next_start} "
        "AND so.status NOT IN ('cancelled', 'draft') "
        "GROUP BY so.channel"
        "), prev_month AS ("
        "SELECT so.channel AS channel, ROUND(SUM(so.revenue), 0) AS revenue "
        "FROM fact_sales_order so "
        f"WHERE {dc} >= {prev_start} AND {dc} < {this_start} "
        "AND so.status NOT IN ('cancelled', 'draft') "
        "GROUP BY so.channel"
        ") "
        "SELECT COALESCE(t.channel, p.channel) AS channel, "
        "COALESCE(t.revenue, 0) AS revenue_this_month, "
        "COALESCE(p.revenue, 0) AS revenue_prev_month, "
        "ROUND((COALESCE(t.revenue, 0) - COALESCE(p.revenue, 0)) * 100.0 "
        "/ NULLIF(COALESCE(p.revenue, 0), 0), 1) AS growth_pct "
        "FROM this_month t "
        "FULL OUTER JOIN prev_month p ON p.channel = t.channel "
        f"ORDER BY growth_pct DESC LIMIT {limit}"
    )


# ---------------------------------------------------------------------------
# B3 — Production line output vs plan
# ---------------------------------------------------------------------------

def _mechanical_production_line(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """B3: Sản lượng thực vs kế hoạch theo dây chuyền sản xuất."""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")
    dimension = plan.dimensions[0] if plan.dimensions else ""

    if dimension != "production_line":
        return None
    if metric not in ("production_yield", "production_output", "oee", "defect_rate", ""):
        return None

    sql = (
        "SELECT m.production_line AS production_line, "
        "SUM(pr.actual_qty) AS output_actual, "
        "SUM(pr.planned_qty) AS output_planned, "
        "ROUND(SUM(pr.actual_qty) * 100.0 / NULLIF(SUM(pr.planned_qty), 0), 1) AS yield_pct, "
        "SUM(pr.defect_qty) AS defect_qty, "
        "ROUND(SUM(pr.defect_qty) * 100.0 / NULLIF(SUM(pr.actual_qty), 0), 2) AS defect_rate_pct "
        "FROM fact_production_run pr "
        "JOIN dim_machine m ON m.machine_id = pr.machine_id"
    )
    sql = apply_where_clause(
        sql,
        build_followup_where_clause(conversation_context, {"production_line": "m.production_line"}),
    )
    return f"{sql} GROUP BY m.production_line ORDER BY output_actual DESC LIMIT {limit}"


# ---------------------------------------------------------------------------
# B4 — Shift breakdown
# ---------------------------------------------------------------------------

def _mechanical_shift_breakdown(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """B4: Sản lượng + defect rate + downtime theo ca (day/night/overtime)."""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")
    dimension = plan.dimensions[0] if plan.dimensions else ""

    if dimension != "shift":
        return None

    # Production metrics by shift
    if metric in ("production_yield", "production_output", "defect_rate", "oee", ""):
        sql = (
            "SELECT pr.shift AS shift, "
            "SUM(pr.actual_qty) AS actual_qty, "
            "SUM(pr.planned_qty) AS planned_qty, "
            "SUM(pr.defect_qty) AS defect_qty, "
            "ROUND(SUM(pr.defect_qty) * 100.0 / NULLIF(SUM(pr.actual_qty), 0), 2) AS defect_rate_pct, "
            "ROUND(SUM(pr.downtime_minutes) / 60.0, 2) AS downtime_hours "
            "FROM fact_production_run pr"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(conversation_context, {"shift": "pr.shift"}),
        )
        return f"{sql} GROUP BY pr.shift ORDER BY actual_qty DESC LIMIT {limit}"

    # Downtime by shift
    if metric in ("downtime_hours_by_reason", "downtime_hours", "downtime"):
        sql = (
            "SELECT dt.shift AS shift, "
            "dt.reason_code AS reason_code, "
            "ROUND(SUM(dt.duration_minutes) / 60.0, 2) AS downtime_hours, "
            "COUNT(dt.id) AS incident_count "
            "FROM fact_downtime dt "
            "WHERE dt.shift IS NOT NULL"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(conversation_context, {"shift": "dt.shift", "reason_code": "dt.reason_code"}),
        )
        return f"{sql} GROUP BY dt.shift, dt.reason_code ORDER BY downtime_hours DESC LIMIT {limit}"

    return None


# ---------------------------------------------------------------------------
# B5 — Customer revenue + gross margin composite
# ---------------------------------------------------------------------------

def _mechanical_customer_margin(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """B5: Top KH theo doanh thu kèm gross margin (pre-aggregated, no row duplication)."""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")
    dimension = plan.dimensions[0] if plan.dimensions else ""

    if dimension != "customer_name":
        return None
    if metric not in ("gross_margin_by_sku", "gross_margin_pct", "gross_profit", "sales_revenue", "revenue", ""):
        return None
    # Only trigger when margin is explicitly requested (not plain revenue ranking)
    if metric not in ("gross_margin_by_sku", "gross_margin_pct", "gross_profit"):
        return None

    sql = (
        "SELECT c.customer_name AS customer_name, "
        "c.channel AS channel, "
        "ROUND(SUM(so.revenue), 0) AS sales_revenue, "
        "ROUND(SUM(so.revenue - so.cogs), 0) AS gross_profit, "
        "ROUND((SUM(so.revenue - so.cogs)) * 100.0 / NULLIF(SUM(so.revenue), 0), 1) AS gross_margin_pct, "
        "COUNT(DISTINCT so.order_id) AS order_count "
        "FROM fact_sales_order so "
        "JOIN dim_customer c ON c.customer_id = so.customer_id "
        "WHERE so.status NOT IN ('cancelled', 'draft')"
    )
    sql = apply_where_clause(
        sql,
        build_followup_where_clause(conversation_context, {"customer_name": "c.customer_name", "channel": "c.channel"}),
    )
    return f"{sql} GROUP BY c.customer_name, c.channel ORDER BY sales_revenue DESC LIMIT {limit}"


def _mechanical_sku_margin(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """B5b: Gross margin by SKU/product (revenue, cogs from fact_sales_order).

    Fires when a margin KPI is requested on a product/sku dimension. Routed
    BEFORE the lead-time builder so a fusion question like
    "...SKU... biên lợi nhuận" computes margin from SQL (authoritative) instead
    of latching onto an incidental production_lead_time KPI and never emitting a
    margin column — the prod QA #8 failure where SQL produced no margin, so the
    SQL pipeline returned nothing and fusion degraded to RAG-only ("chưa thể tính
    biên lợi nhuận"). Margin source-of-truth: metrics.yml gross_margin_by_sku.
    """
    margin_metrics = {"gross_margin_by_sku", "gross_margin_pct", "gross_profit"}
    if not (set(plan.kpis or []) & margin_metrics or (plan.ranking_metric or "") in margin_metrics):
        return None
    dimension = plan.dimensions[0] if plan.dimensions else ""
    if dimension not in ("product_name", "sku"):
        return None
    sql = (
        "SELECT p.product_name AS product_name, "
        "p.sku AS sku, "
        "p.category AS category, "
        "ROUND(SUM(so.revenue), 0) AS sales_revenue, "
        "ROUND(SUM(so.revenue - so.cogs), 0) AS gross_profit, "
        "ROUND((SUM(so.revenue - so.cogs)) * 100.0 / NULLIF(SUM(so.revenue), 0), 1) AS gross_margin_pct, "
        "COUNT(DISTINCT so.order_id) AS order_count "
        "FROM fact_sales_order so "
        "JOIN dim_product p ON p.product_id = so.product_id "
        "WHERE so.status NOT IN ('cancelled', 'draft')"
    )
    sql = apply_where_clause(
        sql,
        build_followup_where_clause(
            conversation_context,
            {"product_name": "p.product_name", "sku": "p.sku", "category": "p.category"},
        ),
    )
    return f"{sql} GROUP BY p.product_name, p.sku, p.category ORDER BY sales_revenue DESC LIMIT {limit}"


# ---------------------------------------------------------------------------
# B6 — Time-series trend (6 months)
# ---------------------------------------------------------------------------

def _mechanical_trend_6m(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """B6: Xu hướng 6 tháng cho oee / defect_rate / sales_revenue.

    Groups by month_bucket(date_col). Uses date_cast() for Postgres safety.
    """
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")

    if plan.query_mode != "trend":
        return None

    # Grain-aware bucket + window. "... theo ngày" → day bucket over a ~2-month
    # window (covers the latest month at day grain → enough points for a
    # brushable line); otherwise the original month bucket over 6 months. The
    # bucket helper (a per-column closure) keeps each branch dialect-safe.
    is_day = getattr(plan, "time_grain", "") == "day"
    bucket = day_bucket if is_day else month_bucket
    window_start = month_offset("CURRENT_DATE", 2 if is_day else 6)
    period_limit = max(limit, 62) if is_day else limit

    if metric in ("sales_revenue", "revenue", "sales_by_channel"):
        dc = date_cast("so.order_date")
        mb = bucket("so.order_date")
        return (
            f"SELECT {mb} AS period, "
            "ROUND(SUM(so.revenue), 0) AS sales_revenue, "
            "ROUND(SUM(so.revenue - so.cogs), 0) AS gross_profit, "
            "COUNT(DISTINCT so.order_id) AS order_count "
            "FROM fact_sales_order so "
            f"WHERE {dc} >= {window_start} "
            "AND so.status NOT IN ('cancelled', 'draft') "
            f"GROUP BY {mb} ORDER BY period ASC LIMIT {period_limit}"
        )

    if metric in ("otd_pct", "on_time_delivery_pct", "late_order_rate", "order_lead_time_days"):
        dc = date_cast("so.order_date")
        mb = bucket("so.order_date")
        on_time = f"{date_cast('so.actual_ship_date')} <= {date_cast('so.promised_date')}"
        # `otd_pct` is percentage points (0–100) so the percentage formatter does not
        # rescale it — mirrors the by-dimension OTD builder (otd_expr, ~:983).
        return (
            f"SELECT {mb} AS period, "
            f"ROUND(SUM(CASE WHEN {on_time} THEN 1 ELSE 0 END) * 100.0 / NULLIF(COUNT(DISTINCT so.order_id), 0), 4) AS otd_pct, "
            "COUNT(DISTINCT so.order_id) AS shipped_order_count "
            "FROM fact_sales_order so "
            f"WHERE {dc} >= {window_start} "
            "AND so.status = 'shipped' AND so.actual_ship_date IS NOT NULL AND so.promised_date IS NOT NULL "
            f"GROUP BY {mb} ORDER BY period ASC LIMIT {period_limit}"
        )

    # "Sản lượng / khối lượng sản xuất" is production VOLUME → lead with
    # SUM(actual_qty); do NOT route it through the OEE formula (a ratio), which
    # would chart OEE under a "sản lượng" question (prod E2E D2 finding).
    if metric in ("production_yield", "production_output", "actual_qty"):
        dc = date_cast("pr.run_date")
        mb = bucket("pr.run_date")
        return (
            f"SELECT {mb} AS period, "
            "SUM(pr.actual_qty) AS actual_qty, "
            "SUM(pr.planned_qty) AS planned_qty, "
            "SUM(pr.defect_qty) AS defect_qty "
            "FROM fact_production_run pr "
            f"WHERE {dc} >= {window_start} "
            f"GROUP BY {mb} ORDER BY period ASC LIMIT {period_limit}"
        )

    if metric == "oee":
        dc = date_cast("pr.run_date")
        mb = bucket("pr.run_date")
        return (
            f"SELECT {mb} AS period, "
            "ROUND(AVG(CASE WHEN pr.run_time_minutes > 0 AND m.capacity_per_hour > 0 THEN "
            "((pr.run_time_minutes - pr.downtime_minutes) / NULLIF(pr.run_time_minutes, 0)) "
            "* (CASE WHEN pr.actual_qty > (m.capacity_per_hour * pr.run_time_minutes / 60.0) THEN 1.0 ELSE pr.actual_qty / NULLIF(m.capacity_per_hour * pr.run_time_minutes / 60.0, 0) END) "
            "* ((pr.actual_qty - pr.defect_qty) / NULLIF(pr.actual_qty, 0)) END), 4) AS oee, "
            "ROUND(SUM(pr.defect_qty) * 100.0 / NULLIF(SUM(pr.actual_qty), 0), 2) AS defect_rate_pct, "
            "SUM(pr.actual_qty) AS actual_qty "
            "FROM fact_production_run pr "
            "JOIN dim_machine m ON m.machine_id = pr.machine_id "
            f"WHERE {dc} >= {window_start} "
            f"GROUP BY {mb} ORDER BY period ASC LIMIT {period_limit}"
        )

    if metric == "defect_rate":
        dc = date_cast("pr.run_date")
        mb = bucket("pr.run_date")
        return (
            f"SELECT {mb} AS period, "
            "ROUND(SUM(pr.defect_qty) * 100.0 / NULLIF(SUM(pr.actual_qty), 0), 2) AS defect_rate_pct, "
            "SUM(pr.defect_qty) AS defect_qty, "
            "SUM(pr.actual_qty) AS actual_qty, "
            "ROUND(AVG(CASE WHEN pr.run_time_minutes > 0 AND m.capacity_per_hour > 0 THEN "
            "((pr.run_time_minutes - pr.downtime_minutes) / NULLIF(pr.run_time_minutes, 0)) "
            "* (CASE WHEN pr.actual_qty > (m.capacity_per_hour * pr.run_time_minutes / 60.0) THEN 1.0 ELSE pr.actual_qty / NULLIF(m.capacity_per_hour * pr.run_time_minutes / 60.0, 0) END) "
            "* ((pr.actual_qty - pr.defect_qty) / NULLIF(pr.actual_qty, 0)) END), 4) AS oee "
            "FROM fact_production_run pr "
            "JOIN dim_machine m ON m.machine_id = pr.machine_id "
            f"WHERE {dc} >= {window_start} "
            f"GROUP BY {mb} ORDER BY period ASC LIMIT {period_limit}"
        )

    if metric in ("downtime_hours_by_reason", "downtime_hours"):
        dc = date_cast("dt.incident_date")
        mb = bucket("dt.incident_date")
        return (
            f"SELECT {mb} AS period, "
            "ROUND(SUM(dt.duration_minutes) / 60.0, 2) AS downtime_hours, "
            "COUNT(dt.id) AS incident_count "
            "FROM fact_downtime dt "
            f"WHERE {dc} >= {window_start} "
            f"GROUP BY {mb} ORDER BY period ASC LIMIT {period_limit}"
        )

    return None


# ---------------------------------------------------------------------------
# B8 — Chart point-drill: customer clicked on mechanical top-customer chart
# ---------------------------------------------------------------------------

def _mechanical_drill_by_customer(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """B8: Direct customer-point drill for mechanical chart clicks.

    Fires when conversation_context carries drill=True and focus_dimension=customer_name.
    Returns correct mechanical columns (customer_name, channel, sales_revenue,
    order_count) so the DrillResultModal never shows heavy-industry labels.
    """
    if not conversation_context or not conversation_context.get("drill"):
        return None
    focus_dim = str(conversation_context.get("focus_dimension") or "").strip().lower()
    if focus_dim != "customer_name":
        return None
    sql = (
        "SELECT c.customer_name AS customer_name, "
        "c.channel AS channel, "
        "ROUND(SUM(so.revenue), 0) AS sales_revenue, "
        "COUNT(DISTINCT so.order_id) AS order_count "
        "FROM fact_sales_order so "
        "JOIN dim_customer c ON c.customer_id = so.customer_id "
        "WHERE so.status NOT IN ('cancelled', 'draft')"
    )
    where = build_followup_where_clause(
        conversation_context, {"customer_name": "c.customer_name", "channel": "c.channel"}
    )
    sql = apply_where_clause(sql, where)
    return f"{sql} GROUP BY c.customer_name, c.channel ORDER BY sales_revenue DESC LIMIT {limit}"


# B7 — Follow-up drill: machine → downtime reasons via conversation_context
# ---------------------------------------------------------------------------

def _mechanical_followup_downtime_drill(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """B7: Follow-up drill — sau 'máy nào OEE thấp nhất' → 'máy đó dừng vì lý do gì'.

    Detects machine_name in conversation_context.focus_values and routes
    deterministically to downtime-by-reason for that specific machine.
    """
    if not conversation_context:
        return None

    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")
    if metric not in ("downtime_hours_by_reason", "downtime_hours", "downtime", ""):
        return None

    # Extract machine focus from conversation context
    focus_values = conversation_context.get("focus_values") or {}
    machine_name = None
    if isinstance(focus_values, dict):
        machine_name = focus_values.get("machine_name") or focus_values.get("machine")
    if not machine_name:
        # Also check previous_columns for machine context
        prev_cols = conversation_context.get("previous_columns") or []
        if "machine_name" not in prev_cols:
            return None
        # machine_name in previous result but no focus_value → let LLM handle
        return None

    safe_machine = sql_safe(str(machine_name))
    sql = (
        "SELECT m.machine_name AS machine_name, "
        "dt.reason_code AS reason_code, "
        "ROUND(SUM(dt.duration_minutes) / 60.0, 2) AS downtime_hours, "
        "COUNT(dt.id) AS incident_count "
        "FROM fact_downtime dt "
        "JOIN dim_machine m ON m.machine_id = dt.machine_id "
        f"WHERE m.machine_name = '{safe_machine}'"
    )
    return f"{sql} GROUP BY m.machine_name, dt.reason_code ORDER BY downtime_hours DESC LIMIT {limit}"


def _real_estate_adr_units(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """ADR / RevPAR by property and units sold."""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")

    if metric in ("adr", "revpar"):
        return (
            "SELECT prop.property_name AS property_name, "
            "ROUND(AVG(fo.adr), 0) AS adr, "
            "ROUND(SUM(fo.room_revenue), 0) AS room_revenue "
            "FROM fact_occupancy fo "
            "JOIN dim_property prop ON prop.property_id = fo.property_id "
            f"GROUP BY prop.property_name ORDER BY adr DESC LIMIT {limit}"
        )

    if metric == "units_sold":
        return (
            "SELECT prop.property_name AS property_name, "
            "COUNT(fs.sale_id) AS units_sold, "
            "ROUND(SUM(fs.sale_price), 0) AS total_sales_value "
            "FROM fact_sales fs "
            "JOIN dim_unit u ON u.unit_id = fs.unit_id "
            "JOIN dim_property prop ON prop.property_id = u.property_id "
            f"GROUP BY prop.property_name ORDER BY units_sold DESC LIMIT {limit}"
        )

    return None


def _real_estate_new_customers(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """Count new customers (first purchase in the current month)."""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")

    if metric not in ("new_customers",):
        return None

    # "New customer" = customer whose earliest contract_date is in the same
    # month as the latest data point (i.e. their first-ever purchase was this month).
    mb_first = month_bucket("MIN(fs.contract_date)")
    mb_max = month_bucket("(SELECT MAX(fs2.contract_date) FROM fact_sales fs2)")
    return (
        "SELECT COUNT(*) AS new_customers "
        "FROM (SELECT fs.customer_id "
        "FROM fact_sales fs "
        "GROUP BY fs.customer_id "
        f"HAVING {mb_first} = {mb_max}) sub"
    )


def _real_estate_pipeline_asp_cogs(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """W3.1: Five missing real_estate builders.

    cogs_pct_fnb     — F&B / service cost-of-goods % from fact_revenue
    pipeline_coverage — pending/confirmed bookings count + value
    conversion_rate  — booking-to-sale conversion rate
    sell_through_rate — % units sold per property (dim_unit.status)
    asp              — average selling price from fact_sales
    """
    dimension = plan.dimensions[0] if plan.dimensions else ""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "")

    # cogs_pct_fnb: F&B/service cost % (fact_revenue.cogs / fact_revenue.amount)
    if metric == "cogs_pct_fnb":
        sql = (
            "SELECT sl.service_name AS service_name, "
            "sl.service_type AS service_type, "
            "ROUND(SUM(fr.cogs), 0) AS total_cogs, "
            "ROUND(SUM(fr.amount), 0) AS total_revenue, "
            "ROUND(SUM(fr.cogs) * 100.0 / NULLIF(SUM(fr.amount), 0), 1) AS cogs_pct "
            "FROM fact_revenue fr "
            "JOIN dim_service_line sl ON sl.service_id = fr.service_id "
            "WHERE sl.service_type = 'fnb'"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {"service_name": "sl.service_name", "service_type": "sl.service_type"},
            ),
        )
        return f"{sql} GROUP BY sl.service_name, sl.service_type ORDER BY cogs_pct DESC LIMIT {limit}"

    # pipeline_coverage: pending/confirmed bookings (not yet converted to sale)
    if metric == "pipeline_coverage":
        sql = (
            "SELECT prop.property_name AS property_name, "
            "COUNT(fb.booking_id) AS booking_count, "
            "ROUND(SUM(fb.booking_amount), 0) AS booking_value "
            "FROM fact_booking fb "
            "JOIN dim_property prop ON prop.property_id = fb.property_id "
            "WHERE fb.status IN ('pending', 'confirmed')"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {"property_name": "prop.property_name"},
            ),
        )
        return f"{sql} GROUP BY prop.property_name ORDER BY booking_value DESC LIMIT {limit}"

    # conversion_rate: bookings converted to actual sales
    if metric == "conversion_rate":
        return (
            "SELECT "
            "COUNT(DISTINCT fb.booking_id) AS total_bookings, "
            "COUNT(DISTINCT fs.sale_id) AS converted_sales, "
            "ROUND(COUNT(DISTINCT fs.sale_id) * 100.0 / "
            "    NULLIF(COUNT(DISTINCT fb.booking_id), 0), 1) AS conversion_rate_pct "
            "FROM fact_booking fb "
            "LEFT JOIN fact_sales fs ON fs.booking_id = fb.booking_id"
        )

    # sell_through_rate: % units sold per property (dim_unit.status = 'sold')
    if metric == "sell_through_rate":
        sql = (
            "SELECT prop.property_name AS property_name, "
            "COUNT(u.unit_id) AS total_units, "
            "SUM(CASE WHEN u.status = 'sold' THEN 1 ELSE 0 END) AS units_sold, "
            "ROUND(SUM(CASE WHEN u.status = 'sold' THEN 1 ELSE 0 END) * 100.0 / "
            "    NULLIF(COUNT(u.unit_id), 0), 1) AS sell_through_rate_pct "
            "FROM dim_unit u "
            "JOIN dim_property prop ON prop.property_id = u.property_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {"property_name": "prop.property_name", "property_type": "prop.property_type"},
            ),
        )
        return f"{sql} GROUP BY prop.property_name ORDER BY sell_through_rate_pct DESC LIMIT {limit}"

    # asp: average selling price per property (or overall)
    if metric == "asp":
        if dimension == "property_name":
            sql = (
                "SELECT prop.property_name AS property_name, "
                "COUNT(fs.sale_id) AS units_sold, "
                "ROUND(AVG(fs.sale_price), 0) AS asp "
                "FROM fact_sales fs "
                "JOIN dim_unit u ON u.unit_id = fs.unit_id "
                "JOIN dim_property prop ON prop.property_id = u.property_id"
            )
            sql = apply_where_clause(
                sql,
                build_followup_where_clause(
                    conversation_context,
                    {"property_name": "prop.property_name"},
                ),
            )
            return f"{sql} GROUP BY prop.property_name ORDER BY asp DESC LIMIT {limit}"
        return (
            "SELECT ROUND(AVG(fs.sale_price), 0) AS asp, "
            "COUNT(fs.sale_id) AS units_sold, "
            "ROUND(SUM(fs.sale_price), 0) AS total_sales_value "
            "FROM fact_sales fs"
        )

    return None


# ---------------------------------------------------------------------------
# pmo_task_tracking builders (single flat fact table: fact_dtl_obt_task)
# ---------------------------------------------------------------------------

_PMO_STATUS_SQL: dict[str, str] = {
    "on_track": "t.task_status = 'Đang triển khai (đúng tiến độ)'",
    "behind": "t.task_status = 'Đang triển khai (chậm tiến độ)'",
    "done": "t.task_status = 'Hoàn thành'",
    # "chưa hoàn thành" covers every task the board has not closed, including the
    # ones with no status at all — a snapshot where nothing is marked 'Hoàn thành'
    # must answer 389, not 0.
    "not_done": "COALESCE(t.task_status, '') <> 'Hoàn thành'",
    "not_started": "t.task_status = 'Chưa thực hiện'",
    "blocked": "t.task_status = 'Vướng mắc/ cần hỗ trợ'",
    "no_status": "t.task_status IS NULL",
}

_PMO_DIMS = ("lead_department", "task_group_name", "task_type_name", "unit_type")
# Catalogue ("danh mục") dimensions and the code column that goes with each.
# Departments and statuses carry no code in the task table, so those catalogues
# list names only.
_PMO_CATALOG_COLUMNS: dict[str, str] = {
    "lead_department": "",
    "task_group_name": "task_group_code",
    "task_type_name": "task_type_code",
    "task_status": "",
}

_PMO_PROGRESS_STALLED_SQL = "t.progress_status LIKE 'Chưa có tiến triển%'"
_PMO_MISMATCH_SQL = (
    "t.task_status IS NOT NULL AND t.task_force_status IS NOT NULL "
    "AND t.task_force_status <> t.task_status"
)

_PMO_CONTENT_COLUMNS: dict[str, tuple[str, ...]] = {
    "result": ("task_result", "next_plan"),
    "reason": ("overdue_reason", "execution_summary"),
    "comments": ("task_force_comments",),
    "recommendation": ("proposed_recommendation",),
    "plan": ("next_plan",),
}
# "Có ý kiến / có kiến nghị gì?" → only rows that have one. Result/reason/plan keep
# every row: an empty cell there IS the answer ("chưa báo cáo").
_PMO_CONTENT_NONEMPTY_FILTER: dict[str, str] = {
    "comments": "t.task_force_comments IS NOT NULL AND TRIM(t.task_force_comments) <> ''",
    "recommendation": "t.proposed_recommendation IS NOT NULL AND TRIM(t.proposed_recommendation) <> ''",
}


def _pmo_is_subtask_grain(tags: dict[str, str]) -> bool:
    return tags.get("pmo_unit") == "subtask"


def _pmo_count_expr(tags: dict[str, str]) -> str:
    """COUNT for the requested grain: a task_code ("nhiệm vụ") by default, a subtask
    row ("nhiệm vụ thành phần") only when the question names it (decision D1)."""
    return "COUNT(*)" if _pmo_is_subtask_grain(tags) else "COUNT(DISTINCT t.task_code)"


def _pmo_count_if(condition: str, tags: dict[str, str]) -> str:
    """Grain-aware conditional count — the numerator of a PMO ratio."""
    if _pmo_is_subtask_grain(tags):
        return f"SUM(CASE WHEN {condition} THEN 1 ELSE 0 END)"
    return f"COUNT(DISTINCT CASE WHEN {condition} THEN t.task_code END)"


_PMO_RATIO_CONDITIONS: dict[str, str] = {
    "focus_task_ratio": "t.task_type_code = 'TT'",
    "reported_task_ratio": "t.task_result IS NOT NULL AND TRIM(t.task_result) <> ''",
    "overdue_ratio": "t.is_overdue = 1",
}
_PMO_RATIO_METRIC = {
    "focus": "focus_task_ratio", "routine": "routine_task_ratio", "overdue": "overdue_ratio",
    "explained": "explained_ratio", "no_reason": "unexplained_ratio", "reported": "reported_task_ratio",
    "no_status": "no_status_ratio", "done": "done_ratio", "stalled": "stalled_ratio",
    "not_done": "unfinished_ratio",
}
_PMO_CONDITION_SQL = {
    "focus": "t.task_type_code = 'TT'",
    "routine": "t.task_type_code = 'TX'",
    "overdue": "t.is_overdue = 1",
    "explained": "NULLIF(TRIM(t.overdue_reason), '') IS NOT NULL",
    "no_reason": "NULLIF(TRIM(t.overdue_reason), '') IS NULL",
    "reported": "NULLIF(TRIM(t.task_result), '') IS NOT NULL",
    "no_status": "t.task_status IS NULL",
    "not_done": "COALESCE(t.task_status, '') <> 'Hoàn thành'",
    "done": "t.task_status = 'Hoàn thành'",
    "stalled": "t.progress_status LIKE 'Chưa có tiến triển%'",
}
_PMO_DEADLINE_EXISTS = (
    "EXISTS (SELECT 1 FROM fact_dtl_obt_task_deadline d "
    "WHERE d.subtask_code = t.subtask_code AND {cond})"
)


def _pmo_tags(plan: QueryPlan) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in str(getattr(plan, "rationale", "") or "").split("|"):
        if part.startswith("pmo_") and "=" in part:
            key, _, value = part.partition("=")
            out[key] = value
    return out


def _pmo_content(tags: dict[str, str]) -> list[str]:
    return [c for c in tags.get("pmo_content", "").split("~") if c in _PMO_CONTENT_COLUMNS]


def _pmo_where(tags: dict[str, str], *, include_condition_tags: bool = True) -> str | None:
    clauses: list[str] = []
    if tags.get("pmo_depts"):
        names = [n for n in tags["pmo_depts"].split("~") if n.strip()]
        if names:
            joined = ", ".join(f"'{sql_safe(n)}'" for n in names)
            clauses.append(f"t.lead_department IN ({joined})")
    elif tags.get("pmo_dept"):
        clauses.append(f"t.lead_department = '{sql_safe(tags['pmo_dept'])}'")
    if tags.get("pmo_group"):
        clauses.append(f"t.task_group_name = '{sql_safe(tags['pmo_group'])}'")
    if tags.get("pmo_code"):
        clauses.append(f"t.task_code = '{sql_safe(tags['pmo_code'])}'")
    if tags.get("pmo_subcode"):
        clauses.append(f"t.subtask_code = '{sql_safe(tags['pmo_subcode'])}'")
    if tags.get("pmo_org") == "hq":
        clauses.append("t.unit_type = 'Cơ quan Tổng công ty'")
    elif tags.get("pmo_org") == "member":
        clauses.append("t.unit_type = 'Đơn vị thành viên'")
    origin = tags.get("pmo_origin")
    if origin in ("M", "PS"):
        clauses.append(f"t.origin_kind = '{origin}'")
    elif origin == "oldest":
        clauses.append("t.origin_period = (SELECT MIN(t2.origin_period) FROM fact_dtl_obt_task t2)")
    if re.fullmatch(r"\d{4}-\d{2}", tags.get("pmo_origin_to", "")):
        clauses.append(f"t.origin_period <= '{tags['pmo_origin_to']}'")
    if re.fullmatch(r"\d{4}-\d{2}", tags.get("pmo_origin_at", "")):
        clauses.append(f"t.origin_period = '{tags['pmo_origin_at']}'")
    if re.fullmatch(r"\d{4}-Q[1-4]", tags.get("pmo_due_q", "")):
        clauses.append(_PMO_DEADLINE_EXISTS.format(cond=f"d.due_quarter = '{tags['pmo_due_q']}'"))
    if re.fullmatch(r"\d{4}-\d{2}", tags.get("pmo_due_m", "")):
        clauses.append(_PMO_DEADLINE_EXISTS.format(
            cond=f"d.due_kind IN ('date', 'month') AND d.due_date LIKE '{tags['pmo_due_m']}-%'"
        ))
    if tags.get("pmo_due_within", "").isdigit():
        clauses.append(_PMO_DEADLINE_EXISTS.format(
            cond=f"d.is_overdue_part = 0 AND d.days_to_due BETWEEN 0 AND {int(tags['pmo_due_within'])}"
        ))
    if tags.get("pmo_overdue_days", "").isdigit():
        clauses.append(f"t.days_overdue >= {int(tags['pmo_overdue_days'])}")
    if tags.get("pmo_overdue_oldest") == "1":
        clauses.append("t.overdue_since = (SELECT MIN(t2.overdue_since) FROM fact_dtl_obt_task t2)")
    if tags.get("pmo_due_unmarked") == "1":
        clauses.append(_PMO_DEADLINE_EXISTS.format(cond="d.is_overdue_part = 0 AND d.days_to_due < 0"))
        clauses.append("NOT " + _PMO_DEADLINE_EXISTS.format(cond="d.due_kind = 'closed'"))
    if tags.get("pmo_due_none") == "1":
        clauses.append("NOT " + _PMO_DEADLINE_EXISTS.format(cond="d.due_date IS NOT NULL"))
    if tags.get("pmo_mismatch") == "1":
        clauses.append(_PMO_MISMATCH_SQL)
    # Only content the question named narrows the rows; the code-lookup default
    # (pmo_content without pmo_content_filter) picks columns to show, not a filter.
    if tags.get("pmo_content_filter") == "1":
        for content in _pmo_content(tags):
            if content in _PMO_CONTENT_NONEMPTY_FILTER:
                clauses.append(_PMO_CONTENT_NONEMPTY_FILTER[content])
    # For a ratio the "trọng tâm" / "đúng tiến độ" wording picks the NUMERATOR
    # metric, not a row filter — applying it as a WHERE makes the ratio 100%.
    if include_condition_tags:
        if tags.get("pmo_overdue") == "1":
            clauses.append("t.is_overdue = 1")
        if tags.get("pmo_progress") == "stalled":
            clauses.append(_PMO_PROGRESS_STALLED_SQL)
        if tags.get("pmo_reason") == "missing":
            clauses.append("NULLIF(TRIM(t.overdue_reason), '') IS NULL")
        elif tags.get("pmo_reason") == "present":
            clauses.append("NULLIF(TRIM(t.overdue_reason), '') IS NOT NULL")
        if tags.get("pmo_type") in ("TT", "TX"):
            clauses.append(f"t.task_type_code = '{tags['pmo_type']}'")
        if tags.get("pmo_status") in _PMO_STATUS_SQL:
            clauses.append(_PMO_STATUS_SQL[tags["pmo_status"]])
        if tags.get("pmo_reported") == "1":
            clauses.append("NULLIF(TRIM(t.task_result), '') IS NOT NULL")
        elif tags.get("pmo_reported") == "0":
            clauses.append("NULLIF(TRIM(t.task_result), '') IS NULL")
    return " AND ".join(clauses) if clauses else None


# Ordered (type, status, overdue) so the alias round-trips through
# semantic._pmo_dynamic_count_label, which walks qualifiers in this same order.
_PMO_TYPE_ALIAS = {"TT": "trong_tam", "TX": "thuong_xuyen"}
_PMO_STATUS_ALIAS = {
    "on_track": "dung_tien_do", "behind": "cham_tien_do", "done": "hoan_thanh",
    "not_done": "chua_hoan_thanh",
    "not_started": "chua_thuc_hien", "blocked": "vuong_mac", "no_status": "chua_cap_nhat",
}


def _pmo_count_alias(tags: dict[str, str]) -> str:
    """A COUNT alias that encodes the grain and active type/status/overdue filters (e.g.
    `so_nhiem_vu_qua_han_count`) so the displayed label — via
    semantic._pmo_dynamic_count_label — says "số nhiệm vụ quá hạn" instead of the
    generic "số lượng nhiệm vụ" regardless of which WHERE clause actually ran."""
    subtask = _pmo_is_subtask_grain(tags)
    parts = [
        _PMO_TYPE_ALIAS[tags["pmo_type"]] if tags.get("pmo_type") in _PMO_TYPE_ALIAS else None,
        _PMO_STATUS_ALIAS[tags["pmo_status"]] if tags.get("pmo_status") in _PMO_STATUS_ALIAS else None,
        "qua_han" if tags.get("pmo_overdue") == "1" else None,
        "chua_giai_trinh" if tags.get("pmo_reason") == "missing" else None,
        "da_giai_trinh" if tags.get("pmo_reason") == "present" else None,
        "da_bao_cao_ket_qua" if tags.get("pmo_reported") == "1" else None,
        "chua_bao_cao_ket_qua" if tags.get("pmo_reported") == "0" else None,
        "co_quan_tct" if tags.get("pmo_org") == "hq" else None,
        "don_vi_thanh_vien" if tags.get("pmo_org") == "member" else None,
    ]
    qualifiers = [p for p in parts if p]
    if not qualifiers:
        return "so_hang_muc_count" if subtask else "so_luong_count"
    base = "so_hang_muc" if subtask else "so_nhiem_vu"
    return f"{base}_" + "_".join(qualifiers) + "_count"


def _pmo_task_tracking(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """Deterministic SQL for the count / ranking / ratio / list PMO shapes that
    _pmo_heuristic_plan tags onto plan.rationale (pmo_shape=...)."""
    if get_current_org_template() != "pmo_task_tracking":
        return None
    tags = _pmo_tags(plan)
    shape = tags.get("pmo_shape")
    if not shape:
        return None

    is_ratio_shape = shape in ("ratio", "ratio_by_dim")
    followup = build_followup_where_clause(
        conversation_context,
        {
            "lead_department": "t.lead_department",
            "task_group_name": "t.task_group_name",
            "task_type_name": "t.task_type_name",
        },
    )
    ratio_condition = _PMO_CONDITION_SQL.get(tags.get("pmo_num", "")) if is_ratio_shape else None
    if ratio_condition:
        where = _pmo_where(tags, include_condition_tags=False)
        populations = [
            _PMO_CONDITION_SQL[key]
            for key in tags.get("pmo_pop", "").split("~")
            if key in _PMO_CONDITION_SQL
        ]
        where = _combine_where(where, " AND ".join(populations) or None)
    else:
        overdue_ratio = is_ratio_shape and tags.get("pmo_metric") == "overdue_ratio"
        where = _pmo_where(tags, include_condition_tags=(not is_ratio_shape) or overdue_ratio)
    where = _combine_where(where, followup)
    where_sql = f" WHERE {where}" if where else ""

    if shape == "scalar_count":
        # Alias ends in "_count" so the deterministic chart/insight fallback layer
        # (_has_declared_metric_unit) recognises it as a chartable measure; it also
        # encodes the active filter (quá hạn/trọng tâm/…) so the label doesn't read
        # as an unfiltered total — see _pmo_count_alias.
        if tags.get("pmo_origin") == "M":
            return (
                f"SELECT {_pmo_count_expr(tags)} AS {_pmo_count_alias(tags)}, "
                "(SELECT COUNT(DISTINCT t3.task_code) FROM fact_dtl_obt_task t3 "
                "WHERE t3.origin_period = SUBSTR(t3.updated_at, 1, 7)) AS so_nhiem_vu_moc_ky_nay_count, "
                "MAX(t.updated_at) AS ngay_cap_nhat "
                f"FROM fact_dtl_obt_task t{where_sql}"
            )
        deadline_anchor = tags.get("pmo_due_within") or tags.get("pmo_overdue_days")
        suffix = ", MAX(t.updated_at) AS ngay_cap_nhat" if deadline_anchor else ""
        return (
            f"SELECT {_pmo_count_expr(tags)} AS {_pmo_count_alias(tags)}{suffix} "
            f"FROM fact_dtl_obt_task t{where_sql}"
        )

    if shape == "distinct_count":
        dim = tags.get("pmo_dim", "lead_department")
        if dim not in _PMO_DIMS:
            dim = "lead_department"
        alias = {
            "lead_department": "so_don_vi_count",
            "task_group_name": "so_nhom_count",
            "task_type_name": "so_loai_count",
            "unit_type": "so_khoi_count",
        }[dim]
        return f"SELECT COUNT(DISTINCT t.{dim}) AS {alias} FROM fact_dtl_obt_task t{where_sql}"

    if shape == "ratio_by_dim":
        dim = tags.get("pmo_dim", "lead_department")
        if dim not in _PMO_DIMS:
            dim = "lead_department"
        if ratio_condition:
            metric = _PMO_RATIO_METRIC[tags["pmo_num"]]
            num = _pmo_count_if(ratio_condition, tags)
            den = _pmo_count_expr(tags)
            den_alias = "so_hang_muc_count" if _pmo_is_subtask_grain(tags) else "so_luong_count"
            direction = "ASC" if tags.get("pmo_order") == "asc" else "DESC"
            return (
                f"SELECT t.{dim} AS {dim}, ROUND({num} * 1.0 / NULLIF({den}, 0), 4) AS {metric}, "
                f"{num} AS so_thoa_dieu_kien_count, {den} AS {den_alias} "
                f"FROM fact_dtl_obt_task t{where_sql} GROUP BY t.{dim} "
                f"ORDER BY {metric} {direction}, t.{dim} ASC LIMIT {limit}"
            )
        metric = tags.get("pmo_metric") if tags.get("pmo_metric") in _PMO_RATIO_CONDITIONS else "reported_task_ratio"
        num = _pmo_count_if(_PMO_RATIO_CONDITIONS[metric], tags)
        den = _pmo_count_expr(tags)
        den_alias = "so_hang_muc_count" if _pmo_is_subtask_grain(tags) else "so_luong_count"
        direction = "ASC" if tags.get("pmo_order") == "asc" else "DESC"
        return (
            f"SELECT t.{dim} AS {dim}, "
            f"ROUND({num} * 1.0 / NULLIF({den}, 0), 4) AS {metric}, "
            f"{den} AS {den_alias} "
            f"FROM fact_dtl_obt_task t{where_sql} "
            f"GROUP BY t.{dim} "
            f"ORDER BY {metric} {direction}, t.{dim} ASC LIMIT {limit}"
        )

    if shape == "ratio":
        if ratio_condition:
            metric = _PMO_RATIO_METRIC[tags["pmo_num"]]
            num = _pmo_count_if(ratio_condition, tags)
            den = _pmo_count_expr(tags)
            den_alias = "so_hang_muc_count" if _pmo_is_subtask_grain(tags) else "so_luong_count"
            return (
                f"SELECT ROUND({num} * 1.0 / NULLIF({den}, 0), 4) AS {metric}, "
                f"{num} AS so_thoa_dieu_kien_count, {den} AS {den_alias} "
                f"FROM fact_dtl_obt_task t{where_sql}"
            )
        metric = tags.get("pmo_metric") if tags.get("pmo_metric") in _PMO_RATIO_CONDITIONS else "focus_task_ratio"
        num = _pmo_count_if(_PMO_RATIO_CONDITIONS[metric], tags)
        den = _pmo_count_expr(tags)
        den_alias = "so_hang_muc_count" if _pmo_is_subtask_grain(tags) else "so_luong_count"
        # Real metric name as the alias → ratio unit-family (renders as %); the
        # count alias carries the denominator for context.
        return (
            f"SELECT ROUND({num} * 1.0 / NULLIF({den}, 0), 4) AS {metric}, "
            f"{den} AS {den_alias} FROM fact_dtl_obt_task t{where_sql}"
        )

    if shape == "overview":
        # The headline numbers of the whole snapshot, in one row: the question is
        # "how are we doing", so the answer has to carry volume, lateness,
        # accountability for that lateness, and reporting discipline together.
        return (
            "SELECT COUNT(DISTINCT t.task_code) AS so_luong_count, "
            "COUNT(DISTINCT CASE WHEN t.is_overdue = 1 THEN t.task_code END) AS so_nhiem_vu_qua_han_count, "
            "COUNT(DISTINCT CASE WHEN t.is_overdue = 1 AND NULLIF(TRIM(t.overdue_reason), '') IS NULL "
            "THEN t.task_code END) AS so_nhiem_vu_qua_han_chua_giai_trinh_count, "
            "COUNT(DISTINCT CASE WHEN NULLIF(TRIM(t.task_result), '') IS NOT NULL THEN t.task_code END) "
            "AS so_nhiem_vu_da_bao_cao_ket_qua_count, "
            "COUNT(DISTINCT CASE WHEN t.task_type_code = 'TT' THEN t.task_code END) AS so_nhiem_vu_trong_tam_count, "
            f"COUNT(DISTINCT CASE WHEN {_PMO_STATUS_SQL['on_track']} THEN t.task_code END) AS so_nhiem_vu_dung_tien_do_count "
            f"FROM fact_dtl_obt_task t{where_sql}"
        )

    if shape == "entity_summary":
        dim = tags.get("pmo_dim", "lead_department")
        if dim not in _PMO_DIMS:
            dim = "lead_department"
        return (
            f"SELECT t.{dim} AS {dim}, "
            "COUNT(DISTINCT t.task_code) AS so_luong_count, "
            "COUNT(DISTINCT CASE WHEN t.is_overdue = 1 THEN t.task_code END) AS so_nhiem_vu_qua_han_count, "
            "COUNT(DISTINCT CASE WHEN t.is_overdue = 1 AND NULLIF(TRIM(t.overdue_reason), '') IS NOT NULL "
            "THEN t.task_code END) AS so_nhiem_vu_qua_han_da_giai_trinh_count, "
            f"COUNT(DISTINCT CASE WHEN {_PMO_STATUS_SQL['on_track']} THEN t.task_code END) AS so_nhiem_vu_dung_tien_do_count, "
            f"COUNT(DISTINCT CASE WHEN {_PMO_PROGRESS_STALLED_SQL} THEN t.task_code END) AS so_nhiem_vu_chua_tien_trien_count, "
            "COUNT(DISTINCT CASE WHEN t.task_status IS NULL THEN t.task_code END) AS so_nhiem_vu_chua_cap_nhat_count "
            f"FROM fact_dtl_obt_task t{where_sql} GROUP BY t.{dim} ORDER BY t.{dim}"
        )

    if shape == "detail":
        content_cols: list[str] = []
        for content in _pmo_content(tags):
            for col in _PMO_CONTENT_COLUMNS[content]:
                if col not in content_cols:
                    content_cols.append(col)
        # subtask_code first: a task fans out into several same-named subtask rows.
        select = ["t.subtask_code", "t.task_code", "t.subtask_name", "t.lead_department"]
        # Keep the task's grouping context even when the question asks for a
        # free-text field. The planner coverage profile requires these fields;
        # omitting them triggers the generic correction loop, whose regenerated
        # SQL drops the very content columns the user requested.
        select += ["t.task_group_name", "t.task_type_name"]
        select += [
            "t.task_status",
            "t.due_date",
            "CASE WHEN t.is_overdue = 1 THEN 'Quá hạn' ELSE 'Chưa quá hạn' END AS tinh_trang_han",
        ]
        origin_detail = any(tags.get(key) for key in ("pmo_origin", "pmo_origin_to", "pmo_origin_at"))
        deadline_detail = any(
            tags.get(key)
            for key in ("pmo_due_q", "pmo_due_m", "pmo_due_within", "pmo_overdue_days", "pmo_overdue_oldest", "pmo_due_unmarked", "pmo_due_none", "pmo_sort")
        )
        if origin_detail:
            select += ["t.incurred_period", "t.origin_period", "t.origin_age_months"]
        if deadline_detail:
            select += ["t.overdue_since", "t.days_overdue", "t.updated_at"]
        select += [f"t.{col}" for col in content_cols]
        if tags.get("pmo_overdue_oldest") == "1" or tags.get("pmo_sort") == "days_overdue":
            order_by = "t.days_overdue DESC, t.task_code, t.subtask_code"
        elif origin_detail:
            order_by = "t.origin_period ASC, t.task_code, t.subtask_code"
        else:
            order_by = "t.is_overdue DESC, t.lead_department, t.task_code, t.subtask_code"
        return (
            f"SELECT {', '.join(select)} "
            f"FROM fact_dtl_obt_task t{where_sql} "
            f"ORDER BY {order_by} LIMIT {limit}"
        )

    if shape == "catalog":
        # A master-data listing read off the snapshot: it reports what the Ban
        # actually used this period, which is not necessarily every code the
        # master sheet defines. The narrative says so.
        dim = tags.get("pmo_dim", "")
        if dim not in _PMO_CATALOG_COLUMNS:
            dim = "lead_department"
        code_col = _PMO_CATALOG_COLUMNS[dim]
        catalog_where = _combine_where(where, f"TRIM(COALESCE(t.{dim}, '')) <> ''")
        select = [f"t.{code_col} AS ma_danh_muc"] if code_col else []
        select.append(f"t.{dim} AS {dim}")
        select.append(f"{_pmo_count_expr(tags)} AS so_luong_count")
        group_by = ", ".join(f"t.{col}" for col in ([code_col] if code_col else []) + [dim])
        return (
            f"SELECT {', '.join(select)} FROM fact_dtl_obt_task t"
            f"{' WHERE ' + catalog_where if catalog_where else ''} "
            f"GROUP BY {group_by} ORDER BY t.{dim} ASC LIMIT {limit}"
        )

    if shape == "count_by_dim":
        dim = tags.get("pmo_dim", "lead_department")
        if dim not in _PMO_DIMS:
            dim = "lead_department"
        direction = "ASC" if tags.get("pmo_order") == "asc" else "DESC"
        count_alias = _pmo_count_alias(tags)
        deadline_anchor = tags.get("pmo_due_within") or tags.get("pmo_overdue_days")
        extra = ", MAX(t.updated_at) AS ngay_cap_nhat" if deadline_anchor else ""
        return (
            f"SELECT t.{dim} AS {dim}, {_pmo_count_expr(tags)} AS {count_alias} "
            f"{extra} "
            f"FROM fact_dtl_obt_task t{where_sql} "
            f"GROUP BY t.{dim} "
            f"ORDER BY {count_alias} {direction}, t.{dim} ASC LIMIT {limit}"
        )

    return None


# ---------------------------------------------------------------------------
# Main dispatcher — called from build_deterministic_sql
# ---------------------------------------------------------------------------

def build_nonheavy_deterministic_sql(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
) -> str | None:
    """Attempt to build deterministic SQL for non-heavy templates.

    Returns SQL string if a matching builder is found, None otherwise
    (caller falls through to LLM path).
    """
    template = get_current_org_template()
    if template == "heavy_industry":
        return None  # handled by the main dispatcher in planner_sql.py

    limit = max(1, min(100, int(plan.limit or 20)))

    if template == "commerce_logistics":
        # Try in priority order
        result = _commerce_revenue_ranking(plan, conversation_context, limit)
        if result:
            return result
        result = _commerce_delivery_performance(plan, conversation_context, limit)
        if result:
            return result
        result = _commerce_inventory_status(plan, conversation_context, limit)
        if result:
            return result
        result = _commerce_sales_metrics(plan, conversation_context, limit)
        if result:
            return result

    elif template == "mechanical_manufacturing":
        # B8 first — chart point-drill by customer (avoids heavy-label fallthrough to LLM)
        result = _mechanical_drill_by_customer(plan, conversation_context, limit)
        if result:
            return result
        # B7 — machine → downtime follow-up drill
        result = _mechanical_followup_downtime_drill(plan, conversation_context, limit)
        if result:
            return result
        # B6 — time-series trend
        result = _mechanical_trend_6m(plan, conversation_context, limit)
        if result:
            return result
        # B2 — MoM channel comparison (before single-period channel builder)
        result = _mechanical_channel_mom(plan, conversation_context, limit)
        if result:
            return result
        # B3 — production line
        result = _mechanical_production_line(plan, conversation_context, limit)
        if result:
            return result
        # B4 — shift breakdown
        result = _mechanical_shift_breakdown(plan, conversation_context, limit)
        if result:
            return result
        # B5b — SKU/product gross margin. Before lead-time so a margin ask on a
        # product dimension (incl. the SKU+quotation fusion question) computes
        # margin from SQL instead of latching onto an incidental lead-time KPI.
        result = _mechanical_sku_margin(plan, conversation_context, limit)
        if result:
            return result
        # B1 — lead time
        result = _mechanical_lead_time(plan, conversation_context, limit)
        if result:
            return result
        result = _mechanical_otd(plan, conversation_context, limit)
        if result:
            return result
        result = _mechanical_defect_pareto(plan, conversation_context, limit)
        if result:
            return result
        result = _mechanical_production_ranking(plan, conversation_context, limit)
        if result:
            return result
        result = _mechanical_mtbf_mttr(plan, conversation_context, limit)
        if result:
            return result
        result = _mechanical_downtime(plan, conversation_context, limit)
        if result:
            return result
        result = _mechanical_inventory(plan, conversation_context, limit)
        if result:
            return result
        # B5 — customer + margin (after plain customer builder)
        result = _mechanical_customer_margin(plan, conversation_context, limit)
        if result:
            return result
        result = _mechanical_customer_ar_defect(plan, conversation_context, limit)
        if result:
            return result

    elif template == "pmo_task_tracking":
        result = _pmo_task_tracking(plan, conversation_context, limit)
        if result:
            return result

    elif template == "real_estate_services":
        result = _real_estate_new_customers(plan, conversation_context, limit)
        if result:
            return result
        result = _real_estate_revenue(plan, conversation_context, limit)
        if result:
            return result
        result = _real_estate_occupancy(plan, conversation_context, limit)
        if result:
            return result
        result = _real_estate_adr_units(plan, conversation_context, limit)
        if result:
            return result
        # W3.1: cogs_pct_fnb / pipeline_coverage / conversion_rate / sell_through_rate / asp
        result = _real_estate_pipeline_asp_cogs(plan, conversation_context, limit)
        if result:
            return result

    return None  # No matching builder → LLM path
