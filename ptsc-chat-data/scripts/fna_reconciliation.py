"""F&A reconciliation report (P2/C3).

Compares aggregates computed from the imported pilot data against
**control totals** supplied by the F&A team (CSV/JSON), flags any deltas
beyond the configured tolerance, and writes a JSON report.

This is the Phase 2 exit criterion §3.3 ("Reconciliation hàng tuần: sai
lệch trong ngưỡng đã ký với F&A Business Owner") — the script is meant to
run weekly during pilot, with control totals refreshed by the Finance team.

Usage:
    python scripts/fna_reconciliation.py \\
        --controls docs/fna-validation/controls-2026-05.json \\
        --connector sqlite \\
        --db-path ptsc_pilot_fna.db
        # or --connector postgres --database-url postgresql://...

Control file shape (JSON):
    {
        "tolerance_pct": 0.01,
        "as_of": "2026-05-31",
        "checks": [
            {"name": "Total revenue 2024", "sql": "SELECT SUM(revenue) FROM fact_project_finance WHERE strftime('%Y', date)='2024'", "expected": 1234567890.0},
            {"name": "Active contract count", "sql": "SELECT COUNT(*) FROM dim_contract", "expected": 120}
        ]
    }
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import settings
from data_connector import build_data_connector


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def _scalar(connector: Any, sql: str) -> float | None:
    rows, _ = await connector.execute(sql)
    if not rows:
        return None
    first = rows[0]
    if isinstance(first, dict):
        value = next(iter(first.values()))
    else:
        value = first[0]
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


async def _run_checks(args: argparse.Namespace) -> dict[str, Any]:
    settings.DATA_CONNECTOR = args.connector
    if args.database_url:
        settings.DATABASE_URL = args.database_url

    controls = json.loads(Path(args.controls).read_text(encoding="utf-8"))
    tolerance_pct = float(controls.get("tolerance_pct", 0.01))
    checks = controls.get("checks") or []
    if not isinstance(checks, list) or not checks:
        raise SystemExit("Control file must include a non-empty 'checks' list.")

    connector = build_data_connector(args.db_path or settings.DATABASE_URL, connector_type=args.connector)

    results: list[dict[str, Any]] = []
    failures = 0
    for check in checks:
        name = str(check.get("name") or check.get("id") or "")
        sql = str(check.get("sql") or "").strip()
        expected = check.get("expected")
        entry: dict[str, Any] = {"name": name, "expected": expected, "actual": None, "delta": None, "ok": False, "error": None}
        if not sql or expected is None:
            entry["error"] = "Missing 'sql' or 'expected' in control entry"
            results.append(entry)
            failures += 1
            continue
        try:
            actual = await _scalar(connector, sql)
        except Exception as exc:
            entry["error"] = str(exc)
            results.append(entry)
            failures += 1
            continue

        if actual is None:
            entry["error"] = "Query returned no row"
            results.append(entry)
            failures += 1
            continue

        try:
            expected_value = float(expected)
        except (TypeError, ValueError):
            entry["error"] = f"Non-numeric expected value: {expected!r}"
            results.append(entry)
            failures += 1
            continue

        delta = actual - expected_value
        ratio = abs(delta) / abs(expected_value) if expected_value else (0.0 if delta == 0.0 else float("inf"))
        ok = ratio <= tolerance_pct

        entry["actual"] = round(actual, 6)
        entry["delta"] = round(delta, 6)
        entry["delta_pct"] = round(ratio, 6)
        entry["ok"] = ok
        if not ok:
            failures += 1
        results.append(entry)

    return {
        "generated_at": _utcnow().isoformat() + "Z",
        "connector": args.connector,
        "controls_path": str(Path(args.controls).resolve()),
        "tolerance_pct": tolerance_pct,
        "as_of": controls.get("as_of"),
        "checks": results,
        "passed": sum(1 for r in results if r["ok"]),
        "failed": failures,
        "ok": failures == 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Reconcile imported F&A pilot data against control totals.")
    parser.add_argument("--controls", required=True, help="Path to JSON control totals file (with 'checks' list).")
    parser.add_argument("--connector", choices=["sqlite", "duckdb", "postgres"], default="sqlite")
    parser.add_argument("--db-path", default=str(ROOT_DIR / "ptsc_pilot_fna.db"))
    parser.add_argument("--database-url", default="")
    parser.add_argument("--report-dir", default=str(ROOT_DIR / "docs" / "fna-validation"), help="Where to write timestamped JSON report. Empty disables.")
    args = parser.parse_args()

    report = asyncio.run(_run_checks(args))
    output = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    print(output)

    if args.report_dir:
        report_dir = Path(args.report_dir)
        report_dir.mkdir(parents=True, exist_ok=True)
        ts = _utcnow().strftime("%Y%m%dT%H%M%S")
        (report_dir / f"reconciliation-{ts}-{args.connector}.json").write_text(output, encoding="utf-8")

    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
