import sys
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
import import_inspector
import routers.orgs as orgs_router
from data_uploader import ImportResult
from import_preview import preview_import_source
from import_specs import EXAMPLE_ROW_SENTINEL


def test_import_preview_accepts_template_csv_and_reports_shape(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR

    main.DB_PATH = str(tmp_path / "import_preview.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@example.com",
                    "email": "owner@example.com",
                    "org_name": "Import Preview Org",
                    "org_id": "import-preview-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            csv_bytes = (
                "business_unit_id,unit_code,unit_name,operation_zone,manager_name,established_date\n"
                "BU-001,OPS,Operations South,South,Nguyen Van A,2024-01-01\n"
            ).encode("utf-8")

            preview_res = client.post(
                "/api/orgs/current/data/import-preview",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "import-preview-org", "X-PTSC-Role": "Admin"},
                files={"file": ("dim_business_unit.csv", csv_bytes, "text/csv")},
            )
            assert preview_res.status_code == 200
            payload = preview_res.json()
            assert payload["template_slug"] == "heavy_industry"
            assert payload["supported"] is True
            assert payload["table_summaries"][0]["table_name"] == "dim_business_unit"
            assert payload["table_summaries"][0]["row_count"] == 1
            assert "unit_name" in payload["table_summaries"][0]["columns"]
            # dim_project and fact_project_finance are core → core_table_empty → block (2 blocks).
            # dim_customer, dim_contract, fact_contract_billing, fact_ar_aging are optional → warn (4 warns).
            # Partial-import: can_commit=True because dim_business_unit IS committable (all required
            # columns mapped and all values non-empty). The missing core tables are skipped, not blocking.
            assert payload["summary"]["block_count"] == 2
            assert payload["summary"]["warn_count"] == 4
            assert payload["summary"]["can_commit"] is True  # ≥1 committable table under partial-import
            assert payload["summary"]["committable_tables_count"] >= 1
            assert payload["errors"]
            # dim_customer (optional, empty) is processed before dim_project (core, empty) — first error is a warn.
            assert payload["errors"][0]["severity"] == "warn"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector


