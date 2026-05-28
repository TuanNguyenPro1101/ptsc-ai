from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from briefing_defaults import DEFAULT_METRIC_NAMES, METRIC_SPECS, render_sql

_RENDER_PAYLOAD = {
    "start_date": "2026-05-01",
    "end_date": "2026-05-08",
    "comparison_start": "2026-04-24",
    "comparison_end": "2026-05-01",
    "anchor_date": "2026-05-08",
}
from metric_registry import load_template_metric_records


def _normalize_label(value: str) -> str:
    cleaned = re.sub(r"\([^)]*\)", "", str(value or ""))
    cleaned = cleaned.replace("—", "-")
    cleaned = cleaned.split("-", 1)[0]
    cleaned = re.sub(r"\s+", " ", cleaned).strip().casefold()
    return cleaned


def _compact_label(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def test_briefing_metric_specs_reconcile_with_canonical_templates() -> None:
    canonical_by_metric: dict[str, dict[str, object]] = {}
    for template_name in DEFAULT_METRIC_NAMES:
        for record in load_template_metric_records(template_name):
            name = str(record.get("name") or "").strip()
            if name:
                canonical_by_metric[name] = record

    for metric_name, spec in METRIC_SPECS.items():
        record = canonical_by_metric.get(metric_name)
        assert record is not None, f"{metric_name}: missing from template metrics.yml"

        canonical_label = _normalize_label(str(record.get("label") or ""))
        briefing_label = _normalize_label(spec.label)
        raw_canonical_label = _compact_label(str(record.get("label") or ""))
        raw_briefing_label = _compact_label(spec.label)
        assert canonical_label and briefing_label, f"{metric_name}: labels must be non-empty"
        assert (
            canonical_label in briefing_label
            or briefing_label in canonical_label
            or raw_canonical_label in raw_briefing_label
            or raw_briefing_label in raw_canonical_label
        ), (
            f"{metric_name}: label drift between briefing spec '{spec.label}' "
            f"and canonical '{record.get('label')}'"
        )

        canonical_tables = {str(item).strip() for item in (record.get("source_tables") or []) if str(item).strip()}
        briefing_tables = set(spec.source_tables)
        assert canonical_tables, f"{metric_name}: canonical source_tables missing"
        assert briefing_tables, f"{metric_name}: briefing source_tables missing"
        assert canonical_tables & briefing_tables, (
            f"{metric_name}: source_tables drift between briefing {sorted(briefing_tables)} "
            f"and canonical {sorted(canonical_tables)}"
        )


def test_briefing_default_metric_sets_only_reference_reconciled_metrics() -> None:
    for template_name, metric_names in DEFAULT_METRIC_NAMES.items():
        canonical_names = {
            str(record.get("name") or "").strip()
            for record in load_template_metric_records(template_name)
            if str(record.get("name") or "").strip()
        }
        for metric_name in metric_names:
            assert metric_name in METRIC_SPECS, f"{template_name}: missing briefing spec for {metric_name}"
            assert metric_name in canonical_names, f"{template_name}: {metric_name} missing from metrics.yml"


def test_briefing_round_is_postgres_safe(monkeypatch) -> None:
    """Postgres has no round(double precision, integer); after the connector's
    central adapt step every two-arg ROUND must carry exactly one ::numeric cast.
    Existing API tests run on SQLite (render_sql strips ::numeric) so they cannot
    catch this. Regression for the revenue_net/aov/revpar miss + the sss_growth
    double-cast. (See also the live-Postgres lane in test_postgres_sql_path.py.)"""
    import config
    from sql_dialect import postgres_round_to_numeric

    monkeypatch.setattr(config.settings, "DATA_CONNECTOR", "postgres", raising=False)
    for metric_name, spec in METRIC_SPECS.items():
        adapted = postgres_round_to_numeric(render_sql(spec.value_sql, _RENDER_PAYLOAD))
        assert adapted.count("ROUND(") == adapted.count("::numeric"), (
            f"{metric_name}: after adapt every ROUND() must carry one ::numeric cast "
            f"(found {adapted.count('ROUND(')} ROUND vs {adapted.count('::numeric')} ::numeric)"
        )


def test_briefing_value_sql_parens_balanced() -> None:
    """value_sql must have balanced parentheses in BOTH render dialects. The
    sss_growth metric shipped with a stray `, 0)` (depth -1) that only surfaced
    when its real_estate briefing actually ran on Postgres — guard it in the
    default suite where no DB is needed."""
    import config

    for mode in ("sqlite", "postgres"):
        config.settings.DATA_CONNECTOR = mode
        for metric_name, spec in METRIC_SPECS.items():
            rendered = render_sql(spec.value_sql, _RENDER_PAYLOAD)
            depth = sum((c == "(") - (c == ")") for c in rendered)
            assert depth == 0, f"{metric_name} ({mode}): unbalanced parens (depth {depth})"
