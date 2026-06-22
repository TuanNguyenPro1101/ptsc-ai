import sqlite3
import sys
import os
import asyncio
import json
import types
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from agents.excel_schema_import import build_preview_payload, commit_with_mapping
from artifact_store import get_artifact
from config import settings as config_settings
from data_connector import build_data_connector
from import_mapping_store import get_mapping_plan
from org_store import create_org_with_admin, get_org
from planner_sql_nonheavy import _mechanical_defect_pareto, _mechanical_mtbf_mttr, _mechanical_otd
from postgres_pool import close_all_pools
from request_context import RequestContext, request_context_scope
from schemas import QueryPlan
from tenant_provisioner import drop_tenant
from workspace_dataset import resolve_workspace_db_path


def _commerce_sheet_rows() -> dict[str, list[list[object]]]:
    return {
        "dim_product": [
            ["sku", "product_name", "category", "brand", "unit_cost", "unit_price", "unit_of_measure"],
            ["SKU-001", "Safety Helmet", "PPE", "ORCA", 10, 15, "piece"],
        ],
        "dim_customer": [
            ["customer_code", "customer_name", "segment", "channel", "region"],
            ["CUS-001", "Alpha Retail", "B2B", "offline", "HCMC"],
        ],
        "dim_warehouse": [
            ["warehouse_code", "warehouse_name", "location", "region", "capacity_sqm"],
            ["WH-01", "Main Warehouse", "Thu Duc", "South", 1000],
        ],
        "fact_sales": [
            ["order_id", "sku", "customer_code", "order_date", "qty", "unit_price", "discount_pct", "channel"],
            ["ORD-001", "SKU-001", "CUS-001", "2026-05-01", 5, 15, 0, "offline"],
        ],
        "fact_inventory": [
            ["sku", "warehouse_code", "snapshot_date", "qty_on_hand", "qty_reserved", "reorder_point"],
            ["SKU-001", "WH-01", "2026-05-01", 100, 5, 20],
        ],
        "fact_shipment": [
            ["shipment_id", "order_id", "ship_date", "promised_date", "actual_date", "status", "delivery_cost", "route_code", "driver_code"],
            ["SHP-001", "ORD-001", "2026-05-01", "2026-05-02", "2026-05-02", "delivered", 2.5, "R-01", "DRV-01"],
        ],
    }


