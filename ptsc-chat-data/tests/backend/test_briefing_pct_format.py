"""Briefing KPI percent rendering — #7c of docs/audit/durability-class-sweep-2026-07-02.md.

Briefing KPI SQL emits 0–1 fractions; the digest table must render ratio/percentage
metrics as a percent (e.g. "75.00%") so it matches the chat surface — before this the
formatter was metric-blind and showed "0.7500" for the same KPI the chat showed "75%".
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from briefing_engine import _format_metric_value, _kpi_table_markdown


def test_ratio_and_percentage_metrics_render_as_percent():
    # _rate → ratio family; _pct → percentage family. Both emit 0–1 in briefing SQL.
    assert _format_metric_value("on_time_delivery_pct", 0.75) == "75.00%"
    assert _format_metric_value("gross_margin_pct", 0.40) == "40.00%"
    assert _format_metric_value("defect_rate", 0.05) == "5.00%"
    assert _format_metric_value("conversion_rate", 0.123) == "12.30%"


def test_already_scaled_value_is_not_double_scaled():
    # The ≤1.5 guard mirrors units.py: an already-0–100 value stays put, not ×100 again.
    assert _format_metric_value("on_time_delivery_pct", 92.0) == "92.00%"


def test_currency_and_count_metrics_unchanged():
    # Non-ratio metrics keep the existing _format_value behavior (no percent sign).
    assert _format_metric_value("aov", 250000) == "250,000"
    assert _format_metric_value("units_sold", 1234) == "1,234"
    assert _format_metric_value("on_time_delivery_pct", None) == "N/A"


def test_kpi_table_renders_percent_not_raw_fraction():
    snapshots = [{
        "name": "on_time_delivery_pct",
        "label": "Tỷ lệ giao hàng đúng hạn",
        "value": 0.75,
        "prior_value": 0.68,
        "delta_pct": 0.10,
        "data_as_of": "2026-06-30",
    }]
    md = _kpi_table_markdown(snapshots)
    assert "75.00%" in md
    assert "68.00%" in md
    assert "0.7500" not in md  # the divergence this fixes
