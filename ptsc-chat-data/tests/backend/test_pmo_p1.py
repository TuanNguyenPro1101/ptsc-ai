"""PMO P1 (brief 16) — normalization, planner tags, SQL, narrative.
Synthetic fixture only; the PTSC snapshot is customer data and is not committed.
"""
from __future__ import annotations

import asyncio
import sqlite3
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from pmo_normalize import deadline_parts, derive, origin, unit_type  # noqa: E402
from planner import _pmo_p1_parse, heuristic_plan  # noqa: E402
from planner_sql_nonheavy import build_nonheavy_deterministic_sql  # noqa: E402
from planner_text import normalize_text  # noqa: E402
from request_context import RequestContext, request_context_scope  # noqa: E402

SNAPSHOT = "2026-08-21"
PMO = "pmo_task_tracking"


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


def _plan_sql(question: str) -> tuple[Any, str]:
    with request_context_scope(RequestContext(org_id=PMO)):
        plan = heuristic_plan(question)
        return plan, build_nonheavy_deterministic_sql(plan, None) or ""


def _nt(question: str) -> str:
    import re

    return re.sub(r"\bgiao ban\b", "giaoban", normalize_text(question))


@pytest.mark.parametrize(
    ("question", "tags"),
    [
        ("Kết quả thực hiện của nhiệm vụ 2026-065 đến nay thế nào?", ["pmo_code=2026-065"]),
        ("Hạng mục 2026-010-01 đang ở trạng thái nào?", ["pmo_subcode=2026-010-01"]),
        ("Nhiệm vụ nào đã qua mốc hạn nhưng báo cáo chưa ghi quá hạn?", ["pmo_due_unmarked=1"]),
        ("Có bao nhiêu nhiệm vụ đã quá hạn trên 6 tháng?", ["pmo_overdue=1", "pmo_overdue_days=180"]),
        ("Những nhiệm vụ nào sắp đến hạn trong 30 ngày tới?", ["pmo_due_within=30"]),
        ("Mỗi ban có bao nhiêu nhiệm vụ đến hạn trong Quý IV/2026?", ["pmo_due_q=2026-Q4"]),
        ("Có bao nhiêu hạng mục không có mốc hạn cụ thể?", ["pmo_due_none=1"]),
        ("Có bao nhiêu nhiệm vụ mới được giao tại cuộc họp giao ban kỳ này?", ["pmo_origin=M"]),
        ("Có bao nhiêu nhiệm vụ phát sinh từ cuộc họp giao ban liền trước?", ["pmo_origin=PS"]),
        ("Nhiệm vụ nào tồn đọng qua nhiều kỳ giao ban nhất?", ["pmo_origin=oldest"]),
        ("Những nhiệm vụ nào tồn đọng từ các kỳ giao ban năm 2025 trở về trước?", ["pmo_origin_to=2025-12"]),
        ("Ban nào có nhiều nhiệm vụ quá hạn nhưng chưa giải trình lý do nhất?", ["pmo_reason=missing", "pmo_overdue=1"]),
        ("Có bao nhiêu nhiệm vụ chưa được cập nhật trạng thái?", ["pmo_status=no_status"]),
        ("Các đơn vị thành viên có bao nhiêu nhiệm vụ quá hạn?", ["pmo_org=member"]),
    ],
)
def test_p1_parse_tags(question: str, tags: list[str]) -> None:
    assert _pmo_p1_parse(_nt(question)).tags == tags


def test_p1_parse_consumes_so_p0_detectors_do_not_cross_fire() -> None:
    parsed = _pmo_p1_parse(_nt("Nhiệm vụ nào đã qua mốc hạn nhưng báo cáo chưa ghi quá hạn?"))
    assert "qua han" not in parsed.ntext
    parsed = _pmo_p1_parse(_nt("Ban nào có nhiều nhiệm vụ quá hạn nhưng chưa giải trình lý do nhất?"))
    assert "ly do" not in parsed.ntext
    assert "ban nao" in parsed.ntext


def test_p1_parse_leaves_every_p0_golden_question_alone() -> None:
    import json

    golden = ROOT / "templates" / PMO / "eval_golden_set.jsonl"
    for line in golden.read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        if item["priority"] == "P0" and item["id"] not in ("PMO-F3", "PMO-F5"):
            parsed = _pmo_p1_parse(_nt(item["q"]))
            assert not parsed.tags and not parsed.dim, item["id"]