def _commerce_workbook_bytes(sheet_names: list[str] | None = None) -> bytes:
    workbook = Workbook()
    default = workbook.active
    workbook.remove(default)

    sheets = _commerce_sheet_rows()
    ordered_sheet_names = sheet_names or list(sheets.keys())

    for sheet_name in ordered_sheet_names:
        rows = sheets[sheet_name]
        sheet = workbook.create_sheet(title=sheet_name)
        for row in rows:
            sheet.append(row)

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _heavy_industry_workbook_bytes(*, project_id: str, contract_id: str) -> bytes:
    workbook = Workbook()
    default = workbook.active
    workbook.remove(default)

    sheets = {
        "dim_business_unit": [
            ["business_unit_id", "unit_code", "unit_name", "operation_zone", "manager_name", "established_date"],
            ["BU-001", "BU1", "Unit One", "South", "Manager One", "2026-01-01"],
        ],
        "dim_customer": [
            ["customer_id", "customer_name", "customer_type", "industry_segment", "country", "risk_tier"],
            ["CUS-001", "Customer One", "Enterprise", "Energy", "VN", "Medium"],
        ],
        "dim_project": [
            ["project_id", "project_name", "business_unit_id", "project_type", "start_date", "end_date", "planned_progress"],
            [project_id, f"Project {project_id}", "BU-001", "EPC", "2026-01-01", "2026-12-31", 0.5],
        ],
        "dim_contract": [
            ["contract_id", "contract_name", "project_id", "customer_id", "contract_type", "contract_value", "signed_date", "status", "contract_currency"],
            [contract_id, f"Contract {contract_id}", project_id, "CUS-001", "EPC", 1000000, "2026-01-10", "active", "VND"],
        ],
        "fact_project_finance": [
            ["project_id", "date", "revenue", "cost", "actual_progress"],
            [project_id, "2026-05-01", 1000, 600, 0.4],
        ],
        "fact_contract_billing": [
            ["contract_id", "billing_date", "billed_value", "invoice_number", "billing_currency", "exchange_rate_on_date"],
            [contract_id, "2026-05-15", 500, f"INV-{contract_id}", "VND", 1],
        ],
    }

    for sheet_name, rows in sheets.items():
        sheet = workbook.create_sheet(title=sheet_name)
        for row in rows:
            sheet.append(row)

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _mechanical_workbook_bytes() -> bytes:
    workbook = Workbook()
    default = workbook.active
    workbook.remove(default)

    sheets = {
        "dim_machine": [
            ["machine_code", "machine_name", "machine_type", "production_line", "capacity_per_hour", "maintenance_cycle_days", "commissioned_date"],
            ["MC-001", "Mazak QT-200", "cnc_lathe", "LINE-A", 120, 30, "2026-01-01"],
        ],
        "dim_product": [
            ["sku", "product_name", "category", "unit_cost", "unit_price", "unit_of_measure", "standard_cycle_min"],
            ["SKU-001", "Truc inox 12mm", "finished_good", 82000, 135000, "piece", 4.5],
            ["SKU-002", "Phoi inox", "raw_material", 28000, 0, "piece", 0],
        ],
        "dim_bom": [
            ["sku", "component_sku", "qty_per_unit", "unit_cost"],
            ["SKU-001", "SKU-002", 1.2, 28000],
        ],
        "dim_customer": [
            ["customer_code", "customer_name", "industry", "channel", "region", "credit_limit"],
            ["CUS-001", "Honda Viet Nam", "automotive", "oem", "mien_nam", 5000000000],
        ],
        "fact_production_run": [
            ["run_id", "machine_code", "sku", "run_date", "shift", "planned_qty", "actual_qty", "defect_qty", "defect_reason", "downtime_minutes", "setup_minutes", "run_time_minutes"],
            ["RUN-001", "MC-001", "SKU-001", "2026-05-01", "day", 1200, 1140, 18, "tooling", 35, 20, 480],
        ],
        "fact_downtime": [
            ["downtime_id", "machine_code", "incident_date", "duration_minutes", "reason_code", "reason_desc", "shift"],
            ["DT-001", "MC-001", "2026-05-01", 42, "mechanical", "Gay dao cat", "day"],
        ],
        "fact_inventory_on_hand": [
            ["sku", "snapshot_date", "qty_on_hand", "qty_wip", "qty_reserved", "unit_cost"],
            ["SKU-001", "2026-05-01", 680, 95, 210, 82000],
        ],
        "fact_sales_order": [
            ["order_id", "sku", "customer_code", "order_date", "promised_date", "actual_ship_date", "qty", "unit_price", "discount_pct", "revenue", "cogs", "channel", "status"],
            ["SO-001", "SKU-001", "CUS-001", "2026-05-01", "2026-05-08", "2026-05-07", 400, 135000, 0.03, 52380000, 32800000, "oem", "shipped"],
        ],
        "fact_invoice": [
            ["invoice_id", "order_id", "customer_code", "invoice_date", "due_date", "gross_amount", "vat_amount", "net_amount", "paid_amount", "status"],
            ["INV-001", "SO-001", "CUS-001", "2026-05-02", "2026-05-30", 52380000, 5238000, 57618000, 30000000, "partial"],
        ],
        "fact_ar_aging": [
            ["customer_code", "invoice_id", "snapshot_date", "days_outstanding", "outstanding_amount", "bucket"],
            ["CUS-001", "INV-001", "2026-05-31", 29, 27618000, "1-30"],
        ],
    }

    for sheet_name, rows in sheets.items():
        sheet = workbook.create_sheet(title=sheet_name)
        for row in rows:
            sheet.append(row)

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _invalid_heavy_workbook_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "dim_business_unit"
    sheet.append(["business_unit_id", "unit_code", "unit_name", "operation_zone", "manager_name", "established_date"])
    sheet.append(["", "BU1", "Invalid Unit", "South", "Manager One", "2026-01-01"])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _messy_downtime_workbook_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Stop report"
    sheet.append(["Ma may", "Ngay su co", "Stop Min", "Ma nguyen nhan", "Mo ta"])
    sheet.append(["MC-001", "2026-05-01", 42, "mechanical", "Gay dao cat"])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _mechanical_readme_plus_downtime_workbook_bytes() -> bytes:
    workbook = Workbook()
    workbook.remove(workbook.active)

    readme = workbook.create_sheet(title="README")
    readme.append(["machine_code", "incident_date", "duration_minutes", "reason_code"])
    readme.append(["README", "File hướng dẫn import downtime, không phải dữ liệu vận hành.", "", ""])

    machines = workbook.create_sheet(title="dim_machine")
    machines.append(["machine_code", "machine_name", "machine_type", "production_line", "capacity_per_hour"])
    machines.append(["MC-001", "Mazak QT-200", "cnc_lathe", "LINE-A", 120])

    downtime = workbook.create_sheet(title="fact_downtime")
    downtime.append(["downtime_id", "machine_code", "incident_date", "duration_minutes", "reason_code", "reason_desc", "shift"])
    downtime.append(["DT-001", "MC-001", "2026-05-01", 42, "mechanical", "Gãy dao cắt", "day"])

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _mechanical_gold_fixture_path() -> Path:
    return Path(__file__).resolve().parents[2] / "scripts" / "test_data" / "co_khi_dai_phat_t3.xlsx"


