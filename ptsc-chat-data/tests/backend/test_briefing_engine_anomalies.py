from __future__ import annotations

import asyncio
import sqlite3
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import briefing_engine


def _seed_sales_revenue_window(db_path: str, *, current_revenues: list[float | None], prior_revenues: list[float | None]) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE fact_sales_order (
                order_id TEXT PRIMARY KEY,
                order_date TEXT NOT NULL,
                revenue REAL,
                status TEXT NOT NULL
            );
            """
        )
        for idx, revenue in enumerate(prior_revenues, start=1):
            conn.execute(
                """
                INSERT INTO fact_sales_order (order_id, order_date, revenue, status)
                VALUES (?, '2026-04-30', ?, 'shipped')
                """,
                (f"SO-PRIOR-{idx}", revenue),
            )
        for idx, revenue in enumerate(current_revenues, start=1):
            conn.execute(
                """
                INSERT INTO fact_sales_order (order_id, order_date, revenue, status)
                VALUES (?, '2026-05-07', ?, 'shipped')
                """,
                (f"SO-CURRENT-{idx}", revenue),
            )
        conn.commit()
    finally:
        conn.close()


def test_build_metric_snapshot_marks_all_null_current_window_as_missing_rows(tmp_path: Path) -> None:
    db_path = str(tmp_path / "briefing-null-window.db")
    _seed_sales_revenue_window(db_path, current_revenues=[None, None], prior_revenues=[1200.0])

    with patch.object(briefing_engine, "resolve_workspace_db_path", return_value=db_path):
        snapshot = asyncio.run(
            briefing_engine.build_metric_snapshot(
                metric_name="sales_revenue",
                org={"org_id": "org-briefing", "industry": "mechanical_manufacturing"},
                access_context={"org_id": "org-briefing", "role": "admin"},
            )
        )

    anomalies = briefing_engine.detect_anomalies(
        snapshots=[asdict(snapshot)],
        stale_threshold_days=2,
    )

    assert snapshot.value == 0
    assert snapshot.row_count == 1
    assert snapshot.contributing_count == 0
    assert any(item["type"] == "missing_rows" for item in anomalies)
    assert all(item["type"] not in {"delta_threshold", "below_target", "above_target"} for item in anomalies)


def test_detect_anomalies_keeps_real_zero_with_contributing_rows_as_signal() -> None:
    anomalies = briefing_engine.detect_anomalies(
        snapshots=[
            {
                "name": "oee",
                "label": "OEE",
                "value": 0.0,
                "prior_value": 0.82,
                "delta_pct": -1.0,
                "data_as_of": datetime.now(UTC).date().isoformat(),
                "source_tables": ["fact_production_run", "dim_machine"],
                "target": 0.85,
                "target_mode": "min",
                "higher_is_better": True,
                "row_count": 1,
                "contributing_count": 3,
            }
        ],
        stale_threshold_days=2,
    )

    anomaly_types = {item["type"] for item in anomalies}
    assert "missing_rows" not in anomaly_types
    assert "delta_threshold" in anomaly_types
    assert "below_target" in anomaly_types


def test_every_briefing_metric_has_a_contributing_count_query() -> None:
    # A metric in METRIC_SPECS without a contributing-count query resolves to
    # contributing_count=0 -> detect_anomalies would falsely flag it missing_rows even
    # with a real value. Keep the two in sync so a newly added metric fails CI here.
    from briefing_defaults import METRIC_SPECS

    missing = sorted(set(METRIC_SPECS.keys()) - set(briefing_engine._CONTRIBUTING_COUNT_SQL.keys()))
    assert not missing, f"briefing metrics missing a contributing-count query: {missing}"


def test_contributing_count_query_failure_degrades_to_row_presence(tmp_path: Path) -> None:
    # A drifted/invalid contributing-count query must not break the briefing nor falsely
    # flag a metric-with-a-value as missing. It degrades to the value-query row presence.
    db_path = str(tmp_path / "briefing-bad-count.db")
    _seed_sales_revenue_window(db_path, current_revenues=[1500.0], prior_revenues=[1200.0])

    with patch.object(briefing_engine, "resolve_workspace_db_path", return_value=db_path), patch.object(
        briefing_engine,
        "_render_contributing_count_sql",
        return_value="SELECT no_such_column AS contributing_count FROM fact_sales_order",
    ):
        snapshot = asyncio.run(
            briefing_engine.build_metric_snapshot(
                metric_name="sales_revenue",
                org={"org_id": "org-briefing", "industry": "mechanical_manufacturing"},
                access_context={"org_id": "org-briefing", "role": "admin"},
            )
        )

    anomalies = briefing_engine.detect_anomalies(snapshots=[asdict(snapshot)], stale_threshold_days=2)

    assert snapshot.value == 1500
    assert snapshot.contributing_count == snapshot.row_count >= 1
    assert all(item["type"] != "missing_rows" for item in anomalies)
