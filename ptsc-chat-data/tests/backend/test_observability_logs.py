import asyncio
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from observability import activate_trace, begin_trace, finalize_trace, record_llm_usage, record_stage_latency, reset_trace


def test_observability_trace_aggregates_stage_and_llm_usage() -> None:
    trace_id = begin_trace("top 5 customers by revenue", "session_1")
    token = activate_trace(trace_id)
    try:
        record_stage_latency("sql_pipeline", 123)
        record_llm_usage(
            kind="sql",
            model="gpt-5.4-nano-2026-03-17",
            usage={
                "prompt_tokens": 100,
                "prompt_tokens_details": {"cached_tokens": 40},
                "completion_tokens": 20,
                "total_tokens": 120,
            },
            duration_ms=210,
        )
        summary = finalize_trace(trace_id, total_latency_ms=420)
    finally:
        reset_trace(token)

    assert summary["trace_id"] == trace_id
    assert summary["total_tokens"] == 120
    assert summary["cached_input_tokens"] == 40
    assert summary["estimated_cost_usd"] > 0
    llm_sql_stage = next(stage for stage in summary["stage_metrics"] if stage["stage"] == "llm_sql")
    assert llm_sql_stage["models"] == ["gpt-5.4-nano-2026-03-17"]
    assert llm_sql_stage["llm_call_details"][0]["model"] == "gpt-5.4-nano-2026-03-17"
    assert llm_sql_stage["llm_call_details"][0]["total_tokens"] == 120


def test_logs_endpoint_returns_summary_and_latest_eval(tmp_path: Path) -> None:
    log_path = tmp_path / "query_log.jsonl"
    entries = [
        {
            "ts": "2026-04-24T10:00:00",
            "question": "top 5 khách hàng",
            "session_hash": "s1",
            "question_hash": "q1",
            "tables_used": ["dim_customer"],
            "latency_ms": 1000,
            "cached": False,
            "query_mode": "ranking",
            "request_intent": {"request_intent": "analytics_query"},
            "observability": {
                "trace_id": "t1",
                "total_latency_ms": 1000,
                "input_tokens": 100,
                "output_tokens": 20,
                "total_tokens": 120,
                "estimated_cost_usd": 0.001,
                "stage_metrics": [],
            },
        },
        {
            "ts": "2026-04-24T10:01:00",
            "question": "so sánh doanh thu theo tháng",
            "session_hash": "s2",
            "question_hash": "q2",
            "tables_used": ["fact_project_finance"],
            "latency_ms": 2000,
            "cached": True,
            "query_mode": "trend",
            "request_intent": {"request_intent": "analytics_query"},
            "sql_attempted": "SELECT period, revenue FROM fact_project_finance",
            "error_message": "schema mismatch",
            "error_type": "validation",
            "correction_steps": [{"attempt_num": 1, "reason": "schema_mismatch", "error": "bad column"}],
            "cache_key_version": "sql-v9-fc-heuristic-labels",
            "cache_check_status": "ok",
            "schema_check_status": "warning",
            "observability": {
                "trace_id": "t2",
                "total_latency_ms": 2000,
                "input_tokens": 300,
                "output_tokens": 80,
                "total_tokens": 380,
                "estimated_cost_usd": 0.003,
                "stage_metrics": [
                    {
                        "stage": "llm_insight",
                        "latency_ms": 10949,
                        "input_tokens": 4200,
                        "cached_input_tokens": 0,
                        "output_tokens": 1566,
                        "total_tokens": 5766,
                        "estimated_cost_usd": 0.005734,
                        "llm_calls": 2,
                        "models": ["gpt-5.4-mini-2026-03-17", "gpt-5.4-nano-2026-03-17"],
                        "llm_call_details": [
                            {
                                "model": "gpt-5.4-mini-2026-03-17",
                                "latency_ms": 7079,
                                "input_tokens": 3900,
                                "cached_input_tokens": 0,
                                "output_tokens": 1500,
                                "total_tokens": 5400,
                                "estimated_cost_usd": 0.0051,
                                "pricing_source": "exact",
                                "unit_price_used": {"input": 0.75, "cached_input": 0.075, "output": 4.5},
                            },
                            {
                                "model": "gpt-5.4-nano-2026-03-17",
                                "latency_ms": 3870,
                                "input_tokens": 300,
                                "cached_input_tokens": 0,
                                "output_tokens": 66,
                                "total_tokens": 366,
                                "estimated_cost_usd": 0.000634,
                                "pricing_source": "exact",
                                "unit_price_used": {"input": 0.2, "cached_input": 0.02, "output": 1.25},
                            },
                        ],
                    }
                ],
            },
        },
        {
            "ts": "2026-04-24T10:02:00",
            "question": "thời tiết hôm nay thế nào",
            "session_hash": "s3",
            "question_hash": "q3",
            "tables_used": [],
            "latency_ms": 0,
            "cached": False,
            "query_mode": "out_of_scope",
            "request_intent": {"request_intent": "out_of_scope"},
            "observability": {
                "trace_id": "t3",
                "total_latency_ms": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "estimated_cost_usd": 0.0,
                "stage_metrics": [],
            },
        },
    ]
    log_path.write_text("\n".join(json.dumps(item, ensure_ascii=False) for item in entries), encoding="utf-8")

    original_log_file = main.settings.LOG_FILE
    original_get_latest_eval_result = main.get_latest_eval_result

    main.settings.LOG_FILE = str(log_path)
    main.get_latest_eval_result = lambda: {
        "ts": "2026-04-24T10:02:00Z",
        "overall_pass_rate": 1.0,
        "golden": {"name": "golden_query", "total": 1, "passed": 1, "pass_rate": 1.0, "cases": []},
        "sql_correctness": {"name": "sql_correctness", "total": 1, "passed": 1, "pass_rate": 1.0, "cases": []},
    }

    try:
        response = asyncio.run(main.get_logs(limit=10))
    finally:
        main.settings.LOG_FILE = original_log_file
        main.get_latest_eval_result = original_get_latest_eval_result

    assert response.summary.total_queries == 3
    assert response.summary.avg_latency_ms == 1500.0
    assert response.summary.avg_tokens == 250.0
    assert response.latest_eval is not None
    assert response.summary.cache_hit_ratio == 0.5
    failure_item = next(item for item in response.items if item.error_type == "validation")
    assert failure_item.correction_steps[0]["reason"] == "schema_mismatch"
    assert failure_item.observability is not None
    assert failure_item.observability.stage_metrics[0].llm_call_details[0].model == "gpt-5.4-mini-2026-03-17"


def test_run_evals_endpoint_uses_runner() -> None:
    async def fake_run_all_evals(_db_path: str):
        return {
            "ts": "2026-04-24T10:03:00Z",
            "overall_pass_rate": 0.9,
            "golden": {"name": "golden_query", "total": 10, "passed": 9, "pass_rate": 0.9, "cases": []},
            "sql_correctness": {"name": "sql_correctness", "total": 10, "passed": 9, "pass_rate": 0.9, "cases": []},
        }

    original_run_all_evals = main.run_all_evals
    main.run_all_evals = fake_run_all_evals
    try:
        response = asyncio.run(main.run_evals_endpoint())
    finally:
        main.run_all_evals = original_run_all_evals

    assert response["overall_pass_rate"] == 0.9
