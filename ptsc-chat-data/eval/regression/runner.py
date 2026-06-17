"""Golden-answer regression runner.

Loads golden question sets per template, runs the planner + intent classifier,
and compares output against expected answers. Detects regressions in:
- Intent classification
- KPI detection
- Planner strategy assignment
- SQL table usage (no cross-template leakage)
"""

from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from eval.config import EvalConfig, GOLDEN_SETS_DIR
from eval.runner import EvalResult

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _load_golden_set(template: str) -> list[dict[str, Any]]:
    path = GOLDEN_SETS_DIR / f"{template}.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def _sqlite_smoke_execute(template: str, sql: str) -> None:
    from semantic import load_template_schema_ddl

    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(load_template_schema_ddl(template))
        conn.execute(sql).fetchmany(1)
    finally:
        conn.close()


def _eval_single_question(question_data: dict[str, Any], template: str) -> dict[str, Any]:
    """Evaluate a single golden question. Returns pass/fail + details."""
    from planner import heuristic_plan
    from planner_intent import detect_kpis
    from request_context import RequestContext, request_context_scope
    from request_intent import classify_request_intent
    from unittest.mock import patch

    question = question_data["question"]
    expected_intent = question_data.get("expected_intent")
    expected_kpis = question_data.get("expected_kpis", [])
    expected_sql_tables = question_data.get("expected_sql_tables", [])
    forbidden_tables = question_data.get("forbidden_tables", [])

    failures: list[str] = []

    org_id = f"eval-{template}"
    with patch("org_store.get_org", return_value={"org_id": org_id, "industry": template, "plan": "active"}):
        with request_context_scope(RequestContext(org_id=org_id)):
            # Test intent classification (with LLM disabled for deterministic regression)
            with patch("config.settings.ENABLE_RAG", True), \
                 patch("config.settings.ENABLE_LLM_INTENT_CLASSIFIER", False):
                result = classify_request_intent(question, template_slug=template)
                if expected_intent and result.request_intent != expected_intent and not result.hybrid_mode:
                    failures.append(
                        f"intent: expected '{expected_intent}', got '{result.request_intent}'"
                    )

            # Test KPI detection
            if expected_kpis:
                detected = detect_kpis(question)
                for kpi in expected_kpis:
                    if kpi not in detected:
                        failures.append(f"kpi: expected '{kpi}' in {detected}")

            # Test planner deterministic table leakage. Non-heavy templates currently
            # fall through to template-aware LLM SQL, so this gate only validates the
            # deterministic path when it emits SQL.
            if expected_intent == "analytics_query":
                plan = heuristic_plan(question)
                if forbidden_tables:
                    # Check that deterministic SQL won't reference forbidden tables
                    from planner_sql import build_deterministic_sql

                    sql = build_deterministic_sql(plan, conversation_context=None)
                    if sql:
                        sql_lower = sql.lower()
                        for table in forbidden_tables:
                            if table in sql_lower:
                                failures.append(f"table_leak: '{table}' in SQL for {template}")
                if expected_sql_tables:
                    from planner_sql import build_deterministic_sql
                    from sql_engine import extract_tables, validate_sql_or_raise

                    sql = build_deterministic_sql(plan, conversation_context=None)
                    if not sql:
                        failures.append("expected_sql_tables: deterministic SQL did not fire")
                    else:
                        validated = validate_sql_or_raise(sql)
                        actual_tables = {t.lower() for t in extract_tables(validated)}
                        missing_tables = {
                            str(table).lower()
                            for table in expected_sql_tables
                            if str(table).strip()
                        } - actual_tables
                        if missing_tables:
                            failures.append(f"expected_sql_tables missing: {sorted(missing_tables)}")
                        try:
                            _sqlite_smoke_execute(template, validated)
                        except Exception as exc:
                            failures.append(f"sqlite_exec: {type(exc).__name__}: {exc}")

    return {
        "question": question,
        "passed": len(failures) == 0,
        "failures": failures,
    }


def run_golden_regression(config: EvalConfig) -> list[EvalResult]:
    """Run golden regression across all configured templates."""
    results: list[EvalResult] = []

    for template in config.templates:
        golden = _load_golden_set(template)
        if not golden:
            results.append(EvalResult(
                suite="regression", template=template,
                total=0, passed=0, failed=0, skipped=1,
                duration_ms=0, failures=[],
            ))
            continue

        start = time.time()
        passed = 0
        failed = 0
        failures: list[dict[str, Any]] = []

        for q_data in golden:
            result = _eval_single_question(q_data, template)
            if result["passed"]:
                passed += 1
            else:
                failed += 1
                failures.append(result)

        duration_ms = int((time.time() - start) * 1000)
        results.append(EvalResult(
            suite="regression", template=template,
            total=len(golden), passed=passed, failed=failed, skipped=0,
            duration_ms=duration_ms, failures=failures,
        ))

    return results
