"""M0.1 — mapping header integrity.

Two failure modes in the AI-mapping wizard import path:

  MAP-02  A blank header column must drop its value IN PLACE, never shift later columns'
          values left. The profiling path (_profile_sheet, which feeds the preview + the AI
          mapping suggestion) previously zipped a *compacted* header list against raw values,
          so every column after a blank header was read from the wrong cell.

  MAP-03  Two source headers that normalize to the same name are ambiguous. _rows_from_sheet
          keys rows by header position and silently keeps only the LAST occurrence, so a column
          mapped from a duplicated header would commit an arbitrary cell's values. The table must
          fail closed (non-committable) and name the offending header.
"""
from __future__ import annotations

import sys
from pathlib import Path

from openpyxl import Workbook

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agents.excel_schema_import import (
    _load_sources,
    _profile_sheet,
    materialize_canonical_dir,
)
from import_specs import build_import_table_specs


# --- MAP-02: blank header must not shift profiled values --------------------

def test_map02_blank_header_in_middle_does_not_shift_values() -> None:
    specs = build_import_table_specs("mechanical_manufacturing")
    rows = [
        ["Ma may", "", "Stop Min", "Ngay su co"],   # blank header at index 1
        ["MC-001", "DROP-ME", 55, "2026-05-03"],
    ]
    prof = _profile_sheet(
        rows=rows,
        source_sheet="Stop report",
        template="mechanical_manufacturing",
        template_specs=specs,
    )
    # Blank header dropped IN PLACE; the order of the real columns is preserved.
    assert prof["headers"] == ["ma may", "stop min", "ngay su co"]
    sample = prof["sample_rows"][0]
    # The value under the blank header ("DROP-ME") is dropped, NOT shifted onto "stop min".
    assert sample["ma may"] == "MC-001"
    assert sample["stop min"] == 55
    assert sample["ngay su co"] == "2026-05-03"
    assert "DROP-ME" not in sample.values()


def test_map02_leading_and_trailing_blank_headers_do_not_shift() -> None:
    specs = build_import_table_specs("mechanical_manufacturing")
    rows = [
        ["", "Ma may", "Stop Min", ""],   # blank at start AND end
        ["SKIP", "MC-002", 30, "TRAIL"],
    ]
    prof = _profile_sheet(
        rows=rows,
        source_sheet="Stop report",
        template="mechanical_manufacturing",
        template_specs=specs,
    )
    assert prof["headers"] == ["ma may", "stop min"]
    sample = prof["sample_rows"][0]
    assert sample["ma may"] == "MC-002"
    assert sample["stop min"] == 30
    assert "SKIP" not in sample.values()
    assert "TRAIL" not in sample.values()


# --- MAP-03: duplicate normalized headers fail closed -----------------------

_FACT_DOWNTIME_MAPPINGS = [
    {"source_column": "ma may", "target_column": "machine_code"},
    {"source_column": "ngay su co", "target_column": "incident_date"},
    {"source_column": "stop min", "target_column": "duration_minutes"},
    {"source_column": "ly do", "target_column": "reason_desc"},
    {"source_column": "ca", "target_column": "shift"},
]


def _plan_for(source, *, mappings=None, header_row_index: int = 1) -> dict:
    return {
        "prompt_version": "test",
        "files": [
            {
                "file_name": source.file_name,
                "file_sha256": source.sha256,
                "sheets": [
                    {
                        "source_sheet": "Stop report",
                        "target_table": "fact_downtime",
                        "header_row_index": header_row_index,
                        "column_mappings": mappings if mappings is not None else _FACT_DOWNTIME_MAPPINGS,
                    }
                ],
            }
        ],
    }


def _source_for(path: Path):
    entry = {"path": str(path), "file_name": path.name, "file_size_bytes": path.stat().st_size}
    return _load_sources([entry])[0]


def test_map03_duplicate_source_header_blocks_commit(tmp_path) -> None:
    workbook_path = tmp_path / "dup_header.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Stop report"
    # "Ma may" and "Mã máy" both normalize to "ma may" → ambiguous (diacritic vs not). Profiling
    # emits one column-mapping per non-blank header, so the plan carries TWO "ma may" sources.
    sheet.append(["Ma may", "Ngay su co", "Stop Min", "Ly do", "Ca", "Mã máy"])
    sheet.append(["MC-001", "2026-05-03", 55, "Gãy dao", "day", "MC-999"])
    workbook.save(workbook_path)
    source = _source_for(workbook_path)
    dup_mappings = [*_FACT_DOWNTIME_MAPPINGS, {"source_column": "ma may", "target_column": "machine_code"}]

    _dir, block_issues, committable, skipped = materialize_canonical_dir(
        _plan_for(source, mappings=dup_mappings), [source], "mechanical_manufacturing",
        tmp_path / "canonical", allow_partial=True,
    )

    # Fail-closed: the ambiguous table is NOT committable.
    assert "fact_downtime" not in committable
    assert any(issue["code"] == "duplicate_source_header" for issue in block_issues)
    assert any(entry["reason"] == "duplicate_source_header" for entry in skipped)
    # The offending header is named so the user can fix it.
    dup_issue = next(i for i in block_issues if i["code"] == "duplicate_source_header")
    assert "ma may" in dup_issue["message_vi"]


def test_map03_unique_headers_still_commit(tmp_path) -> None:
    """Guard must NOT over-block: a clean sheet with unique headers stays committable."""
    workbook_path = tmp_path / "clean_header.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Stop report"
    sheet.append(["Ma may", "Ngay su co", "Stop Min", "Ly do", "Ca"])
    sheet.append(["MC-001", "2026-05-03", 55, "Gãy dao", "day"])
    workbook.save(workbook_path)
    source = _source_for(workbook_path)

    _dir, block_issues, committable, _skipped = materialize_canonical_dir(
        _plan_for(source), [source], "mechanical_manufacturing", tmp_path / "canonical", allow_partial=True,
    )

    assert "fact_downtime" in committable
    assert not any(issue["code"] == "duplicate_source_header" for issue in block_issues)
