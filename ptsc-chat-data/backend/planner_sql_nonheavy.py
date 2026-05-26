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

from typing import Any

from metric_registry import get_current_org_template
from planner_sql import (
    apply_where_clause,
    build_followup_where_clause,
)
from planner_text import sql_safe, time_bucket
from schemas import QueryPlan
from sql_dialect import month_bucket, string_agg


# ---------------------------------------------------------------------------
# Template detection helpers
# ---------------------------------------------------------------------------

def _is_commerce() -> bool:
    return get_current_org_template() == "commerce_logistics"


def _is_real_estate() -> bool:
    return get_current_org_template() == "real_estate_services"


def _is_mechanical() -> bool:
    return get_current_org_template() == "mechanical_manufacturing"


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

    # Revenue by product
    if dimension in ("product_name", "") and metric in ("revenue_by_channel", "revenue", "gross_profit", "revenue_net", ""):
        actual_metric = metric if metric in ("gross_profit", "revenue_net") else "revenue"
        metric_exprs = {
            "revenue": "ROUND(SUM(s.revenue), 0)",
            "gross_profit": "ROUND(SUM(s.revenue - s.cogs), 0)",
            "revenue_net": "ROUND(SUM(s.revenue * (1 - COALESCE(s.discount_pct, 0)) * CASE WHEN s.is_returned = 1 THEN 0 ELSE 1 END), 0)",
        }
        metric_expr = metric_exprs.get(actual_metric, metric_exprs["revenue"])
        dim_field = "p.product_name" if dimension in ("product_name", "") else "s.channel"
        dim_alias = "product_name" if dimension in ("product_name", "") else "channel"

        sql = (
            f"SELECT {dim_field} AS {dim_alias}, "
            f"{metric_expr} AS {actual_metric}, "
            "ROUND(SUM(s.cogs), 0) AS cogs, "
            "COUNT(DISTINCT s.order_id) AS order_count "
            "FROM fact_sales s "
            "JOIN dim_product p ON p.product_id = s.product_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {"product_name": "p.product_name", "channel": "s.channel", "customer_id": "s.customer_id"},
            ),
        )
        return f"{sql} GROUP BY {dim_field} ORDER BY {actual_metric} DESC LIMIT {limit}"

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
                "ROUND(SUM(fd.is_on_time) * 1.0 / NULLIF(COUNT(fd.delivery_id), 0), 4) AS on_time_delivery_pct "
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
                "ROUND(SUM(fd.is_on_time) * 1.0 / NULLIF(COUNT(fd.delivery_id), 0), 4) AS on_time_delivery_pct "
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

    # OEE / production output by machine
    if dimension in ("machine_name", "") and metric in ("oee", "production_output", "yield_rate", "production_yield", "defect_rate", ""):
        sql = (
            "SELECT m.machine_name AS machine_name, "
            "m.production_line AS production_line, "
            "SUM(pr.actual_qty) AS actual_qty, "
            "SUM(pr.defect_qty) AS defect_qty, "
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
        return f"{sql} GROUP BY m.machine_name, m.production_line ORDER BY actual_qty DESC LIMIT {limit}"

    # Sales revenue by product
    if dimension == "product_name" and metric in ("sales_revenue", "revenue", "gross_margin_by_sku", ""):
        sql = (
            "SELECT p.product_name AS product_name, "
            "p.category AS category, "
            "ROUND(SUM(so.revenue), 0) AS sales_revenue, "
            "SUM(so.qty) AS total_qty "
            "FROM fact_sales_order so "
            "JOIN dim_product p ON p.product_id = so.product_id"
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
            build_followup_where_clause(
                conversation_context,
                {"machine_name": "m.machine_name", "reason_code": "dt.reason_code", "production_line": "m.production_line"},
            ),
        )
        return f"{sql} GROUP BY m.machine_name, m.production_line, dt.reason_code ORDER BY downtime_hours DESC LIMIT {limit}"

    return None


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

    # Revenue by property
    if dimension in ("property_name", "") and metric in ("revenue", "booking_revenue", "recognized_revenue_pct_completion", ""):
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

    # Commission by agent
    if dimension == "agent_name" and metric in ("commission", "total_commission", "commission_payout", "agent_productivity", ""):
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

    elif template == "mechanical_manufacturing":
        result = _mechanical_production_ranking(plan, conversation_context, limit)
        if result:
            return result
        result = _mechanical_downtime(plan, conversation_context, limit)
        if result:
            return result

    elif template == "real_estate_services":
        result = _real_estate_revenue(plan, conversation_context, limit)
        if result:
            return result
        result = _real_estate_occupancy(plan, conversation_context, limit)
        if result:
            return result

    return None  # No matching builder → LLM path
