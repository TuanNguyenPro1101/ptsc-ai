#!/usr/bin/env python
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "docs" / "demo-results" / "demo-readiness-gate.json"


def _run_step(name: str, command: list[str], cwd: Path) -> dict[str, Any]:
    started = time.time()
    result = subprocess.run(
        command,
        cwd=str(cwd),
        capture_output=True,
        text=True,
    )
    return {
        "name": name,
        "command": command,
        "cwd": str(cwd),
        "passed": result.returncode == 0,
        "exit_code": result.returncode,
        "duration_ms": int((time.time() - started) * 1000),
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the local demo readiness gate for PTSC.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8010", help="Backend base URL for smoke checks.")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="Path to write the readiness JSON artifact.")
    parser.add_argument("--skip-backend-tests", action="store_true", help="Skip pytest backend suite.")
    parser.add_argument("--skip-frontend-tests", action="store_true", help="Skip frontend vitest suite.")
    parser.add_argument("--skip-smoke", action="store_true", help="Skip production smoke checks.")
    args = parser.parse_args()

    steps: list[dict[str, Any]] = []

    if not args.skip_backend_tests:
      steps.append(
          _run_step(
              "backend_tests",
              [sys.executable, "-m", "pytest", "tests/backend", "-q"],
              ROOT,
          )
      )

    if not args.skip_frontend_tests:
      steps.append(
          _run_step(
              "frontend_tests",
              ["npm", "run", "test:run"],
              ROOT / "frontend",
          )
      )

    steps.append(
        _run_step(
            "demo_verify",
            [sys.executable, "scripts/verify_demo_9q_local.py"],
            ROOT,
        )
    )

    if not args.skip_smoke:
      steps.append(
          _run_step(
              "production_smoke",
              [sys.executable, "scripts/production_smoke.py", "--base-url", args.base_url],
              ROOT,
          )
      )

    payload = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "base_url": args.base_url,
        "all_ok": all(step["passed"] for step in steps),
        "steps": steps,
    }

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    for step in steps:
        status = "PASS" if step["passed"] else "FAIL"
        print(f"[{status}] {step['name']} ({step['duration_ms']} ms)")

    print(f"\nReadiness artifact: {output_path}")
    return 0 if payload["all_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())