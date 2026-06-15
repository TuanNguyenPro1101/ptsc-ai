"""T0-3: when an import drops fact rows because a foreign key has no matching
dimension row, the drop record names the offending value(s) so the onboarding
wizard can tell the admin *which* codes were unresolved — not just a count.

Before: dropped_items carried only {sheet, fk_column, target_table, count}, so a
bad mechanical import surfaced as "đã bỏ N dòng" with no way to know which
machine_code / sku / customer_code values to fix.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from data_uploader import (  # noqa: E402
    _aggregate_dropped_items,
    _import_mechanical_mfg_tables,
    load_template_schema_ddl,
)


def test_mechanical_import_names_unresolved_machine_code():
    """A fact_production_run row whose machine_code has no dim_machine match is
    dropped, and the drop record now carries that machine_code value."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(load_template_schema_ddl("mechanical_manufacturing"))
    conn.execute(
        "INSERT INTO dim_machine (machine_code, machine_name, production_line, capacity_per_hour) "
        "VALUES ('MC-001', 'AIDA', 'L1', 100)"
    )
    conn.commit()

    tables = {
        "fact_production_run": [
            {"run_id": "R1", "machine_code": "GHOST-99", "run_date": "2026-01-05",
             "planned_qty": 100, "actual_qty": 90, "defect_qty": 3},
        ]
    }
    _loaded, dropped = _import_mechanical_mfg_tables(conn, tables)

    assert any(d.get("value") == "GHOST-99" for d in dropped), dropped
    agg = _aggregate_dropped_items(dropped)
    pr = next(d for d in agg if d["sheet"] == "fact_production_run")
    assert "GHOST-99" in pr["sample_values"]


def test_aggregate_dropped_items_dedups_caps_and_tolerates_missing_value():
    """The aggregator collapses per-row drops into distinct sample_values
    (deduped, capped at 8); legacy items without a value yield an empty list,
    never a crash."""
    raw = [
        {"sheet": "fact_production_run", "fk_column": "machine_code",
         "target_table": "dim_machine", "value": f"M{i}", "count": 1}
        for i in range(10)
    ]
    raw.append({"sheet": "fact_production_run", "fk_column": "machine_code",
                "target_table": "dim_machine", "value": "M0", "count": 1})  # duplicate
    raw.append({"sheet": "fact_invoice", "fk_column": "customer_code",
                "target_table": "dim_customer", "count": 1})  # legacy: no value key

    out = _aggregate_dropped_items(raw)
    pr = next(d for d in out if d["sheet"] == "fact_production_run")
    assert pr["count"] == 11
    assert len(pr["sample_values"]) == 8  # capped
    assert len(set(pr["sample_values"])) == len(pr["sample_values"])  # deduped
    inv = next(d for d in out if d["sheet"] == "fact_invoice")
    assert inv["sample_values"] == []  # missing value tolerated
