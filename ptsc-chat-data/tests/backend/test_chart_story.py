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
    assert takeaway == "Ban A và Ban B chiếm 77% số hạng mục (27+23/65)."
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
