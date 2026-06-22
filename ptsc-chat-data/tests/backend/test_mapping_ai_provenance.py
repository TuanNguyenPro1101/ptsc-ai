"""M0.2 — AI-mapping hardening: typed provenance, honest status, confidence clamp.

These exercise the plan builder directly (DB-free; the AI call is mocked) so the assertions are
deterministic and offline.
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import agents.excel_schema_import as agent
from agents.excel_schema_import import _build_plan_payload, _profile_sheet
from import_specs import build_import_table_specs

_DOWNTIME_ROWS = [
    ["Ma may", "Ngay su co", "Stop Min", "Ly do", "Ca"],
    ["MC-001", "2026-05-03", 55, "Gãy dao", "day"],
]


def _downtime_profiles():
    specs = build_import_table_specs("mechanical_manufacturing")
    sheet = _profile_sheet(
        rows=_DOWNTIME_ROWS,
        source_sheet="Stop report",
        template="mechanical_manufacturing",
        template_specs=specs,
    )
    return [{"file_name": "f.xlsx", "file_sha256": "abc", "file_size_bytes": 1, "sheets": [sheet]}]


def _plan(**kwargs):
    return _build_plan_payload(
        template="mechanical_manufacturing",
        description="",
        org_id="org-test",
        profiles=_downtime_profiles(),
        **kwargs,
    )


# --- provenance (mapping_source) -------------------------------------------

def test_mapping_source_deterministic_when_no_ai_no_edits() -> None:
    plan = _plan(enable_ai_mapping=False)
    assert plan["mapping_source"] == "deterministic"
    assert plan["ai_mapping_status"] is None  # AI not requested → no status surfaced


def test_mapping_source_user_edited_when_deterministic_plan_edited() -> None:
    edited = {"files": [{"file_sha256": "abc", "sheets": [
        {"source_sheet": "Stop report", "target_table": "fact_downtime", "column_mappings": []}
    ]}]}
    plan = _plan(enable_ai_mapping=False, edited_plan=edited)
    assert plan["mapping_source"] == "user_edited"


def test_mapping_source_ai_when_ai_enabled(monkeypatch) -> None:
    monkeypatch.setattr(agent, "_run_llm_resolution", lambda **kw: {
        "target_table": "fact_downtime", "target_table_confidence": 0.9, "column_mappings": [],
    })
    plan = _plan(enable_ai_mapping=True, explicit_ai_request=True)
    assert plan["mapping_source"] == "ai"


# --- honest AI status ------------------------------------------------------

def test_ai_status_applied_when_model_resolves(monkeypatch) -> None:
    monkeypatch.setattr(agent, "_run_llm_resolution", lambda **kw: {
        "target_table": "fact_downtime", "target_table_confidence": 0.9, "column_mappings": [],
    })
    plan = _plan(enable_ai_mapping=True, explicit_ai_request=True)
    assert plan["ai_mapping_status"] == "applied"


def test_ai_status_fallback_when_model_fails(monkeypatch) -> None:
    # Model returns nothing usable (timeout/invalid/empty) → must report fallback, NOT success.
    monkeypatch.setattr(agent, "_run_llm_resolution", lambda **kw: None)
    plan = _plan(enable_ai_mapping=True, explicit_ai_request=True)
    assert plan["ai_mapping_status"] == "fallback"


# --- confidence clamp ------------------------------------------------------

def test_ai_confidence_is_clamped_to_unit_interval(monkeypatch) -> None:
    # A buggy/hostile model returns wildly out-of-range confidence; nothing downstream may exceed 1.0.
    monkeypatch.setattr(agent, "_run_llm_resolution", lambda **kw: {
        "target_table": "fact_downtime",
        "target_table_confidence": 9.0,
        "column_mappings": [{"source_column": "ma may", "target_column": "machine_code", "confidence": 5.0}],
    })
    plan = _plan(enable_ai_mapping=True, explicit_ai_request=True)
    sheet = plan["files"][0]["sheets"][0]
    # Table confidence accepted from the model (fact_downtime is a valid table) but clamped from 9.0.
    assert float(sheet["confidence"]) <= 1.0
    assert all(float(m["confidence"]) <= 1.0 for m in sheet["column_mappings"])