def test_org_import_routes_accept_repeated_multipart_file_fields(monkeypatch, tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ai_enabled = main.settings.AI_EXCEL_IMPORT_ENABLED
    original_markitdown_enabled = main.settings.MARKITDOWN_ENABLED
    original_dataset_dir = main.settings.TENANT_DATASET_DIR

    main.DB_PATH = str(tmp_path / "multipart_import_routes.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.AI_EXCEL_IMPORT_ENABLED = True
    main.settings.MARKITDOWN_ENABLED = False
    main.settings.TENANT_DATASET_DIR = str(tmp_path / "tenant_datasets")

    captured: list[tuple[str, list[str]]] = []

    def _fake_preview_payload(**kwargs):
        file_entries = list(kwargs.get("file_entries") or [])
        captured.append((str(kwargs.get("template") or ""), [str(item.get("file_name") or "") for item in file_entries]))
        return {
            "file_name": file_entries[0]["file_name"] if len(file_entries) == 1 else f"{len(file_entries)} files",
            "file_size_bytes": sum(int(item.get("file_size_bytes") or 0) for item in file_entries),
            "template_slug": str(kwargs.get("template") or "mechanical_manufacturing"),
            "plan": str(kwargs.get("plan") or "trial"),
            "supported": True,
            "table_summaries": [],
            "missing_tables": [],
            "errors": [],
            "notes": [],
            "ai_summary": None,
            "predicted_dropped_rows": {},
            "summary": {
                "block_count": 0,
                "warn_count": 0,
                "can_commit": True,
                "committable_tables_count": 1,
                "skipped_tables_count": 0,
            },
            "mapping_plan_id": "plan-test",
            "mapping_plan": None,
            "requires_mapping_confirmation": False,
            "requires_ai_mapping": False,
            "ai_mapping_available": False,
            "ai_mapping_locked_reason": None,
            "suggested_action": "ready_for_commit",
        }

    def _fake_commit_with_mapping(**kwargs):
        file_entries = list(kwargs.get("file_entries") or [])
        captured.append(("commit", [str(item.get("file_name") or "") for item in file_entries]))
        return (
            ImportResult(
                db_path=str(tmp_path / "tenant.db"),
                source_path=str(tmp_path / "canonical"),
                batch_id="batch-test",
                tables={"dim_machine": 1},
                warnings=[],
                template=str(kwargs.get("template") or "mechanical_manufacturing"),
            ),
            {"plan_id": "plan-test", "skipped_tables": [], "imported_tables": ["dim_machine"]},
        )

    async def _noop_load_from_db(_db_path: str) -> None:
        return None

    monkeypatch.setattr(orgs_router, "build_preview_payload", _fake_preview_payload)
    monkeypatch.setattr(orgs_router, "commit_with_mapping", _fake_commit_with_mapping)
    monkeypatch.setattr(orgs_router, "_resolve_ai_excel_import_runtime_state", lambda **_: ({"allowed": True, "enabled": True}, True, None))
    monkeypatch.setattr(orgs_router, "_create_pending_data_health_artifact", lambda **_: {"id": "artifact-test"})
    monkeypatch.setattr(orgs_router, "_launch_post_import_data_quality", lambda **_: None)
    monkeypatch.setattr(orgs_router.mdm_resolver, "load_from_db", _noop_load_from_db)

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@example.com",
                    "email": "owner@example.com",
                    "org_name": "Multipart Org",
                    "org_id": "multipart-import-org",
                    "industry": "mechanical_manufacturing",
                    "role": "admin",
                    "plan": "growth",
                },
            )
            assert create_res.status_code == 200
            headers = {"X-App-Key": "local-secret", "X-PTSC-Org-Id": "multipart-import-org", "X-PTSC-Role": "Admin"}

            preview_res = client.post(
                "/api/orgs/current/data/import-preview",
                headers=headers,
                files=[
                    ("files", ("one.xlsx", b"one", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
                    ("files", ("two.xlsx", b"two", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
                ],
            )
            assert preview_res.status_code == 200
            assert preview_res.json()["file_name"] == "2 files"

            ai_res = client.post(
                "/api/orgs/current/data/import-ai-map",
                headers=headers,
                files=[
                    ("files", ("one.xlsx", b"one", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
                    ("files", ("two.xlsx", b"two", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
                    ("files", ("three.xlsx", b"three", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
                ],
            )
            assert ai_res.status_code == 200
            assert ai_res.json()["file_name"] == "3 files"

            commit_res = client.post(
                "/api/orgs/current/data/import",
                headers=headers,
                files=[
                    ("files[]", ("one.xlsx", b"one", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
                    ("files[]", ("two.xlsx", b"two", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
                ],
            )
            assert commit_res.status_code == 200
            assert commit_res.json()["imported_tables"] == {"dim_machine": 1}

        assert captured[0] == ("mechanical_manufacturing", ["one.xlsx", "two.xlsx"])
        assert captured[1] == ("mechanical_manufacturing", ["one.xlsx", "two.xlsx", "three.xlsx"])
        assert captured[2] == ("mechanical_manufacturing", ["one.xlsx", "two.xlsx"])
        assert captured[3] == ("commit", ["one.xlsx", "two.xlsx"])
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.AI_EXCEL_IMPORT_ENABLED = original_ai_enabled
        main.settings.MARKITDOWN_ENABLED = original_markitdown_enabled
        main.settings.TENANT_DATASET_DIR = original_dataset_dir


def _invalid_heavy_workbook_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "dim_business_unit"
    sheet.append(["business_unit_id", "unit_code", "unit_name", "operation_zone", "manager_name", "established_date"])
    sheet.append(["", "OPS", "Missing Key Unit", "South", "Manager", "2026-01-01"])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_import_preview_returns_block_errors_for_invalid_rows(tmp_path) -> None:
    source = tmp_path / "invalid.xlsx"
    source.write_bytes(_invalid_heavy_workbook_bytes())

    payload = preview_import_source(
        source_path=source,
        template="heavy_industry",
        file_name="invalid.xlsx",
        file_size_bytes=source.stat().st_size,
        plan="active",
    )

    # 1 required_missing block + 2 core_table_empty blocks (dim_project, fact_project_finance).
    assert payload["summary"]["block_count"] == 3
    assert payload["summary"]["can_commit"] is False
    assert any(item["code"] == "required_missing" for item in payload["errors"])


def test_import_preview_ai_summary_is_best_effort(monkeypatch, tmp_path) -> None:
    source = tmp_path / "invalid.xlsx"
    source.write_bytes(_invalid_heavy_workbook_bytes())
    original_flag = main.settings.IMPORT_AI_SUMMARY_ENABLED
    main.settings.IMPORT_AI_SUMMARY_ENABLED = True
    monkeypatch.setattr(import_inspector, "generate_text_sync", lambda **_: (_ for _ in ()).throw(RuntimeError("llm down")))

    try:
        payload = preview_import_source(
            source_path=source,
            template="heavy_industry",
            file_name="invalid.xlsx",
            file_size_bytes=source.stat().st_size,
            plan="active",
        )
    finally:
        main.settings.IMPORT_AI_SUMMARY_ENABLED = original_flag

    # 1 required_missing block + 2 core_table_empty blocks (dim_project, fact_project_finance).
    assert payload["summary"]["block_count"] == 3
    assert payload["ai_summary"] is None


def test_import_preview_ignores_example_rows_without_warning(tmp_path) -> None:
    workbook = Workbook()
    workbook.remove(workbook.active)
    sheet = workbook.create_sheet("dim_business_unit")
    sheet.append(["business_unit_id", "unit_code", "unit_name", "operation_zone", "manager_name", "established_date"])
    sheet.append([f"{EXAMPLE_ROW_SENTINEL}BU_001", "OPS", "Đơn vị ví dụ", "South", "Manager", "2026-01-01"])
    sheet.append(["BU-001", "OPS", "Đơn vị thật", "South", "Manager", "2026-01-01"])
    source = tmp_path / "with-example.xlsx"
    workbook.save(source)

    payload = preview_import_source(
        source_path=source,
        template="heavy_industry",
        file_name="with-example.xlsx",
        file_size_bytes=source.stat().st_size,
        plan="active",
    )

    assert payload["table_summaries"][0]["row_count"] == 1
    assert all(item["code"] != "example_row_present" for item in payload["errors"])
