import asyncio
import sys
import unicodedata
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
import insight
import planner as planner_module
import sql_engine
from observability import activate_trace, begin_trace, finalize_trace, reset_trace
from planner import build_deterministic_sql, heuristic_plan
from schemas import ChartConfig, InsightResponse, QueryPlan
from insight import build_deterministic_insight_payload


def test_heuristic_plan_prefers_deterministic_for_top_customer() -> None:
    plan = heuristic_plan("top 5 khách hàng theo doanh thu hiện tại", primary_intent="customer")
    assert plan.intent == "customer"
    assert plan.query_mode == "ranking"
    assert plan.strategy == "deterministic"


def test_sanitize_plan_does_not_override_compiler_first_dimension_with_generic_profile() -> None:
    raw_plan = QueryPlan(
        intent="employee",
        query_mode="ranking",
        strategy="deterministic",
        complexity="low",
        detail_level="summary",
        dimensions=["full_name"],
        kpis=["total_man_days"],
        ranking_metric="total_man_days",
        requested_fields=["full_name", "total_man_days"],
        coverage_profile=["full_name", "total_man_days"],
        time_grain="none",
        limit=10,
        hard_reasoning=False,
        rationale="test",
    )

    sanitized = planner_module._sanitize_plan(raw_plan)
    assert sanitized.dimensions == ["full_name"]


def test_compiler_first_uses_ranking_metric_when_kpis_empty() -> None:
    plan = QueryPlan(
        intent="vendor",
        query_mode="ranking",
        strategy="deterministic",
        complexity="low",
        detail_level="summary",
        dimensions=["vendor_name"],
        kpis=[],
        ranking_metric="procurement_value",
        requested_fields=["vendor_name"],
        coverage_profile=["vendor_name"],
        time_grain="none",
        limit=5,
        hard_reasoning=False,
        rationale="test",
    )

    sql = build_deterministic_sql(plan, conversation_context=None)
    assert sql is not None
    lower_sql = sql.lower()
    assert "from fact_purchase_order" in lower_sql
    assert "as procurement_value" in lower_sql


def test_heuristic_plan_detects_procurement_from_bare_po_keyword() -> None:
    plan = heuristic_plan("vendor nào có po nhiều nhất", primary_intent="vendor")
    assert "procurement_value" in plan.kpis


def test_heuristic_plan_routes_risk_metric_by_entity() -> None:
    plan = heuristic_plan("hợp đồng nào đang chậm", primary_intent="contract")
    assert plan.query_mode == "risk"
    # Phase 2 planner prepends the entity-specific risk metric when query_mode=="risk"
    # (RISK_METRIC_BY_ENTITY["contract"] == "contract_risk_score").
    assert plan.kpis[0] == "contract_risk_score"


def test_heuristic_plan_prefers_direct_billing_metric_over_proxy_risk_score() -> None:
    plan = heuristic_plan("hợp đồng nào có tiến độ billing chậm nhất", primary_intent="contract")

    assert plan.query_mode == "risk"
    assert "contract_progress" in plan.kpis
    assert plan.kpis[0] == "contract_progress"
    assert plan.ranking_metric == "contract_progress"


def test_build_query_plan_skips_llm_for_deterministic_customer_top5() -> None:
    original_generate_structured_output = planner_module.generate_structured_output

    async def should_not_call_planner_llm(**_kwargs):
        raise AssertionError("generate_structured_output should not be called for deterministic query")

    planner_module.generate_structured_output = should_not_call_planner_llm
    try:
        trace_id = begin_trace("top 5 khách hàng theo doanh thu", "session_planner_det")
        token = activate_trace(trace_id)
        try:
            plan = asyncio.run(
                planner_module.build_query_plan(
                    "top 5 khách hàng theo doanh thu",
                    primary_intent="customer",
                    conversation_context=None,
                )
            )
            summary = finalize_trace(trace_id, total_latency_ms=50)
        finally:
            reset_trace(token)

        assert plan.strategy == "deterministic"
        assert plan.complexity != "hard"
        assert not any(stage.get("stage") == "llm_planner" for stage in summary.get("stage_metrics", []))
    finally:
        planner_module.generate_structured_output = original_generate_structured_output