def test_task_code_lookup_filters_and_shows_all_content() -> None:
    plan, sql = _plan_sql("Tình hình thực hiện nhiệm vụ 2026-245 hiện nay ra sao?")
    assert "pmo_shape=detail" in plan.rationale
    assert "t.task_code = '2026-245'" in sql
    for column in ("t.task_result", "t.execution_summary", "t.next_plan", "t.overdue_reason",
                   "t.task_force_comments", "t.proposed_recommendation"):
        assert column in sql
    _, sql = _plan_sql("Hạng mục 2026-010-01 đang ở trạng thái nào?")
    assert "t.subtask_code = '2026-010-01'" in sql


def test_overdue_without_explanation_is_a_filter_not_a_content_ask() -> None:
    plan, sql = _plan_sql("Ban nào có nhiều nhiệm vụ quá hạn nhưng chưa giải trình lý do nhất?")
    assert "pmo_shape=count_by_dim" in plan.rationale
    assert "t.is_overdue = 1" in sql
    assert "NULLIF(TRIM(t.overdue_reason), '') IS NULL" in sql
    assert "AS so_nhiem_vu_qua_han_chua_giai_trinh_count" in sql


def test_no_status_filter() -> None:
    _, sql = _plan_sql("Có bao nhiêu nhiệm vụ chưa được cập nhật trạng thái?")
    assert "t.task_status IS NULL" in sql
    assert "COUNT(DISTINCT t.task_code) AS so_nhiem_vu_chua_cap_nhat_count" in sql


def test_explanation_label_round_trips() -> None:
    from semantic import field_labels

    with request_context_scope(RequestContext(org_id=PMO)):
        label = field_labels(["so_nhiem_vu_qua_han_chua_giai_trinh_count"])[
            "so_nhiem_vu_qua_han_chua_giai_trinh_count"
        ]
    assert label.lower() == "số nhiệm vụ quá hạn chưa giải trình lý do"


@pytest.mark.parametrize(
    ("question", "num", "pop"),
    [
        ("Tỷ lệ nhiệm vụ quá hạn đã có giải trình lý do là bao nhiêu?", "explained", ["overdue"]),
        ("Tỷ lệ nhiệm vụ trọng tâm đang quá hạn là bao nhiêu?", "overdue", ["focus"]),
        ("Trong các nhiệm vụ quá hạn, bao nhiêu phần trăm là nhiệm vụ trọng tâm?", "focus", ["overdue"]),
        ("Tỷ lệ quá hạn của nhiệm vụ trọng tâm?", "overdue", ["focus"]),
        ("Tỷ lệ hoàn thành nhiệm vụ trọng tâm là bao nhiêu?", "done", ["focus"]),
        ("Tỷ lệ nhiệm vụ trọng tâm trên tổng số nhiệm vụ là bao nhiêu?", "focus", []),
        ("Tỷ lệ nhiệm vụ đã cập nhật kết quả thực hiện trong kỳ là bao nhiêu?", "reported", []),
        ("Ban nào có tỷ lệ nhiệm vụ quá hạn cao nhất?", "overdue", []),
        ("Đơn vị nào có tỷ lệ quá hạn cao nhất?", "overdue", []),
        ("Tỷ lệ nhiệm vụ quá hạn trên tổng số nhiệm vụ trọng tâm", "overdue", ["focus"]),
        ("Tỷ lệ nhiệm vụ quá hạn chưa giải trình là bao nhiêu?", "no_reason", ["overdue"]),
        ("Loại nhiệm vụ nào chiếm tỷ lệ cao nhất?", None, []),
    ],
)
def test_ratio_roles(question: str, num: str | None, pop: list[str]) -> None:
    from planner import pmo_ratio_roles

    assert pmo_ratio_roles(_nt(question)) == (num, pop)


def test_explained_ratio_sql_uses_overdue_population() -> None:
    plan, sql = _plan_sql("Tỷ lệ nhiệm vụ quá hạn đã có giải trình lý do là bao nhiêu?")
    assert "pmo_num=explained" in plan.rationale and "pmo_pop=overdue" in plan.rationale
    assert "WHERE t.is_overdue = 1" in sql
    assert "NULLIF(TRIM(t.overdue_reason), '') IS NOT NULL THEN t.task_code" in sql
    assert "AS explained_ratio" in sql and "AS so_thoa_dieu_kien_count" in sql


def test_ratio_fixture_values() -> None:
    db = load_fixture([
        {"subtask_code": "A-01", "task_code": "A", "task_type_code": "TT", "is_overdue": 1, "overdue_reason": "Chờ phê duyệt"},
        {"subtask_code": "B-01", "task_code": "B", "task_type_code": "TT", "is_overdue": 1},
        {"subtask_code": "C-01", "task_code": "C", "task_type_code": "TX", "is_overdue": 0},
    ])
    _, sql = _plan_sql("Tỷ lệ nhiệm vụ quá hạn đã có giải trình lý do là bao nhiêu?")
    assert db.execute(sql).fetchone()[:3] == (0.5, 1, 2)
    _, sql = _plan_sql("Tỷ lệ nhiệm vụ trọng tâm đang quá hạn là bao nhiêu?")
    assert db.execute(sql).fetchone()[:3] == (1.0, 2, 2)


