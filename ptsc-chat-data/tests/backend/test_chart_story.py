"""Deterministic chart-story and presentation-contract tests."""
from __future__ import annotations

import sys
from pathlib import Path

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
