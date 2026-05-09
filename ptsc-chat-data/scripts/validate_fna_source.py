"""F&A source validator (P1/C1).

Usage:
    python scripts/validate_fna_source.py --connector sqlite --db-path ptsc_pilot_fna.db
    python scripts/validate_fna_source.py --connector postgres --database-url postgresql://... --checks

Beyond the original schema check, `--checks` (default on) runs:

- Row-count delta vs the previous import (warn if >20% delta in any table)
- FK integrity for the canonical F&A relationships (e.g. contract.project_id ∈ projects)
- Value-range guards (no negative revenue/cost, progress in [0, 100])
- Null-rate per column, comparing against `FNA_NULL_RATE_RULES`

Output is a JSON report. With `--report-dir`, a timestamped file is also
written to `docs/fna-validation/<ts>.json` and the prior row counts are
persisted to `.last_counts.json` so subsequent runs can compute deltas.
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
from fna_data_contract import (
    FNA_EXCEL_IMPORT_CONTRACT,
    FNA_FK_RULES,
    FNA_MINIMUM_MART_CONTRACT,
    FNA_NULL_RATE_RULES,
    FNA_VALUE_RANGE_RULES,
    validate_fna_schema,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def _row_count(connector: Any, table: str) -> int | None:
    try:
        rows, _columns = await connector.execute(f"SELECT COUNT(*) AS n FROM {table}")
    except Exception:
        return None
    if not rows:
        return 0
    first = rows[0]
    if isinstance(first, dict):
        return int(next(iter(first.values())) or 0)
    return int(first[0] or 0)


async def _fk_violation_count(connector: Any, rule) -> int | None:
    sql = (
        f"SELECT COUNT(*) AS n FROM {rule.child_table} c "
        f"WHERE c.{rule.child_column} IS NOT NULL AND c.{rule.child_column} NOT IN "
        f"(SELECT p.{rule.parent_column} FROM {rule.parent_table} p)"
    )
    try:
        rows, _ = await connector.execute(sql)
    except Exception:
        return None
    if not rows:
        return 0
    first = rows[0]
    if isinstance(first, dict):
        return int(next(iter(first.values())) or 0)
    return int(first[0] or 0)


async def _value_range_violation_count(connector: Any, rule) -> int | None:
    conditions: list[str] = []
    if rule.min_value is not None:
        conditions.append(f"{rule.column} < {rule.min_value}")
    if rule.max_value is not None:
        conditions.append(f"{rule.column} > {rule.max_value}")
    if not conditions:
        return 0
    where = " OR ".join(conditions)
    sql = f"SELECT COUNT(*) AS n FROM {rule.table} WHERE {rule.column} IS NOT NULL AND ({where})"
    try:
        rows, _ = await connector.execute(sql)
    except Exception:
        return None
    if not rows:
        return 0
    first = rows[0]
    if isinstance(first, dict):
        return int(next(iter(first.values())) or 0)
    return int(first[0] or 0)


async def _null_rate(connector: Any, table: str, column: str) -> float | None:
    sql = (
        f"SELECT COUNT(*) AS total, "
        f"SUM(CASE WHEN {column} IS NULL THEN 1 ELSE 0 END) AS nulls "
        f"FROM {table}"
    )
    try:
        rows, _ = await connector.execute(sql)
    except Exception:
        return None
    if not rows:
        return 0.0
    first = rows[0]
    if isinstance(first, dict):
        total = int(first.get("total") or 0)
        nulls = int(first.get("nulls") or 0)
    else:
        total = int(first[0] or 0)
        nulls = int(first[1] or 0)
    if total <= 0:
        return 0.0
    return nulls / total


async def _data_quality_report(connector: Any) -> dict[str, Any]:
    report: dict[str, Any] = {
        "row_counts": {},
        "fk_violations": [],
        "value_range_violations": [],
        "null_rate_violations": [],
        "warnings": [],
        "errors": [],
    }

    table_set: set[str] = set()
    for rule in FNA_FK_RULES:
        table_set.update({rule.child_table, rule.parent_table})
    for rule in FNA_VALUE_RANGE_RULES:
        table_set.add(rule.table)
    for rule in FNA_NULL_RATE_RULES:
        table_set.add(rule.table)

    for table in sorted(table_set):
        count = await _row_count(connector, table)
        report["row_counts"][table] = count

    for rule in FNA_FK_RULES:
        violations = await _fk_violation_count(connector, rule)
        if violations is None:
            report["warnings"].append(
                f"FK check skipped (table missing or query failed): "
                f"{rule.child_table}.{rule.child_column} -> {rule.parent_table}.{rule.parent_column}"
            )
            continue
        if violations > 0:
            entry = {
                "child": f"{rule.child_table}.{rule.child_column}",
                "parent": f"{rule.parent_table}.{rule.parent_column}",
                "orphan_rows": violations,
            }
            report["fk_violations"].append(entry)
            report["errors"].append(
                f"FK violation: {entry['orphan_rows']} rows of {entry['child']} have no match in {entry['parent']}"
            )

    for rule in FNA_VALUE_RANGE_RULES:
        violations = await _value_range_violation_count(connector, rule)
        if violations is None:
            continue
        if violations > 0:
            entry = {
                "table": rule.table,
                "column": rule.column,
                "min_value": rule.min_value,
                "max_value": rule.max_value,
                "out_of_range_rows": violations,
                "severity": rule.severity,
            }
            report["value_range_violations"].append(entry)
            msg = (
                f"Value-range {rule.severity} on {rule.table}.{rule.column}: "
                f"{violations} rows outside [{rule.min_value}, {rule.max_value}]"
            )
            (report["errors"] if rule.severity == "error" else report["warnings"]).append(msg)

    for rule in FNA_NULL_RATE_RULES:
        rate = await _null_rate(connector, rule.table, rule.column)
        if rate is None:
            continue
        if rate > rule.max_null_rate:
            entry = {
                "table": rule.table,
                "column": rule.column,
                "null_rate": round(rate, 4),
                "max_null_rate": rule.max_null_rate,
            }
            report["null_rate_violations"].append(entry)
            report["errors"].append(
                f"Null rate {entry['null_rate']:.2%} on {rule.table}.{rule.column} exceeds threshold {rule.max_null_rate:.2%}"
            )

    return report


def _row_count_deltas(prev: dict[str, int | None], current: dict[str, int | None], threshold: float = 0.20) -> tuple[list[dict[str, Any]], list[str]]:
    deltas: list[dict[str, Any]] = []
    warnings: list[str] = []
    for table, current_count in current.items():
        prev_count = (prev or {}).get(table)
        if prev_count is None or current_count is None:
            continue
        if prev_count <= 0:
            continue
        delta = (current_count - prev_count) / prev_count
        if abs(delta) >= threshold:
            entry = {
                "table": table,
                "previous": prev_count,
                "current": current_count,
                "delta": round(delta, 4),
            }
            deltas.append(entry)
            warnings.append(
                f"Row-count delta on {table}: {prev_count} -> {current_count} ({delta:+.1%})"
            )
    return deltas, warnings


async def _validate(args: argparse.Namespace) -> dict:
    settings.DATA_CONNECTOR = args.connector
    if args.database_url:
        settings.DATABASE_URL = args.database_url

    connector = build_data_connector(args.db_path or settings.DATABASE_URL, connector_type=args.connector)
    schema = await connector.get_schema()
    contract = FNA_MINIMUM_MART_CONTRACT if args.contract == "mart" else FNA_EXCEL_IMPORT_CONTRACT
    schema_errors = validate_fna_schema(schema, contract=contract)

    result: dict[str, Any] = {
        "ok": not schema_errors,
        "connector": args.connector,
        "contract": args.contract,
        "tables_checked": [table.name for table in contract],
        "errors": list(schema_errors),
        "warnings": [],
        "generated_at": _utcnow().isoformat() + "Z",
    }

    if args.checks and not schema_errors:
        quality = await _data_quality_report(connector)
        result["row_counts"] = quality["row_counts"]
        result["fk_violations"] = quality["fk_violations"]
        result["value_range_violations"] = quality["value_range_violations"]
        result["null_rate_violations"] = quality["null_rate_violations"]
        result["warnings"].extend(quality["warnings"])
        result["errors"].extend(quality["errors"])

        last_counts_path = Path(args.report_dir) / ".last_counts.json" if args.report_dir else None
        prev_counts: dict[str, int] = {}
        if last_counts_path and last_counts_path.exists():
            try:
                prev_counts = json.loads(last_counts_path.read_text(encoding="utf-8"))
            except Exception:
                prev_counts = {}

        deltas, delta_warnings = _row_count_deltas(prev_counts, quality["row_counts"])
        result["row_count_deltas"] = deltas
        result["warnings"].extend(delta_warnings)

        if last_counts_path:
            last_counts_path.parent.mkdir(parents=True, exist_ok=True)
            last_counts_path.write_text(
                json.dumps(quality["row_counts"], ensure_ascii=False, indent=2, sort_keys=True),
                encoding="utf-8",
            )

        if result["errors"]:
            result["ok"] = False

    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate an F&A pilot source against the logical schema contract and run data-quality checks.")
    parser.add_argument("--connector", choices=["sqlite", "duckdb", "postgres"], default="sqlite")
    parser.add_argument("--db-path", default=str(ROOT_DIR / "ptsc_pilot_fna.db"), help="SQLite/DuckDB path, or unused when --connector=postgres and --database-url is set.")
    parser.add_argument("--database-url", default="", help="Postgres mart URL for --connector=postgres.")
    parser.add_argument("--contract", choices=["excel", "mart"], default="excel")
    parser.add_argument("--checks", action=argparse.BooleanOptionalAction, default=True, help="Run row-count/FK/value-range/null-rate checks (default: on). Use --no-checks to skip.")
    parser.add_argument("--report-dir", default=str(ROOT_DIR / "docs" / "fna-validation"), help="Directory to write timestamped JSON report (and persist prior row counts). Empty string disables.")
    args = parser.parse_args()

    result = asyncio.run(_validate(args))
    output = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)
    print(output)

    if args.report_dir:
        report_dir = Path(args.report_dir)
        report_dir.mkdir(parents=True, exist_ok=True)
        ts = _utcnow().strftime("%Y%m%dT%H%M%S")
        (report_dir / f"{ts}-{args.connector}.json").write_text(output, encoding="utf-8")

    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