def _mech_plan(**kwargs):
    defaults = dict(intent="generic", query_mode="ranking", strategy="deterministic", kpis=[], dimensions=[], limit=10)
    defaults.update(kwargs)
    return QueryPlan(**defaults)


def test_workspace_import_commit_creates_isolated_sqlite_mart(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_dataset_dir = main.settings.TENANT_DATASET_DIR

    main.DB_PATH = str(tmp_path / "workspace_import_commit.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.TENANT_DATASET_DIR = str(tmp_path / "tenant_datasets")

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@commerce.com",
                    "email": "owner@commerce.com",
                    "org_name": "Commerce Org",
                    "org_id": "commerce-org",
                    "industry": "commerce_logistics",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            import_res = client.post(
                "/api/orgs/current/data/import",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "commerce-org", "X-PTSC-Role": "Admin"},
                files={"file": ("commerce.xlsx", _commerce_workbook_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            assert import_res.status_code == 200
            payload = import_res.json()
            assert payload["activated"] is True
            assert payload["template_slug"] == "commerce_logistics"
            assert payload["imported_tables"]["fact_sales"] == 1
            assert payload["org"]["active_import_batch_id"]
            dataset_path = payload["org"]["active_sqlite_db_path"]
            assert dataset_path
            assert Path(dataset_path).exists()

            resolved = resolve_workspace_db_path(main.DB_PATH, "commerce-org")
            assert resolved == dataset_path

            conn = sqlite3.connect(dataset_path)
            try:
                sales_count = conn.execute("SELECT COUNT(*) FROM fact_sales").fetchone()[0]
                delivery_count = conn.execute("SELECT COUNT(*) FROM fact_delivery").fetchone()[0]
                assert sales_count == 1
                assert delivery_count == 1
            finally:
                conn.close()

            org_after_import = get_org("commerce-org")
            assert org_after_import is not None
            assert org_after_import["setup_step"] == "review"
            assert org_after_import["setup_template"] == "commerce_logistics"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.TENANT_DATASET_DIR = original_dataset_dir


def test_workspace_import_commit_returns_422_when_preview_has_block_errors(monkeypatch, tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR

    main.DB_PATH = str(tmp_path / "workspace_import_commit_invalid.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    sentry_events: list[dict] = []
    monkeypatch.setitem(sys.modules, "sentry_sdk", types.SimpleNamespace(capture_event=sentry_events.append))

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@example.com",
                    "email": "owner@example.com",
                    "org_name": "Invalid Import Org",
                    "org_id": "invalid-import-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "active",
                },
            )
            assert create_res.status_code == 200

            import_res = client.post(
                "/api/orgs/current/data/import",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "invalid-import-org", "X-PTSC-Role": "Admin"},
                files={"file": ("invalid.xlsx", _invalid_heavy_workbook_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            assert import_res.status_code == 422
            payload = import_res.json()["detail"]
            # 1 required_missing block + 2 core_table_empty blocks (dim_project, fact_project_finance).
            assert payload["summary"]["block_count"] == 3
            assert payload["summary"]["can_commit"] is False
            assert sentry_events
            assert sentry_events[-1]["message"] == "workspace_import_failure:preview_blocked_zero_committable"
            assert sentry_events[-1]["tags"]["status_code"] == "422"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector


def test_workspace_import_commit_emits_sentry_warning_on_zero_row_commit(monkeypatch, tmp_path) -> None:
    import routers.orgs as orgs_router

    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR

    main.DB_PATH = str(tmp_path / "workspace_import_zero_rows.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"

    sentry_events: list[dict] = []
    monkeypatch.setitem(sys.modules, "sentry_sdk", types.SimpleNamespace(capture_event=sentry_events.append))
    monkeypatch.setattr(
        orgs_router,
        "build_preview_payload",
        lambda **_: {"summary": {"committable_tables_count": 1}},
    )
    monkeypatch.setattr(
        orgs_router,
        "commit_with_mapping",
        lambda **_: (
            types.SimpleNamespace(
                tables={"dim_business_unit": 0},
                dropped_rows=[],
                dropped_total=0,
                batch_id="batch-zero",
                db_path="",
            ),
            {"skipped_tables": []},
        ),
    )

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@example.com",
                    "email": "owner@example.com",
                    "org_name": "Zero Row Import Org",
                    "org_id": "zero-row-import-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "active",
                },
            )
            assert create_res.status_code == 200

            import_res = client.post(
                "/api/orgs/current/data/import",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "zero-row-import-org", "X-PTSC-Role": "Admin"},
                files={"file": ("empty.xlsx", _invalid_heavy_workbook_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            assert import_res.status_code == 422
            payload = import_res.json()["detail"]
            assert payload["code"] == "import_committed_zero_rows"
            assert sentry_events
            assert sentry_events[-1]["message"] == "workspace_import_failure:import_committed_zero_rows"
            assert sentry_events[-1]["tags"]["status_code"] == "422"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector


def test_multifile_mapping_preview_and_commit_mark_plan_applied(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_dataset_dir = main.settings.TENANT_DATASET_DIR

    main.DB_PATH = str(tmp_path / "workspace_import_commit_multifile.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.TENANT_DATASET_DIR = str(tmp_path / "tenant_datasets")

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@commerce.com",
                    "email": "owner@commerce.com",
                    "org_name": "Commerce Org",
                    "org_id": "commerce-org",
                    "industry": "commerce_logistics",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

        dims_path = tmp_path / "commerce-dims.xlsx"
        facts_path = tmp_path / "commerce-facts.xlsx"
        dims_path.write_bytes(_commerce_workbook_bytes(["dim_product", "dim_customer", "dim_warehouse"]))
        facts_path.write_bytes(_commerce_workbook_bytes(["fact_sales", "fact_inventory", "fact_shipment"]))
        file_entries = [
            {"file_name": dims_path.name, "file_size_bytes": dims_path.stat().st_size, "path": str(dims_path)},
            {"file_name": facts_path.name, "file_size_bytes": facts_path.stat().st_size, "path": str(facts_path)},
        ]

        preview_payload = build_preview_payload(
            file_entries=file_entries,
            template="commerce_logistics",
            org_id="commerce-org",
            plan="trial",
        )
        assert preview_payload["file_name"] == "2 files"
        assert preview_payload["mapping_plan_id"]
        assert preview_payload["requires_mapping_confirmation"] is False
        assert len(preview_payload["mapping_plan"]["files"]) == 2
        assert preview_payload["summary"]["block_count"] == 0
        assert preview_payload["summary"]["can_commit"] is True

        dataset_path = tmp_path / "tenant_datasets" / "commerce-org-confirmed.db"
        result, applied_plan = commit_with_mapping(
            file_entries=file_entries,
            template="commerce_logistics",
            org_id="commerce-org",
            plan="trial",
            connector="sqlite",
            mapping_plan_id=preview_payload["mapping_plan_id"],
            mapping_plan_json=preview_payload["mapping_plan"],
            sqlite_db_path=dataset_path,
        )
        assert result.tables["fact_sales"] == 1
        assert applied_plan["plan_id"] == preview_payload["mapping_plan_id"]

        stored_plan = get_mapping_plan(preview_payload["mapping_plan_id"], org_id="commerce-org")
        assert stored_plan is not None
        assert stored_plan["status"] == "applied"
        assert stored_plan["applied_at"] is not None
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.TENANT_DATASET_DIR = original_dataset_dir


def test_multifile_same_target_table_can_commit_without_ai_when_clean(tmp_path) -> None:
    def _write_workbook(path: Path, sheets: dict[str, list[list[object]]]) -> None:
        workbook = Workbook()
        workbook.remove(workbook.active)
        for sheet_name, rows in sheets.items():
            sheet = workbook.create_sheet(title=sheet_name)
            for row in rows:
                sheet.append(row)
        workbook.save(path)

    source_rows = _commerce_sheet_rows()
    base_path = tmp_path / "commerce-base.xlsx"
    extra_sales_path = tmp_path / "commerce-extra-sales.xlsx"
    _write_workbook(base_path, source_rows)
    _write_workbook(
        extra_sales_path,
        {
            "fact_sales": [
                source_rows["fact_sales"][0],
                ["ORD-002", "SKU-001", "CUS-001", "2026-05-02", 3, 15, 0, "offline"],
            ],
        },
    )

    preview_payload = build_preview_payload(
        file_entries=[
            {"file_name": base_path.name, "file_size_bytes": base_path.stat().st_size, "path": str(base_path)},
            {"file_name": extra_sales_path.name, "file_size_bytes": extra_sales_path.stat().st_size, "path": str(extra_sales_path)},
        ],
        template="commerce_logistics",
        org_id="commerce-org",
        plan="trial",
    )

    assert preview_payload["file_name"] == "2 files"
    assert preview_payload["summary"]["block_count"] == 0
    assert preview_payload["requires_mapping_confirmation"] is False
    assert preview_payload["requires_ai_mapping"] is False
    assert preview_payload["summary"]["can_commit"] is True


def test_build_preview_payload_ai_mapping_enriches_messy_sheet(monkeypatch, tmp_path) -> None:
    source = tmp_path / "messy_downtime.xlsx"
    source.write_bytes(_messy_downtime_workbook_bytes())

    monkeypatch.setattr(main.settings, "DB_PATH", str(tmp_path / "workspace_import_preview_ai_map.db"))
    monkeypatch.setattr(main.settings, "DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr(main.settings, "DATABASE_URL", "")
    monkeypatch.setattr(main.settings, "AI_EXCEL_IMPORT_ENABLED", True)
    monkeypatch.setattr(main.settings, "AI_EXCEL_IMPORT_MODEL", "gpt-test")
    monkeypatch.setattr(
        "agents.excel_schema_import.generate_text_sync",
        lambda **_: json.dumps(
            {
                "target_table": "fact_downtime",
                "target_table_confidence": 0.94,
                "column_mappings": [
                    {"source_column": "ma may", "target_column": "machine_code", "confidence": 0.97},
                    {"source_column": "ngay su co", "target_column": "incident_date", "confidence": 0.96},
                    {"source_column": "stop min", "target_column": "duration_minutes", "confidence": 0.95},
                    {"source_column": "ma nguyen nhan", "target_column": "reason_code", "confidence": 0.95},
                    {"source_column": "mo ta", "target_column": "reason_desc", "confidence": 0.88},
                ],
                "warnings": [],
            },
            ensure_ascii=False,
        ),
    )

    preview_payload = build_preview_payload(
        file_entries=[{"file_name": source.name, "file_size_bytes": source.stat().st_size, "path": str(source)}],
        template="mechanical_manufacturing",
        org_id="mechanical-org-ai-map",
        plan="growth",
        enable_ai_mapping=True,
        explicit_ai_request=True,
    )

    sheet_plan = preview_payload["mapping_plan"]["files"][0]["sheets"][0]
    mapped_targets = {
        item["source_column"]: item["target_column"]
        for item in sheet_plan["column_mappings"]
    }

    assert preview_payload["mapping_plan"]["prompt_version"] == "import-mapping-v3-mechanical-pilot"
    assert preview_payload["mapping_plan_reused"] is False
    assert sheet_plan["target_table"] == "fact_downtime"
    assert mapped_targets["ma may"] == "machine_code"
    assert mapped_targets["ngay su co"] == "incident_date"
    assert mapped_targets["stop min"] == "duration_minutes"
    assert mapped_targets["ma nguyen nhan"] == "reason_code"


def test_mechanical_import_skips_readme_sheet_and_commits_downtime_rows(tmp_path) -> None:
    """R2-1 regression: note/README sheets must not be treated as data, and
    the real downtime sheet must still survive mapper + commit.
    """
    source = tmp_path / "mechanical_readme_downtime.xlsx"
    source.write_bytes(_mechanical_readme_plus_downtime_workbook_bytes())
    mart_db = tmp_path / "mechanical_readme_downtime.sqlite"
    file_entries = [{"file_name": source.name, "file_size_bytes": source.stat().st_size, "path": str(source)}]

    preview_payload = build_preview_payload(
        file_entries=file_entries,
        template="mechanical_manufacturing",
        org_id="mechanical-readme-downtime",
        plan="growth",
        enable_ai_mapping=False,
        explicit_ai_request=False,
    )

    assert "fact_downtime" in preview_payload["committable_tables"]
    assert any(
        item.get("table") == "README" and item.get("reason") == "note_only_sheet"
        for item in preview_payload["skipped_tables"]
    )

    result, applied_plan = commit_with_mapping(
        file_entries=file_entries,
        template="mechanical_manufacturing",
        org_id="mechanical-readme-downtime",
        plan="growth",
        connector="sqlite",
        sqlite_db_path=str(mart_db),
        mapping_plan_id=preview_payload["mapping_plan_id"],
        mapping_plan_json=preview_payload["mapping_plan"],
        allow_partial=True,
    )

    assert result.tables["fact_downtime"] == 1
    assert "fact_downtime" in applied_plan["imported_tables"]

    conn = sqlite3.connect(mart_db)
    try:
        row = conn.execute(
            "SELECT m.machine_code, d.duration_minutes "
            "FROM fact_downtime d JOIN dim_machine m ON m.machine_id = d.machine_id"
        ).fetchone()
        assert row == ("MC-001", 42.0)
    finally:
        conn.close()


def test_ai_mapping_confidence_tracks_llm_when_llm_changes_target_table(monkeypatch, tmp_path) -> None:
    source = tmp_path / "messy_downtime.xlsx"
    source.write_bytes(_messy_downtime_workbook_bytes())

    monkeypatch.setattr(main.settings, "DB_PATH", str(tmp_path / "workspace_import_preview_ai_confidence.db"))
    monkeypatch.setattr(main.settings, "DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr(main.settings, "DATABASE_URL", "")
    monkeypatch.setattr(main.settings, "AI_EXCEL_IMPORT_ENABLED", True)
    monkeypatch.setattr(main.settings, "AI_EXCEL_IMPORT_MODEL", "gpt-test")
    monkeypatch.setattr(
        "agents.excel_schema_import.generate_text_sync",
        lambda **_: json.dumps(
            {
                "target_table": "dim_machine",
                "target_table_confidence": 0.61,
                "column_mappings": [
                    {"source_column": "ma may", "target_column": "machine_code", "confidence": 0.88},
                ],
                "warnings": ["Low-confidence alternate table selected for review."],
            },
            ensure_ascii=False,
        ),
    )

    preview_payload = build_preview_payload(
        file_entries=[{"file_name": source.name, "file_size_bytes": source.stat().st_size, "path": str(source)}],
        template="mechanical_manufacturing",
        org_id="mechanical-org-ai-confidence",
        plan="growth",
        enable_ai_mapping=True,
        explicit_ai_request=True,
    )

    sheet_plan = preview_payload["mapping_plan"]["files"][0]["sheets"][0]
    assert sheet_plan["target_table"] == "dim_machine"
    assert sheet_plan["confidence"] == pytest.approx(0.61)


def test_mechanical_gold_fixture_imports_known_kpis_without_ai(monkeypatch, tmp_path) -> None:
    source = _mechanical_gold_fixture_path()
    meta_db = tmp_path / "mechanical_gold_meta.db"
    mart_db = tmp_path / "mechanical_gold.sqlite"

    monkeypatch.setattr(config_settings, "DB_PATH", str(meta_db))
    monkeypatch.setattr(config_settings, "DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr(config_settings, "DATABASE_URL", "")

    file_entries = [{"file_name": source.name, "file_size_bytes": source.stat().st_size, "path": str(source)}]
    preview_payload = build_preview_payload(
        file_entries=file_entries,
        template="mechanical_manufacturing",
        org_id="mechanical-gold-fixture",
        plan="growth",
        enable_ai_mapping=False,
        explicit_ai_request=False,
    )

    expected_tables = {
        "dim_machine",
        "dim_product",
        "dim_customer",
        "fact_production_run",
        "fact_downtime",
        "fact_sales_order",
    }
    assert expected_tables.issubset(set(preview_payload["committable_tables"]))
    assert preview_payload["summary"]["can_commit"] is True
    assert preview_payload["skipped_tables"] == []

    result, applied_plan = commit_with_mapping(
        file_entries=file_entries,
        template="mechanical_manufacturing",
        org_id="mechanical-gold-fixture",
        plan="growth",
        connector="sqlite",
        sqlite_db_path=str(mart_db),
        allow_partial=True,
    )

    assert expected_tables.issubset(set(applied_plan["imported_tables"]))
    assert result.tables["fact_sales_order"] == 8

    conn = sqlite3.connect(mart_db)
    conn.row_factory = sqlite3.Row
    try:
        order = dict(
            conn.execute(
                "SELECT order_id, revenue, cogs, actual_ship_date "
                "FROM fact_sales_order WHERE order_id = 'SO002'"
            ).fetchone()
        )
        assert order["revenue"] == pytest.approx(14400000.0)
        assert order["cogs"] == pytest.approx(9000000.0)

        otd_row = dict(conn.execute(_mechanical_otd(_mech_plan(kpis=["otd_pct"]), None, 10)).fetchone())
        assert otd_row["shipped_order_count"] == 7
        assert otd_row["on_time_order_count"] == 4
        # otd_pct is now a 0–1 ratio (RATIO_COLUMNS formats ×100 for display)
        assert otd_row["otd_pct"] == pytest.approx(0.5714, abs=0.0001)
        assert otd_row["shipped_order_count"] - otd_row["on_time_order_count"] == 3

        defect_row = dict(
            conn.execute(
                _mechanical_defect_pareto(
                    _mech_plan(kpis=["defect_by_reason"], dimensions=["defect_reason"]),
                    None,
                    10,
                )
            ).fetchone()
        )
        assert defect_row["defect_reason"] == "mòn dao"
        assert defect_row["defect_qty"] == pytest.approx(50.0)
        assert defect_row["reason_rank"] == 1

        mtbf_row = dict(conn.execute(_mechanical_mtbf_mttr(_mech_plan(kpis=["mtbf_hours"]), None, 10)).fetchone())
        assert mtbf_row["unplanned_incident_count"] == 5
    finally:
        conn.close()


def test_import_ai_map_route_requires_premium_tier(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_ai_enabled = main.settings.AI_EXCEL_IMPORT_ENABLED

    main.DB_PATH = str(tmp_path / "workspace_import_ai_locked.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.AI_EXCEL_IMPORT_ENABLED = True

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@trial.com",
                    "email": "owner@trial.com",
                    "org_name": "Trial Org",
                    "org_id": "trial-org",
                    "industry": "mechanical_manufacturing",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            ai_res = client.post(
                "/api/orgs/current/data/import-ai-map",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "trial-org", "X-PTSC-Role": "Admin"},
                files={"file": ("messy.xlsx", _messy_downtime_workbook_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            assert ai_res.status_code == 403
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.AI_EXCEL_IMPORT_ENABLED = original_ai_enabled


def test_import_ai_map_route_returns_preview_for_growth_workspace(monkeypatch, tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_ai_enabled = main.settings.AI_EXCEL_IMPORT_ENABLED
    original_ai_tiers = main.settings.AI_EXCEL_IMPORT_TIERS

    main.DB_PATH = str(tmp_path / "workspace_import_ai_growth.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.AI_EXCEL_IMPORT_ENABLED = True
    main.settings.AI_EXCEL_IMPORT_TIERS = "growth,business"
    monkeypatch.setattr(
        "agents.excel_schema_import.generate_text_sync",
        lambda **_: json.dumps(
            {
                "target_table": "fact_downtime",
                "target_table_confidence": 0.94,
                "column_mappings": [
                    {"source_column": "ma may", "target_column": "machine_code", "confidence": 0.97},
                    {"source_column": "ngay su co", "target_column": "incident_date", "confidence": 0.96},
                    {"source_column": "stop min", "target_column": "duration_minutes", "confidence": 0.95},
                    {"source_column": "ma nguyen nhan", "target_column": "reason_code", "confidence": 0.95},
                    {"source_column": "mo ta", "target_column": "reason_desc", "confidence": 0.88},
                ],
                "warnings": [],
            },
            ensure_ascii=False,
        ),
    )

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@growth.com",
                    "email": "owner@growth.com",
                    "org_name": "Growth Org",
                    "org_id": "growth-org",
                    "industry": "mechanical_manufacturing",
                    "role": "admin",
                    "plan": "growth",
                },
            )
            assert create_res.status_code == 200

            ai_res = client.post(
                "/api/orgs/current/data/import-ai-map",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "growth-org", "X-PTSC-Role": "Admin"},
                files={"file": ("messy.xlsx", _messy_downtime_workbook_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            assert ai_res.status_code == 200, ai_res.text
            payload = ai_res.json()
            assert payload["ai_mapping_available"] is True
            assert payload["mapping_plan"]["files"][0]["sheets"][0]["target_table"] == "fact_downtime"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.AI_EXCEL_IMPORT_ENABLED = original_ai_enabled
        main.settings.AI_EXCEL_IMPORT_TIERS = original_ai_tiers


def test_workspace_import_route_creates_pending_data_health_artifact(tmp_path, monkeypatch) -> None:
    import routers.orgs as orgs_router

    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_dataset_dir = main.settings.TENANT_DATASET_DIR

    main.DB_PATH = str(tmp_path / "workspace_import_route_data_health.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.TENANT_DATASET_DIR = str(tmp_path / "tenant_datasets")
    monkeypatch.setattr(orgs_router, "_launch_post_import_data_quality", lambda **_: None)

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@commerce.com",
                    "email": "owner@commerce.com",
                    "org_name": "Commerce Org",
                    "org_id": "commerce-org",
                    "industry": "commerce_logistics",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            import_res = client.post(
                "/api/orgs/current/data/import",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "commerce-org", "X-PTSC-Role": "Admin"},
                files={
                    "file": (
                        "commerce.xlsx",
                        _commerce_workbook_bytes(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
            )
            assert import_res.status_code == 200, import_res.text
            payload = import_res.json()
            assert payload["activated"] is True
            assert payload["data_health_status"] == "pending"
            assert payload["data_health_artifact_id"]

            artifact = get_artifact(payload["data_health_artifact_id"], tenant_id="commerce-org")
            assert artifact is not None
            assert artifact.type == "data_health"
            assert artifact.status == "pending"
            assert artifact.content["status"] == "pending"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.TENANT_DATASET_DIR = original_dataset_dir


@pytest.mark.skipif(
    not os.getenv("PTSC_TEST_POSTGRES_URL"),
    reason="Postgres integration test requires PTSC_TEST_POSTGRES_URL env var.",
)
def test_workspace_import_commit_loads_postgres_tenant_schema_and_replaces(tmp_path) -> None:
    pg_url = os.environ["PTSC_TEST_POSTGRES_URL"]
    org_id = "pg-import-org"

    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_database_url = main.settings.DATABASE_URL

    main.DB_PATH = str(tmp_path / "workspace_import_commit_pg.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "postgres"
    main.settings.DATABASE_URL = pg_url
    close_all_pools()

    try:
        with TestClient(main.app) as client:
            create_org_with_admin(
                user_id="owner@paid.com",
                user_email="owner@paid.com",
                org_id=org_id,
                org_name="Paid Org",
                industry="heavy_industry",
                role="admin",
                plan="active",
            )

            first_import = client.post(
                "/api/orgs/current/data/import",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": org_id, "X-PTSC-Role": "Admin"},
                files={"file": ("heavy-1.xlsx", _heavy_industry_workbook_bytes(project_id="PRJ-001", contract_id="CTR-001"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            assert first_import.status_code == 200
            first_payload = first_import.json()
            assert first_payload["activated"] is True
            assert first_payload["template_slug"] == "heavy_industry"
            assert first_payload["imported_tables"]["fact_project_finance"] == 1

            org_after_first = get_org(org_id)
            assert org_after_first is not None
            assert not (org_after_first or {}).get("active_sqlite_db_path")

            connector = build_data_connector(pg_url, connector_type="postgres")
            with request_context_scope(RequestContext(org_id=org_id, role="admin")):
                rows_first, cols_first = asyncio.run(
                    connector.execute(
                        "SELECT project_id, revenue FROM fact_project_finance ORDER BY project_id"
                    )
                )
            assert cols_first == ["project_id", "revenue"]
            assert rows_first == [{"project_id": "PRJ-001", "revenue": 1000.0}]

            second_import = client.post(
                "/api/orgs/current/data/import",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": org_id, "X-PTSC-Role": "Admin"},
                files={"file": ("heavy-2.xlsx", _heavy_industry_workbook_bytes(project_id="PRJ-002", contract_id="CTR-002"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            assert second_import.status_code == 200

            with request_context_scope(RequestContext(org_id=org_id, role="admin")):
                rows_second, cols_second = asyncio.run(
                    connector.execute(
                        "SELECT project_id, revenue FROM fact_project_finance ORDER BY project_id"
                    )
                )
            assert cols_second == ["project_id", "revenue"]
            assert rows_second == [{"project_id": "PRJ-002", "revenue": 1000.0}]

            org_after_second = get_org(org_id)
            assert org_after_second is not None
            assert org_after_second["setup_step"] == "review"
            assert org_after_second["setup_template"] == "heavy_industry"
    finally:
        try:
            drop_tenant(org_id, database_url=pg_url)
        except Exception:
            pass
        close_all_pools()
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.DATABASE_URL = original_database_url


@pytest.mark.skipif(
    not os.getenv("PTSC_TEST_POSTGRES_URL"),
    reason="Postgres integration test requires PTSC_TEST_POSTGRES_URL env var.",
)
def test_workspace_import_commit_loads_mechanical_postgres_facts_after_dimensions(tmp_path) -> None:
    pg_url = os.environ["PTSC_TEST_POSTGRES_URL"]
    org_id = "pg-mechanical-import-org"

    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_database_url = main.settings.DATABASE_URL

    main.DB_PATH = str(tmp_path / "workspace_import_commit_mechanical_pg.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "postgres"
    main.settings.DATABASE_URL = pg_url
    close_all_pools()

    try:
        with TestClient(main.app) as client:
            create_org_with_admin(
                user_id="owner@mechanical.com",
                user_email="owner@mechanical.com",
                org_id=org_id,
                org_name="Mechanical Org",
                industry="mechanical_manufacturing",
                role="admin",
                plan="active",
            )

            import_res = client.post(
                "/api/orgs/current/data/import",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": org_id, "X-PTSC-Role": "Admin"},
                files={"file": ("mechanical.xlsx", _mechanical_workbook_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            assert import_res.status_code == 200, import_res.text
            payload = import_res.json()
            assert payload["activated"] is True
            assert payload["template_slug"] == "mechanical_manufacturing"
            assert payload["imported_tables"]["fact_ar_aging"] == 1

            connector = build_data_connector(pg_url, connector_type="postgres")
            with request_context_scope(RequestContext(org_id=org_id, role="admin")):
                rows, cols = asyncio.run(
                    connector.execute(
                        "SELECT invoice_id, outstanding_amount FROM fact_ar_aging ORDER BY invoice_id"
                    )
                )
            assert cols == ["invoice_id", "outstanding_amount"]
            assert rows == [{"invoice_id": "INV-001", "outstanding_amount": 27618000.0}]
    finally:
        try:
            drop_tenant(org_id, database_url=pg_url)
        except Exception:
            pass
        close_all_pools()
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.DATABASE_URL = original_database_url