def test_build_query_plan_skips_llm_for_q1_business_unit_multi_kpi() -> None:
    original_generate_structured_output = planner_module.generate_structured_output

    async def should_not_call_planner_llm(**_kwargs):
        raise AssertionError("generate_structured_output should not be called for deterministic business_unit query")

    planner_module.generate_structured_output = should_not_call_planner_llm
    try:
        plan = asyncio.run(
            planner_module.build_query_plan(
                "So sánh chi tiết doanh thu, chi phí và lợi nhuận của tất cả đơn vị kinh doanh",
                primary_intent="business_unit",
                conversation_context=None,
            )
        )

        assert plan.intent == "business_unit"
        assert plan.query_mode == "breakdown"
        assert plan.strategy == "deterministic"
        assert set(plan.kpis) >= {"revenue", "cost", "profit"}
    finally:
        planner_module.generate_structured_output = original_generate_structured_output


def test_heuristic_confidence_marks_top_customer_query_as_high_confidence() -> None:
    plan = heuristic_plan("top 5 khách hàng theo doanh thu", primary_intent="customer")

    assert planner_module._heuristic_confidence(plan, "top 5 khách hàng theo doanh thu") > 0.9


@pytest.mark.parametrize(
    "question,primary_intent",
    [
        ("Tại sao doanh thu tháng 3 giảm?", "project"),
        ("Vì sao lợi nhuận giảm?", "project"),
        ("Lý do billing chậm là gì?", "contract"),
    ],
)
def test_heuristic_plan_marks_vietnamese_why_queries_as_hard(question: str, primary_intent: str) -> None:
    plan = heuristic_plan(question, primary_intent=primary_intent)

    assert plan.hard_reasoning is True
    assert plan.complexity == "hard"
    assert plan.strategy == "llm"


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


def test_demo_script_question_autolocks_even_when_demo_mode_off() -> None:
    original_demo_mode = planner_module.settings.DEMO_SCRIPT_MODE
    planner_module.settings.DEMO_SCRIPT_MODE = False
    try:
        plan = heuristic_plan("Top 5 du an co loi nhuan cao nhat quy 1 nam 2024, kem bien loi nhuan va so sanh voi ke hoach")
        assert plan.rationale == "heuristic-demo-q1"
    finally:
        planner_module.settings.DEMO_SCRIPT_MODE = original_demo_mode


def test_demo_mode_off_keeps_similar_non_script_question_generic() -> None:
    original_demo_mode = planner_module.settings.DEMO_SCRIPT_MODE
    planner_module.settings.DEMO_SCRIPT_MODE = False
    try:
        plan = heuristic_plan("Khach hang nao co cong no billing chua thanh toan tren 30%?")
        assert plan.rationale == "heuristic-planner"
        assert plan.intent == "customer"
        assert plan.query_mode == "risk"
    finally:
        planner_module.settings.DEMO_SCRIPT_MODE = original_demo_mode


def test_demo_mode_on_locks_demo_script_question() -> None:
    original_demo_mode = planner_module.settings.DEMO_SCRIPT_MODE
    planner_module.settings.DEMO_SCRIPT_MODE = True
    try:
        plan = heuristic_plan("Top 5 dự án có lợi nhuận cao nhất quý 1 năm 2024, kèm biên lợi nhuận và so sánh với kế hoạch")
        assert plan.rationale == "heuristic-demo-q1"
    finally:
        planner_module.settings.DEMO_SCRIPT_MODE = original_demo_mode


def test_project_profit_ranking_with_plan_phrase_still_ranks_by_profit() -> None:
    plan = heuristic_plan(
        "Top 5 dự án có lợi nhuận cao nhất quý 1 năm nay, kèm biên lợi nhuận và so sánh với kế hoạch",
        primary_intent="project",
    )
    sql = build_deterministic_sql(plan, conversation_context=None)

    assert plan.intent == "project"
    assert plan.query_mode == "ranking"
    assert plan.ranking_metric == "profit"
    assert plan.kpis[0] == "profit"
    assert sql is not None
    assert "progress_gap" in sql
    assert "ORDER BY profit DESC" in sql


def test_demo_mode_on_keeps_non_demo_question_in_general_flow() -> None:
    original_demo_mode = planner_module.settings.DEMO_SCRIPT_MODE
    planner_module.settings.DEMO_SCRIPT_MODE = True
    try:
        plan = heuristic_plan("chi tiết toàn bộ dự án hiện tại", primary_intent="project")
        assert plan.rationale == "heuristic-planner"
        assert plan.intent == "project"
    finally:
        planner_module.settings.DEMO_SCRIPT_MODE = original_demo_mode


