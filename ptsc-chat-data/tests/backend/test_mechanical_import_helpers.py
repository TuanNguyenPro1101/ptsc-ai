from __future__ import annotations

import json
import sys
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agents.excel_schema_import import (
    DETERMINISTIC_IMPORT_PROMPT_VERSION,
    _best_column_candidates,
    build_preview_payload,
)
from prompts.import_mapping import IMPORT_SCHEMA_MAPPING_PROMPT_VERSION
from data_uploader import _resolve_mechanical_defect_reason, _resolve_mechanical_reason_code
from import_specs import build_import_table_specs


def _messy_downtime_workbook_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Bao cao dung may"
    sheet.append(["Ma may", "Ngay su co", "Stop Min", "Ma nguyen nhan", "Mo ta"])
    sheet.append(["MC-001", "2026-05-01", 42, "", "Mat dien tu dieu khien"])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_mechanical_reason_code_classifier_maps_vietnamese_free_text() -> None:
    code, desc = _resolve_mechanical_reason_code("", "Mất điện tủ điều khiển")
    assert code == "electrical"
    assert desc == "Mất điện tủ điều khiển"

    code, desc = _resolve_mechanical_reason_code("", "Đổi khuôn line A")
    assert code == "changeover"
    assert desc == "Đổi khuôn line A"

    code, desc = _resolve_mechanical_reason_code("", "Chưa rõ nguyên nhân")
    assert code == "unknown"
    assert desc == "Chưa rõ nguyên nhân"


def test_mechanical_defect_reason_classifier_maps_shopfloor_terms() -> None:
    assert _resolve_mechanical_defect_reason("Ba via do mon dao") == "tooling"
    assert _resolve_mechanical_defect_reason("Sai kich thuoc do set up dau ca") == "machine_setup"
    assert _resolve_mechanical_defect_reason("Xuoc be mat khi van chuyen") == "surface_finish"
    assert _resolve_mechanical_defect_reason("Loi la khong ro") == "unknown"


def test_mechanical_alias_matcher_prefers_shopfloor_shortcuts() -> None:
    specs = {spec.table_name: spec for spec in build_import_table_specs("mechanical_manufacturing")}
    machine_spec = specs["dim_machine"]
    product_spec = specs["dim_product"]
    production_spec = specs["fact_production_run"]
    sales_spec = specs["fact_sales_order"]
    downtime_spec = specs["fact_downtime"]

    assert _best_column_candidates("kh", "number", production_spec, template="mechanical_manufacturing")[0]["target_column"] == "planned_qty"
    assert _best_column_candidates("sl", "number", production_spec, template="mechanical_manufacturing")[0]["target_column"] == "actual_qty"
    assert _best_column_candidates("phe", "number", production_spec, template="mechanical_manufacturing")[0]["target_column"] == "defect_qty"
    assert _best_column_candidates("tg dung", "number", production_spec, template="mechanical_manufacturing")[0]["target_column"] == "downtime_minutes"
    assert _best_column_candidates("ma lenh", "text", production_spec, template="mechanical_manufacturing")[0]["target_column"] == "run_id"
    assert _best_column_candidates("tg chay phut", "number", production_spec, template="mechanical_manufacturing")[0]["target_column"] == "run_time_minutes"
    assert _best_column_candidates("chuyen", "text", machine_spec, template="mechanical_manufacturing")[0]["target_column"] == "production_line"
    assert _best_column_candidates("cong suat gio", "number", machine_spec, template="mechanical_manufacturing")[0]["target_column"] == "capacity_per_hour"
    assert _best_column_candidates("chu ky bt ngay", "number", machine_spec, template="mechanical_manufacturing")[0]["target_column"] == "maintenance_cycle_days"
    assert _best_column_candidates("ten sp", "text", product_spec, template="mechanical_manufacturing")[0]["target_column"] == "product_name"
    assert _best_column_candidates("gia von", "number", product_spec, template="mechanical_manufacturing")[0]["target_column"] == "unit_cost"
    assert _best_column_candidates("dvt", "text", product_spec, template="mechanical_manufacturing")[0]["target_column"] == "unit_of_measure"
    assert _best_column_candidates("thoi gian phut", "number", downtime_spec, template="mechanical_manufacturing")[0]["target_column"] == "duration_minutes"
    assert _best_column_candidates("ngay giao thuc te", "date", sales_spec, template="mechanical_manufacturing")[0]["target_column"] == "actual_ship_date"
    assert _best_column_candidates("ngay giao thuc", "date", sales_spec, template="mechanical_manufacturing")[0]["target_column"] == "actual_ship_date"