def test_ratio_metric_aliases_are_ratio_units() -> None:
    from planner_sql_nonheavy import _PMO_RATIO_METRIC
    from units import metric_family_for_column

    assert all(metric_family_for_column(alias) == "ratio" for alias in _PMO_RATIO_METRIC.values())


CARRY = [
    {"subtask_code": "A-01", "task_code": "A", "lead_department": "PTSC Quảng Ngãi", "incurred_period": "GB-06/2018"},
    {"subtask_code": "B-01", "task_code": "B", "lead_department": "PTSC Quảng Ngãi", "incurred_period": "GB-12/2025"},
    {"subtask_code": "C-01", "task_code": "C", "lead_department": "Ban Công nghiệp", "incurred_period": "M"},
    {"subtask_code": "D-01", "task_code": "D", "lead_department": "Ban Công nghiệp", "incurred_period": "GB-08/2026"},
    {"subtask_code": "E-01", "task_code": "E", "lead_department": "Ban Công nghiệp", "incurred_period": "PS"},
]


def test_origin_filters() -> None:
    db = load_fixture(CARRY)
    _, sql = _plan_sql("Có bao nhiêu nhiệm vụ mới được giao tại cuộc họp giao ban kỳ này?")
    row = db.execute(sql).fetchone()
    assert row[0] == 1
    assert 1 in row[1:]
    _, sql = _plan_sql("Những nhiệm vụ nào tồn đọng từ các kỳ giao ban năm 2025 trở về trước?")
    assert {r[1] for r in db.execute(sql).fetchall()} == {"A", "B"}
    _, sql = _plan_sql("Nhiệm vụ nào tồn đọng qua nhiều kỳ giao ban nhất?")
    assert {r[1] for r in db.execute(sql).fetchall()} == {"A"}
    _, sql = _plan_sql("Có bao nhiêu nhiệm vụ phát sinh từ cuộc họp giao ban liền trước?")
    assert db.execute(sql).fetchone()[0] == 1


DUE = [
    {"subtask_code": "A-01", "task_code": "A", "lead_department": "Ban Công nghiệp", "due_date": "Quý III/2026"},
    {"subtask_code": "B-01", "task_code": "B", "lead_department": "Ban Công nghiệp", "due_date": "i) 30/10/2026\nii) 15/9/2026"},
    {"subtask_code": "C-01", "task_code": "C", "lead_department": "PTSC Marine", "due_date": "Quá hạn (30/6/2025)", "is_overdue": 1},
    {"subtask_code": "D-01", "task_code": "D", "lead_department": "PTSC Marine", "due_date": "Quá hạn (31/5/2026)", "is_overdue": 1},
    {"subtask_code": "E-01", "task_code": "E", "lead_department": "PTSC Marine", "due_date": "30/6/2026"},
    {"subtask_code": "F-01", "task_code": "F", "lead_department": "PTSC Marine", "due_date": "Thường xuyên"},
    {"subtask_code": "G-01", "task_code": "G", "lead_department": "PTSC Marine", "due_date": "i) 30/6/2026\nii) Đóng"},
]


@pytest.mark.parametrize(
    ("question", "codes"),
    [
        ("Liệt kê các nhiệm vụ có hạn trong Quý III/2026", {"A", "B"}),
        ("Những nhiệm vụ nào sắp đến hạn trong 30 ngày tới?", {"B"}),
        ("Nhiệm vụ nào quá hạn lâu nhất?", {"C"}),
        ("Nhiệm vụ nào đã qua mốc hạn nhưng báo cáo chưa ghi quá hạn?", {"E"}),
    ],
)
def test_deadline_lists(question: str, codes: set[str]) -> None:
    db = load_fixture(DUE)
    _, sql = _plan_sql(question)
    assert {r[1] for r in db.execute(sql).fetchall()} == codes


def test_deadline_scalars() -> None:
    db = load_fixture(DUE)
    _, sql = _plan_sql("Có bao nhiêu nhiệm vụ đã quá hạn trên 6 tháng?")
    assert db.execute(sql).fetchone()[0] == 1
    _, sql = _plan_sql("Có bao nhiêu hạng mục không có mốc hạn cụ thể?")
    assert db.execute(sql).fetchone()[0] == 1


