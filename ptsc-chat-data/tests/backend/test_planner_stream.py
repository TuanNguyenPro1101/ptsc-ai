import sys
import unicodedata
from pathlib import Path

from fastapi.testclient import TestClient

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
