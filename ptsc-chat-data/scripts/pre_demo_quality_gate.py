"""Pre-demo quality gate runner.

Runs the minimum required backend checks plus regression/smoke scripts.
Use this before demo or release candidate handoff.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run_step(command: list[str], name: str) -> tuple[bool, str]:
    print(f"\n==> {name}")
    print("$", " ".join(command))
    completed = subprocess.run(command, cwd=ROOT)
    ok = completed.returncode == 0
    status = "PASS" if ok else "FAIL"
    print(f"[{status}] {name}")
    return ok, name


def main() -> int:
    parser = argparse.ArgumentParser(description="Run pre-demo quality gate for PTSC chat analytics")
    parser.add_argument("--base-url", default="http://127.0.0.1:8010")
    parser.add_argument("--min-pass-15q", type=int, default=12)
    parser.add_argument("--max-critical-15q", type=int, default=0)
    parser.add_argument("--skip-smoke", action="store_true")
    args = parser.parse_args()

    steps: list[tuple[list[str], str]] = [
        ([sys.executable, "-m", "pytest", "tests/backend/test_units.py", "tests/backend/test_insight_labels.py", "tests/backend/test_sql_guardrails.py", "-q"], "Backend sanitizer + guardrail tests"),
        ([sys.executable, "scripts/verify_demo_9q_local.py"], "Demo 9-question verification"),
        (
            [
                sys.executable,
                "scripts/verify_regression_15q.py",
                "--base-url",
                args.base_url,
                "--min-pass",
                str(args.min_pass_15q),
                "--max-critical-failures",
                str(args.max_critical_15q),
            ],
            "Regression 15-question quality gate",
        ),
    ]

    if not args.skip_smoke:
        steps.append(
            ([sys.executable, "scripts/production_smoke.py", "--base-url", args.base_url], "Production smoke checks"),
        )

    failures: list[str] = []
    for command, name in steps:
        ok, step_name = _run_step(command, name)
        if not ok:
            failures.append(step_name)

    print("\n=== Pre-demo Quality Gate Summary ===")
    if not failures:
        print("PASS: all checks succeeded.")
        return 0

    print("FAIL:")
    for item in failures:
        print(f"- {item}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
