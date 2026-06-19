# ruff: noqa: E402
from __future__ import annotations

import sqlite3
import sys
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import Workbook

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agents.excel_schema_import import build_preview_payload, commit_with_mapping
from data_batch_store import get_data_batch, read_batch_snapshots
from data_version import current_org_data_version
from replace_period_import import RollbackBlockedError, rollback_replace_period_batch
from semantic import load_template_schema_ddl


def _sales_replace_workbook_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "fact_sales_order"
    sheet.append(
        [
            "order_id",
            "sku",
            "customer_code",
            "order_date",
            "promised_date",
            "actual_ship_date",
            "qty",
            "unit_price",
            "discount_pct",
            "revenue",
            "cogs",
            "channel",
            "status",
        ]
    )
    sheet.append(["SO-MAY-OLD", "SKU-001", "CUS-001", "2026-05-01", "2026-05-08", "2026-05-07", 120, 135000, 0.02, 15876000, 9840000, "oem", "shipped"])
    sheet.append(["SO-MAY-NEW", "SKU-001", "CUS-001", "2026-05-01", "2026-05-09", "2026-05-08", 60, 135000, 0.00, 8100000, 4920000, "oem", "confirmed"])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _invoice_replace_workbook_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "fact_invoice"
    sheet.append(
        [
            "invoice_id",
            "order_id",
            "customer_code",
            "invoice_date",
            "due_date",
            "gross_amount",
            "vat_amount",
            "net_amount",
            "paid_amount",
            "status",
        ]
    )
    sheet.append(["INV-001", "SO-001", "CUS-001", "2026-05-02", "2026-05-30", 52380000, 5238000, 57618000, 30000000, "partial"])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _seed_workspace_for_sales(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(load_template_schema_ddl("mechanical_manufacturing"))
        conn.execute(
            """
            INSERT INTO dim_product (sku, product_name, category, unit_cost, unit_price, unit_of_measure, standard_cycle_min)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            ("SKU-001", "Truc inox 12mm", "finished_good", 82000, 135000, "piece", 4.5),
        )
        conn.execute(
            """
            INSERT INTO dim_customer (customer_code, customer_name, industry, channel, region, credit_limit)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            ("CUS-001", "Honda Viet Nam", "automotive", "oem", "mien_nam", 5000000000),
        )
        product_id = conn.execute("SELECT product_id FROM dim_product WHERE sku = 'SKU-001'").fetchone()[0]
        customer_id = conn.execute("SELECT customer_id FROM dim_customer WHERE customer_code = 'CUS-001'").fetchone()[0]
        conn.execute(
            """
            INSERT INTO fact_sales_order (
                batch_id, order_id, product_id, customer_id, order_date, promised_date, actual_ship_date,
                qty, unit_price, discount_pct, revenue, cogs, channel, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "seed-batch",
                "SO-MAY-OLD",
                product_id,
                customer_id,
                "2026-05-01",
                "2026-05-08",
                "2026-05-07",
                100,
                135000,
                0.03,
                13095000,
                8200000,
                "oem",
                "shipped",
            ),
        )
        conn.execute(
            """
            INSERT INTO fact_sales_order (
                batch_id, order_id, product_id, customer_id, order_date, promised_date, actual_ship_date,
                qty, unit_price, discount_pct, revenue, cogs, channel, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "seed-batch",
                "SO-JUN-KEEP",
                product_id,
                customer_id,
                "2026-06-01",
                "2026-06-08",
                "2026-06-07",
                80,
                135000,
                0.00,
                10800000,
                6560000,
                "oem",
                "confirmed",
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _seed_workspace_for_invoice_fk(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(load_template_schema_ddl("mechanical_manufacturing"))
        conn.execute(
            """
            INSERT INTO dim_customer (customer_code, customer_name, industry, channel, region, credit_limit)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            ("CUS-001", "Honda Viet Nam", "automotive", "oem", "mien_nam", 5000000000),
        )
        customer_id = conn.execute("SELECT customer_id FROM dim_customer WHERE customer_code = 'CUS-001'").fetchone()[0]
        conn.execute(
            """
            INSERT INTO fact_invoice (
                invoice_id, batch_id, order_id, customer_id, invoice_date, due_date,
                gross_amount, vat_amount, net_amount, paid_amount, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("INV-001", "seed-batch", "SO-001", customer_id, "2026-05-02", "2026-05-30", 52380000, 5238000, 57618000, 30000000, "partial"),
        )
        conn.execute(
            """
            INSERT INTO fact_ar_aging (
                batch_id, customer_id, invoice_id, snapshot_date, days_outstanding, outstanding_amount, bucket
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            ("seed-batch", customer_id, "INV-001", "2026-06-30", 59, 27618000, "31-60"),
        )
        conn.commit()
    finally:
        conn.close()


def test_replace_period_preview_and_commit_only_touch_target_partition(monkeypatch, tmp_path) -> None:
    control_db = tmp_path / "control-plane.sqlite"
    workspace_db = tmp_path / "workspace.sqlite"
    workbook_path = tmp_path / "replace-sales.xlsx"
    workbook_path.write_bytes(_sales_replace_workbook_bytes())
    _seed_workspace_for_sales(workspace_db)

    monkeypatch.setattr("config.settings.DB_PATH", str(control_db))
    monkeypatch.setattr("config.settings.DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr("config.settings.DATABASE_URL", "")

    file_entries = [{"file_name": workbook_path.name, "file_size_bytes": workbook_path.stat().st_size, "path": str(workbook_path)}]
    preview = build_preview_payload(
        file_entries=file_entries,
        template="mechanical_manufacturing",
        org_id="replace-period-org",
        plan="growth",
        mode="replace_period",
        sqlite_db_path=str(workspace_db),
    )

    sales_counts = preview["replace_period_preview"]["row_counts"]["fact_sales_order"]
    delete_counts = preview["replace_period_preview"]["delete_counts"]
    assert preview["summary"]["can_commit"] is True
    assert sales_counts["insert"] == 1
    assert sales_counts["update"] == 1
    assert delete_counts["fact_sales_order"] == 1

    result, applied_plan = commit_with_mapping(
        file_entries=file_entries,
        template="mechanical_manufacturing",
        org_id="replace-period-org",
        plan="growth",
        connector="sqlite",
        mapping_plan_id=str(preview.get("mapping_plan_id") or ""),
        sqlite_db_path=str(workspace_db),
        mode="replace_period",
    )

    assert result.tables["fact_sales_order"] == 2
    assert "fact_sales_order" in applied_plan["imported_tables"]

    conn = sqlite3.connect(workspace_db)
    try:
        may_rows = conn.execute(
            "SELECT order_id, qty, batch_id FROM fact_sales_order WHERE order_date = '2026-05-01' ORDER BY order_id"
        ).fetchall()
        june_rows = conn.execute(
            "SELECT order_id, qty, batch_id FROM fact_sales_order WHERE order_date = '2026-06-01'"
        ).fetchall()
        assert [(row[0], row[1]) for row in may_rows] == [("SO-MAY-NEW", 60.0), ("SO-MAY-OLD", 120.0)]
        assert all(row[2] == result.batch_id for row in may_rows)
        assert [(row[0], row[1], row[2]) for row in june_rows] == [("SO-JUN-KEEP", 80.0, "seed-batch")]
    finally:
        conn.close()

    snapshots = read_batch_snapshots(result.batch_id)
    assert len(snapshots) == 1
    assert snapshots[0]["table_name"] == "fact_sales_order"
    assert [row["order_id"] for row in snapshots[0]["payload"]] == ["SO-MAY-OLD"]


def test_replace_period_commit_rolls_back_whole_workspace_on_insert_failure(monkeypatch, tmp_path) -> None:
    control_db = tmp_path / "control-plane.sqlite"
    workspace_db = tmp_path / "workspace.sqlite"
    workbook_path = tmp_path / "replace-sales-fail.xlsx"
    workbook_path.write_bytes(_sales_replace_workbook_bytes())
    _seed_workspace_for_sales(workspace_db)

    monkeypatch.setattr("config.settings.DB_PATH", str(control_db))
    monkeypatch.setattr("config.settings.DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr("config.settings.DATABASE_URL", "")

    file_entries = [{"file_name": workbook_path.name, "file_size_bytes": workbook_path.stat().st_size, "path": str(workbook_path)}]
    preview = build_preview_payload(
        file_entries=file_entries,
        template="mechanical_manufacturing",
        org_id="replace-period-fail-org",
        plan="growth",
        mode="replace_period",
        sqlite_db_path=str(workspace_db),
    )

    original_insert = commit_with_mapping.__globals__["commit_replace_period_import"].__globals__["_insert_rows_for_table"]

    def _boom_once(conn, table_name, rows, *, is_postgres):
        if table_name == "fact_sales_order":
            raise RuntimeError("boom during replace-period insert")
        return original_insert(conn, table_name, rows, is_postgres=is_postgres)

    monkeypatch.setitem(
        commit_with_mapping.__globals__["commit_replace_period_import"].__globals__,
        "_insert_rows_for_table",
        _boom_once,
    )

    with pytest.raises(RuntimeError, match="boom during replace-period insert"):
        commit_with_mapping(
            file_entries=file_entries,
            template="mechanical_manufacturing",
            org_id="replace-period-fail-org",
            plan="growth",
            connector="sqlite",
            mapping_plan_id=str(preview.get("mapping_plan_id") or ""),
            sqlite_db_path=str(workspace_db),
            mode="replace_period",
        )

    conn = sqlite3.connect(workspace_db)
    try:
        rows = conn.execute(
            "SELECT order_id, order_date, qty, batch_id FROM fact_sales_order ORDER BY order_date, order_id"
        ).fetchall()
        assert rows == [
            ("SO-MAY-OLD", "2026-05-01", 100.0, "seed-batch"),
            ("SO-JUN-KEEP", "2026-06-01", 80.0, "seed-batch"),
        ]
    finally:
        conn.close()

    control_conn = sqlite3.connect(control_db)
    try:
        status = control_conn.execute(
            "SELECT status FROM data_batches ORDER BY created_at DESC, batch_id DESC LIMIT 1"
        ).fetchone()[0]
        assert status == "rolled_back"
    finally:
        control_conn.close()


def test_replace_period_preview_blocks_invoice_delete_when_ar_aging_exists_outside_scope(monkeypatch, tmp_path) -> None:
    control_db = tmp_path / "control-plane.sqlite"
    workspace_db = tmp_path / "workspace.sqlite"
    workbook_path = tmp_path / "replace-invoice.xlsx"
    workbook_path.write_bytes(_invoice_replace_workbook_bytes())
    _seed_workspace_for_invoice_fk(workspace_db)

    monkeypatch.setattr("config.settings.DB_PATH", str(control_db))
    monkeypatch.setattr("config.settings.DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr("config.settings.DATABASE_URL", "")

    file_entries = [{"file_name": workbook_path.name, "file_size_bytes": workbook_path.stat().st_size, "path": str(workbook_path)}]
    preview = build_preview_payload(
        file_entries=file_entries,
        template="mechanical_manufacturing",
        org_id="replace-period-fk-org",
        plan="growth",
        mode="replace_period",
        sqlite_db_path=str(workspace_db),
    )

    assert preview["summary"]["can_commit"] is False
    assert preview["replace_period_preview"]["delete_counts"]["fact_invoice"] == 1
    assert any(str(item.get("code") or "") == "replace_period_fk_conflict" for item in preview["errors"])


def test_replace_period_rollback_restores_snapshot_and_records_forward_version(monkeypatch, tmp_path) -> None:
    control_db = tmp_path / "control-plane.sqlite"
    workspace_db = tmp_path / "workspace.sqlite"
    workbook_path = tmp_path / "replace-sales-rollback.xlsx"
    workbook_path.write_bytes(_sales_replace_workbook_bytes())
    _seed_workspace_for_sales(workspace_db)

    monkeypatch.setattr("config.settings.DB_PATH", str(control_db))
    monkeypatch.setattr("config.settings.DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr("config.settings.DATABASE_URL", "")

    org_id = "replace-period-rollback-org"
    file_entries = [{"file_name": workbook_path.name, "file_size_bytes": workbook_path.stat().st_size, "path": str(workbook_path)}]
    preview = build_preview_payload(
        file_entries=file_entries,
        template="mechanical_manufacturing",
        org_id=org_id,
        plan="growth",
        mode="replace_period",
        sqlite_db_path=str(workspace_db),
    )
    commit_result, _applied_plan = commit_with_mapping(
        file_entries=file_entries,
        template="mechanical_manufacturing",
        org_id=org_id,
        plan="growth",
        connector="sqlite",
        mapping_plan_id=str(preview.get("mapping_plan_id") or ""),
        sqlite_db_path=str(workspace_db),
        mode="replace_period",
    )
    version_after_commit = current_org_data_version(org_id)

    rollback_result = rollback_replace_period_batch(
        org_id=org_id,
        template="mechanical_manufacturing",
        sqlite_db_path=str(workspace_db),
        batch_id=commit_result.batch_id,
    )

    assert rollback_result.rolled_back_batch_id == commit_result.batch_id
    assert current_org_data_version(org_id) > version_after_commit

    conn = sqlite3.connect(workspace_db)
    try:
        rows = conn.execute(
            "SELECT order_id, order_date, qty, batch_id FROM fact_sales_order ORDER BY order_date, order_id"
        ).fetchall()
        assert rows == [
            ("SO-MAY-OLD", "2026-05-01", 100.0, "seed-batch"),
            ("SO-JUN-KEEP", "2026-06-01", 80.0, "seed-batch"),
        ]
    finally:
        conn.close()

    original_batch = get_data_batch(commit_result.batch_id, org_id=org_id)
    rollback_batch = get_data_batch(rollback_result.batch_id, org_id=org_id)
    assert original_batch is not None
    assert original_batch["status"] == "rolled_back"
    assert rollback_batch is not None
    assert rollback_batch["mode"] == "rollback"
    assert rollback_batch["status"] == "committed"
    assert rollback_batch["parent_batch_id"] == commit_result.batch_id


def test_replace_period_rollback_only_allows_latest_committed_batch(monkeypatch, tmp_path) -> None:
    control_db = tmp_path / "control-plane.sqlite"
    workspace_db = tmp_path / "workspace.sqlite"
    workbook_path = tmp_path / "replace-sales-latest-only.xlsx"
    workbook_path.write_bytes(_sales_replace_workbook_bytes())
    _seed_workspace_for_sales(workspace_db)

    monkeypatch.setattr("config.settings.DB_PATH", str(control_db))
    monkeypatch.setattr("config.settings.DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr("config.settings.DATABASE_URL", "")

    org_id = "replace-period-latest-only-org"
    file_entries = [{"file_name": workbook_path.name, "file_size_bytes": workbook_path.stat().st_size, "path": str(workbook_path)}]

    first_preview = build_preview_payload(
        file_entries=file_entries,
        template="mechanical_manufacturing",
        org_id=org_id,
        plan="growth",
        mode="replace_period",
        sqlite_db_path=str(workspace_db),
    )
    first_result, _ = commit_with_mapping(
        file_entries=file_entries,
        template="mechanical_manufacturing",
        org_id=org_id,
        plan="growth",
        connector="sqlite",
        mapping_plan_id=str(first_preview.get("mapping_plan_id") or ""),
        sqlite_db_path=str(workspace_db),
        mode="replace_period",
    )

    # Re-seed a current-row change in the same partition, then commit a second batch so
    # the first one is no longer the latest committed rollback target.
    conn = sqlite3.connect(workspace_db)
    try:
        conn.execute(
            """
            UPDATE fact_sales_order
            SET qty = ?, batch_id = ?
            WHERE order_id = 'SO-MAY-OLD' AND order_date = '2026-05-01'
            """,
            (90, "manual-adjust"),
        )
        conn.commit()
    finally:
        conn.close()

    second_preview = build_preview_payload(
        file_entries=file_entries,
        template="mechanical_manufacturing",
        org_id=org_id,
        plan="growth",
        mode="replace_period",
        sqlite_db_path=str(workspace_db),
    )
    second_result, _ = commit_with_mapping(
        file_entries=file_entries,
        template="mechanical_manufacturing",
        org_id=org_id,
        plan="growth",
        connector="sqlite",
        mapping_plan_id=str(second_preview.get("mapping_plan_id") or ""),
        sqlite_db_path=str(workspace_db),
        mode="replace_period",
    )

    assert second_result.batch_id != first_result.batch_id
    with pytest.raises(RollbackBlockedError) as excinfo:
        rollback_replace_period_batch(
            org_id=org_id,
            template="mechanical_manufacturing",
            sqlite_db_path=str(workspace_db),
            batch_id=first_result.batch_id,
        )

    assert excinfo.value.status_code == 409
    assert excinfo.value.detail["code"] == "rollback_only_latest_batch"
