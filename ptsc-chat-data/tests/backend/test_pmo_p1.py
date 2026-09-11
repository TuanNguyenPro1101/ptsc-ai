"""PMO P1 (brief 16) — normalization, planner tags, SQL, narrative.
Synthetic fixture only; the PTSC snapshot is customer data and is not committed.
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from pmo_normalize import deadline_parts, derive, origin, unit_type  # noqa: E402
from request_context import RequestContext, request_context_scope  # noqa: E402

SNAPSHOT = "2026-08-21"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("31/12/2026", [("date", "2026-12-31", 0)]),
        ("Quý III/2026", [("quarter", "2026-09-30", 0)]),
        ("QIV/2026", [("quarter", "2026-12-31", 0)]),
        ("Quý 3/2026", [("quarter", "2026-09-30", 0)]),
        ("46296", [("date", "2026-10-01", 0)]),
        ("Quá hạn (Q2/2025)", [("quarter", "2025-06-30", 1)]),
        ("Quá hạn\n(Quý II/2026)", [("quarter", "2026-06-30", 1)]),
        ("i) 31/6/2026\nii) iii) QI/2027", [("date", "2026-06-30", 0), ("quarter", "2027-03-31", 0)]),
        ("i) 7/2026\nii) Theo tiến độ khách hàng yêu cầu", [("month", "2026-07-31", 0), ("project", None, 0)]),
        ("i) Quá hạn \n(Quý II/2026)\nii) Đóng", [("quarter", "2026-06-30", 1), ("closed", None, 0)]),
        ("Thường xuyên", [("recurring", None, 0)]),
        (None, [("unknown", None, 0)]),
    ],
)
def test_deadline_parts(raw: str | None, expected: list[tuple]) -> None:
    got = [(p["kind"], p["due_date"], p["is_overdue_part"]) for p in deadline_parts(raw)]
    assert got == expected


def test_origin_codes_follow_khung_bao_cao() -> None:
    snap = date(2026, 8, 21)
    assert origin("M", snap) == ("M", None, 0)
    assert origin("PS", snap) == ("PS", None, None)
    assert origin("GB-06/2018", snap) == ("C", "2018-06", 98)
    assert origin("C-01/2026", snap) == ("C", "2026-01", 7)
    assert origin("i) GB-07/2020; ii) PS", snap) == ("C", "2020-07", 73)
    assert origin("i) ii) PS\r\niii) M", snap) == ("KHAC", None, None)
    assert origin(None, snap) == (None, None, None)


def test_unit_type_mapping() -> None:
    assert unit_type("Ban Công nghiệp") == "Cơ quan Tổng công ty"
    assert unit_type("Phòng Văn phòng") == "Cơ quan Tổng công ty"
    assert unit_type("Công ty mẹ PTSC") == "Cơ quan Tổng công ty"
    assert unit_type("PTSC Marine") == "Đơn vị thành viên"


def test_derive_row() -> None:
    full, parts = derive({
        "subtask_code": "2026-001-01", "task_code": "2026-001", "updated_at": SNAPSHOT,
        "due_date": "i) 31/12/2026\nii) Quá hạn (31/5/2026)\niii) Quá hạn (30/6/2026)",
        "incurred_period": "GB-03/2025", "lead_department": "PTSC Marine",
    })
    assert full["overdue_since"] == "2026-05-31"
    assert full["days_overdue"] == 82
    assert (full["origin_kind"], full["origin_period"], full["origin_age_months"]) == ("C", "2025-03", 17)
    assert full["unit_type"] == "Đơn vị thành viên"
    assert [(p["part_no"], p["due_date"], p["days_to_due"]) for p in parts] == [
        (1, "2026-05-31", -82), (2, "2026-06-30", -52), (3, "2026-12-31", 132)]


def test_derive_requires_snapshot() -> None:
    with pytest.raises(ValueError):
        derive({"subtask_code": "x", "task_code": "x", "updated_at": None})


def load_fixture(rows: list[dict[str, Any]]) -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.executescript((ROOT / "templates" / "pmo_task_tracking" / "schema.sql").read_text(encoding="utf-8"))
    for row in rows:
        full, parts = derive({"updated_at": SNAPSHOT, **row})
        db.execute(
            f"INSERT INTO fact_dtl_obt_task ({', '.join(full)}) VALUES ({', '.join('?' * len(full))})",
            list(full.values()),
        )
        for part in parts:
            db.execute(
                f"INSERT INTO fact_dtl_obt_task_deadline ({', '.join(part)}) VALUES ({', '.join('?' * len(part))})",
                list(part.values()),
            )
    return db


def test_pmo_llm_planner_catalog_is_pmo_only() -> None:
    from planner import _pmo_llm_catalog

    dims, kpis = _pmo_llm_catalog()
    assert set(dims) == {"lead_department", "task_group_name", "task_type_name", "unit_type"}
    assert "total_tasks" in kpis and "overdue_ratio" in kpis
    assert not {"revenue", "contract_progress", "work_package_id", "project_risk_score"} & (set(dims) | set(kpis))


def test_pmo_llm_plan_is_restricted_to_pmo_fields() -> None:
    from planner import _pmo_restrict_plan
    from schemas import QueryPlan

    leaked = QueryPlan(
        intent="project", query_mode="generic", strategy="llm", complexity="low",
        detail_level="summary", dimensions=["work_package_id"], kpis=["contract_progress", "revenue"],
        ranking_metric="contract_progress", requested_fields=["work_package_name", "task_status"],
        coverage_profile=["contract_progress"], time_grain="none", limit=20, rationale="x",
    )
    with request_context_scope(RequestContext(org_id="pmo_task_tracking")):
        clean = _pmo_restrict_plan(leaked)
    assert clean.intent == "generic"
    assert clean.dimensions == [] and clean.kpis == ["total_tasks"] and clean.ranking_metric == "total_tasks"
    assert clean.requested_fields == ["task_status"] and clean.coverage_profile == []


def test_pmo_sql_with_heavy_alias_is_rejected() -> None:
    from sql_engine import validate_sql_or_raise

    sql = "SELECT t.task_code AS work_package_name, t.task_force_status AS contract_progress FROM fact_dtl_obt_task t"
    with request_context_scope(RequestContext(org_id="pmo_task_tracking")):
        with pytest.raises(ValueError, match="pmo_heavy_alias"):
            validate_sql_or_raise(sql, strategy="llm")
