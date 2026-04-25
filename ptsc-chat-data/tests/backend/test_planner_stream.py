import sys
import unicodedata
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from planner import build_deterministic_sql, heuristic_plan
from schemas import ChartConfig, InsightResponse, QueryPlan


def test_heuristic_plan_prefers_deterministic_for_top_customer() -> None:
    plan = heuristic_plan("top 5 khách hàng theo doanh thu hiện tại", primary_intent="customer")
    assert plan.intent == "customer"
    assert plan.query_mode == "ranking"
    assert plan.strategy == "deterministic"


def test_build_deterministic_sql_for_monthly_project_trend() -> None:
    plan = QueryPlan(
        intent="project",
        query_mode="trend",
        strategy="deterministic",
        complexity="low",
        dimensions=["project_name"],
        kpis=["revenue"],
        time_grain="month",
        limit=12,
        hard_reasoning=False,
        rationale="test",
    )

    sql = build_deterministic_sql(plan, conversation_context=None)

    assert sql is not None
    assert "strftime('%Y-%m', f.date)" in sql
    assert "project_name" in sql
    assert "LIMIT 12" in sql


def test_heuristic_plan_detects_duration_vs_plan_question() -> None:
    question = "thời gian thực hiện tất cả dự án hiện tại, so sánh với kế hoạch"
    plan = heuristic_plan(question, primary_intent="project")

    assert plan.intent == "project"
    assert plan.query_mode == "comparison"
    assert plan.strategy == "deterministic"
    assert plan.kpis[0] == "duration_vs_plan"


def test_heuristic_plan_detects_duration_vs_plan_with_decomposed_unicode() -> None:
    question = unicodedata.normalize("NFD", "thời gian thực hiện tất cả dự án hiện tại, so sánh với kế hoạch")
    plan = heuristic_plan(question, primary_intent="project")

    assert plan.kpis[0] == "duration_vs_plan"


def test_build_deterministic_sql_for_duration_vs_plan() -> None:
    plan = QueryPlan(
        intent="project",
        query_mode="comparison",
        strategy="deterministic",
        complexity="medium",
        dimensions=["project_name"],
        kpis=["duration_vs_plan"],
        time_grain="none",
        limit=20,
        hard_reasoning=False,
        rationale="test",
    )

    sql = build_deterministic_sql(plan, conversation_context=None)

    assert sql is not None
    assert "elapsed_months" in sql
    assert "actual_total_months_est" in sql
    assert "planned_total_months_est" in sql
    assert "duration_gap_months" in sql


def test_heuristic_plan_for_detailed_top_projects_uses_limit_and_project_value() -> None:
    question = "chi tiết 5 dự án có giá trị cao nhất"
    plan = heuristic_plan(question, primary_intent="project")

    assert plan.intent == "project"
    assert plan.query_mode == "breakdown"
    assert plan.strategy == "deterministic"
    assert plan.limit == 5
    assert plan.kpis[0] == "project_value"


def test_build_deterministic_sql_for_project_breakdown_contains_detail_columns() -> None:
    plan = QueryPlan(
        intent="project",
        query_mode="breakdown",
        strategy="deterministic",
        complexity="medium",
        dimensions=["project_name"],
        kpis=["project_value"],
        time_grain="none",
        limit=5,
        hard_reasoning=False,
        rationale="test",
    )

    sql = build_deterministic_sql(plan, conversation_context=None)

    assert sql is not None
    assert "project_value" in sql
    assert "business_unit" in sql
    assert "contract_count" in sql
    assert "planned_progress" in sql
    assert "actual_progress_avg" in sql
    assert "LIMIT 5" in sql


def test_build_deterministic_sql_for_detailed_top3_paraphrase() -> None:
    plan = heuristic_plan("liệt kê 3 dự án giá trị cao nhất đầy đủ thông tin", primary_intent="project")
    sql = build_deterministic_sql(plan, conversation_context=None)

    assert plan.limit == 3
    assert plan.detail_level == "detail"
    assert sql is not None
    assert "LIMIT 3" in sql
    assert "project_value" in sql
    assert "revenue" in sql
    assert "profit" in sql


