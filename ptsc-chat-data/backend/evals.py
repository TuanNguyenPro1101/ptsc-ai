from __future__ import annotations

import time
from datetime import datetime, timezone

from config import settings
from schemas import EvalCaseResult, EvalRunResult, EvalSuiteResult
from sql_engine import _detect_primary_dimension_intent, _sql_matches_intent, run_pipeline

GOLDEN_QUERY_CASES = [
    {
        "question": "top 5 khách hàng theo doanh thu hiện tại",
        "intent": "customer",
        "query_mode": "ranking",
        "required_columns": ["customer_name", "revenue"],
        "expect_no_llm_sql": True,
    },
    {
        "question": "billing chậm theo tháng",
        "intent": "contract",
        "query_mode": "trend",
        "required_columns": ["period", "contract_name", "contract_progress"],
        "expect_no_llm_sql": True,
    },
    {
        "question": "thời gian thực hiện tất cả dự án hiện tại, so sánh với kế hoạch",
        "intent": "project",
        "query_mode": "comparison",
        "required_columns": ["project_name", "duration_gap_months"],
        "expect_no_llm_sql": True,
    },
    {
        "question": "chi tiết các khách hàng lớn nhất",
        "intent": "customer",
        "query_mode": "breakdown",
        "required_columns": ["customer_name", "project_value", "revenue", "profit"],
        "expect_no_llm_sql": True,
    },
    {
        "question": "hợp đồng nào có công nợ billing gap cao nhất",
        "intent": "contract",
        "query_mode": "ranking",
        "required_columns": ["contract_name", "billing_gap"],
        "expect_no_llm_sql": True,
    },
]

SQL_CORRECTNESS_CASES = [
    "top 10 customers by revenue",
    "billing chậm theo tháng",
    "so sánh doanh thu và chi phí theo quý của dự án",
]

_LAST_EVAL_RESULT: dict | None = None


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


async def _run_golden_eval_case(case: dict, db_path: str) -> EvalCaseResult:
    started = time.perf_counter()
    question = str(case.get("question", ""))
    expected_intent = str(case.get("intent", "generic"))
    expected_mode = str(case.get("query_mode", "generic"))
    required_columns = {str(col).strip().lower() for col in case.get("required_columns", []) if str(col).strip()}
    expect_no_llm_sql = bool(case.get("expect_no_llm_sql", False))

    try:
        result = await run_pipeline(question, db_path)
        detected_intent = _detect_primary_dimension_intent(question) or expected_intent
        planner = result.get("planner") or {}
        returned_columns = {str(col).strip().lower() for col in result.get("columns", []) if str(col).strip()}
        missing_required_columns = sorted(required_columns - returned_columns)
        llm_sql_calls = int(result.get("sql_generation_attempts", 0) or 0)

        checks = {
            "has_rows": bool(result.get("rows")),
            "has_columns": bool(result.get("columns")),
            "intent_match": _sql_matches_intent(result.get("sql", ""), detected_intent),
            "planner_intent_match": str(planner.get("intent", "")).lower() == expected_intent.lower(),
            "planner_mode_match": str(result.get("query_mode", "")).lower() == expected_mode.lower(),
            "required_columns_covered": len(missing_required_columns) == 0,
            "limit_respected": len(result.get("rows", [])) <= settings.MAX_RESULT_ROWS,
            "no_llm_sql_for_deterministic": (llm_sql_calls == 0) if expect_no_llm_sql else True,
        }
        score = sum(1 for ok in checks.values() if ok) / max(len(checks), 1)
        return EvalCaseResult(
            question=question,
            passed=all(checks.values()),
            score=round(score, 4),
            checks=checks,
            detail=(
                f"Missing required columns: {', '.join(missing_required_columns)}"
                if missing_required_columns
                else None
            ),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
    except Exception as e:
        return EvalCaseResult(
            question=question,
            passed=False,
            score=0.0,
            checks={"pipeline_execution": False},
            detail=str(e),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )


async def run_golden_query_evals(db_path: str) -> EvalSuiteResult:
    cases: list[EvalCaseResult] = []
    for case in GOLDEN_QUERY_CASES:
        cases.append(await _run_golden_eval_case(case, db_path))

    passed = sum(1 for case in cases if case.passed)
    total = len(cases)
    pass_rate = (passed / total) if total else 0.0
    return EvalSuiteResult(
        name="golden_query",
        total=total,
        passed=passed,
        pass_rate=round(pass_rate, 4),
        cases=cases,
    )


async def _run_sql_correctness_case(question: str, db_path: str) -> EvalCaseResult:
    started = time.perf_counter()
    try:
        result = await run_pipeline(question, db_path)
        rows = result.get("rows", [])
        sql = str(result.get("sql", "")).lower()
        checks = {
            "sql_select_only": sql.strip().startswith("select") or sql.strip().startswith("with"),
            "returns_columns": bool(result.get("columns")),
            "returns_rows_or_empty_valid": isinstance(rows, list),
            "max_rows_respected": len(rows) <= settings.MAX_RESULT_ROWS,
            "uses_allowed_tables": bool(result.get("tables_used")),
        }
        score = sum(1 for ok in checks.values() if ok) / max(len(checks), 1)
        return EvalCaseResult(
            question=question,
            passed=all(checks.values()),
            score=round(score, 4),
            checks=checks,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
    except Exception as e:
        return EvalCaseResult(
            question=question,
            passed=False,
            score=0.0,
            checks={"pipeline_execution": False},
            detail=str(e),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )


async def run_sql_correctness_evals(db_path: str) -> EvalSuiteResult:
    cases: list[EvalCaseResult] = []
    for question in SQL_CORRECTNESS_CASES:
        cases.append(await _run_sql_correctness_case(question, db_path))

    passed = sum(1 for case in cases if case.passed)
    total = len(cases)
    pass_rate = (passed / total) if total else 0.0
    return EvalSuiteResult(
        name="sql_correctness",
        total=total,
        passed=passed,
        pass_rate=round(pass_rate, 4),
        cases=cases,
    )


async def run_all_evals(db_path: str) -> dict:
    global _LAST_EVAL_RESULT

    golden = await run_golden_query_evals(db_path)
    sql_correctness = await run_sql_correctness_evals(db_path)

    weighted_total = golden.total + sql_correctness.total
    weighted_pass = golden.passed + sql_correctness.passed
    overall_pass_rate = (weighted_pass / weighted_total) if weighted_total else 0.0

    result = EvalRunResult(
        ts=_utc_now_iso(),
        overall_pass_rate=round(overall_pass_rate, 4),
        golden=golden,
        sql_correctness=sql_correctness,
    )
    _LAST_EVAL_RESULT = result.model_dump()
    return _LAST_EVAL_RESULT


def get_latest_eval_result() -> dict | None:
    return _LAST_EVAL_RESULT
