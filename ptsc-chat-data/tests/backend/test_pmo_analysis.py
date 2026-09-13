"""PMO analysis layer — deterministic fact pack, and the gates around the LLM.

The model narrates; it must never be able to put a number on screen that the
pipeline did not compute, nor another template's vocabulary.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import pmo_analysis as pa  # noqa: E402

RANK_ROWS = [
    {"lead_department": "Ban Quản trị Nguồn nhân lực", "so_luong_count": 27},
    {"lead_department": "Ban Thương mại", "so_luong_count": 24},
    {"lead_department": "Ban Kỹ thuật Công nghệ", "so_luong_count": 22},
    {"lead_department": "Ban Pháp chế", "so_luong_count": 4},
]
RANK_COLUMNS = ["lead_department", "so_luong_count"]

BREAKDOWN_27 = [
    {"nhom": f"Ban {index:02d}", "n": 27 - index}
    for index in range(27)
]


def _rank_pack() -> dict:
    return pa.build_fact_pack(
        question="Mỗi ban chủ trì có bao nhiêu nhiệm vụ?",
        summary="Tổng cộng 77 nhiệm vụ trên 4 ban chủ trì.",
        scope="Phạm vi: toàn bộ nhiệm vụ (chưa áp dụng điều kiện lọc nào).",
        tags={"pmo_shape": "count_by_dim"},
        rows=RANK_ROWS,
        columns=RANK_COLUMNS,
    )


def _analyze(monkeypatch, payload: str, pack: dict | None = None, *, cached: bool = False):
    async def fake_llm(_payload):
        return payload

    monkeypatch.setattr(pa, "_call_llm", fake_llm)
    monkeypatch.setattr(pa.settings, "PMO_ANALYSIS_ENABLED", True)
    if not cached:
        # Every case below feeds the same fact pack, so a live cache would serve
        # the first case's answer to all the others.
        import cache as cache_module

        monkeypatch.setattr(cache_module, "get_named_cache", lambda *_a, **_k: None)
        monkeypatch.setattr(cache_module, "set_named_cache", lambda *_a, **_k: None)
    return asyncio.run(pa.analyze(pack if pack is not None else _rank_pack()))


def test_fact_pack_computes_the_numbers_the_model_may_use() -> None:
    pack = _rank_pack()
    assert pack["so_nhom"] == 4
    assert pack["tong_gia_tri"] == 77
    assert pack["tong_top3"] == 73
    assert pack["xep_hang_cao"][0]["ten"] == "Ban Quản trị Nguồn nhân lực"
    assert pack["xep_hang_thap"][0]["gia_tri"] == 4


def test_fact_pack_is_none_when_a_detail_list_has_nothing_to_group() -> None:
    assert (
        pa.build_fact_pack(
            question="Chi tiết nhiệm vụ 2026-021",
            summary="Nhiệm vụ 2026-021 có 1 hạng mục.",
            scope="Phạm vi: nhiệm vụ 2026-021.",
            tags={"pmo_shape": "detail"},
            rows=[{"task_code": "2026-021", "lead_department": "Ban Thương mại"}],
            columns=["task_code", "lead_department"],
        )
        is None
    )


def test_a_scalar_answer_without_a_breakdown_has_nothing_to_analyse() -> None:
    assert (
        pa.build_fact_pack(
            question="Bao nhiêu nhiệm vụ quá hạn?",
            summary="56 nhiệm vụ quá hạn.",
            scope="Phạm vi: quá hạn.",
            tags={"pmo_shape": "scalar_count"},
            rows=[{"so_luong_qua_han_count": 56}],
            columns=["so_luong_qua_han_count"],
        )
        is None
    )


def test_a_derived_breakdown_makes_a_scalar_answer_analysable() -> None:
    pack = pa.build_fact_pack(
        question="Bao nhiêu nhiệm vụ quá hạn?",
        summary="56 nhiệm vụ quá hạn.",
        scope="Phạm vi: quá hạn.",
        tags={"pmo_shape": "scalar_count"},
        rows=[{"so_luong_qua_han_count": 56}],
        columns=["so_luong_qua_han_count"],
        breakdown=(
            [
                {"lead_department": "Ban Điện", "so_luong_qua_han_count": 9},
                {"lead_department": "Ban Thương mại", "so_luong_qua_han_count": 7},
            ],
            "lead_department",
            "so_luong_qua_han_count",
            "ban chủ trì",
        ),
    )
    assert pack is not None
    assert pack["chi_so"]["so_luong_qua_han_count"] == 56
    assert pack["phan_bo"]["theo_ban"][0] == {"ten": "Ban Điện", "gia_tri": 9}


def test_a_breakdown_that_does_not_reconcile_is_discarded(monkeypatch) -> None:
    import pmo_breakdown

    async def fake_execute(_db_path, _sql):
        return (
            [
                {"lead_department": "Ban Điện", "so_luong_qua_han_count": 9},
                {"lead_department": "Ban Thương mại", "so_luong_qua_han_count": 7},
            ],
            ["lead_department", "so_luong_qua_han_count"],
        )

    monkeypatch.setattr("sql_engine._execute_sql_query", fake_execute)
    monkeypatch.setattr("planner_sql_nonheavy._pmo_task_tracking", lambda *_a, **_k: "SELECT 1")
    monkeypatch.setattr("workspace_dataset.resolve_workspace_db_path", lambda *_a, **_k: ":memory:")
    rationale = "pmo_shape=scalar_count|pmo_overdue=1"
    # 9 + 7 = 16 — the answer said 56, so the chart would contradict the sentence.
    assert asyncio.run(pmo_breakdown.fetch(rationale=rationale, total=56)) is None
    matched = asyncio.run(pmo_breakdown.fetch(rationale=rationale, total=16))
    assert matched is not None
    assert matched[1:] == ("lead_department", "so_luong_qua_han_count", "ban chủ trì")


def test_a_fabricated_number_is_dropped(monkeypatch) -> None:
    result = _analyze(
        monkeypatch,
        '{"trends": ["Ban Thương mại giữ 24 nhiệm vụ.", "Tăng 12% so với kỳ trước."],'
        ' "causes": [], "actions": []}',
    )
    assert result == {
        "trends": ["Ban Thương mại giữ 24 nhiệm vụ."],
        "causes": [],
        "actions": [],
    }


def test_another_templates_vocabulary_is_dropped(monkeypatch) -> None:
    result = _analyze(
        monkeypatch,
        '{"trends": ["Ban Pháp chế thấp nhất với 4 nhiệm vụ.", "Doanh thu của Ban Thương mại dẫn đầu."],'
        ' "causes": ["Chi phí tăng làm chậm tiến độ."], "actions": []}',
    )
    assert result["trends"] == ["Ban Pháp chế thấp nhất với 4 nhiệm vụ."]
    assert result["causes"] == []


def test_actions_must_satisfy_the_action_contract(monkeypatch) -> None:
    result = _analyze(
        monkeypatch,
        '{"trends": ["Ban Thương mại giữ 24 nhiệm vụ."], "causes": [], "actions": ['
        '{"title": "Đốc thúc Ban Pháp chế cập nhật 4 nhiệm vụ", "type": "task", "priority": "high", "target_id": "Ban Pháp chế"},'
        '{"title": "Việc không hợp lệ", "type": "email", "priority": "high"},'
        '{"title": "Rà soát 99 nhiệm vụ tồn", "type": "task", "priority": "low"}]}',
    )
    assert result["actions"] == [
        {
            "title": "Đốc thúc Ban Pháp chế cập nhật 4 nhiệm vụ",
            "type": "task",
            "priority": "high",
            "target_id": "Ban Pháp chế",
        }
    ]


def test_unparseable_output_keeps_the_deterministic_answer(monkeypatch) -> None:
    assert _analyze(monkeypatch, "xin lỗi, tôi không chắc") is None


def test_nothing_usable_survives_the_gates_means_no_analysis(monkeypatch) -> None:
    assert _analyze(monkeypatch, '{"trends": ["Doanh thu tăng 5%."], "causes": [], "actions": []}') is None


def test_the_llm_is_not_called_when_the_flag_is_off(monkeypatch) -> None:
    async def boom(_payload):
        raise AssertionError("LLM must not be called when PMO_ANALYSIS_ENABLED is off")

    monkeypatch.setattr(pa, "_call_llm", boom)
    monkeypatch.setattr(pa.settings, "PMO_ANALYSIS_ENABLED", False)
    assert asyncio.run(pa.analyze(_rank_pack())) is None


def test_the_same_fact_pack_is_analysed_once(monkeypatch) -> None:
    import cache as cache_module

    store: dict[str, Any] = {}
    monkeypatch.setattr(cache_module, "get_named_cache", lambda ns, payload: store.get(ns))
    monkeypatch.setattr(cache_module, "set_named_cache", lambda ns, payload, value, ttl: store.__setitem__(ns, value))
    first = _analyze(
        monkeypatch,
        '{"trends": ["Ban Thương mại giữ 24 nhiệm vụ."], "causes": [], "actions": []}',
        cached=True,
    )

    async def boom(_payload):
        raise AssertionError("a repeated question must not call the LLM again")

    monkeypatch.setattr(pa, "_call_llm", boom)
    assert asyncio.run(pa.analyze(_rank_pack())) == first


RATIO_ROWS = [
    {"lead_department": "Ban Pháp chế", "reported_task_ratio": 0.8333, "so_luong_count": 6},
    {"lead_department": "PV Security", "reported_task_ratio": 0.6667, "so_luong_count": 3},
    {"lead_department": "Ban Thương mại", "reported_task_ratio": 0.25, "so_luong_count": 24},
]


def test_a_ratio_breakdown_must_cover_the_same_population(monkeypatch) -> None:
    import pmo_breakdown

    async def fake_run(*_a, **_k):
        return RATIO_ROWS, ["lead_department", "reported_task_ratio", "so_luong_count"]

    monkeypatch.setattr(pmo_breakdown, "_run", fake_run)
    rationale = "pmo_shape=ratio|pmo_metric=reported_task_ratio"
    # 6 + 3 + 24 = 33 — the answer divided by 389, so this is not the same rows.
    assert asyncio.run(pmo_breakdown.fetch_ratio(rationale=rationale, denominator=389)) is None
    matched = asyncio.run(pmo_breakdown.fetch_ratio(rationale=rationale, denominator=33))
    assert matched is not None
    assert matched[1:] == ("lead_department", "reported_task_ratio", "so_luong_count", "ban chủ trì")


def _ratio_pack() -> dict:
    return pa.build_fact_pack(
        question="Tỷ lệ nhiệm vụ đã báo cáo kết quả?",
        summary="tỷ lệ đã báo cáo kết quả: 33,0% (11/33 nhiệm vụ).",
        scope="Phạm vi: toàn bộ nhiệm vụ.",
        tags={"pmo_shape": "ratio"},
        rows=[{"reported_task_ratio": 0.33, "so_luong_count": 33}],
        columns=["reported_task_ratio", "so_luong_count"],
        ratio_breakdown=(
            RATIO_ROWS,
            "lead_department",
            "reported_task_ratio",
            "so_luong_count",
            "ban chủ trì",
        ),
    )


def test_a_ratio_pack_carries_the_denominators_and_flags_small_samples() -> None:
    pack = _ratio_pack()
    assert pack["ty_le_theo_nhom"]["theo_ban"][0] == {
        "ten": "Ban Pháp chế",
        "ty_le": "83,3%",
        "mau_so": 6,
    }
    # A 66,7% on 3 tasks is not news, and the model is told so by name.
    assert pack["nhom_mau_nho"] == ["PV Security"]


def test_the_ratio_chart_plots_the_ratio_column_highest_first() -> None:
    pack = _ratio_pack()
    chart = pa.ratio_chart_from_pack(
        pack, RATIO_ROWS, "lead_department", "reported_task_ratio", "so_luong_count"
    )
    assert chart is not None
    chart_rows, label, total_groups, small_samples = chart
    assert [row[pa.CHART_DIM_KEY] for row in chart_rows] == [
        "Ban Pháp chế",
        "PV Security",
        "Ban Thương mại",
    ]
    assert chart_rows[0]["reported_task_ratio"] == 0.8333
    assert (label, total_groups) == ("ban chủ trì", 3)
    # PV Security's 66,7% stands on 3 tasks; the caller says so under the chart.
    assert small_samples == 1


def test_tied_ratios_are_ordered_by_how_much_work_they_stand_on() -> None:
    """Nine departments at 100% is the live case: which eight get drawn must be
    decided by the denominator, not by the alphabet."""
    pack = _ratio_pack()
    rows = [
        {"lead_department": "Ban Z", "reported_task_ratio": 1.0, "so_luong_count": 2},
        {"lead_department": "Ban A", "reported_task_ratio": 1.0, "so_luong_count": 11},
        {"lead_department": "Ban M", "reported_task_ratio": 0.5, "so_luong_count": 40},
    ]
    chart_rows, _label, _total, small_samples = pa.ratio_chart_from_pack(
        pack, rows, "lead_department", "reported_task_ratio", "so_luong_count"
    )
    assert [row[pa.CHART_DIM_KEY] for row in chart_rows] == ["Ban A", "Ban Z", "Ban M"]
    assert small_samples == 1


def test_chart_rows_sum_to_the_answer_total() -> None:
    rows = pa.chart_rows_with_others(
        BREAKDOWN_27,
        value_key="n",
        dim_key="nhom",
        dim_label="ban chủ trì",
        top_n=8,
    )
    assert len(rows) == 9
    assert rows[-1]["nhom"] == "19 ban chủ trì còn lại"
    assert sum(row["n"] for row in rows) == sum(row["n"] for row in BREAKDOWN_27)


def test_chart_rows_do_not_aggregate_small_or_ratio_breakdowns() -> None:
    small = pa.chart_rows_with_others(
        BREAKDOWN_27[:9],
        value_key="n",
        dim_key="nhom",
        dim_label="ban chủ trì",
        top_n=8,
    )
    assert len(small) == 9
    assert "còn lại" not in small[-1]["nhom"]

    ratio = pa.chart_rows_with_others(
        [{"nhom": "Ban A", "rate": 0.9}, {"nhom": "Ban B", "rate": 0.8}, {"nhom": "Ban C", "rate": 0.7}],
        value_key="rate",
        dim_key="nhom",
        dim_label="ban chủ trì",
        top_n=2,
        is_ratio=True,
    )
    assert len(ratio) == 2
    assert "còn lại" not in ratio[-1]["nhom"]


def test_pmo_derived_chart_carries_deterministic_story_and_source(monkeypatch) -> None:
    import pmo_breakdown
    from request_context import RequestContext, request_context_scope
    from routers._query_pipeline import _resolve_postprocess_results

    breakdown_rows = [
        {"lead_department": "Ban A", "so_luong_count": 27},
        {"lead_department": "Ban B", "so_luong_count": 23},
        {"lead_department": "Ban C", "so_luong_count": 8},
        {"lead_department": "Ban D", "so_luong_count": 7},
    ]

    async def fake_fetch(**_kwargs):
        return breakdown_rows, "lead_department", "so_luong_count", "ban chủ trì"

    monkeypatch.setattr(pmo_breakdown, "fetch", fake_fetch)
    monkeypatch.setattr(pa.settings, "PMO_ANALYSIS_ENABLED", False)
    with request_context_scope(RequestContext(org_id="pmo_task_tracking")):
        _insight, charts = asyncio.run(
            _resolve_postprocess_results(
                question="Mỗi ban chủ trì đang phụ trách bao nhiêu nhiệm vụ?",
                sql="SELECT 65 AS so_luong_count",
                rows=[{"so_luong_count": 65, "ngay_cap_nhat": "2026-08-21"}],
                columns=["so_luong_count", "ngay_cap_nhat"],
                tables_used=["fact_dtl_obt_task"],
                planner={
                    "strategy": "deterministic",
                    "complexity": "low",
                    "rationale": "pmo_shape=scalar_count",
                },
            )
        )

    chart = charts[0]
    assert chart.takeaway == "Ban A và Ban B chiếm 77% số lượng nhiệm vụ (27+23 trong tổng 65)."
    assert chart.highlight == ["Ban A", "Ban B"]
    assert chart.reference == {"value": 16.25, "label": "Trung bình 16,3"}
    # The snapshot the answer itself carried, rendered the way the exported brief
    # renders it.
    assert chart.source_note == "Nguồn: fact_dtl_obt_task · số liệu đến 21/08/2026 · n = 65"


def test_pmo_flat_derived_chart_keeps_the_descriptive_title(monkeypatch) -> None:
    import pmo_breakdown
    from request_context import RequestContext, request_context_scope
    from routers._query_pipeline import _resolve_postprocess_results

    flat_rows = [
        {"lead_department": f"Ban {index}", "so_luong_count": 10}
        for index in range(6)
    ]

    async def fake_fetch(**_kwargs):
        return flat_rows, "lead_department", "so_luong_count", "ban chủ trì"

    monkeypatch.setattr(pmo_breakdown, "fetch", fake_fetch)
    monkeypatch.setattr(pa.settings, "PMO_ANALYSIS_ENABLED", False)
    with request_context_scope(RequestContext(org_id="pmo_task_tracking")):
        _insight, charts = asyncio.run(
            _resolve_postprocess_results(
                question="Mỗi ban chủ trì đang phụ trách bao nhiêu nhiệm vụ?",
                sql="SELECT 60 AS so_luong_count",
                rows=[{"so_luong_count": 60, "ngay_cap_nhat": "2026-08-21"}],
                columns=["so_luong_count", "ngay_cap_nhat"],
                tables_used=["fact_dtl_obt_task"],
                planner={
                    "strategy": "deterministic",
                    "complexity": "low",
                    "rationale": "pmo_shape=scalar_count",
                },
            )
        )

    chart = charts[0]
    assert chart.takeaway is None
    assert chart.title == "Phân bổ theo ban chủ trì"


def test_existing_pmo_breakdown_chart_carries_source_note(monkeypatch) -> None:
    from request_context import RequestContext, request_context_scope
    from routers._query_pipeline import _resolve_postprocess_results

    with request_context_scope(RequestContext(org_id="pmo_task_tracking")):
        _insight, charts = asyncio.run(
            _resolve_postprocess_results(
                question="Mỗi ban chủ trì đang phụ trách bao nhiêu nhiệm vụ?",
                sql="SELECT lead_department, so_luong_count FROM fact_dtl_obt_task",
                rows=[
                    {"lead_department": "Ban A", "so_luong_count": 27},
                    {"lead_department": "Ban B", "so_luong_count": 23},
                    {"lead_department": "Ban C", "so_luong_count": 8},
                    {"lead_department": "Ban D", "so_luong_count": 7},
                ],
                columns=["lead_department", "so_luong_count"],
                tables_used=["fact_dtl_obt_task"],
                planner={
                    "strategy": "deterministic",
                    "complexity": "low",
                    "rationale": "pmo_shape=count_by_dim",
                },
            )
        )

    assert charts
    # No date column, no PMO table behind this fixture: the source line drops the
    # period rather than printing filler the reader cannot check.
    assert charts[0].source_note == "Nguồn: fact_dtl_obt_task · n = 65"


def test_an_entity_summary_is_analysable_from_its_own_measures() -> None:
    pack = pa.build_fact_pack(
        question="Tổng hợp tình hình Ban Thương mại",
        summary="Tổng hợp Ban Thương mại: 24 nhiệm vụ; 5 nhiệm vụ quá hạn.",
        scope="Phạm vi: Ban Thương mại.",
        tags={"pmo_shape": "entity_summary"},
        rows=[
            {
                "lead_department": "Ban Thương mại",
                "so_luong_count": 24,
                "so_nhiem_vu_qua_han_count": 5,
                "so_nhiem_vu_chua_cap_nhat_count": 18,
            }
        ],
        columns=[
            "lead_department",
            "so_luong_count",
            "so_nhiem_vu_qua_han_count",
            "so_nhiem_vu_chua_cap_nhat_count",
        ],
    )
    assert pack is not None
    assert pack["doi_tuong"] == "Ban Thương mại"
    assert pack["phan_bo"]["theo_chi_so"] == [
        {"ten": "nhiệm vụ", "gia_tri": 24},
        {"ten": "nhiệm vụ quá hạn", "gia_tri": 5},
        {"ten": "nhiệm vụ chưa cập nhật trạng thái", "gia_tri": 18},
    ]
    chart = pa.chart_from_pack(pack)
    assert chart is not None and chart[1] == "chỉ số"


def _detail_rows_over_twelve_departments() -> list[dict[str, str]]:
    """31 hạng mục across 12 departments — the live "ý kiến tổ công tác" shape."""
    sizes = [7, 3, 3, 3, 3, 2, 2, 2, 2, 2, 1, 1]
    return [
        {"task_code": f"T{index}-{seq}", "lead_department": f"Ban {index:02d}"}
        for index, size in enumerate(sizes)
        for seq in range(size)
    ]


def test_a_derived_chart_draws_every_group_not_the_five_the_prompt_was_given() -> None:
    """The fact pack keeps five groups per distribution because a prompt has to
    stay short. A chart built from that slice showed 5 of 12 bars AND computed
    its takeaway share over the visible 19 instead of the real 31."""
    rows = _detail_rows_over_twelve_departments()
    pack = pa.build_fact_pack(
        question="Ý kiến tổ công tác cho các nhiệm vụ đầu tư",
        summary="Có 31 nhiệm vụ thành phần thuộc 19 nhiệm vụ.",
        scope="Phạm vi: nhóm Đầu tư.",
        tags={"pmo_shape": "detail"},
        rows=rows,
        columns=["task_code", "lead_department"],
    )
    assert pack is not None
    assert len(pack["phan_bo"]["theo_ban"]) == 5  # the prompt still gets the head

    chart = pa.chart_from_pack(pack, source_rows=rows)
    assert chart is not None
    chart_rows, dim_label, total_groups = chart
    assert (dim_label, total_groups) == ("ban chủ trì", 12)
    assert len(chart_rows) == 12
    # Reconciliation: the bars account for every hạng mục the answer counted.
    assert sum(row[pa.CHART_VALUE_KEY] for row in chart_rows) == len(rows)


def test_a_long_tail_is_folded_into_one_reconciled_row_instead_of_dropped() -> None:
    rows = [
        {"task_code": f"T{index}-{seq}", "lead_department": f"Ban {index:02d}"}
        for index, size in enumerate([40 - index for index in range(40)])
        for seq in range(size)
    ]
    pack = pa.build_fact_pack(
        question="Danh sách nhiệm vụ",
        summary="Có 820 nhiệm vụ thành phần.",
        scope="Phạm vi: toàn bộ.",
        tags={"pmo_shape": "detail"},
        rows=rows,
        columns=["task_code", "lead_department"],
    )
    assert pack is not None
    chart_rows, _label, total_groups = pa.chart_from_pack(pack, source_rows=rows)
    assert total_groups == 40
    assert len(chart_rows) == pa.CHART_VISIBLE + 1
    assert pa.is_aggregate_label(chart_rows[-1][pa.CHART_DIM_KEY])
    # Nothing disappears: the folded row carries what the bars above it do not.
    assert sum(row[pa.CHART_VALUE_KEY] for row in chart_rows) == len(rows)