def test_unit_type_dimension_and_filter() -> None:
    db = load_fixture([
        {"subtask_code": "A-01", "task_code": "A", "lead_department": "Ban Công nghiệp", "is_overdue": 1},
        {"subtask_code": "B-01", "task_code": "B", "lead_department": "PTSC Marine", "is_overdue": 1},
        {"subtask_code": "C-01", "task_code": "C", "lead_department": "PTSC Marine", "is_overdue": 0},
    ])
    _, sql = _plan_sql("Các đơn vị thành viên có bao nhiêu nhiệm vụ quá hạn?")
    assert db.execute(sql).fetchone()[0] == 1
    plan, sql = _plan_sql("So sánh số nhiệm vụ giữa khối cơ quan Tổng công ty và các đơn vị thành viên")
    assert "pmo_dim=unit_type" in plan.rationale
    assert dict(db.execute(sql).fetchall()) == {"Đơn vị thành viên": 2, "Cơ quan Tổng công ty": 1}
    plan, _ = _plan_sql("Đơn vị thành viên nào có nhiều nhiệm vụ nhất?")
    assert "pmo_dim=lead_department" in plan.rationale and "pmo_org=member" in plan.rationale


def test_plain_ban_still_means_every_department() -> None:
    plan, sql = _plan_sql("Mỗi ban chủ trì đang phụ trách bao nhiêu nhiệm vụ?")
    assert "unit_type" not in sql


def _narrate(question: str, rows: list[dict[str, Any]], columns: list[str]) -> str:
    from pmo_narrative import pmo_postprocess_insight
    from schemas import InsightResponse

    plan, _ = _plan_sql(question)
    stub = InsightResponse(summary="(generic)", trends=[], anomalies=[], causes=[], actions=[], confidence=0.9, data_sources=[])
    with request_context_scope(RequestContext(org_id=PMO)):
        return pmo_postprocess_insight(stub, rows=rows, columns=columns, planner=plan.model_dump()).summary


def test_ratio_sentence_states_fraction_with_one_decimal() -> None:
    text = _narrate(
        "Tỷ lệ nhiệm vụ quá hạn đã có giải trình lý do là bao nhiêu?",
        [{"explained_ratio": Decimal("0.0556"), "so_thoa_dieu_kien_count": 3, "so_luong_count": 54}],
        ["explained_ratio", "so_thoa_dieu_kien_count", "so_luong_count"],
    )
    assert "5,6%" in text and "3/54" in text and "(generic)" not in text
    assert text.startswith("Phạm vi: quá hạn.")


def test_ratio_by_dim_states_sample_size() -> None:
    text = _narrate(
        "Đơn vị nào có tỷ lệ quá hạn cao nhất?",
        [
            {"lead_department": "Ban NCPT", "overdue_ratio": 0.5, "so_thoa_dieu_kien_count": 7, "so_luong_count": 14},
            {"lead_department": "PV Security", "overdue_ratio": 0.3333, "so_thoa_dieu_kien_count": 1, "so_luong_count": 3},
        ],
        ["lead_department", "overdue_ratio", "so_thoa_dieu_kien_count", "so_luong_count"],
    )
    assert "50,0% (7/14" in text


def test_followup_carries_p1_filters_through_entity_swap() -> None:
    from planner import _apply_pmo_context_followup_to_fallback

    with request_context_scope(RequestContext(org_id=PMO)):
        first = heuristic_plan("Ban Thương mại có bao nhiêu nhiệm vụ quá hạn chưa giải trình lý do?")
        second = _apply_pmo_context_followup_to_fallback(
            "Vậy còn Ban Pháp chế thì sao?",
            heuristic_plan("Vậy còn Ban Pháp chế thì sao?"),
            {"previous_planner": first.model_dump()},
        )
    assert "pmo_reason=missing" in second.rationale


ROWS = [
    {"subtask_code": "2026-001-01", "lead_department": "Ban Công nghiệp", "overdue_reason": "Thiếu 3 ứng viên đạt yêu cầu"},
    {"subtask_code": "2026-001-02", "lead_department": "Ban Công nghiệp", "overdue_reason": "Chờ TCT phê duyệt phương án"},
]


def test_summary_keeps_only_cited_grounded_points(monkeypatch) -> None:
    import pmo_content_summary as pcs

    async def fake_llm(**_):
        return (
            '{"points": ['
            '{"text": "Thiếu nhân sự: thiếu 3 ứng viên đạt yêu cầu.", "codes": ["2026-001-01"]},'
            '{"text": "Chờ phê duyệt từ TCT.", "codes": ["2026-001-02"]},'
            '{"text": "Chậm 45 ngày do thời tiết.", "codes": ["2026-001-01"]},'
            '{"text": "Không trích dẫn.", "codes": ["2026-999-01"]}]}'
        )

    monkeypatch.setattr(pcs, "_call_llm", fake_llm)
    monkeypatch.setattr(pcs.settings, "PMO_CONTENT_SUMMARY_ENABLED", True)
    points = asyncio.run(pcs.summarize(ROWS, ["overdue_reason"]))
    assert points == [
        "Thiếu nhân sự: thiếu 3 ứng viên đạt yêu cầu. (2026-001-01)",
        "Chờ phê duyệt từ TCT. (2026-001-02)",
    ]


