"""Deterministic-coverage gate for non-heavy "common SMB questions".

Designed by role-playing a real SMB user (retail/3PL, manufacturer, hospitality
/developer) — varied phrasing, time windows, ranking/comparison framings — NOT
cherry-picked to questions known to fire. Each must resolve through a
deterministic builder (build_deterministic_sql) whose SQL also validates, so
answers are reproducible, cheap and auditable.

Excluded on purpose:
  * Questions whose DATA the template does not model (e.g. mechanical on-time
    delivery / production-order status — there is no delivery or order-status
    table). Those route to the guarded LLM path and cannot be deterministic.
  * Rare / advanced analytics (CLV, IFRS-15 % completion, same-store sales,
    RevPAR trends, food-cost %, causal "tại sao/nguyên nhân" questions) —
    handled in parallel during pilot on the guarded LLM path.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

import pytest

from request_context import RequestContext, request_context_scope
from planner import build_query_plan, heuristic_plan
from planner_sql import build_deterministic_sql
from schemas import QueryPlan
from sql_engine import validate_sql_or_raise

# Role-played common questions per template (data-answerable subset).
CORE_QUESTIONS: dict[str, list[str]] = {
    "commerce_logistics": [
        "Doanh thu tháng này bao nhiêu",
        "Doanh thu tháng này so với tháng trước",
        "Sản phẩm nào bán chạy nhất",
        "Top 10 SKU doanh thu cao nhất tuần qua",
        "Doanh thu theo kênh online và offline",
        "Kênh nào tăng trưởng tốt nhất",
        "Khách hàng nào mua nhiều nhất",
        "Doanh thu nhóm khách B2B so với B2C",
        "Tỷ lệ giao hàng đúng hạn tháng này",
        "Tài xế nào giao trễ nhiều nhất",
        "Tuyến nào chi phí giao hàng cao nhất",
        "Chi phí giao hàng trung bình mỗi đơn",
        "Tồn kho hiện tại còn bao nhiêu",
        "Sản phẩm nào sắp hết hàng",
        "Vòng quay tồn kho thế nào",
        "Biên lợi nhuận theo sản phẩm",
        "Có bao nhiêu đơn hàng tháng này",
        "Giá trị đơn trung bình",
        "Tỷ lệ trả hàng tháng này",
        "Doanh thu theo thành phố",
    ],
    "mechanical_manufacturing": [
        "Sản lượng tháng này bao nhiêu",
        "Máy nào chạy nhiều nhất",
        "OEE nhà máy tháng này",
        "Máy nào có OEE thấp nhất",
        "Tỷ lệ lỗi sản phẩm tháng này",
        "Pareto nguyên nhân lỗi hiện tại",
        "Máy nào downtime nhiều nhất",
        "Tổng giờ dừng máy tháng này",
        "MTBF theo máy hiện tại",
        "MTTR theo dây chuyền hiện tại",
        "Doanh thu bán hàng tháng này",
        "Tỷ lệ giao hàng đúng hạn hiện tại",
        "Lead time đơn hàng thực tế hiện tại",
        "Sản phẩm nào bán chạy nhất",
        "Khách hàng nào mua nhiều nhất",
        "Công nợ phải thu hiện tại",
        # Still excluded (data-absent → guarded LLM): "Có bao nhiêu đơn đang sản xuất"
        # because the template has no production-order status table.
    ],
    "real_estate_services": [
        # Original 10 — all deterministic
        "Doanh thu tháng này bao nhiêu",
        "Dự án nào doanh thu cao nhất",
        "Công suất phòng tháng này",
        "Giá phòng trung bình",
        "Doanh thu theo loại hình dịch vụ",
        "Hoa hồng môi giới tháng này",
        "Agent nào bán tốt nhất",
        "Số căn đã bán tháng này",
        "Tỷ lệ lấp đầy phòng",
        "Có bao nhiêu khách mới tháng này",
        # W3.1: 5 new builders (cogs_pct_fnb / pipeline_coverage / conversion_rate /
        # sell_through_rate / asp) — all data-answerable from fact_revenue, fact_booking,
        # fact_sales, dim_unit; now deterministic.
        "Chi phí food và beverage tháng này",
        "Pipeline booking hiện tại",
        "Tỷ lệ chuyển đổi booking thành hợp đồng",
        "Tỷ lệ hấp thụ căn hộ theo dự án",
        "Giá bán trung bình căn hộ",
    ],
}

MIN_CORE_COVERAGE = 0.90

# Per-template overrides: raise the bar where builders have been fully implemented.
# W3.1 raised real_estate_services to 1.0 after adding 5 new builders.
MIN_CORE_COVERAGE_BY_TEMPLATE: dict[str, float] = {
    "real_estate_services": 1.0,
}


def _fires_deterministic(question: str) -> bool:
    plan = heuristic_plan(question)
    sql = build_deterministic_sql(plan, None)
    if not sql:
        return False
    validate_sql_or_raise(sql)  # builder output must pass the template-aware validator
    return True


@pytest.mark.parametrize("template", sorted(CORE_QUESTIONS))
def test_core_questions_route_deterministic(template: str) -> None:
    questions = CORE_QUESTIONS[template]
    threshold = MIN_CORE_COVERAGE_BY_TEMPLATE.get(template, MIN_CORE_COVERAGE)
    with request_context_scope(RequestContext(org_id=template)):
        fired = [q for q in questions if _fires_deterministic(q)]
    rate = len(fired) / len(questions)
    missed = [q for q in questions if q not in fired]
    assert rate >= threshold, (
        f"{template}: deterministic core coverage {rate:.0%} "
        f"< {threshold:.0%}; missed={missed}"
    )


def _mechanical_w1_golden_questions() -> list[tuple[str, str]]:
    """W1 builder questions live in eval_golden_set.jsonl, which the CLI eval
    tool (eval_sql_accuracy.py reads few_shot_examples.jsonl) does NOT cover.
    Gate them here so the B1-B7 builders stay deterministic + valid."""
    import json
    path = (
        Path(__file__).resolve().parents[2]
        / "templates" / "mechanical_manufacturing" / "eval_golden_set.jsonl"
    )
    out: list[tuple[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        if str(row.get("source", "")).startswith("w1"):
            out.append((row["id"], row["q"]))
    return out


@pytest.mark.parametrize("qid,question", _mechanical_w1_golden_questions())
def test_mechanical_w1_builders_route_deterministic(qid: str, question: str) -> None:
    """Every W1 (B1-B7) golden question must route to a deterministic builder
    whose SQL passes the template-aware validator. Protects the new builders
    since the CLI eval tool does not read eval_golden_set.jsonl."""
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        assert _fires_deterministic(question), (
            f"{qid} no longer routes deterministic: {question!r}"
        )


def test_mechanical_total_revenue_routes_to_aggregate_not_product_ranking() -> None:
    question = "Tổng doanh thu hiện tại là bao nhiêu?"
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = heuristic_plan(question)
        sql = build_deterministic_sql(plan, None)

    assert plan.kpis[:1] == ["sales_revenue"]
    assert plan.dimensions == []
    assert sql is not None
    lowered = sql.lower()
    assert "sum(so.revenue)" in lowered
    assert "fact_sales_order" in lowered
    assert " group by " not in lowered
    assert "product_name" not in lowered


def test_mechanical_total_order_value_routes_to_sales_aggregate() -> None:
    """Q7 must map order value to sales without relying on an inventory alias."""
    question = "Tổng giá trị đơn hàng đã nhận trong tháng này là bao nhiêu?"
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = heuristic_plan(question)
        sql = build_deterministic_sql(plan, None)

    assert plan.kpis[:1] == ["sales_revenue"]
    assert plan.dimensions == []
    assert "total_aggregate" in plan.rationale
    assert sql is not None
    lowered = sql.lower()
    assert "sum(so.revenue)" in lowered
    assert "from fact_sales_order" in lowered
    assert " group by " not in lowered


def test_mechanical_downtime_entity_ranking_keeps_machine_dimension_and_filters_month() -> None:
    question = "Máy nào có downtime nhiều nhất trong tháng 5/2026?"
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = heuristic_plan(question)
        sql = build_deterministic_sql(plan, None)

    assert plan.dimensions[:1] == ["machine_name"]
    # The explicit month is a FILTER, not a grouping grain. If time_grain were
    # "month", _validate_sql_result_against_plan would demand a period column and
    # the LLM correction loop would re-bucket the result by period (the prod
    # blocker: answered by 2026-05 instead of by machine).
    assert plan.time_grain == "none"
    assert sql is not None
    lowered = sql.lower()
    assert "m.machine_name" in lowered
    assert "group by m.machine_name" in lowered
    assert "dt.incident_date" in lowered
    assert "2026-05-01" in sql
    assert "2026-06-01" in sql
    assert "period" not in lowered


def test_mechanical_otd_aggregate_skips_llm_planner(monkeypatch) -> None:
    """Prod SQL-07: OTD must keep the audited date-safe deterministic builder."""
    question = "Tỷ lệ OTD tháng 5"

    async def _unexpected_llm(**_kwargs):
        raise AssertionError("OTD should not call the LLM planner")

    monkeypatch.setattr("planner.generate_structured_output", _unexpected_llm)
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = asyncio.run(build_query_plan(question, None, None))
        sql = build_deterministic_sql(plan, None)

    assert plan.strategy == "deterministic"
    assert plan.kpis[:1] == ["otd_pct"]
    assert sql is not None
    assert "date(so.actual_ship_date) <= date(so.promised_date)" in sql


def test_mechanical_total_ar_routes_to_aggregate_fact_ar_aging(monkeypatch) -> None:
    """Prod SQL-09: 'phải thu / AR' must not be hijacked by sales revenue."""
    import sqlite3
    from semantic import load_template_schema_ddl

    question = "Tổng AR phải thu"

    async def _unexpected_llm(**_kwargs):
        raise AssertionError("Mechanical AR should not call the LLM planner")

    monkeypatch.setattr("planner.generate_structured_output", _unexpected_llm)
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = asyncio.run(build_query_plan(question, None, None))
        sql = build_deterministic_sql(plan, None)

    assert plan.strategy == "deterministic"
    assert plan.kpis[:1] == ["ar_days_outstanding"]
    assert sql is not None
    lowered = sql.lower()
    assert "from fact_ar_aging" in lowered
    assert "fact_sales_order" not in lowered
    assert " group by " not in lowered

    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(load_template_schema_ddl("mechanical_manufacturing"))
        conn.executemany(
            """
            INSERT INTO fact_ar_aging (
                customer_id, invoice_id, snapshot_date, days_outstanding,
                outstanding_amount, bucket
            ) VALUES (?, ?, '2026-05-31', ?, ?, ?)
            """,
            [
                (1, "INV-001", 29, 70_000_000, "1-30"),
                (2, "INV-002", 61, 70_873_940, "61-90"),
            ],
        )
        assert conn.execute(sql).fetchone() is not None
    finally:
        conn.close()


@pytest.mark.parametrize(
    ("plan", "required_tokens"),
    [
        (
            QueryPlan(
                intent="generic",
                query_mode="ranking",
                strategy="deterministic",
                complexity="low",
                detail_level="summary",
                dimensions=["machine_name"],
                kpis=["oee"],
                limit=8,
            ),
            ("machine_name", "oee", "fact_production_run"),
        ),
        (
            QueryPlan(
                intent="generic",
                query_mode="ranking",
                strategy="deterministic",
                complexity="low",
                detail_level="summary",
                dimensions=["product_name"],
                kpis=["defect_rate"],
                limit=8,
            ),
            ("product_name", "defect_rate_pct", "fact_production_run"),
        ),
        (
            QueryPlan(
                intent="generic",
                query_mode="ranking",
                strategy="deterministic",
                complexity="low",
                detail_level="summary",
                dimensions=["product_name"],
                kpis=["gross_margin_by_sku"],
                limit=8,
            ),
            ("product_name", "gross_margin_pct", "fact_sales_order"),
        ),
        (
            QueryPlan(
                intent="generic",
                query_mode="ranking",
                strategy="deterministic",
                complexity="low",
                detail_level="summary",
                dimensions=[],
                kpis=["downtime_hours_by_reason"],
                limit=20,
            ),
            ("reason_code", "downtime_hours", "fact_downtime"),
        ),
    ],
)
def test_mechanical_dashboard_chart_plans_validate_deterministically(plan: QueryPlan, required_tokens: tuple[str, ...]) -> None:
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        sql = build_deterministic_sql(plan, None)
    assert sql is not None
    validate_sql_or_raise(sql)
    lowered = sql.lower()
    for token in required_tokens:
        assert token.lower() in lowered


@pytest.mark.parametrize(
    "question,expected_table",
    [
        ("Tồn kho hiện tại còn bao nhiêu", "fact_inventory_on_hand"),
        ("Giá trị WIP hiện tại", "fact_inventory_on_hand"),
        ("Tổng doanh thu hiện tại", "fact_sales_order"),
    ],
)
def test_mechanical_ar_routing_does_not_hijack_sibling_kpis(question: str, expected_table: str) -> None:
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = heuristic_plan(question)
        sql = build_deterministic_sql(plan, None)

    assert sql is not None
    assert expected_table in sql
