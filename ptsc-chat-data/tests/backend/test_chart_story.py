"""Deterministic chart-story and presentation-contract tests."""
from __future__ import annotations

import sys
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def test_chart_config_new_fields_default_to_none() -> None:
    from schemas import ChartConfig

    chart = ChartConfig(
        type="bar",
        x_key="nhom",
        y_keys=["so_luong_count"],
        title="T",
        description="D",
        colors=["#1"],
    )
    assert chart.orientation is None
    assert chart.takeaway is None
    assert chart.highlight is None
    assert chart.reference is None
    assert chart.source_note is None


ROWS_CONC = [
    {"nhom": "Ban A", "n": 27},
    {"nhom": "Ban B", "n": 23},
    {"nhom": "Ban C", "n": 8},
    {"nhom": "Ban D", "n": 7},
]


def test_concentration_names_both_leaders_and_their_share() -> None:
    from chart_story import build_story

    takeaway, highlight, reference = build_story(
        ROWS_CONC,
        x_key="nhom",
        y_key="n",
        dim_label="ban chủ trì",
        metric_label="số hạng mục",
    )
    assert takeaway == "Ban A và Ban B chiếm 77% số hạng mục (27+23 trong tổng 65)."
    assert highlight == ["Ban A", "Ban B"]
    assert reference == {"value": 16.25, "label": "Trung bình 16,3"}


def test_flat_distribution_has_no_story() -> None:
    from chart_story import build_story

    rows = [{"nhom": f"Ban {i}", "n": 10} for i in range(6)]
    takeaway, highlight, _ = build_story(
        rows,
        x_key="nhom",
        y_key="n",
        dim_label="ban",
        metric_label="số hạng mục",
    )
    assert takeaway is None
    assert highlight == []


def test_every_number_in_the_takeaway_comes_from_the_rows() -> None:
    from chart_story import build_story

    takeaway, _, _ = build_story(
        ROWS_CONC,
        x_key="nhom",
        y_key="n",
        dim_label="ban chủ trì",
        metric_label="số hạng mục",
    )
    assert takeaway is not None
    assert set(re.findall(r"\d+(?:[.,]\d+)?", takeaway)) <= {"27", "23", "8", "7", "50", "65", "77"}


def test_time_series_story_uses_first_and_last_points() -> None:
    from chart_story import build_story

    takeaway, highlight, reference = build_story(
        [
            {"period": "T1", "n": 10},
            {"period": "T2", "n": 12},
            {"period": "T3", "n": 14},
        ],
        x_key="period",
        y_key="n",
        dim_label="kỳ",
        metric_label="số hạng mục",
        is_time_axis=True,
    )
    assert takeaway == "Tăng từ 10 lên 14 qua 3 kỳ."
    assert highlight == []
    assert reference is None


def test_ratio_story_highlights_the_maximum() -> None:
    from chart_story import build_story

    takeaway, highlight, reference = build_story(
        [
            {"nhom": "Ban A", "rate": 0.8},
            {"nhom": "Ban B", "rate": 0.4},
            {"nhom": "Ban C", "rate": 0.2},
        ],
        x_key="nhom",
        y_key="rate",
        dim_label="ban",
        metric_label="tỷ lệ hoàn thành",
        is_ratio=True,
    )
    assert takeaway == "Ban A cao nhất 80%, gấp 1,7 lần trung bình 47%."
    assert highlight == ["Ban A"]
    assert reference is None


def test_leader_story_is_used_after_concentration_rule_does_not_match() -> None:
    from chart_story import build_story

    takeaway, highlight, _ = build_story(
        [{"nhom": "Ban A", "n": 20}, {"nhom": "Ban B", "n": 10}]
        + [{"nhom": f"Ban {letter}", "n": 10} for letter in "CDEFGH"],
        x_key="nhom",
        y_key="n",
        dim_label="ban",
        metric_label="số hạng mục",
    )
    assert takeaway == "Ban A dẫn đầu với 20, gấp 2,0 lần Ban B."
    assert highlight == ["Ban A"]


def test_story_is_safe_on_empty_single_invalid_and_non_numeric_rows() -> None:
    from chart_story import build_story

    for rows in ([], [{"nhom": "Ban A", "n": 3}], [{"nhom": "Ban A", "n": "không có"}, {"nhom": "Ban B", "n": None}]):
        assert build_story(
            rows,
            x_key="nhom",
            y_key="n",
            dim_label="ban",
            metric_label="số hạng mục",
        ) == (None, [], None)


# --- Rows that stand for many groups at once ----------------------------------

ROWS_WITH_OTHERS = [
    {"nhom": "Ban A", "n": 28},
    {"nhom": "Ban B", "n": 27},
    {"nhom": "Ban C", "n": 24},
    {"nhom": "Ban D", "n": 22},
    {"nhom": "19 ban chủ trì còn lại", "n": 264},
]


def test_an_aggregate_row_can_never_be_a_leader() -> None:
    """A top-8 chart puts "19 ban còn lại" on the biggest bar. Reading that bar
    as a finding ("19 ban còn lại dẫn đầu") describes where the chart was cut,
    not the business."""
    from chart_story import build_story

    takeaway, highlight, reference = build_story(
        ROWS_WITH_OTHERS,
        x_key="nhom",
        y_key="n",
        dim_label="ban chủ trì",
        metric_label="số hạng mục",
        aggregate_labels=["19 ban chủ trì còn lại"],
    )
    assert takeaway is None
    assert "19 ban chủ trì còn lại" not in highlight
    # The mean of the drawn bars is the mean of the leaders, and the line says
    # "Trung bình" — so a truncated chart gets no line at all.
    assert reference is None


def test_the_share_is_still_taken_over_the_whole_population() -> None:
    """Excluding the aggregate row from the ranking must not shrink the total the
    percentage is taken over, or the chart would overstate every leader."""
    from chart_story import build_story

    rows = [
        {"nhom": "Ban A", "n": 60},
        {"nhom": "Ban B", "n": 30},
        {"nhom": "3 ban chủ trì còn lại", "n": 10},
    ]
    takeaway, highlight, _reference = build_story(
        rows,
        x_key="nhom",
        y_key="n",
        dim_label="ban chủ trì",
        metric_label="số hạng mục",
        aggregate_labels=["3 ban chủ trì còn lại"],
    )
    assert takeaway == "Ban A và Ban B chiếm 90% số hạng mục (60+30 trong tổng 100)."
    assert highlight == ["Ban A", "Ban B"]


def test_aggregate_label_is_recognised_by_the_module_that_writes_it() -> None:
    from pmo_analysis import chart_rows_with_others, is_aggregate_label

    rows = [{"d": f"Ban {i}", "n": 30 - i} for i in range(12)]
    chart_rows = chart_rows_with_others(
        rows, value_key="n", dim_key="d", dim_label="ban chủ trì", top_n=8
    )
    assert sum(row["n"] for row in chart_rows) == sum(row["n"] for row in rows)
    assert [row["d"] for row in chart_rows if is_aggregate_label(row["d"])] == [
        "4 ban chủ trì còn lại"
    ]
    assert not is_aggregate_label("Ban Thương mại")