def test_build_deterministic_insight_payload_populates_sections_for_ranking_rows() -> None:
    rows = [
        {
            "project_name": "Du an A",
            "profit": 1200.0,
            "revenue": 5000.0,
            "margin": 0.24,
            "planned_progress": 0.82,
            "actual_progress_avg": 0.71,
            "progress_gap": 0.11,
            "project_id": "PRJ-A",
        },
        {
            "project_name": "Du an B",
            "profit": 900.0,
            "revenue": 4700.0,
            "margin": 0.19,
            "planned_progress": 0.76,
            "actual_progress_avg": 0.75,
            "progress_gap": 0.01,
            "project_id": "PRJ-B",
        },
        {
            "project_name": "Du an C",
            "profit": 700.0,
            "revenue": 4500.0,
            "margin": 0.14,
            "planned_progress": 0.79,
            "actual_progress_avg": 0.78,
            "progress_gap": 0.01,
            "project_id": "PRJ-C",
        },
    ]

    insight = build_deterministic_insight_payload(
        "Top 3 du an co loi nhuan cao nhat, kem bien loi nhuan va so sanh voi ke hoach",
        rows,
        ["project_name", "profit", "revenue", "margin", "planned_progress", "actual_progress_avg", "progress_gap"],
        ["dim_project", "fact_project_finance"],
    )

    assert insight.summary
    assert insight.trends
    assert insight.causes
    assert insight.actions
    assert any(action.priority == "high" for action in insight.actions)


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


def test_build_deterministic_sql_for_asset_detail_uses_asset_entity_columns() -> None:
    plan = heuristic_plan("chi tiết tình hình tài sản", primary_intent="asset")
    sql = build_deterministic_sql(plan, conversation_context=None)

    assert plan.intent == "asset"
    assert plan.detail_level == "detail"
    assert sql is not None
    assert "from dim_asset" in sql.lower()
    assert "asset_name" in sql.lower()
    assert "fact_project_finance" not in sql.lower()


def test_asset_lowest_utilization_uses_asset_utilization_metric() -> None:
    plan = heuristic_plan("tài sản có utilization thấp nhất", primary_intent=None)
    sql = build_deterministic_sql(plan, conversation_context=None)

    assert plan.intent == "asset"
    assert plan.query_mode == "ranking"
    assert plan.ranking_metric == "asset_utilization_rate"
    assert "asset_utilization_rate" in plan.kpis
    assert sql is not None
    lower_sql = sql.lower()
    assert "fact_asset_utilization" in lower_sql
    assert "asset_utilization_rate" in lower_sql
    assert "fact_project_finance" not in lower_sql
    assert "order by asset_utilization_rate asc" in lower_sql


def test_contract_count_by_type_builds_contract_type_breakdown_sql() -> None:
    plan = heuristic_plan("có bao nhiêu hợp đồng theo từng loại", primary_intent=None)
    sql = build_deterministic_sql(plan, conversation_context=None)

    assert plan.intent == "contract"
    assert plan.query_mode == "breakdown"
    assert plan.dimensions == ["contract_type"]
    assert plan.kpis == ["contract_count"]
    assert sql is not None
    lower_sql = sql.lower()
    assert "from dim_contract" in lower_sql
    assert "contract_type" in lower_sql
    assert "count(distinct ct.contract_id) as contract_count" in lower_sql


def test_build_deterministic_sql_for_employee_detail_uses_employee_entity_columns() -> None:
    plan = heuristic_plan("chi tiết danh sách nhân sự", primary_intent="employee")
    sql = build_deterministic_sql(plan, conversation_context=None)

    assert plan.intent == "employee"
    assert plan.detail_level == "detail"
    assert sql is not None
    assert "from dim_employee" in sql.lower()
    assert "full_name" in sql.lower()
    assert "fact_project_finance" not in sql.lower()