def test_project_detail_profit_question_orders_by_profit() -> None:
    plan = heuristic_plan("chi tiết thông tin 3 dự án có lợi nhuận cao nhất", primary_intent="project")
    sql = build_deterministic_sql(plan, conversation_context=None)

    assert plan.kpis[0] == "profit"
    assert plan.ranking_metric == "profit"
    assert sql is not None
    assert "order by profit desc" in sql.lower()


def test_build_deterministic_sql_for_detailed_top_customers_contains_profit() -> None:
    plan = heuristic_plan("chi tiết về các khách hàng lớn nhất", primary_intent="customer")
    sql = build_deterministic_sql(plan, conversation_context=None)

    assert plan.intent == "customer"
    assert plan.detail_level == "detail"
    assert sql is not None
    assert "customer_name" in sql
    assert "revenue" in sql
    assert "profit" in sql
    assert "margin" in sql


def test_build_deterministic_sql_for_contract_detail_contains_progress_and_gap() -> None:
    plan = QueryPlan(
        intent="contract",
        query_mode="breakdown",
        strategy="deterministic",
        complexity="medium",
        detail_level="detail",
        dimensions=["contract_name"],
        kpis=["contract_progress"],
        ranking_metric="billing_gap",
        coverage_profile=["contract_name", "contract_progress", "billing_gap"],
        time_grain="none",
        limit=10,
        hard_reasoning=False,
        rationale="test",
    )

    sql = build_deterministic_sql(plan, conversation_context=None)

    assert sql is not None
    assert "contract_name" in sql
    assert "contract_progress" in sql
    assert "billing_gap" in sql
    assert "LIMIT 10" in sql


def test_contract_detail_branch_is_not_shadowed_by_summary_metric_branch() -> None:
    plan = QueryPlan(
        intent="contract",
        query_mode="breakdown",
        strategy="deterministic",
        complexity="medium",
        detail_level="detail",
        dimensions=["contract_name"],
        kpis=["contract_progress"],
        ranking_metric="billing_gap",
        coverage_profile=["contract_name", "contract_progress", "billing_gap", "project_name", "customer_name"],
        time_grain="none",
        limit=8,
        hard_reasoning=False,
        rationale="test-ordering",
    )

    sql = build_deterministic_sql(plan, conversation_context=None)

    assert sql is not None
    assert "project_name" in sql
    assert "customer_name" in sql
    assert "billing_gap" in sql
    assert "LIMIT 8" in sql


def test_relationship_lookup_sql_supports_project_to_contract() -> None:
    plan = QueryPlan(
        intent="contract",
        query_mode="comparison",
        strategy="deterministic",
        complexity="medium",
        detail_level="summary",
        dimensions=["contract_name"],
        kpis=["revenue"],
        ranking_metric="revenue",
        coverage_profile=["project_name", "contract_name"],
        time_grain="none",
        limit=10,
        hard_reasoning=False,
        rationale="relationship-test",
    )
    conversation_context = {
        "resolved_reference": {
            "operation": "relationship_lookup",
            "source_entity_type": "project",
            "target_entity_type": "contract",
            "source_key_field": "project_id",
            "source_values": ["P001", "P002"],
        }
    }

    sql = build_deterministic_sql(plan, conversation_context=conversation_context)
    assert sql is not None
    assert "project_name" in sql.lower()
    assert "contract_name" in sql.lower()
    assert "ct.project_id = p.project_id" in sql.lower()
    assert "where p.project_id in" in sql.lower()


def test_relationship_lookup_sql_supports_contract_to_customer() -> None:
    plan = QueryPlan(
        intent="customer",
        query_mode="comparison",
        strategy="deterministic",
        complexity="medium",
        detail_level="summary",
        dimensions=["customer_name"],
        kpis=["revenue"],
        ranking_metric="revenue",
        coverage_profile=["contract_name", "customer_name"],
        time_grain="none",
        limit=10,
        hard_reasoning=False,
        rationale="relationship-test",
    )
    conversation_context = {
        "resolved_reference": {
            "operation": "relationship_lookup",
            "source_entity_type": "contract",
            "target_entity_type": "customer",
            "source_key_field": "contract_id",
            "source_values": ["C001", "C002"],
        }
    }

    sql = build_deterministic_sql(plan, conversation_context=conversation_context)
    assert sql is not None
    assert "contract_name" in sql.lower()
    assert "customer_name" in sql.lower()
    assert "cu.customer_id = ct.customer_id" in sql.lower()
    assert "where ct.contract_id in" in sql.lower()


