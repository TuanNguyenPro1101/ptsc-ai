import asyncio
import json
import sys
from pathlib import Path
from starlette.requests import Request

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from schemas import QueryRequest
from observability import activate_trace, begin_trace, finalize_trace, record_llm_usage, record_stage_latency, reset_trace


def _internal_request(secret: str) -> Request:
    return Request(
        {
            "type": "http",
            "headers": [(b"x-cron-secret", secret.encode("utf-8"))],
        }
    )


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
    assert any(stage["stage"] == "llm_sql" for stage in summary["stage_metrics"])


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
            "planner_llm_calls": 1,
            "correction_reasons": ["schema_mismatch"],
            "schema_validation_failures": 1,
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
            "observability": {
                "trace_id": "t2",
                "total_latency_ms": 2000,
                "input_tokens": 300,
                "output_tokens": 80,
                "total_tokens": 380,
                "estimated_cost_usd": 0.003,
                "stage_metrics": [],
            },
        },
    ]
    log_path.write_text("\n".join(json.dumps(item, ensure_ascii=False) for item in entries), encoding="utf-8")

    original_log_file = main.settings.LOG_FILE
    original_get_latest_eval_result = main.get_latest_eval_result
    original_internal_secret = main.settings.INTERNAL_CRON_SECRET

    main.settings.LOG_FILE = str(log_path)
    main.settings.INTERNAL_CRON_SECRET = "ops-secret"
    main.get_latest_eval_result = lambda: {
        "ts": "2026-04-24T10:02:00Z",
        "overall_pass_rate": 1.0,
        "golden": {"name": "golden_query", "total": 1, "passed": 1, "pass_rate": 1.0, "cases": []},
        "sql_correctness": {"name": "sql_correctness", "total": 1, "passed": 1, "pass_rate": 1.0, "cases": []},
    }

    try:
        response = asyncio.run(main.get_logs(request=_internal_request("ops-secret"), limit=10))
    finally:
        main.settings.LOG_FILE = original_log_file
        main.settings.INTERNAL_CRON_SECRET = original_internal_secret
        main.get_latest_eval_result = original_get_latest_eval_result

    assert response.summary.total_queries == 2
    assert response.summary.avg_latency_ms == 1500.0
    assert response.summary.p50_latency_ms == 1000.0
    assert response.summary.p95_latency_ms == 2000.0
    assert response.summary.llm_query_ratio == 0.5
    assert response.summary.top_failure_patterns
    assert response.summary.avg_tokens == 250.0
    assert response.latest_eval is not None


def test_append_query_log_includes_postprocess_quality(tmp_path: Path) -> None:
    log_path = tmp_path / "query_log.jsonl"
    original_log_file = main.settings.LOG_FILE
    main.settings.LOG_FILE = str(log_path)

    try:
        main._append_query_log(
            QueryRequest(question="test observability", session_id="session-test"),
            ["dim_contract"],
            123,
            False,
            query_id="q-test",
            postprocess_quality={
                "has_placeholder_insight": False,
                "has_malformed_number": False,
                "mixed_unit_single_axis_count": 0,
                "critical_failures": [],
            },
        )
    finally:
        main.settings.LOG_FILE = original_log_file

    lines = [line for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["postprocess_quality"]["mixed_unit_single_axis_count"] == 0
    assert payload["postprocess_quality"]["critical_failures"] == []


def test_run_evals_endpoint_uses_runner() -> None:
    async def fake_run_all_evals(_db_path: str):
        return {
            "ts": "2026-04-24T10:03:00Z",
            "overall_pass_rate": 0.9,
            "golden": {"name": "golden_query", "total": 10, "passed": 9, "pass_rate": 0.9, "cases": []},
            "sql_correctness": {"name": "sql_correctness", "total": 10, "passed": 9, "pass_rate": 0.9, "cases": []},
        }

    original_run_all_evals = main.run_all_evals
    original_internal_secret = main.settings.INTERNAL_CRON_SECRET
    main.run_all_evals = fake_run_all_evals
    main.settings.INTERNAL_CRON_SECRET = "ops-secret"
    try:
        response = asyncio.run(main.run_evals_endpoint(request=_internal_request("ops-secret")))
    finally:
        main.run_all_evals = original_run_all_evals
        main.settings.INTERNAL_CRON_SECRET = original_internal_secret

    assert response["overall_pass_rate"] == 0.9