def test_heuristic_plan_business_unit_multi_kpi_detail_preserves_profile_fields() -> None:
    plan = heuristic_plan(
        "so sánh chi tiết doanh thu, chi phí và lợi nhuận của tất cả đơn vị kinh doanh",
        primary_intent="business_unit",
    )

    assert plan.intent == "business_unit"
    assert plan.query_mode == "breakdown"
    assert plan.detail_level == "detail"
    assert plan.dimensions == ["unit_name"]
    assert set(plan.kpis) >= {"revenue", "cost", "profit"}
    assert set(plan.requested_fields) >= {"unit_name", "revenue", "cost", "profit"}
    assert set(plan.coverage_profile) >= {"unit_name", "revenue", "cost", "profit"}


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


def test_planner_ranking_profit_orders_by_profit() -> None:
    plan = heuristic_plan("dự án nào có lợi nhuận cao nhất", primary_intent="project")
    sql = build_deterministic_sql(plan, conversation_context=None)
    assert sql is not None
    assert "order by profit desc" in sql.lower()


def test_planner_ranking_project_value_orders_by_project_value() -> None:
    plan = heuristic_plan("dự án nào có giá trị cao nhất", primary_intent="project")
    sql = build_deterministic_sql(plan, conversation_context=None)
    assert sql is not None
    assert "order by project_value desc" in sql.lower()


def test_planner_ranking_billing_gap_orders_by_billing_gap() -> None:
    plan = heuristic_plan("hợp đồng nào có công nợ cao nhất", primary_intent="contract")
    sql = build_deterministic_sql(plan, conversation_context=None)
    assert sql is not None
    assert "order by billing_gap desc" in sql.lower()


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

    original_run_pipeline = sql_engine.run_pipeline
    original_insight = insight.generate_insight_payload
    original_charts = insight.generate_chart_configs
    original_api_key = main.settings.OPENAI_API_KEY

    sql_engine.run_pipeline = fake_run_pipeline
    insight.generate_insight_payload = fake_insight
    insight.generate_chart_configs = fake_charts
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
        sql_engine.run_pipeline = original_run_pipeline
        insight.generate_insight_payload = original_insight
        insight.generate_chart_configs = original_charts
        main.settings.OPENAI_API_KEY = original_api_key


def test_query_stream_rate_limit_blocks_second_request() -> None:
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
            "planner": {},
        }

    async def fake_insight(_question: str, _sql: str, _rows: list[dict], tables: list[str]) -> InsightResponse:
        return InsightResponse(
            summary="ok",
            trends=[],
            anomalies=[],
            causes=[],
            actions=[],
            confidence=0.9,
            data_sources=tables,
        )

    async def fake_charts(_question: str, _sql: str, _rows: list[dict], _columns: list[str], _tables: list[str]):
        return []

    original_run_pipeline = sql_engine.run_pipeline
    original_insight = insight.generate_insight_payload
    original_charts = insight.generate_chart_configs
    original_api_key = main.settings.OPENAI_API_KEY
    original_rate_limit_enabled = main.settings.RATE_LIMIT_ENABLED
    original_rate_limit_window = main.settings.RATE_LIMIT_WINDOW_SECONDS
    original_rate_limit_max = main.settings.RATE_LIMIT_MAX_REQUESTS

    sql_engine.run_pipeline = fake_run_pipeline
    insight.generate_insight_payload = fake_insight
    insight.generate_chart_configs = fake_charts
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.RATE_LIMIT_ENABLED = True
    main.settings.RATE_LIMIT_WINDOW_SECONDS = 60
    main.settings.RATE_LIMIT_MAX_REQUESTS = 1
    main._RATE_LIMIT_EVENTS.clear()
    import rate_limit as _rl
    _rl._fallback_buckets.clear()

    try:
        with TestClient(main.app) as client:
            first = client.post(
                "/api/query/stream",
                json={"question": "first", "session_id": "session_stream_rate_limit"},
            )
            second = client.post(
                "/api/query/stream",
                json={"question": "second", "session_id": "session_stream_rate_limit"},
            )

            assert first.status_code == 200
            assert second.status_code == 429
    finally:
        sql_engine.run_pipeline = original_run_pipeline
        insight.generate_insight_payload = original_insight
        insight.generate_chart_configs = original_charts
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.RATE_LIMIT_ENABLED = original_rate_limit_enabled
        main.settings.RATE_LIMIT_WINDOW_SECONDS = original_rate_limit_window
        main.settings.RATE_LIMIT_MAX_REQUESTS = original_rate_limit_max
        main._RATE_LIMIT_EVENTS.clear()
        import rate_limit as _rl
        _rl._fallback_buckets.clear()
