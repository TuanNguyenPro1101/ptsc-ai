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