def test_summary_is_off_by_default(monkeypatch) -> None:
    import pmo_content_summary as pcs

    async def boom(**_):
        raise AssertionError("LLM must not be called when the flag is off")

    monkeypatch.setattr(pcs, "_call_llm", boom)
    assert asyncio.run(pcs.summarize(ROWS, ["overdue_reason"])) is None


def test_meeting_brief_sections_and_counts(monkeypatch) -> None:
    import pmo_meeting_brief as pmb

    db = load_fixture([
        {"subtask_code": "A-01", "task_code": "A", "lead_department": "Ban Tài chính Kế toán", "task_type_code": "TT",
         "is_overdue": 1, "due_date": "Quá hạn (30/6/2026)", "task_result": "Đã trình <b>HĐQT</b>",
         "next_plan": "Ngày 30/9/2026: phê duyệt", "incurred_period": "GB-03/2025"},
        {"subtask_code": "B-01", "task_code": "B", "lead_department": "Ban Tài chính Kế toán", "task_type_code": "TX",
         "proposed_recommendation": "Đề nghị TCT cho ý kiến", "task_force_comments": "Đẩy nhanh"},
        {"subtask_code": "C-01", "task_code": "C", "lead_department": "PTSC Marine"},
    ])
    monkeypatch.setattr(pmb, "_query", lambda sql: _sqlite_rows(db, sql))
    brief = pmb.build("Ban Tài chính Kế toán")
    assert brief["overview"] == {
        "tasks": 2, "subtasks": 2, "focus": 1, "overdue": 1, "overdue_unexplained": 1,
        "no_status": 2, "stalled": 0, "carried_over": 1,
    }
    titles = [section["title"] for section in brief["sections"]]
    assert titles == [
        "Việc thực hiện trong tháng", "Kế hoạch thực hiện tiếp theo", "Giải trình quá hạn và đề xuất",
        "Ý kiến Tổ công tác", "Tồn đọng từ các kỳ trước", "Cần bổ sung trước giao ban",
    ]
    with pytest.raises(pmb.UnknownDepartment):
        pmb.build("Ban Không Tồn Tại")


def _sqlite_rows(db: sqlite3.Connection, sql: str) -> list[dict[str, Any]]:
    cur = db.execute(sql)
    columns = [column[0] for column in cur.description]
    return [dict(zip(columns, row)) for row in cur.fetchall()]


def test_meeting_brief_html_escapes_report_text() -> None:
    import pmo_meeting_brief as pmb

    html = pmb.render_html({
        "department": "Ban <X>", "snapshot": "2026-08-21", "overview": {},
        "sections": [{"title": "t", "items": [{"code": "A-01", "text": "<script>alert(1)</script>"}]}],
    })
    assert "<script>alert" not in html and "&lt;script&gt;" in html and "Ban &lt;X&gt;" in html


def test_report_review_is_off_by_default(monkeypatch) -> None:
    import agents.report_review as review

    monkeypatch.setattr(review.settings, "REPORT_REVIEW_ENABLED", False)
    assert review.available_modes() == []
    assert review.run("overdue_reason_class")["error"] == "disabled"


def test_report_review_verifies_evidence_and_breakdown(monkeypatch) -> None:
    import agents.report_review as review

    monkeypatch.setattr(review.settings, "REPORT_REVIEW_ENABLED", True)
    monkeypatch.setattr(review, "_run_sql", lambda _sql: ([
        {
            "subtask_code": "A-01", "subtask_name": "A", "lead_department": "Ban A",
            "overdue_reason": "Thiếu 3 ứng viên", "execution_summary": "Đã phỏng vấn",
            "task_force_comments": "Đẩy nhanh",
        },
        {
            "subtask_code": "B-01", "subtask_name": "B", "lead_department": "Ban B",
            "overdue_reason": "Chờ phê duyệt", "execution_summary": "Đang xử lý",
            "task_force_comments": "Theo dõi",
        },
    ], ["subtask_code", "overdue_reason", "execution_summary", "task_force_comments"]))
    monkeypatch.setattr(
        review,
        "generate_text_sync",
        lambda **_: '[{"subtask_code":"A-01","category":"chủ quan","verdict":"x","evidence":"Thiếu 3 ứng viên","confidence":0.9},'
                   '{"subtask_code":"B-01","category":"khách quan","verdict":"y","evidence":"Thời tiết 45 ngày","confidence":0.8}]',
    )
    with request_context_scope(RequestContext(org_id=PMO)):
        result = review.run("overdue_reason_class")
    assert result["results"][0]["evidence_verified"] is True
    assert result["results"][1]["evidence_verified"] is False
    assert result["category_breakdown"] == {"chủ quan": 1}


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


