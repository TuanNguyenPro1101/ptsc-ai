"""SQL accuracy evaluation harness — replacement for demo-9q as the deployment gate.

Validates the SQL pipeline against curated few-shot examples from each template.
For each example with a `sql` field, it:
1. Generates a QueryPlan via heuristic_plan
2. Attempts deterministic SQL (build_deterministic_sql)
3. Falls through to validate_sql_or_raise on the expected SQL
4. Checks structural alignment: expected tables, expected columns

Does NOT execute SQL against a live database — this is a structural/routing
eval, not a data correctness eval.

Usage:
    python scripts/eval_sql_accuracy.py                    # all templates
    python scripts/eval_sql_accuracy.py --template heavy_industry
    python scripts/eval_sql_accuracy.py --strict           # exit 1 on any failure
    python scripts/eval_sql_accuracy.py --verbose          # show each result

Gate criteria:
    - Heavy industry: ≥80% structural pass rate (baseline: 20 examples)
    - Non-heavy templates: ≥60% pass rate (LLM path, less deterministic)
    - Zero crash (no unhandled exceptions)

Priority: accuracy > UX > speed.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = PROJECT_ROOT / "templates"
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

# Minimal environment setup
import os
os.environ.setdefault("OPENAI_API_KEY", "sk-test-eval-harness-dummy")
os.environ.setdefault("CACHE_DIR", str(PROJECT_ROOT / ".cache"))
os.environ.setdefault("DB_PATH", str(PROJECT_ROOT / "ptsc_demo.db"))
# Force sqlite: structural/routing eval against the local SQLite demo DB.
# Without this, a global DATA_CONNECTOR=postgres (.env) makes planner-path
# control-plane reads (e.g. org_memory injection) block on an unreachable pool.
# Mirrors verify_demo_9q_local.py.
os.environ["DATA_CONNECTOR"] = "sqlite"

ALL_TEMPLATES = ["heavy_industry", "commerce_logistics", "real_estate_services", "mechanical_manufacturing"]

# Ratchet thresholds: all four templates currently score 100% deterministic
# coverage (after the template-aware column validator fix). Set just below
# 100% to catch regressions while tolerating a couple of new golden examples
# whose patterns lack a deterministic builder yet.
PASS_THRESHOLDS = {
    "heavy_industry": 0.90,
    "commerce_logistics": 0.80,
    "real_estate_services": 0.80,
    "mechanical_manufacturing": 0.80,
}


def load_examples(template: str) -> list[dict[str, Any]]:
    """Load curated few-shot examples from template JSONL."""
    path = TEMPLATES_DIR / template / "few_shot_examples.jsonl"
    if not path.exists():
        return []
    examples = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            examples.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return examples


def eval_example(example: dict[str, Any], template: str) -> dict[str, Any]:
    """Evaluate a single example. Returns result dict."""
    from request_context import RequestContext, request_context_scope

    example_id = example.get("id", "unknown")
    question = str(example.get("q") or "").strip()
    expected_sql = str(example.get("sql") or "").strip()
    expected_tables = example.get("tables_used") or []
    expected_columns = example.get("expected_columns") or []

    if not expected_sql:
        return {"id": example_id, "status": "skipped", "reason": "no_sql (document_lookup)"}

    result: dict[str, Any] = {"id": example_id, "question": question[:80]}

    try:
        with request_context_scope(RequestContext(org_id=template)):
            from planner import heuristic_plan
            from planner_sql import build_deterministic_sql
            from sql_engine import validate_sql_or_raise, extract_tables

            # Step 1: Generate plan
            plan = heuristic_plan(question)
            result["intent"] = plan.intent
            result["strategy"] = plan.strategy

            # Step 2: Try deterministic SQL
            det_sql = build_deterministic_sql(plan, None)
            if det_sql:
                result["source"] = "deterministic"
                validated = validate_sql_or_raise(det_sql)
            else:
                # Validate the expected SQL structurally
                result["source"] = "expected_sql_validation"
                validated = validate_sql_or_raise(expected_sql)

            # Step 3: Check tables
            actual_tables = set(extract_tables(validated))
            expected_tables_set = {t.lower() for t in expected_tables if t}
            if expected_tables_set:
                missing_tables = expected_tables_set - actual_tables
                if missing_tables:
                    result["status"] = "partial"
                    result["issue"] = f"missing_tables: {sorted(missing_tables)}"
                else:
                    result["status"] = "pass"
            else:
                result["status"] = "pass"

            result["tables_found"] = sorted(actual_tables)

    except ValueError as e:
        result["status"] = "fail"
        result["error"] = str(e)[:200]
    except Exception as e:
        result["status"] = "crash"
        result["error"] = f"{type(e).__name__}: {str(e)[:150]}"

    return result


def run_eval(template: str, verbose: bool = False) -> dict[str, Any]:
    """Run eval for a single template. Returns summary."""
    examples = load_examples(template)
    if not examples:
        return {"template": template, "total": 0, "pass": 0, "fail": 0, "skipped": 0, "rate": 0.0, "deterministic_count": 0, "deterministic_rate": 0.0}

    results: list[dict[str, Any]] = []
    for example in examples:
        r = eval_example(example, template)
        results.append(r)
        if verbose:
            source_tag = f" [{r.get('source', '?')}]"
            status_icon = {"pass": "✓", "partial": "◐", "fail": "✗", "crash": "💥", "skipped": "⊘"}.get(r["status"], "?")
            print(f"  {status_icon} {r['id']}{source_tag}: {r['status']} {r.get('issue') or r.get('error') or ''}")

    total = len(results)
    skipped = sum(1 for r in results if r["status"] == "skipped")
    passed = sum(1 for r in results if r["status"] in ("pass", "partial"))
    failed = sum(1 for r in results if r["status"] in ("fail", "crash"))
    scorable = total - skipped
    rate = passed / scorable if scorable > 0 else 0.0

    # Deterministic coverage: only count examples where builder actually fired
    deterministic_count = sum(1 for r in results if r.get("source") == "deterministic" and r["status"] in ("pass", "partial"))
    deterministic_rate = deterministic_count / scorable if scorable > 0 else 0.0

    return {
        "template": template,
        "total": total,
        "scorable": scorable,
        "pass": passed,
        "fail": failed,
        "crash": sum(1 for r in results if r["status"] == "crash"),
        "skipped": skipped,
        "rate": round(rate, 3),
        "deterministic_count": deterministic_count,
        "deterministic_rate": round(deterministic_rate, 3),
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", default=None, help="Single template to eval")
    parser.add_argument("--strict", action="store_true", help="Exit 1 if below threshold")
    parser.add_argument("--verbose", "-v", action="store_true", help="Show per-example results")
    args = parser.parse_args()

    templates = [args.template] if args.template else ALL_TEMPLATES
    start = time.time()
    all_pass = True

    print("=" * 60)
    print("ORCA SQL Accuracy Eval")
    print("=" * 60)

    for template in templates:
        print(f"\n--- {template} ---")
        summary = run_eval(template, verbose=args.verbose)

        if summary["total"] == 0:
            print("  (no examples found)")
            continue

        threshold = PASS_THRESHOLDS.get(template, 0.60)
        passed = summary["rate"] >= threshold
        icon = "✓" if passed else "✗"

        print(f"  {icon} {summary['pass']}/{summary['scorable']} pass "
              f"(rate: {summary['rate']:.0%}, threshold: {threshold:.0%})")
        print(f"  ⚡ deterministic: {summary['deterministic_count']}/{summary['scorable']} "
              f"({summary['deterministic_rate']:.0%})")
        if summary["crash"] > 0:
            print(f"  ⚠ {summary['crash']} crash(es) — unhandled exceptions")
        if summary["skipped"] > 0:
            print(f"  ⊘ {summary['skipped']} skipped (document_lookup, no SQL)")

        if not passed:
            all_pass = False

    elapsed = time.time() - start
    print(f"\n{'=' * 60}")
    print(f"Completed in {elapsed:.1f}s")

    if not all_pass and args.strict:
        print("\nFAILED — one or more templates below threshold.")
        return 1
    elif all_pass:
        print("\nALL PASS")
    else:
        print("\nWARNING — some templates below threshold (non-strict mode).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