def test_build_preview_payload_reuses_cached_mapping_plan_for_same_signature(tmp_path) -> None:
    db_path = tmp_path / "import_mapping_cache.db"
    source = tmp_path / "messy_downtime.xlsx"
    source.write_bytes(_messy_downtime_workbook_bytes())

    llm_calls: list[str] = []

    def _fake_llm(**_: object) -> str:
        llm_calls.append("called")
        return json.dumps(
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
        )

    with patch("agents.excel_schema_import.settings") as mock_settings, patch(
        "agents.excel_schema_import.generate_text_sync",
        side_effect=_fake_llm,
    ), patch("import_mapping_store.settings") as store_settings:
        mock_settings.DB_PATH = str(db_path)
        mock_settings.DATA_CONNECTOR = "sqlite"
        mock_settings.DATABASE_URL = ""
        mock_settings.AI_EXCEL_IMPORT_MAX_ROWS_PER_SHEET_SAMPLE = 20
        mock_settings.AI_EXCEL_IMPORT_TIMEOUT_SECONDS = 30.0
        mock_settings.AI_EXCEL_IMPORT_MODEL = "gpt-test"
        mock_settings.MODEL = "gpt-test"
        store_settings.DB_PATH = str(db_path)
        store_settings.DATA_CONNECTOR = "sqlite"
        store_settings.DATABASE_URL = ""

        file_entries = [{"file_name": source.name, "file_size_bytes": source.stat().st_size, "path": str(source)}]
        first = build_preview_payload(
            file_entries=file_entries,
            template="mechanical_manufacturing",
            org_id="mechanical-org",
            plan="growth",
            enable_ai_mapping=True,
            explicit_ai_request=True,
        )
        second = build_preview_payload(
            file_entries=file_entries,
            template="mechanical_manufacturing",
            org_id="mechanical-org",
            plan="growth",
            enable_ai_mapping=True,
            explicit_ai_request=True,
        )

    assert len(llm_calls) == 1, "second identical preview should reuse stored mapping plan without another LLM call"
    assert first["mapping_plan"]["files"][0]["sheets"][0]["target_table"] == "fact_downtime"
    assert second["mapping_plan_reused"] is True
    assert any("tái sử dụng mapping plan" in note for note in second["notes"])


def test_explicit_ai_mapping_does_not_reuse_cached_deterministic_plan(tmp_path) -> None:
    db_path = tmp_path / "import_mapping_ai_cache.db"
    source = tmp_path / "messy_downtime.xlsx"
    source.write_bytes(_messy_downtime_workbook_bytes())

    llm_calls: list[str] = []

    def _fake_llm(**_: object) -> str:
        llm_calls.append("called")
        return json.dumps(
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
        )

    with patch("agents.excel_schema_import.settings") as mock_settings, patch(
        "agents.excel_schema_import.generate_text_sync",
        side_effect=_fake_llm,
    ), patch("import_mapping_store.settings") as store_settings:
        mock_settings.DB_PATH = str(db_path)
        mock_settings.DATA_CONNECTOR = "sqlite"
        mock_settings.DATABASE_URL = ""
        mock_settings.AI_EXCEL_IMPORT_MAX_ROWS_PER_SHEET_SAMPLE = 20
        mock_settings.AI_EXCEL_IMPORT_TIMEOUT_SECONDS = 30.0
        mock_settings.AI_EXCEL_IMPORT_MODEL = "gpt-test"
        mock_settings.MODEL = "gpt-test"
        store_settings.DB_PATH = str(db_path)
        store_settings.DATA_CONNECTOR = "sqlite"
        store_settings.DATABASE_URL = ""

        file_entries = [{"file_name": source.name, "file_size_bytes": source.stat().st_size, "path": str(source)}]
        deterministic = build_preview_payload(
            file_entries=file_entries,
            template="mechanical_manufacturing",
            org_id="mechanical-org-ai-cache",
            plan="growth",
            enable_ai_mapping=False,
            explicit_ai_request=False,
        )
        ai_payload = build_preview_payload(
            file_entries=file_entries,
            template="mechanical_manufacturing",
            org_id="mechanical-org-ai-cache",
            plan="growth",
            enable_ai_mapping=True,
            explicit_ai_request=True,
        )

    assert deterministic["mapping_plan"]["prompt_version"] == DETERMINISTIC_IMPORT_PROMPT_VERSION
    assert ai_payload["mapping_plan"]["prompt_version"] == IMPORT_SCHEMA_MAPPING_PROMPT_VERSION
    assert ai_payload["mapping_plan_reused"] is False
    assert llm_calls == ["called"], "explicit AI mapping must bypass a cached deterministic plan once"