# ─── CTO nghiệm thu P1 (doc 18) — 4 regressions found by the live golden eval ───


def test_task_code_lookup_does_not_filter_on_optional_report_text() -> None:
    """A named task code must be found even when it carries no Tổ công tác
    comment or đề xuất — those are columns to SHOW, not row filters. Before the
    fix 381/389 real tasks answered "không tìm thấy"."""
    plan, sql = _plan_sql("Tình hình thực hiện nhiệm vụ 2026-245 hiện nay ra sao?")
    assert "pmo_code=2026-245" in plan.rationale
    assert "pmo_content_filter" not in plan.rationale
    assert "task_force_comments IS NOT NULL" not in sql
    assert "proposed_recommendation IS NOT NULL" not in sql
    assert "t.task_code = '2026-245'" in sql


def test_content_named_in_the_question_still_filters_rows() -> None:
    plan, sql = _plan_sql("Nhiệm vụ nào có đề xuất, kiến nghị của đơn vị?")
    assert "pmo_content_filter=1" in plan.rationale
    assert "proposed_recommendation IS NOT NULL" in sql


def test_own_organisation_name_is_not_a_web_company_lookup() -> None:
    """'Tổng công ty' is the PMO tenant itself (and a unit_type value), not an
    external company to look up on the web."""
    from request_intent import classify_request_intent

    for question in (
        "So sánh số nhiệm vụ giữa khối cơ quan Tổng công ty và các đơn vị thành viên",
        "Các ban của Tổng công ty đang làm gì?",
    ):
        assert classify_request_intent(question, template_slug=PMO).request_intent == "analytics_query"
    # Other templates keep the web-company route untouched.
    assert classify_request_intent(
        "Tin tức về công ty Vietsovpetro", template_slug="heavy_industry"
    ).request_intent == "web_company_fusion"


def test_top_n_breakdown_keeps_its_leader_sentence() -> None:
    """A truncated list has no trustworthy total, but the leader IS the answer."""
    rows = [{"lead_department": f"Ban {i}", "so_nhiem_vu_qua_han_count": 10 - i} for i in range(5)]
    text = _narrate(
        "Top 5 ban có nhiều nhiệm vụ quá hạn nhất?", rows, ["lead_department", "so_nhiem_vu_qua_han_count"]
    )
    assert "Ban 0 cao nhất với 10" in text
    assert "Tổng cộng" not in text
    assert "đầu tiên" in text


def test_scalar_count_answer_does_not_rank_the_snapshot_date() -> None:
    """Before the fix the generic insight said '2026-08-21 đang dẫn đầu…'."""
    text = _narrate(
        "Có bao nhiêu nhiệm vụ đã quá hạn trên 6 tháng?",
        [{"so_nhiem_vu_qua_han_count": 24, "ngay_cap_nhat": SNAPSHOT}],
        ["so_nhiem_vu_qua_han_count", "ngay_cap_nhat"],
    )
    assert "24 nhiệm vụ quá hạn" in text
    assert "dẫn đầu" not in text and SNAPSHOT not in text.split("tính đến")[0]


def test_bare_condition_followup_stays_deterministic() -> None:
    """"Chỉ tính nhiệm vụ trọng tâm thôi" after a breakdown must reuse the previous
    shape AND dimension. Handed to the LLM planner it answered with a focus RATIO
    plus two invented KPI columns (golden PMO-M3b)."""
    import planner as planner_module

    with request_context_scope(RequestContext(org_id=PMO)):
        previous = heuristic_plan("Mỗi nhóm công việc có bao nhiêu nhiệm vụ?")
        fallback = heuristic_plan("Chỉ tính nhiệm vụ trọng tâm thôi")
        assert "pmo_shape=" not in fallback.rationale
        plan = planner_module._apply_pmo_filter_followup_to_fallback(
            "Chỉ tính nhiệm vụ trọng tâm thôi",
            fallback,
            {"previous_planner": previous.model_dump()},
        )
    assert "pmo_shape=count_by_dim" in plan.rationale
    assert "pmo_dim=task_group_name" in plan.rationale
    assert "pmo_type=TT" in plan.rationale


