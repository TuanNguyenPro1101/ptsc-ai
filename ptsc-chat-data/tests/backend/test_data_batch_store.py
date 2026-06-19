# ruff: noqa: E402
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from data_batch_store import (
    create_data_batch,
    get_latest_committed_batch,
    read_batch_snapshots,
    update_batch_status,
    write_batch_snapshot,
)


def test_snapshot_write_read_and_latest_committed_batch(monkeypatch, tmp_path) -> None:
    db_path = tmp_path / "data_batch_store.sqlite"
    monkeypatch.setattr("config.settings.DB_PATH", str(db_path))
    monkeypatch.setattr("config.settings.DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr("config.settings.DATABASE_URL", "")

    first = create_data_batch(
        org_id="org-a",
        template="mechanical_manufacturing",
        mode="replace_period",
        target_tables=["fact_sales_order"],
        period_scope={"start": "2026-05-01", "end": "2026-05-31"},
    )
    write_batch_snapshot(
        first["batch_id"],
        "org-a",
        "fact_sales_order",
        "2026-05-01..2026-05-31",
        [{"order_id": "SO-001", "revenue": 1000}],
    )
    update_batch_status(
        first["batch_id"],
        status="committed",
        org_id="org-a",
        row_counts={"fact_sales_order": {"delete": 1, "insert": 2}},
        committed_at="2026-06-19T12:00:00+00:00",
    )

    second = create_data_batch(
        org_id="org-a",
        template="mechanical_manufacturing",
        mode="append",
        target_tables=["fact_invoice"],
    )
    update_batch_status(
        second["batch_id"],
        status="committed",
        org_id="org-a",
        row_counts={"fact_invoice": {"insert": 1}},
        committed_at="2026-06-19T12:05:00+00:00",
    )

    snapshots = read_batch_snapshots(first["batch_id"])
    latest = get_latest_committed_batch("org-a")

    assert len(snapshots) == 1
    assert snapshots[0]["table_name"] == "fact_sales_order"
    assert snapshots[0]["scope_key"] == "2026-05-01..2026-05-31"
    assert snapshots[0]["payload"] == [{"order_id": "SO-001", "revenue": 1000}]
    assert latest is not None
    assert latest["batch_id"] == second["batch_id"]
    assert latest["row_counts"] == {"fact_invoice": {"insert": 1}}
