"""Eval runner CLI — orchestrates all eval suites and generates reports.

Usage:
    python -m eval.runner --all
    python -m eval.runner --suite regression --template heavy_industry
    python -m eval.runner --diff
    python -m eval.runner --update-baseline
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from eval.config import EvalConfig, REPORTS_DIR, TEMPLATES


@dataclass
class EvalResult:
    suite: str
    template: str
    total: int
    passed: int
    failed: int
    skipped: int
    duration_ms: int
    failures: list[dict[str, Any]]

    @property
    def pass_rate(self) -> float:
        return self.passed / self.total if self.total else 0.0


@dataclass
class EvalReport:
    timestamp: str
    config: dict[str, Any]
    results: list[EvalResult]
    overall_pass_rate: float
    regression_detected: bool

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, ensure_ascii=False, default=str)


def run_regression(config: EvalConfig) -> list[EvalResult]:
    """Run golden-answer regression tests."""
    from eval.regression.runner import run_golden_regression
    return run_golden_regression(config)


def run_template_eval(config: EvalConfig) -> list[EvalResult]:
    """Run template schema coverage checks."""
    from eval.template.schema_coverage import run_schema_coverage
    return run_schema_coverage(config)


def run_semantic_eval(config: EvalConfig) -> list[EvalResult]:
    """Run semantic drift detection."""
    from eval.semantic.drift import run_drift_detection
    return run_drift_detection(config)


def run_governance_eval(config: EvalConfig) -> list[EvalResult]:
    """Run governance compliance checks."""
    from eval.governance.rbac_eval import run_rbac_eval
    return run_rbac_eval(config)


def run_hybrid_eval(config: EvalConfig) -> list[EvalResult]:
    """Run hybrid SQL+RAG fusion quality checks."""
    from eval.hybrid.fusion_eval import run_fusion_eval
    return run_fusion_eval(config)


SUITES = {
    "regression": run_regression,
    "template": run_template_eval,
    "semantic": run_semantic_eval,
    "governance": run_governance_eval,
    "hybrid": run_hybrid_eval,
}


def run_eval(config: EvalConfig, suites: list[str] | None = None) -> EvalReport:
    """Execute specified eval suites and build a report."""
    target_suites = suites or list(SUITES.keys())
    all_results: list[EvalResult] = []

    for suite_name in target_suites:
        runner_fn = SUITES.get(suite_name)
        if not runner_fn:
            print(f"[WARN] Unknown suite: {suite_name}", file=sys.stderr)
            continue
        try:
            results = runner_fn(config)
            all_results.extend(results)
        except NotImplementedError:
            print(f"[SKIP] {suite_name} — not yet implemented")
        except Exception as exc:
            print(f"[ERROR] {suite_name} — {exc}", file=sys.stderr)

    total_tests = sum(r.total for r in all_results)
    total_passed = sum(r.passed for r in all_results)
    overall_rate = total_passed / total_tests if total_tests else 0.0
    regression = overall_rate < config.min_pass_rate

    report = EvalReport(
        timestamp=datetime.now(timezone.utc).isoformat(),
        config=asdict(config),
        results=all_results,
        overall_pass_rate=round(overall_rate, 4),
        regression_detected=regression,
    )

    # Write report
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report_path = REPORTS_DIR / f"eval_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    report_path.write_text(report.to_json(), encoding="utf-8")
    print(f"\n{'='*60}")
    print(f"EVAL REPORT: {total_passed}/{total_tests} passed ({overall_rate:.1%})")
    print(f"Regression detected: {regression}")
    print(f"Report: {report_path}")
    print(f"{'='*60}")

    return report


def main():
    parser = argparse.ArgumentParser(description="ORCA eval runner")
    parser.add_argument("--all", action="store_true", help="Run all suites")
    parser.add_argument("--suite", type=str, help="Run specific suite")
    parser.add_argument("--template", type=str, help="Filter to specific template")
    parser.add_argument("--ci", action="store_true", help="CI mode (strict)")
    parser.add_argument("--fail-on-regression", action="store_true")
    parser.add_argument("--diff", action="store_true", help="Generate diff report")
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()

    config = EvalConfig(
        ci_mode=args.ci,
        fail_on_regression=args.fail_on_regression or args.ci,
        diff_mode=args.diff,
        update_baseline=args.update_baseline,
    )
    if args.template:
        config.templates = [args.template]

    suites = None
    if args.suite:
        suites = [args.suite]
    elif args.all:
        suites = list(SUITES.keys())
    else:
        suites = ["regression"]  # default

    report = run_eval(config, suites)

    if config.fail_on_regression and report.regression_detected:
        sys.exit(1)


if __name__ == "__main__":
    main()
