from __future__ import annotations

from dataclasses import asdict
from typing import Any

from metadata_registry import REGISTRY, MetricSpec


def legacy_kpi_definitions() -> dict[str, str]:
    return {
        name: spec.expression
        for name, spec in sorted(REGISTRY.metric_by_name.items())
    }


def get_metric_spec(metric: str) -> MetricSpec | None:
    return REGISTRY.metric_by_name.get(str(metric or "").strip().lower())


def metric_catalog() -> dict[str, dict[str, Any]]:
    return {
        name: asdict(spec)
        for name, spec in sorted(REGISTRY.metric_by_name.items())
    }


def metric_prompt_catalog() -> dict[str, dict[str, Any]]:
    return {
        name: {
            "source_table": spec.source_table,
            "expression": spec.expression,
            "date_field": spec.date_field,
            "grain": spec.grain,
            "supported_dimensions": spec.supported_dimensions,
        }
        for name, spec in sorted(REGISTRY.metric_by_name.items())
    }


def allowed_metric_names() -> set[str]:
    return set(REGISTRY.metric_by_name.keys())