def test_stale_deterministic_cached_plan_is_not_reused(tmp_path) -> None:
    """A cached deterministic plan from an OLDER matcher version must be discarded, not
    replayed as forced edits. Regression for the onboarding gap where a pre-R2 cached
    plan (mis-mapping 'Tên SP' -> sku) overrode the corrected R2 aliases on the live
    HTTP path. The deterministic gold-fixture test cannot catch this because it runs on a
    fresh org with no cached plan; this test seeds the stale plan explicitly."""
    import copy as _copy

    from import_mapping_store import create_mapping_plan, get_mapping_plan

    db_path = tmp_path / "stale_plan_cache.db"
    fixture = Path(__file__).resolve().parents[2] / "scripts" / "test_data" / "co_khi_dai_phat_t3.xlsx"
    file_entries = [{"file_name": fixture.name, "file_size_bytes": fixture.stat().st_size, "path": str(fixture)}]
    org_id = "stale-cache-org"

    def _ten_sp_target(payload: dict) -> str | None:
        for file_plan in (payload.get("mapping_plan") or {}).get("files", []):
            for sheet in file_plan.get("sheets", []):
                if sheet.get("target_table") == "dim_product":
                    for mapping in sheet.get("column_mappings", []):
                        if mapping.get("source_column") == "ten sp":
                            return mapping.get("target_column")
        return None

    def _preview() -> dict:
        return build_preview_payload(
            file_entries=file_entries,
            template="mechanical_manufacturing",
            org_id=org_id,
            plan="growth",
            enable_ai_mapping=False,
            explicit_ai_request=False,
        )

    with patch("agents.excel_schema_import.settings") as mock_settings, patch(
        "import_mapping_store.settings"
    ) as store_settings:
        for cfg in (mock_settings, store_settings):
            cfg.DB_PATH = str(db_path)
            cfg.DATA_CONNECTOR = "sqlite"
            cfg.DATABASE_URL = ""
        mock_settings.AI_EXCEL_IMPORT_MAX_ROWS_PER_SHEET_SAMPLE = 20
        mock_settings.AI_EXCEL_IMPORT_TIMEOUT_SECONDS = 30.0
        mock_settings.AI_EXCEL_IMPORT_MODEL = "gpt-test"
        mock_settings.MODEL = "gpt-test"

        # 1) Fresh deterministic preview maps the messy header correctly (R2 aliases).
        first = _preview()
        assert first["mapping_plan_reused"] is False
        assert _ten_sp_target(first) == "product_name"

        # 2) An identical re-preview reuses the same-version cached plan (no over-invalidation).
        second = _preview()
        assert second["mapping_plan_reused"] is True
        assert _ten_sp_target(second) == "product_name"

        # 3) Seed a STALE (older matcher version) plan that mis-maps 'ten sp' -> sku.
        stored = get_mapping_plan(first["mapping_plan_id"], org_id=org_id)
        assert stored is not None
        stale_plan_json = _copy.deepcopy(stored["plan_json"])
        stale_plan_json["prompt_version"] = "import-deterministic-v2"
        for file_plan in stale_plan_json.get("files", []):
            for sheet in file_plan.get("sheets", []):
                if sheet.get("target_table") == "dim_product":
                    for mapping in sheet.get("column_mappings", []):
                        if mapping.get("source_column") == "ten sp":
                            mapping["target_column"] = "sku"
        create_mapping_plan(
            template_slug="mechanical_manufacturing",
            source_signature=stored["source_signature"],
            file_hashes=stored["file_hashes"],
            plan_json=stale_plan_json,
            org_id=org_id,
            status="draft",
        )

        # 4) Re-preview must DISCARD the stale plan and recompute with the current matcher.
        third = _preview()
        assert third["mapping_plan_reused"] is False, "stale-version cached plan must not be reused"
        assert _ten_sp_target(third) == "product_name", "R2 aliases must win over a stale cached mis-map"
        assert third["mapping_plan"]["prompt_version"] == DETERMINISTIC_IMPORT_PROMPT_VERSION