def test_pmo_refinement_phrasing_keeps_conversation_context() -> None:
    """The shared REFINEMENT_MARKERS only cover top-N and time narrowing, so this
    turn used to arrive with no conversation context at all."""
    from conversation_context import SessionContextStore

    with request_context_scope(RequestContext(org_id=PMO)):
        assert SessionContextStore._looks_like_refinement_followup("Chỉ tính nhiệm vụ trọng tâm thôi")
    with request_context_scope(RequestContext(org_id="heavy_industry")):
        assert not SessionContextStore._looks_like_refinement_followup("Chỉ tính nhiệm vụ trọng tâm thôi")


def test_pmo_answer_drops_llm_anomalies() -> None:
    """A single-snapshot task table has no trend anomalies; the LLM's were carrying
    other templates' vocabulary ("bất thường về doanh thu/billing")."""
    from pmo_narrative import pmo_postprocess_insight
    from schemas import InsightResponse

    plan, _ = _plan_sql("Mỗi nhóm công việc có bao nhiêu nhiệm vụ?")
    stub = InsightResponse(
        summary="(generic)", trends=[], anomalies=["bất thường về doanh thu/billing"],
        causes=[], actions=[], confidence=0.9, data_sources=[],
    )
    with request_context_scope(RequestContext(org_id=PMO)):
        out = pmo_postprocess_insight(
            stub,
            rows=[{"task_group_name": "Sản xuất kinh doanh", "so_luong_count": 42}],
            columns=["task_group_name", "so_luong_count"],
            planner=plan.model_dump(),
        )
    assert out.anomalies == []


def test_self_resolved_pmo_plan_survives_the_generic_followups() -> None:
    """Found by driving the UI: asking "Top 5 ban có nhiều nhiệm vụ quá hạn nhất?"
    right after a khối breakdown answered with the khối breakdown again and no
    overdue filter — "top 5" matches the shared refinement marker, so the generic
    follow-up hooks grafted the previous dimension over the one this question
    named. Every golden item runs in a fresh session, so the eval could not see it."""
    import planner as planner_module

    question = "Top 5 ban có nhiều nhiệm vụ quá hạn nhất?"
    with request_context_scope(RequestContext(org_id=PMO)):
        fresh = heuristic_plan(question)
        previous = heuristic_plan("So sánh số nhiệm vụ giữa khối cơ quan Tổng công ty và các đơn vị thành viên")
        context = {
            "previous_planner": previous.model_dump(),
            "previous_question": "so sánh khối",
            "previous_columns": ["unit_type", "so_luong_count"],
            "focus_dimension": "",
            "focus_values": [],
        }
        plan = fresh
        for hook in (
            planner_module._apply_refinement_followup_to_fallback,
            planner_module._apply_metric_followup_to_fallback,
            planner_module._apply_context_metric_inheritance_to_fallback,
        ):
            plan = hook(question, plan, context)

    assert "pmo_dim=lead_department" in plan.rationale
    assert "pmo_overdue=1" in plan.rationale
    assert "unit_type" not in plan.rationale


def test_code_lookup_scope_does_not_claim_an_unapplied_filter() -> None:
    """The scope line is the honesty contract: it must describe the filters that
    actually ran. A code lookup selects the comment/recommendation columns without
    filtering on them, so it must not say "có ý kiến Tổ công tác"."""
    from pmo_narrative import scope_sentence
    from planner import _pmo_tags_from_rationale

    with request_context_scope(RequestContext(org_id=PMO)):
        lookup, _ = _plan_sql("Tình hình thực hiện nhiệm vụ 2026-245 hiện nay ra sao?")
        asked, _ = _plan_sql("Nhiệm vụ nào có đề xuất, kiến nghị của đơn vị?")

    lookup_scope = scope_sentence(_pmo_tags_from_rationale(lookup.rationale))
    assert "có ý kiến Tổ công tác" not in lookup_scope
    assert "có đề xuất" not in lookup_scope
    assert "2026-245" in lookup_scope
    assert "có đề xuất, kiến nghị" in scope_sentence(_pmo_tags_from_rationale(asked.rationale))


def test_leading_count_with_a_superlative_sets_the_row_limit() -> None:
    """"5 ban nào có nhiều nhiệm vụ nhất?" returned 20 rows. detect_limit only
    recognised "top N" and a list of heavy_industry nouns, so every other
    template quietly showed four times what the question asked for."""
    from planner_intent import detect_limit

    assert detect_limit("5 ban nào có nhiều nhiệm vụ nhất?") == 5
    assert detect_limit("3 nhóm công việc nhiều nhiệm vụ nhất?") == 3
    assert detect_limit("Liệt kê 15 nhiệm vụ quá hạn mới nhất") == 15
    # A measurement inside the question is not a row count.
    assert detect_limit("Có bao nhiêu nhiệm vụ đã quá hạn trên 6 tháng?") == 20
    assert detect_limit("Mỗi ban có bao nhiêu nhiệm vụ?") == 20
    assert detect_limit("Nhiệm vụ nào quá hạn lâu nhất?") == 20


