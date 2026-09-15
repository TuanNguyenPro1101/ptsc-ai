"""pmo_task_tracking — planner + deterministic builder behaviour (CI-safe).

Synthetic fixture only: the real PTSC snapshot is customer data and is NOT
committed. Answer-level grading on the real snapshot lives in
tests/eval/pmo_task_tracking_eval.py (opt-in, needs a running backend).
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from planner import heuristic_plan  # noqa: E402
from planner_sql_nonheavy import build_nonheavy_deterministic_sql  # noqa: E402
from request_context import RequestContext, request_context_scope  # noqa: E402

TEMPLATE = "pmo_task_tracking"
ON_TRACK = "Đang triển khai (đúng tiến độ)"
BEHIND = "Đang triển khai (chậm tiến độ)"
STALLED = "Chưa có tiến triển so với kỳ trước"

# 3 tasks / 6 subtask rows. Every "nhiệm vụ" count must see 3, every
# "nhiệm vụ thành phần" count 6.
#   2026-001  Ban Công nghiệp        Trọng tâm     Nhân sự    3 subtasks, overdue, -01 stalled, -03 no status
#   2026-002  Ban Công nghiệp        Thường xuyên  Đầu tư     1 subtask, no status, no result
#   2026-003  Ban Tài chính Kế toán  Trọng tâm     Tài chính  2 subtasks, on track; board says "chậm" on -02
_T1 = {
    "task_code": "2026-001",
    "task_type_code": "TT",
    "task_type_name": "Trọng tâm",
    "task_group_name": "Nhân sự",
    "lead_department": "Ban Công nghiệp",
    "subtask_name": "Bổ sung nguồn lực",
    "is_overdue": 1,
    "due_date": "Quá hạn (30/6/2025)",
}
_T2 = {
    "task_code": "2026-002",
    "task_type_code": "TX",
    "task_type_name": "Thường xuyên",
    "task_group_name": "Đầu tư",
    "lead_department": "Ban Công nghiệp",
    "subtask_name": "Kế hoạch đầu tư bến",
    "is_overdue": 0,
    "due_date": "Thường xuyên",
}
_T3 = {
    "task_code": "2026-003",
    "task_type_code": "TT",
    "task_type_name": "Trọng tâm",
    "task_group_name": "Tài chính",
    "lead_department": "Ban Tài chính Kế toán",
    "subtask_name": "Tăng vốn điều lệ",
    "is_overdue": 0,
    "due_date": "Quý IV/2026",
    "task_result": "Đã trình HĐQT",
    "proposed_recommendation": "Đề nghị TCT phê duyệt phương án",
}
_FIXTURE: list[dict[str, Any]] = [
    {
        **_T1,
        "subtask_code": "2026-001-01",
        "task_status": ON_TRACK,
        "task_force_status": ON_TRACK,
        "progress_status": STALLED,
        "task_result": "Đã tuyển 2/5 kỹ sư",
        "overdue_reason": "Thiếu ứng viên đạt yêu cầu",
        "execution_summary": "Đang phỏng vấn đợt 2",
        "next_plan": "Ngày 30/9/2026: hoàn thành tuyển dụng",
        "task_force_comments": "Đề nghị đẩy nhanh",
    },
    {
        **_T1,
        "subtask_code": "2026-001-02",
        "task_status": ON_TRACK,
        "task_force_status": ON_TRACK,
        "task_result": "Đã tuyển 1 kỹ sư",
    },
    {**_T1, "subtask_code": "2026-001-03", "task_result": "Chưa có ứng viên"},
    {**_T2, "subtask_code": "2026-002"},
    {
        **_T3,
        "subtask_code": "2026-003-01",
        "task_status": ON_TRACK,
        "task_force_status": ON_TRACK,
    },
    {
        **_T3,
        "subtask_code": "2026-003-02",
        "task_status": ON_TRACK,
        "task_force_status": BEHIND,
    },
]


@pytest.fixture()
def conn() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.executescript((ROOT / "templates" / TEMPLATE / "schema.sql").read_text(encoding="utf-8"))
    for row in _FIXTURE:
        cols = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        db.execute(f"INSERT INTO fact_dtl_obt_task ({cols}) VALUES ({marks})", list(row.values()))
    return db


def _plan(question: str):
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        return heuristic_plan(question)


def _run(conn: sqlite3.Connection, question: str) -> list[dict[str, Any]]:
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        sql = build_nonheavy_deterministic_sql(heuristic_plan(question), None)
    assert sql, f"no deterministic SQL for {question!r}"
    cur = conn.execute(sql)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _first_value(rows: list[dict[str, Any]]) -> Any:
    return next(iter(rows[0].values()))


def test_fixture_loads(conn: sqlite3.Connection) -> None:
    assert conn.execute("SELECT COUNT(*), COUNT(DISTINCT task_code) FROM fact_dtl_obt_task").fetchone() == (6, 3)


# --- Task 1: task grain (D1) -------------------------------------------------------


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Có tổng cộng bao nhiêu nhiệm vụ?", 3),
        ("Có bao nhiêu nhiệm vụ thành phần?", 6),
        ("Có bao nhiêu nhiệm vụ trọng tâm?", 2),
        ("Có bao nhiêu nhiệm vụ đang quá hạn?", 1),
        ("Ban Công nghiệp có bao nhiêu nhiệm vụ?", 2),
        ("Ban Công nghiệp có bao nhiêu nhiệm vụ thành phần?", 4),
    ],
)
def test_counts_default_to_task_grain(conn: sqlite3.Connection, question: str, expected: int) -> None:
    assert _first_value(_run(conn, question)) == expected


def test_department_breakdown_counts_tasks_not_subtasks(conn: sqlite3.Connection) -> None:
    rows = _run(conn, "Mỗi ban chủ trì đang phụ trách bao nhiêu nhiệm vụ? Xếp từ nhiều đến ít.")
    assert {r["lead_department"]: r["so_luong_count"] for r in rows} == {
        "Ban Công nghiệp": 2,
        "Ban Tài chính Kế toán": 1,
    }


@pytest.mark.parametrize(
    "question",
    [
        "Tỷ lệ nhiệm vụ trọng tâm trên tổng số nhiệm vụ là bao nhiêu?",
        "Tỷ lệ nhiệm vụ đã cập nhật kết quả thực hiện trong kỳ là bao nhiêu?",
    ],
)
def test_ratios_use_task_grain(conn: sqlite3.Connection, question: str) -> None:
    assert _first_value(_run(conn, question)) == pytest.approx(2 / 3, abs=1e-4)


def test_count_labels_name_the_grain() -> None:
    from semantic import field_label

    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        assert field_label("so_hang_muc_count") == "số nhiệm vụ thành phần"
        assert field_label("so_hang_muc_qua_han_count") == "số nhiệm vụ thành phần quá hạn"
        assert field_label("so_nhiem_vu_qua_han_count") == "số nhiệm vụ quá hạn"


# --- Task 2: "giao ban" / "cho ban" --------------------------------------------------


@pytest.mark.parametrize(
    "question",
    [
        "Tóm tắt tình hình thực hiện nhiệm vụ của Ban Tài chính Kế toán để báo cáo giao ban",
        "Các nhiệm vụ quá hạn của Ban Tài chính Kế toán cần đưa vào báo cáo giao ban tháng này",
        "Tóm tắt cho ban lãnh đạo các nhiệm vụ quá hạn của Ban Tài chính Kế toán",
    ],
)
def test_meeting_words_never_drop_the_named_department(question: str) -> None:
    rationale = _plan(question).rationale
    assert "pmo_dept=Ban Tài chính Kế toán" in rationale
    assert "pmo_shape=count_by_dim" not in rationale


def test_giao_ban_overdue_list_is_filtered(conn: sqlite3.Connection) -> None:
    rows = _run(conn, "Các nhiệm vụ quá hạn của Ban Công nghiệp cần đưa vào báo cáo giao ban tháng này")
    assert {r["task_code"] for r in rows} == {"2026-001"}


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Nhóm công việc Đầu tư có bao nhiêu nhiệm vụ quá hạn?", 0),
        ("Nhóm công việc Nhân sự có bao nhiêu nhiệm vụ quá hạn?", 1),
        ("Ban chủ trì Ban Công nghiệp có bao nhiêu nhiệm vụ?", 2),
    ],
)
def test_dimension_noun_before_a_named_entity_is_a_filter(
    conn: sqlite3.Connection, question: str, expected: int
) -> None:
    rows = _run(conn, question)
    assert len(rows) == 1, f"expected one value, got a {len(rows)}-row breakdown"
    assert _first_value(rows) == expected


def test_plural_dimension_cue_still_breaks_down() -> None:
    assert "pmo_shape=count_by_dim" in _plan("Mỗi nhóm công việc có bao nhiêu nhiệm vụ?").rationale
    assert "pmo_shape=count_by_dim" in _plan("Ban nào có nhiều nhiệm vụ quá hạn nhất?").rationale


# --- Task 3: new filters / shapes --------------------------------------------------


def test_overdue_ratio_by_department_is_a_ratio(conn: sqlite3.Connection) -> None:
    rows = _run(conn, "Ban nào có tỷ lệ nhiệm vụ quá hạn cao nhất?")
    assert rows[0]["lead_department"] == "Ban Công nghiệp"
    assert rows[0]["overdue_ratio"] == pytest.approx(0.5)
    assert {r["lead_department"] for r in rows} == {"Ban Công nghiệp", "Ban Tài chính Kế toán"}


def test_stalled_progress_filter(conn: sqlite3.Connection) -> None:
    rows = _run(conn, "Nhiệm vụ nào chưa có tiến triển so với kỳ trước?")
    assert {r["task_code"] for r in rows} == {"2026-001"}


def test_self_report_vs_board_mismatch(conn: sqlite3.Connection) -> None:
    rows = _run(conn, "Nhiệm vụ nào đơn vị tự đánh giá đúng tiến độ nhưng Tổ công tác đánh giá khác?")
    assert {r["task_code"] for r in rows} == {"2026-003"}


def test_entity_summary_for_one_department(conn: sqlite3.Connection) -> None:
    rows = _run(conn, "Tóm tắt tình hình thực hiện nhiệm vụ của Ban Công nghiệp")
    assert rows == [
        {
            "lead_department": "Ban Công nghiệp",
            "so_luong_count": 2,
            "so_nhiem_vu_qua_han_count": 1,
            "so_nhiem_vu_qua_han_da_giai_trinh_count": 1,
            "so_nhiem_vu_dung_tien_do_count": 1,
            "so_nhiem_vu_chua_tien_trien_count": 1,
            "so_nhiem_vu_chua_cap_nhat_count": 2,
        }
    ]


def test_new_qualifier_labels() -> None:
    from semantic import field_label

    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        assert field_label("so_nhiem_vu_chua_tien_trien_count") == "số nhiệm vụ chưa có tiến triển"
        assert field_label("so_nhiem_vu_chua_cap_nhat_count") == "số nhiệm vụ chưa cập nhật trạng thái"


# --- Task 4: honest capability gap ---------------------------------------------------


@pytest.mark.parametrize(
    ("question", "reason"),
    [
        ("Doanh thu của PTSC Marine năm 2026 là bao nhiêu?", "pmo_foreign_measure"),
        ("Hạn chót của nhiệm vụ trọng tâm là khi nào?", "pmo_deadline"),
        ("Nhiệm vụ nào phải xong trước ngày nào?", "pmo_deadline"),
        ("Số nhiệm vụ quá hạn tháng này so với tháng trước thay đổi thế nào?", "pmo_single_snapshot"),
    ],
)
def test_unanswerable_constraints_abstain(question: str, reason: str) -> None:
    plan = _plan(question)
    assert plan.abstain is True
    assert plan.abstain_reason == reason


@pytest.mark.parametrize(
    "question",
    [
        "Nhiệm vụ nào chưa có tiến triển so với kỳ trước?",
        "Những nhiệm vụ nào liên quan đến tiết kiệm chi phí?",
        "Có bao nhiêu nhiệm vụ đang quá hạn?",
    ],
)
def test_answerable_questions_do_not_abstain(question: str) -> None:
    assert not _plan(question).abstain


def test_abstain_labels_exist_and_stay_on_template() -> None:
    from planner_intent import unsupported_measure_label

    for reason in ("pmo_foreign_measure", "pmo_deadline", "pmo_single_snapshot"):
        label = unsupported_measure_label(reason)
        assert label != reason
        assert "OEE" not in label


def test_dangling_so_voi_gate_yields_to_pmo_planner() -> None:
    from routers.query import _metric_refinement_prompt, _pmo_plans_standalone

    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        assert _pmo_plans_standalone("Nhiệm vụ nào chưa có tiến triển so với kỳ trước?")
        assert _pmo_plans_standalone("Số nhiệm vụ quá hạn tháng này so với tháng trước thay đổi thế nào?")
        assert "OEE" not in _metric_refinement_prompt()
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        assert not _pmo_plans_standalone("So với tháng trước thì sao?")
        assert "OEE" in _metric_refinement_prompt()


# --- Task 5: detail content + limit --------------------------------------------------


def test_result_question_shows_result_columns(conn: sqlite3.Connection) -> None:
    rows = _run(conn, "Liệt kê các nhiệm vụ thuộc nhóm Đầu tư kèm trạng thái và kết quả mới nhất.")
    assert {"task_status", "task_result", "due_date"} <= set(rows[0])
    assert {r["task_code"] for r in rows} == {"2026-002"}


@pytest.mark.parametrize(
    ("question", "columns", "codes"),
    [
        (
            "Vì sao các nhiệm vụ của Ban Công nghiệp bị quá hạn?",
            {"overdue_reason", "execution_summary"},
            {"2026-001"},
        ),
        (
            "Tổ công tác có ý kiến gì về nhiệm vụ của Ban Công nghiệp?",
            {"task_force_comments"},
            {"2026-001"},
        ),
        (
            "Những nhiệm vụ nào đang có kiến nghị, đề xuất cần lãnh đạo cho ý kiến?",
            {"proposed_recommendation"},
            {"2026-003"},
        ),
        (
            "Kế hoạch tiếp theo của các nhiệm vụ trọng tâm Ban Công nghiệp là gì?",
            {"next_plan"},
            {"2026-001"},
        ),
    ],
)
def test_content_questions_show_their_text(
    conn: sqlite3.Connection, question: str, columns: set[str], codes: set[str]
) -> None:
    rows = _run(conn, question)
    assert columns <= set(rows[0])
    assert {"task_group_name", "task_type_name"} <= set(rows[0])
    assert {r["task_code"] for r in rows} == codes


def test_detail_shows_the_full_filtered_list_unless_a_number_is_asked() -> None:
    assert _plan("Liệt kê các nhiệm vụ thuộc nhóm Đầu tư").limit == 100
    assert _plan("Liệt kê top 5 nhiệm vụ quá hạn").limit == 5


# --- Task 6: narrative ----------------------------------------------------------------


def _generic_insight():
    from schemas import InsightResponse

    return InsightResponse(
        summary="Kết quả hiện cho thấy Ban A đang dẫn đầu. Khoảng cách giữa vị trí đầu và cuối trong nhóm top 3 là 5.",
        trends=["Ban A chiếm 43.8% tổng của nhóm top."],
        anomalies=[],
        causes=["Chênh lệch phản ánh phạm vi công việc được giao."],
        actions=[],
        confidence=0.8,
        data_sources=["fact_dtl_obt_task"],
    )


def test_ranking_narrative_states_total_and_ties_without_filler() -> None:
    from pmo_narrative import pmo_postprocess_insight

    rows = [
        {"lead_department": "Ban A", "so_nhiem_vu_qua_han_count": 7},
        {"lead_department": "Ban B", "so_nhiem_vu_qua_han_count": 7},
        {"lead_department": "Ban C", "so_nhiem_vu_qua_han_count": 2},
    ]
    planner = {
        "limit": 50,
        "rationale": "heuristic-planner|pmo_shape=count_by_dim|pmo_overdue=1|pmo_dim=lead_department|pmo_order=desc",
    }
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        out = pmo_postprocess_insight(_generic_insight(), rows=rows, columns=list(rows[0]), planner=planner)
    assert out.summary.startswith("Phạm vi: quá hạn.")
    assert "Tổng cộng 16 nhiệm vụ quá hạn" in out.summary
    assert "Ban A và Ban B cùng cao nhất với 7" in out.summary
    assert "nhóm top" not in out.summary + " ".join(out.trends)
    assert out.causes == [] and out.actions == []


def test_detail_narrative_counts_tasks_and_discloses_truncation() -> None:
    from pmo_narrative import pmo_postprocess_insight

    rows = [{"task_code": "2026-001", "subtask_code": f"2026-001-0{i}"} for i in (1, 2)]
    rows.append({"task_code": "2026-002", "subtask_code": "2026-002"})
    rationale = "heuristic-planner|pmo_shape=detail|pmo_dept=Ban Công nghiệp|pmo_order=desc"
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        full = pmo_postprocess_insight(
            _generic_insight(),
            rows=rows,
            columns=list(rows[0]),
            planner={"limit": 100, "rationale": rationale},
        )
        cut = pmo_postprocess_insight(
            _generic_insight(),
            rows=rows,
            columns=list(rows[0]),
            planner={"limit": 3, "rationale": rationale},
        )
    assert full.summary.startswith("Phạm vi: Ban Công nghiệp.")
    assert "3 nhiệm vụ thành phần thuộc 2 nhiệm vụ" in full.summary
    assert "Đang hiển thị 3 dòng đầu tiên" in cut.summary


def test_entity_summary_narrative_is_not_a_ranking() -> None:
    from pmo_narrative import pmo_postprocess_insight

    rows = [
        {
            "lead_department": "Ban Tài chính Kế toán",
            "so_luong_count": 22,
            "so_nhiem_vu_qua_han_count": 5,
            "so_nhiem_vu_dung_tien_do_count": 4,
            "so_nhiem_vu_chua_tien_trien_count": 0,
            "so_nhiem_vu_chua_cap_nhat_count": 19,
        }
    ]
    planner = {
        "rationale": "heuristic-planner|pmo_shape=entity_summary|pmo_dept=Ban Tài chính Kế toán|pmo_dim=lead_department",
    }
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        out = pmo_postprocess_insight(
            _generic_insight(), rows=rows, columns=list(rows[0]), planner=planner
        )
    assert "22 nhiệm vụ" in out.summary
    assert "5 nhiệm vụ quá hạn" in out.summary
    assert "nhóm top" not in out.summary + " ".join(out.trends)
    assert out.causes == [] and out.actions == []


def test_scope_sentence_flags_an_unfiltered_answer() -> None:
    from pmo_narrative import scope_sentence

    assert "chưa áp dụng điều kiện lọc" in scope_sentence({"pmo_shape": "detail"})


# --- Task 7: follow-up context --------------------------------------------------------


_PREV_OVERDUE_TM = "heuristic-planner|pmo_shape=scalar_count|pmo_dept=Ban Thương mại|pmo_overdue=1|pmo_order=desc"


@pytest.mark.parametrize(
    ("columns", "rows"),
    [
        (["so_nhiem_vu_qua_han_count"], [{"so_nhiem_vu_qua_han_count": 1}]),
        (
            ["lead_department", "so_nhiem_vu_qua_han_count"],
            [{"lead_department": "Ban Thương mại", "so_nhiem_vu_qua_han_count": 1}],
        ),
    ],
)
def test_followup_context_survives_a_pmo_turn(
    columns: list[str], rows: list[dict[str, Any]]
) -> None:
    from conversation_store import build_conversation_state_store
    from planner_sql import build_followup_where_clause

    store = build_conversation_state_store(store_type="in_memory", session_ttl_seconds=600)
    planner = {"rationale": _PREV_OVERDUE_TM, "strategy": "deterministic", "detail_level": "summary"}
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        store.record_turn(
            "s1",
            "Ban Thương mại có bao nhiêu nhiệm vụ quá hạn?",
            "SELECT 1",
            columns,
            rows,
            planner=planner,
        )
        ctx = store.get_followup_context("s1", "Vậy còn Ban Pháp chế thì sao?")
    assert ctx is not None, "PMO follow-up context dropped → run_pipeline serves a context-free cached answer"
    assert ctx["previous_planner"]["rationale"] == _PREV_OVERDUE_TM
    # No focus scope: the entity swap is done by the PMO planner, never by an IN-filter
    # on the previous department (that would AND two departments → always 0 rows).
    assert build_followup_where_clause(ctx, {"lead_department": "t.lead_department"}) is None


def test_bare_entity_followup_keeps_previous_filters(conn: sqlite3.Connection) -> None:
    from planner import _apply_pmo_context_followup_to_fallback

    ctx = {
        "previous_planner": {
            "rationale": _PREV_OVERDUE_TM.replace("Ban Thương mại", "Ban Tài chính Kế toán")
        }
    }
    question = "Vậy còn Ban Công nghiệp thì sao?"
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        plan = _apply_pmo_context_followup_to_fallback(question, heuristic_plan(question), ctx)
        sql = build_nonheavy_deterministic_sql(plan, ctx)
    assert "pmo_overdue=1" in plan.rationale
    assert conn.execute(sql).fetchone()[0] == 1


def test_pmo_context_followup_stays_deterministic_in_sql_engine() -> None:
    from planner import _apply_pmo_context_followup_to_fallback
    from sql_engine import _should_preserve_deterministic_followup

    ctx = {
        "previous_planner": {"rationale": _PREV_OVERDUE_TM},
        "enforce_scope": False,
    }
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        plan = _apply_pmo_context_followup_to_fallback(
            "Vậy còn Ban Pháp chế thì sao?", heuristic_plan("Vậy còn Ban Pháp chế thì sao?"), ctx
        )
    assert plan.strategy == "deterministic"
    assert _should_preserve_deterministic_followup(plan, ctx) is True


# --- Mã ban chức năng (PTSC abbreviations) -------------------------------------


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Ban KTSX có bao nhiêu nhiệm vụ?", "Ban Kỹ thuật Sản xuất"),
        ("Nhiệm vụ của VP có bao nhiêu cái quá hạn?", "Phòng Văn phòng"),
        # The unit is called Văn phòng; the fact table spells it "Phòng Văn phòng".
        ("Văn phòng có bao nhiêu nhiệm vụ quá hạn?", "Phòng Văn phòng"),
        ("NCPT có bao nhiêu nhiệm vụ trọng tâm?", "Ban Nghiên cứu Phát triển và Chuyển đổi số"),
        # Written "Ban AT Chất lượng" on the org chart, stored in full in the table.
        ("Ban AT Chất lượng có bao nhiêu nhiệm vụ?", "Ban An Toàn Chất lượng"),
        ("Liệt kê nhiệm vụ quá hạn của PSB", "PTSC Supply Base"),
        ("Sao Mai có bao nhiêu nhiệm vụ quá hạn?", "PTSC Sao Mai"),
    ],
)
def test_department_code_resolves_to_the_exact_lead_department(question: str, expected: str) -> None:
    assert f"pmo_dept={expected}" in _plan(question).rationale


def test_two_department_codes_compare_those_two_departments() -> None:
    rationale = _plan("TCKT và KTSX ban nào nhiều nhiệm vụ hơn?").rationale
    assert "pmo_depts=Ban Tài chính Kế toán~Ban Kỹ thuật Sản xuất" in rationale


def test_hq_wording_is_not_read_as_the_parent_company_department() -> None:
    # "khối cơ quan TCT" is the HQ block, not the "Công ty mẹ PTSC" lead department.
    rationale = _plan("Nhiệm vụ của khối cơ quan TCT là bao nhiêu?").rationale
    assert "pmo_org=hq" in rationale
    assert "pmo_dept=" not in rationale


def test_department_code_works_in_a_bare_followup(conn: sqlite3.Connection) -> None:
    from planner import _apply_pmo_context_followup_to_fallback

    ctx = {"previous_planner": {"rationale": _PREV_OVERDUE_TM}}
    question = "Vậy còn CN thì sao?"
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        plan = _apply_pmo_context_followup_to_fallback(question, heuristic_plan(question), ctx)
        sql = build_nonheavy_deterministic_sql(plan, ctx)
    assert "pmo_dept=Ban Công nghiệp" in plan.rationale
    assert "pmo_overdue=1" in plan.rationale
    assert conn.execute(sql).fetchone()[0] == 1


def test_template_schema_body_is_read_to_the_last_column() -> None:
    """The schema parser reads a CREATE TABLE body up to the first `);` — so a
    `);` anywhere inside it, a comment included, silently truncates the column
    list. Every PMO answer then references an "unknown column" and the router
    sanitizes that into a bare "chưa đủ dữ liệu" for EVERY question at once.
    Guard the tail of the table, not just the columns the builders name."""
    from semantic import _parse_schema_columns, load_template_schema_ddl

    columns = _parse_schema_columns(load_template_schema_ddl(TEMPLATE))["fact_dtl_obt_task"]
    for column in ("task_code", "lead_department", "is_overdue", "reporting_year"):
        assert column in columns, f"schema body truncated before {column}"


# --- Danh mục (master data) ----------------------------------------------------


@pytest.mark.parametrize(
    ("question", "expected_dim", "expected_tag"),
    [
        ("ATCL là ban nào?", "lead_department", "pmo_dept=Ban An Toàn Chất lượng"),
        ("SXKD là nhóm công việc gì?", "task_group_name", "pmo_group=Sản xuất kinh doanh"),
        ("TT là loại nhiệm vụ gì?", "task_type_name", "pmo_type=TT"),
    ],
)
def test_a_code_lookup_answers_with_that_one_catalogue_row(
    question: str, expected_dim: str, expected_tag: str
) -> None:
    """"ATCL là ban nào?" used to rank all 27 departments with the named one
    dropped — the interrogative "ban nào" read as a breakdown cue."""
    rationale = _plan(question).rationale
    assert "pmo_shape=catalog" in rationale
    assert f"pmo_dim={expected_dim}" in rationale
    assert expected_tag in rationale


def test_an_ambiguous_code_is_resolved_by_the_dimension_the_question_names() -> None:
    # TT is both a loại nhiệm vụ (Trọng tâm) and a nhóm công việc (Truyền thông);
    # TCT is both an đơn vị (Công ty mẹ PTSC) and a nhóm (Tái cấu trúc).
    assert "pmo_group=Truyền thông" in _plan("TT là nhóm công việc gì?").rationale
    assert "pmo_type=TT" in _plan("TT là loại nhiệm vụ gì?").rationale
    assert "pmo_group=Tái cấu trúc" in _plan("TCT là nhóm công việc gì?").rationale
    # …and never two entity filters at once, which would AND to an empty answer.
    rationale = _plan("TCT là nhóm công việc gì?").rationale
    assert "pmo_dept=" not in rationale


@pytest.mark.parametrize(
    ("question", "expected_dim"),
    [
        ("Có những nhóm công việc nào?", "task_group_name"),
        ("Liệt kê các tình trạng công việc", "task_status"),
        ("Danh mục ban chức năng gồm những đơn vị nào?", "lead_department"),
    ],
)
def test_a_catalogue_ask_lists_the_dimension(question: str, expected_dim: str) -> None:
    rationale = _plan(question).rationale
    assert "pmo_shape=catalog" in rationale
    assert f"pmo_dim={expected_dim}" in rationale


@pytest.mark.parametrize(
    "question",
    [
        "Liệt kê các nhiệm vụ quá hạn",
        "Liệt kê nhiệm vụ của Ban Thương mại",
        "Có những nhiệm vụ nào chưa cập nhật trạng thái?",
    ],
)
def test_a_task_question_is_never_swallowed_by_the_catalogue_rule(question: str) -> None:
    """The catalogue cues ("liệt kê", "có những … nào") are also how people ask
    for TASKS. What separates the two is whether the question still talks about
    tasks once the dimension phrase is removed."""
    assert "pmo_shape=catalog" not in _plan(question).rationale


def test_the_catalogue_lists_the_whole_dimension_not_a_top_20(conn: sqlite3.Connection) -> None:
    plan = _plan("Có những nhóm công việc nào?")
    assert plan.limit >= 25, "a 20-row cap would present a 25-entry catalogue as 20 entries"
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        sql = build_nonheavy_deterministic_sql(plan, None)
    assert sql and "task_group_code" in sql and "GROUP BY" in sql
    rows = _run(conn, "Có những nhóm công việc nào?")
    # The fixture has 3 groups, one per task; an empty group name is not a value.
    assert {row["task_group_name"] for row in rows} == {"Nhân sự", "Đầu tư", "Tài chính"}


@pytest.mark.parametrize(
    "question",
    [
        "Tỉ lệ công việc quá hạn trên tổng số công việc",
        "Tỷ lệ công việc quá hạn trên tổng số công việc",
    ],
)
def test_both_vietnamese_spellings_of_ty_le_ask_for_a_ratio(question: str) -> None:
    """"tỉ lệ" and "tỷ lệ" are both standard and strip to different ASCII (ti/ty).
    Matching only one answered half the ratio questions with a bare count of the
    numerator — 54 nhiệm vụ quá hạn where the question asked what share that is."""
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        plan = heuristic_plan(question)
    assert plan is not None
    assert "pmo_shape=ratio" in plan.rationale
    assert "pmo_num=overdue" in plan.rationale


def test_the_volume_chart_is_dropped_unless_it_adds_up_to_the_ratio_numerator() -> None:
    """The percentage card and the count card must be two views of one query."""
    from routers._query_pipeline import _pmo_volume_label, _pmo_volume_rows

    rows = [
        {"lead_department": "Ban A", "overdue_ratio": 0.5, "so_thoa_dieu_kien_count": 7},
        {"lead_department": "Ban B", "overdue_ratio": 0.2, "so_thoa_dieu_kien_count": 3},
    ]
    assert _pmo_volume_rows(rows, dim_col="lead_department", dim_label="ban chủ trì", numerator=9) is None

    volume = _pmo_volume_rows(rows, dim_col="lead_department", dim_label="ban chủ trì", numerator=10)
    assert volume is not None
    chart_rows, groups = volume
    assert groups == 2
    assert [row["so_hang_muc_count"] for row in chart_rows] == [7, 3]

    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        # "số nhiệm vụ thỏa điều kiện" never says WHICH condition; the rate does.
        assert _pmo_volume_label("overdue_ratio") == "số nhiệm vụ quá hạn"


def test_chua_hoan_thanh_is_not_answered_as_hoan_thanh(conn: sqlite3.Connection) -> None:
    """The snapshot has nothing marked 'Hoàn thành'. Dropping the "chưa" turned
    "bao nhiêu nhiệm vụ trọng tâm chưa hoàn thành" into its opposite and answered
    0 — a number the reader cannot tell is wrong."""
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        plan = heuristic_plan("Có bao nhiêu nhiệm vụ trọng tâm chưa hoàn thành?")
    assert plan is not None
    assert "pmo_status=not_done" in plan.rationale
    # 2 of the 3 fixture tasks are Trọng tâm and neither is marked Hoàn thành.
    assert _first_value(_run(conn, "Có bao nhiêu nhiệm vụ trọng tâm chưa hoàn thành?")) == 2
    assert _first_value(_run(conn, "Có bao nhiêu nhiệm vụ trọng tâm đã hoàn thành?")) == 0


def test_bare_cham_means_overdue_but_cham_tien_do_stays_a_status() -> None:
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        slow = heuristic_plan("Ban nào đang chậm nhất?")
        spelled_out = heuristic_plan("Những nhiệm vụ nào chậm tiến độ?")
    assert slow is not None and "pmo_overdue=1" in slow.rationale
    assert "pmo_status=behind" not in (slow.rationale or "")
    # "chậm tiến độ" names the task_status value; it must not be rewritten.
    assert spelled_out is None or "pmo_overdue=1" not in spelled_out.rationale


def test_the_word_ma_is_not_read_as_the_MA_code() -> None:
    """"mã SXKD là nhóm gì" contains "mã", which strips to the same letters as the
    M&A code — and answered about M&A."""
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        plan = heuristic_plan("Mã SXKD là nhóm gì?")
        bare = heuristic_plan("MA là nhóm gì?")
        ambiguous = heuristic_plan("Mã TT là gì?")
    assert plan is not None and "pmo_group=Sản xuất kinh doanh" in plan.rationale
    # With no other code in the question, MA is still the M&A group.
    assert bare is not None and "pmo_group=M&A" in bare.rationale
    # TT is both Trọng tâm (loại) and Truyền thông (nhóm); the loại is what a
    # reader of this report means unless they name the other dimension.
    assert ambiguous is not None and "pmo_type=TT" in ambiguous.rationale


def test_the_overview_question_has_a_deterministic_shape(conn: sqlite3.Connection) -> None:
    """"Tình hình thực hiện nhiệm vụ đến nay thế nào" is the first question a board
    member asks. On the LLM path it picked a different breakdown every run and
    once stated a total that does not exist."""
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        plan = heuristic_plan("Tình hình thực hiện nhiệm vụ đến nay thế nào?")
    assert plan is not None and "pmo_shape=overview" in plan.rationale

    rows = _run(conn, "Tình hình thực hiện nhiệm vụ đến nay thế nào?")
    assert len(rows) == 1
    row = rows[0]
    # 3 tasks: 1 overdue (unexplained), 2 with a result, 2 trọng tâm, 2 on track.
    assert row["so_luong_count"] == 3
    assert row["so_nhiem_vu_qua_han_count"] == 1
    assert row["so_nhiem_vu_trong_tam_count"] == 2
    # An entity-scoped "tình hình" still summarises that entity, not the workspace.
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        scoped = heuristic_plan("Tình hình nhiệm vụ của Ban Công nghiệp?")
    assert scoped is not None and "pmo_shape=entity_summary" in scoped.rationale


def test_chua_bao_cao_ket_qua_filters_rows_instead_of_counting_everything(
    conn: sqlite3.Connection,
) -> None:
    """The tag said "show the result column", so the count ignored it and
    answered with the whole population for a question about the part of it that
    has reported nothing."""
    assert _first_value(_run(conn, "Có bao nhiêu nhiệm vụ chưa báo cáo kết quả?")) == 1
    assert _first_value(_run(conn, "Có bao nhiêu nhiệm vụ đã báo cáo kết quả?")) == 2
    # "cập nhật tiến độ" is the same act: progress_status is empty on 381 of 389
    # rows, so task_result is the only record of an update.
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        plan = heuristic_plan("Tỷ lệ nhiệm vụ đã cập nhật tiến độ là bao nhiêu?")
    assert plan is not None and "pmo_num=reported" in plan.rationale


def test_an_ambiguous_code_names_the_other_catalogue_it_belongs_to() -> None:
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        plan = heuristic_plan("Mã TT là gì?")
    assert plan is not None
    assert "pmo_catalog_alt=nhóm công việc:Truyền thông" in plan.rationale