@pytest.mark.parametrize(
    "question,primary_intent,expected_intent,expected_mode,expected_detail,expected_kpi",
    [
        ("chi tiết các khách hàng lớn nhất", "customer", "customer", "breakdown", "detail", "revenue"),
        ("chi tiet cac khach hang lon nhat", "customer", "customer", "breakdown", "detail", "revenue"),
        ("hợp đồng nào có công nợ cao nhất", "contract", "contract", "ranking", "summary", "billing_gap"),
        ("hop dong nao co cong no cao nhat", "contract", "contract", "ranking", "summary", "billing_gap"),
        ("thời gian thực hiện dự án so với kế hoạch", "project", "project", "comparison", "summary", "duration_vs_plan"),
        ("keo dai toi khi nao so voi ke hoach du an", "project", "project", "comparison", "summary", "duration_vs_plan"),
    ],
)
def test_planner_matrix_cases(
    question: str,
    primary_intent: str,
    expected_intent: str,
    expected_mode: str,
    expected_detail: str,
    expected_kpi: str,
) -> None:
    plan = heuristic_plan(question, primary_intent=primary_intent)
    sql = build_deterministic_sql(plan, conversation_context=None)

    assert plan.intent == expected_intent
    assert plan.query_mode == expected_mode
    assert plan.detail_level == expected_detail
    assert plan.kpis[0] == expected_kpi
    assert plan.limit >= 1
    assert len(plan.coverage_profile) >= 1
    assert sql is not None


def test_query_stream_emits_progressive_events() -> None:
    async def fake_run_pipeline(_question: str, _db_path: str, conversation_context=None):
        return {
            "question": "top 5 customers by revenue",
            "sql": "SELECT customer_name, revenue FROM dim_customer LIMIT 5",
            "columns": ["customer_name", "revenue"],
            "rows": [{"customer_name": "A", "revenue": 100}],
            "entity_resolutions": [],
            "cached": False,
            "tables_used": ["dim_customer"],
            "query_mode": "ranking",
            "planner": {
                "intent": "customer",
                "query_mode": "ranking",
                "strategy": "deterministic",
                "complexity": "low",
                "dimensions": ["customer_name"],
                "kpis": ["revenue"],
                "time_grain": "none",
                "limit": 5,
                "hard_reasoning": False,
                "rationale": "test",
            },
        }

    async def fake_insight(_question: str, _sql: str, _rows: list[dict], tables: list[str]) -> InsightResponse:
        return InsightResponse(
            summary="ok",
            trends=["t1"],
            anomalies=[],
            causes=[],
            actions=[],
            confidence=0.9,
            data_sources=tables,
        )

    async def fake_charts(_question: str, _sql: str, _rows: list[dict], _columns: list[str], _tables: list[str]):
        return [
            ChartConfig(
                type="bar",
                x_key="customer_name",
                y_keys=["revenue"],
                title="Top khách hàng",
                description="desc",
                colors=["#1E3A5F"],
            )
        ]

    original_run_pipeline = main.run_pipeline
    original_insight = main.generate_insight_payload
    original_charts = main.generate_chart_configs
    original_api_key = main.settings.OPENAI_API_KEY

    main.run_pipeline = fake_run_pipeline
    main.generate_insight_payload = fake_insight
    main.generate_chart_configs = fake_charts
    main.settings.OPENAI_API_KEY = "sk-test-key"

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query/stream",
                json={"question": "top 5 customers by revenue", "session_id": "session_stream_1"},
            )
            assert response.status_code == 200
            body = response.text
            assert '"event": "table"' in body
            assert '"event": "insight"' in body
            assert '"event": "charts"' in body
            assert '"event": "done"' in body
    finally:
        main.run_pipeline = original_run_pipeline
        main.generate_insight_payload = original_insight
        main.generate_chart_configs = original_charts
        main.settings.OPENAI_API_KEY = original_api_key