def test_a_followup_asking_for_rows_switches_to_the_detail_shape() -> None:
    """After "Tổng hợp tình hình Ban Thương mại", "những nhiệm vụ quá hạn của ban
    này là gì?" asks for the rows — inheriting entity_summary made the narrative
    answer "Không có chỉ số tổng hợp hợp lệ" over a list of real tasks."""
    import planner

    previous = {
        "rationale": "heuristic-planner|pmo_shape=entity_summary|pmo_dept=Ban Thương mại"
        "|pmo_dim=lead_department|pmo_order=desc"
    }
    question = "Những nhiệm vụ quá hạn của ban này là gì?"
    with request_context_scope(RequestContext(org_id=PMO)):
        plan = planner._apply_pmo_filter_followup_to_fallback(
            question, planner.heuristic_plan(question), {"previous_planner": previous}
        )
    assert "pmo_shape=detail" in plan.rationale
    assert "pmo_dept=Ban Thương mại" in plan.rationale  # the filter is still inherited
    assert "pmo_overdue=1" in plan.rationale
    assert "pmo_dim=" not in plan.rationale


def test_a_bare_condition_followup_still_keeps_the_previous_shape() -> None:
    import planner

    previous = {
        "rationale": "heuristic-planner|pmo_shape=entity_summary|pmo_dept=Ban Thương mại"
        "|pmo_dim=lead_department|pmo_order=desc"
    }
    question = "Chỉ tính nhiệm vụ trọng tâm thôi"
    with request_context_scope(RequestContext(org_id=PMO)):
        plan = planner._apply_pmo_filter_followup_to_fallback(
            question, planner.heuristic_plan(question), {"previous_planner": previous}
        )
    assert "pmo_shape=entity_summary" in plan.rationale
    assert "pmo_type=TT" in plan.rationale


def test_meeting_brief_html_is_a_self_contained_report() -> None:
    """The export is the document PTSC sees — it must carry its own styling, its
    own summary of the numbers, and the escaping the security fix added."""
    import pmo_meeting_brief as pmb

    rendered = pmb.render_html({
        "department": "Ban Thương mại",
        "snapshot": "2026-08-21",
        "overview": {
            "tasks": 23, "subtasks": 24, "focus": 5, "overdue": 1,
            "overdue_unexplained": 1, "no_status": 19, "stalled": 0, "carried_over": 6,
        },
        "sections": [
            {"title": "Việc thực hiện trong tháng", "items": [
                {"code": "2026-020-01", "name": "Dự án <A>", "text": "(chưa báo cáo kết quả)"},
            ]},
            {"title": "Ý kiến Tổ công tác", "items": []},
        ],
    })
    assert "<!doctype html>" in rendered and "<style>" in rendered
    assert "21/08/2026" in rendered  # snapshot shown the Vietnamese way
    # The lede states the exceptions, and only from the overview numbers.
    assert "23 nhiệm vụ" in rendered and "1 nhiệm vụ quá hạn" in rendered
    assert "19 nhiệm vụ chưa cập nhật trạng thái" in rendered
    # An exception at zero must not be dressed up as a problem.
    assert "chưa có tiến triển" in rendered and "kpi zero" in rendered
    assert "01" in rendered and "Không có mục nào trong kỳ này." in rendered
    assert "class='na'" in rendered  # the absence is muted, not shouted
    assert "Dự án &lt;A&gt;" in rendered and "<A>" not in rendered


def test_meeting_brief_html_has_one_escaped_section_chart() -> None:
    import pmo_meeting_brief as pmb

    sections = [
        {"title": f"Mục <{index}>", "items": [{"code": f"A-{index}", "text": "x"} for _ in range(index)]}
        for index in range(1, 7)
    ]
    rendered = pmb.render_html({
        "department": "Ban <X>",
        "snapshot": "2026-08-21",
        "overview": {"tasks": 6, "subtasks": 6, "focus": 1, "overdue": 0, "overdue_unexplained": 0, "no_status": 0, "stalled": 0, "carried_over": 0},
        "sections": sections,
    })
    assert rendered.count("<svg ") == 1
    svg = rendered.split("<svg ", 1)[1].split("</svg>", 1)[0]
    for value in range(1, 7):
        assert f">{value}</text>" in svg
    assert "Mục &lt;1&gt;" in svg
    assert "<image" not in svg and "href=" not in svg and "url(" not in svg
