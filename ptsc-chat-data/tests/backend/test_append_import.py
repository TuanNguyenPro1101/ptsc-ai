# ruff: noqa: E402
from __future__ import annotations

import sqlite3
import sys
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agents.excel_schema_import import build_preview_payload, commit_with_mapping
from semantic import load_template_schema_ddl


def _append_sales_workbook_bytes() -> bytes:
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
    sheet.append(["SO-001", "SKU-001", "CUS-001", "2026-05-01", "2026-05-08", "2026-05-07", 400, 135000, 0.03, 52380000, 32800000, "oem", "shipped"])
    sheet.append(["SO-002", "SKU-001", "CUS-001", "2026-05-02", "2026-05-09", "2026-05-08", 120, 135000, 0.00, 16200000, 9840000, "oem", "confirmed"])
    sheet.append(["SO-003", "SKU-001", "CUS-999", "2026-05-03", "2026-05-10", "2026-05-09", 50, 135000, 0.00, 6750000, 4100000, "oem", "confirmed"])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _seed_mechanical_workspace_db(db_path: Path) -> None:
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
                None,
                "SO-001",
                product_id,
                customer_id,
                "2026-05-01",
                "2026-05-08",
                "2026-05-07",
                400,
                135000,
                0.03,
                52380000,
                32800000,
                "oem",
                "shipped",
            ),
        )
        conn.commit()
    finally:
        conn.close()


def test_append_preview_and_commit_are_idempotent(monkeypatch, tmp_path) -> None:
    control_db = tmp_path / "control-plane.sqlite"
    workspace_db = tmp_path / "workspace.sqlite"
    workbook_path = tmp_path / "append-sales.xlsx"
    workbook_path.write_bytes(_append_sales_workbook_bytes())
    _seed_mechanical_workspace_db(workspace_db)

    monkeypatch.setattr("config.settings.DB_PATH", str(control_db))
    monkeypatch.setattr("config.settings.DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr("config.settings.DATABASE_URL", "")

    file_entries = [{"file_name": workbook_path.name, "file_size_bytes": workbook_path.stat().st_size, "path": str(workbook_path)}]

    preview = build_preview_payload(
        file_entries=file_entries,
        template="mechanical_manufacturing",
        org_id="append-org",
        plan="growth",
        mode="append",
        sqlite_db_path=str(workspace_db),
    )

    sales_counts = preview["append_preview"]["row_counts"]["fact_sales_order"]
    assert preview["summary"]["can_commit"] is True
    assert sales_counts["insert"] == 1
    assert sales_counts["dup"] == 1
    assert sales_counts["reject"] == 1
    assert "1 insert, 1 dup, 1 reject" in " ".join(preview.get("notes") or [])

    result, applied_plan = commit_with_mapping(
        file_entries=file_entries,
        template="mechanical_manufacturing",
        org_id="append-org",
        plan="growth",
        connector="sqlite",
        mapping_plan_id=str(preview.get("mapping_plan_id") or ""),
        sqlite_db_path=str(workspace_db),
        mode="append",
    )

    assert result.tables["fact_sales_order"] == 1
    assert result.row_counts == preview["append_preview"]["row_counts"]
    assert "fact_sales_order" in applied_plan["imported_tables"]

    conn = sqlite3.connect(workspace_db)
    try:
        total = conn.execute("SELECT COUNT(*) FROM fact_sales_order").fetchone()[0]
        assert total == 2
        assert conn.execute("SELECT COUNT(*) FROM fact_sales_order WHERE order_id = 'SO-001'").fetchone()[0] == 1
        new_row = conn.execute(
            "SELECT batch_id, order_id FROM fact_sales_order WHERE order_id = 'SO-002'"
        ).fetchone()
        assert new_row is not None
        assert new_row[0] == result.batch_id
    finally:
        conn.close()

    replay_preview = build_preview_payload(
        file_entries=file_entries,
        template="mechanical_manufacturing",
        org_id="append-org",
        plan="growth",
        mode="append",
        sqlite_db_path=str(workspace_db),
    )

    assert replay_preview["summary"]["can_commit"] is False
    assert replay_preview["append_preview"]["exact_replay"] is True
    assert any("Exact replay" in note for note in replay_preview.get("notes") or [])
