from __future__ import annotations

import csv
import sqlite3
import sys
from pathlib import Path

from openpyxl import Workbook

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agents.excel_schema_import import (
    _load_sources,
    _workspace_reference_values,
    materialize_canonical_dir,
)
from config import settings
from data_uploader import import_excel, load_template_schema_ddl
from import_preview import preview_import_source


def _seed_mechanical_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.executescript(load_template_schema_ddl("mechanical_manufacturing"))
        conn.execute(
            "INSERT INTO dim_machine (machine_code, machine_name, production_line, capacity_per_hour) "
            "VALUES ('MC-001', 'Haas ST-20 CNC Lathe', 'LINE-A', 42)"
        )
        conn.commit()
    finally:
        conn.close()


def _write_downtime_workbook(path: Path) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Stop report"
    sheet.append(["Ma may", "Ngay su co", "Stop Min", "Ly do", "Ca"])
    sheet.append(["MC-001", "2026-05-03", 55, "Gãy dao cắt", "day"])
    workbook.save(path)


def test_import_preview_uses_existing_workspace_refs_for_fact_only_upload(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "workspace.db"
    _seed_mechanical_db(db_path)
    original_connector = settings.DATA_CONNECTOR
    settings.DATA_CONNECTOR = "sqlite"
    try:
        monkeypatch.setattr(
            "org_store.get_org",
            lambda org_id, **_kw: {"org_id": org_id, "industry": "mechanical_manufacturing", "active_sqlite_db_path": str(db_path)},
        )
        refs = _workspace_reference_values(org_id="org-mech", template="mechanical_manufacturing")
        assert refs["dim_machine"] == {"MC-001"}

        canonical_dir = tmp_path / "canonical"
        canonical_dir.mkdir()
        with (canonical_dir / "fact_downtime.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=["downtime_id", "machine_code", "incident_date", "duration_minutes", "reason_code"],
            )
            writer.writeheader()
            writer.writerow(
                {
                    "downtime_id": "DT-001",
                    "machine_code": "MC-001",
                    "incident_date": "2026-05-03",
                    "duration_minutes": 55,
                    "reason_code": "tooling",
                }
            )

        without_refs = preview_import_source(
            source_path=canonical_dir,
            template="mechanical_manufacturing",
            file_name="fact_downtime.csv",
            file_size_bytes=1,
            plan="growth",
        )
        assert any(issue["code"] == "fk_missing" for issue in without_refs["errors"])

        with_refs = preview_import_source(
            source_path=canonical_dir,
            template="mechanical_manufacturing",
            file_name="fact_downtime.csv",
            file_size_bytes=1,
            plan="growth",
            existing_reference_values=refs,
        )
        assert not any(issue["code"] == "fk_missing" for issue in with_refs["errors"])
        assert with_refs["predicted_dropped_rows"].get("fact_downtime") is None
    finally:
        settings.DATA_CONNECTOR = original_connector


def test_fact_downtime_commit_synthesizes_missing_downtime_id(tmp_path) -> None:
    db_path = tmp_path / "workspace.db"
    _seed_mechanical_db(db_path)
    workbook_path = tmp_path / "messy_downtime.xlsx"
    _write_downtime_workbook(workbook_path)
    entry = {"path": str(workbook_path), "file_name": workbook_path.name, "file_size_bytes": workbook_path.stat().st_size}
    source = _load_sources([entry])[0]
    plan_payload = {
        "prompt_version": "test",
        "files": [
            {
                "file_name": source.file_name,
                "file_sha256": source.sha256,
                "sheets": [
                    {
                        "source_sheet": "Stop report",
                        "target_table": "fact_downtime",
                        "header_row_index": 1,
                        "column_mappings": [
                            {"source_column": "ma may", "target_column": "machine_code"},
                            {"source_column": "ngay su co", "target_column": "incident_date"},
                            {"source_column": "stop min", "target_column": "duration_minutes"},
                            {"source_column": "ly do", "target_column": "reason_desc"},
                            {"source_column": "ca", "target_column": "shift"},
                        ],
                    }
                ],
            }
        ],
    }

    canonical_dir, block_issues, committable, skipped = materialize_canonical_dir(
        plan_payload,
        [source],
        "mechanical_manufacturing",
        tmp_path / "canonical",
        allow_partial=True,
    )
    assert block_issues == []
    assert skipped == []
    assert committable == {"fact_downtime"}

    result = import_excel(
        canonical_dir,
        db_path,
        template="mechanical_manufacturing",
        replace=True,
        backup=False,
        tables_to_replace=committable,
    )
    assert result.tables["fact_downtime"] == 1

    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT downtime_id, duration_minutes, reason_code FROM fact_downtime"
        ).fetchone()
        assert row is not None
        assert row[0].startswith("DT-")
        assert row[1] == 55
        assert row[2] == "tooling"
    finally:
        conn.close()
