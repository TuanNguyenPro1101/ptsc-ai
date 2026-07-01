from __future__ import annotations

import functools
from dataclasses import asdict
from pathlib import Path
import re
from typing import Any

from cache import register_lru_clear_hook
from config import settings
from metadata_registry import REGISTRY, MetricSpec
from request_context import get_current_org_id
from tenant_overrides import load_override_payload

_TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"
_SHARED_VAS_METRICS_YML = _TEMPLATES_DIR / "_shared" / "vas_metrics.yml"

# Shared VAS metrics that are NOT production-ready and must be hidden from ALL
# templates until fixed. doanh_thu_vas_vs_dieu_hanh promises a VAS-vs-operational
# comparison but its SQL returns only the VAS leg — the :ops_revenue_sql binding
# is unimplemented for every industry (not just mechanical). Hidden everywhere
# until the per-industry operational basis is wired in. See docs/template-enrichment.
_VAS_METRICS_NOT_READY = {"doanh_thu_vas_vs_dieu_hanh"}


@functools.lru_cache(maxsize=1)
def _load_shared_vas_records() -> list[dict[str, Any]]:
    """Load shared VAS metrics from templates/_shared/vas_metrics.yml.

    Returns [] if VAS overlay is disabled, YAML is missing, or pyyaml is absent.
    """
    if not getattr(settings, "ENABLE_VAS_OVERLAY", True):
        return []
    try:
        import yaml  # type: ignore
    except ImportError:
        return []
    if not _SHARED_VAS_METRICS_YML.exists():
        return []
    try:
        with _SHARED_VAS_METRICS_YML.open(encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except Exception:
        return []
    records: list[dict[str, Any]] = []
    for metric in (data or {}).get("metrics", []):
        name = str(metric.get("name") or "").strip()
        if not name:
            continue
        if name in _VAS_METRICS_NOT_READY:
            continue  # incomplete metric: ops_revenue_sql binding unimplemented — hidden until fixed
        records.append(
            {
                "name": name,
                "label": str(metric.get("label") or name).strip(),
                "description": str(metric.get("description") or "").strip(),
                "formula_expression": str((metric.get("formula") or {}).get("expression") or "").strip(),
                "grain": str(metric.get("grain") or "").strip(),
                "owner": str(metric.get("owner") or "").strip(),
                "tags": [str(t).strip() for t in (metric.get("tags") or []) if str(t).strip()],
                "aliases": [str(a).strip() for a in (metric.get("aliases") or []) if str(a).strip()],
                "overridden": False,
                "shared": True,
                "category": str(metric.get("category") or "").strip(),
                "approval_status": str(metric.get("approval_status") or "").strip(),
                "version": str(metric.get("version") or "").strip(),
                "source_tables": [str(t).strip() for t in (metric.get("source_tables") or []) if str(t).strip()],
                "last_reviewed": str(metric.get("last_reviewed") or "").strip(),
                "approved_by": str(metric.get("approved_by") or "").strip(),
            }
        )
    return records


@functools.lru_cache(maxsize=1)
def _known_templates() -> frozenset[str]:
    """Industry slugs that have a template definition on disk (excludes _shared).

    Derived from the templates/ directory so a newly added template is picked up
    automatically — a hardcoded list silently routed it to the heavy_industry
    fallback (e.g. mechanical_manufacturing was missing here, so its workspaces
    ran against the heavy_industry schema and every query hit a missing table).
    """
    fallback = frozenset(
        {"heavy_industry", "commerce_logistics", "real_estate_services", "mechanical_manufacturing"}
    )
    try:
        discovered = frozenset(
            p.name
            for p in _TEMPLATES_DIR.iterdir()
            if p.is_dir() and not p.name.startswith("_") and (p / "metrics.yml").exists()
        )
        return discovered or fallback
    except Exception:
        return fallback


def get_current_org_template() -> str:
    """Return the industry template slug for the current request context.

    Reads from request_context.get_current_org_id() → looks up orgs.industry
    when that module is available. Falls back to 'heavy_industry' only when
    org_id is genuinely absent (unauthenticated / default context).
    """
    import logging as _logging
    _log = _logging.getLogger(__name__)

    known = _known_templates()
    org_id = get_current_org_id()
    if org_id in known:
        return org_id
    if not org_id:
        return "heavy_industry"
    try:
        from org_store import get_org

        # Only need industry — skip the trial_query_count DB round-trip (this runs
        # ~8×/request via the various builders/planner paths).
        org = get_org(org_id, include_trial_count=False)
        industry = str((org or {}).get("industry") or "").strip()
        # "default" pilot org: use org.industry if set, fallback heavy_industry
        if not industry and org_id == "default":
            return "heavy_industry"
        if industry in known:
            return industry
        if industry:
            _log.warning(
                "get_current_org_template: org_id=%s has unknown industry=%r, "
                "falling back to heavy_industry. Add template to templates/ dir.",
                org_id, industry,
            )
    except Exception as exc:
        _log.error(
            "get_current_org_template: failed to resolve industry for org_id=%s (%s), "
            "falling back to heavy_industry — queries may return wrong data.",
            org_id, exc,
        )
    return "heavy_industry"


@functools.lru_cache(maxsize=8)
def load_template_metrics(template_name: str) -> dict[str, str]:
    """Load KPI name → SQL expression from templates/<name>/metrics.yml.

    Returns an empty dict if the template or YAML file is missing, so callers
    can fall back gracefully without crashing.
    """
    try:
        import yaml  # type: ignore
    except ImportError:
        return {}

    yml_path = _TEMPLATES_DIR / template_name / "metrics.yml"
    if not yml_path.exists():
        return {}

    try:
        with yml_path.open(encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except Exception:
        return {}

    result: dict[str, str] = {}
    for metric in (data or {}).get("metrics", []):
        name = str(metric.get("name") or "").strip()
        expr = str((metric.get("formula") or {}).get("expression") or "").strip()
        if name and expr:
            result[name] = expr
    # Phase 2: merge shared VAS metrics (template-level wins on name collision)
    for shared in _load_shared_vas_records():
        name = str(shared.get("name") or "").strip()
        expr = str(shared.get("formula_expression") or "").strip()
        if name and expr and name not in result:
            result[name] = expr
    return result


@functools.lru_cache(maxsize=8)
def load_template_metric_records(template_name: str) -> list[dict[str, Any]]:
    try:
        import yaml  # type: ignore
    except ImportError:
        return []

    yml_path = _TEMPLATES_DIR / template_name / "metrics.yml"
    if not yml_path.exists():
        return []

    try:
        with yml_path.open(encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except Exception:
        return []

    records: list[dict[str, Any]] = []
    for metric in (data or {}).get("metrics", []):
        name = str(metric.get("name") or "").strip()
        if not name:
            continue
        if name in _VAS_METRICS_NOT_READY:
            continue  # incomplete metric: ops_revenue_sql binding unimplemented — hidden until fixed
        records.append(
            {
                "name": name,
                "label": str(metric.get("label") or name).strip(),
                "description": str(metric.get("description") or "").strip(),
                "formula_expression": str((metric.get("formula") or {}).get("expression") or "").strip(),
                "grain": str(metric.get("grain") or "").strip(),
                "owner": str(metric.get("owner") or "").strip(),
                "tags": [str(item).strip() for item in (metric.get("tags") or []) if str(item).strip()],
                "aliases": [str(item).strip() for item in (metric.get("aliases") or []) if str(item).strip()],
                "overridden": False,
                "approval_status": str(metric.get("approval_status") or "").strip(),
                "version": str(metric.get("version") or "").strip(),
                "source_tables": [str(t).strip() for t in (metric.get("source_tables") or []) if str(t).strip()],
                "last_reviewed": str(metric.get("last_reviewed") or "").strip(),
                "approved_by": str(metric.get("approved_by") or "").strip(),
            }
        )
    return records


# Register LRU clear hooks so bump_org_cache_version() flushes template caches.
register_lru_clear_hook(load_template_metrics.cache_clear)
register_lru_clear_hook(load_template_metric_records.cache_clear)
register_lru_clear_hook(_load_shared_vas_records.cache_clear)


def _org_memory_formula_overrides(org_id: str) -> dict[str, str]:
    """Approved org_memory metric_definition formula overrides {KPI name -> SQL formula}.

    Moat #2 SSoT: the tenant's curated dictionary is the single source for metric formula
    overrides. Fail-open — the metric catalog is on the SQL-prompt path, so an unreachable
    control-plane store must degrade to 'no override', never raise.
    """
    try:
        from org_memory_store import get_approved

        out: dict[str, str] = {}
        for entry in get_approved(tenant_id=org_id, category="metric_definition"):
            formula = str(entry.get("formula_expression") or "").strip()
            name = str(entry.get("value") or "").strip()
            if formula and name:
                out[name] = formula
        return out
    except Exception:
        return {}


def load_effective_metric_records(
    *,
    org_id: str | None = None,
    template_name: str | None = None,
) -> list[dict[str, Any]]:
    resolved_org = str(org_id or get_current_org_id() or "").strip() or "default"
    resolved_template = str(template_name or get_current_org_template()).strip() or "heavy_industry"
    base_records = list(load_template_metric_records(resolved_template))
    # Shared VAS metrics (Phase 2) — appended to every template when enabled.
    # Template-level metric of the same name takes precedence (already in base_records).
    # Not-ready VAS metrics are filtered centrally in _load_shared_vas_records().
    base_names = {str(r.get("name") or "").strip() for r in base_records}
    for shared in _load_shared_vas_records():
        if str(shared.get("name") or "").strip() not in base_names:
            base_records.append(shared)
    overrides = ((load_override_payload(resolved_org).get("metrics") or {}) if resolved_org else {})

    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for base in base_records:
        item = dict(base)
        override = dict(overrides.get(base["name"]) or {})
        if override:
            for field in ("label", "description", "formula_expression", "grain", "owner", "approved_by", "approved_at"):
                if override.get(field) is not None:
                    item[field] = override.get(field)
            for field in ("tags", "aliases"):
                if override.get(field) is not None:
                    item[field] = [str(value).strip() for value in (override.get(field) or []) if str(value).strip()]
            item["overridden"] = True
        merged.append(item)
        seen.add(base["name"])

    for name, override in sorted(overrides.items()):
        if name in seen:
            continue
        merged.append(
            {
                "name": name,
                "label": str(override.get("label") or name).strip(),
                "description": str(override.get("description") or "").strip(),
                "formula_expression": str(override.get("formula_expression") or "").strip(),
                "grain": str(override.get("grain") or "").strip(),
                "owner": str(override.get("owner") or "").strip(),
                "tags": [str(value).strip() for value in (override.get("tags") or []) if str(value).strip()],
                "aliases": [str(value).strip() for value in (override.get("aliases") or []) if str(value).strip()],
                "overridden": True,
            }
        )

    # Moat #2 SSoT: approved org_memory metric formulas win over file-YAML overrides.
    org_memory_formulas = _org_memory_formula_overrides(resolved_org)
    if org_memory_formulas:
        for item in merged:
            formula = org_memory_formulas.get(str(item.get("name") or "").strip())
            if formula:
                item["formula_expression"] = formula
                item["overridden"] = True

    return merged


def get_effective_metrics(org_id: str | None = None) -> dict[str, MetricSpec]:
    """C4.2 — Return merged metric dict with 3-level precedence.

    Precedence (highest first):
      1. DB semantic override (tenant_semantic_overrides, via semantic_overrides.py)
      2. File-based override (tenant_overrides YAML, legacy / UI edits)
      3. Template YAML (metrics.yml)
      4. Legacy hardcoded REGISTRY (lowest)

    Result is a plain dict keyed by metric name. Not LRU-cached at this level
    because the inputs depend on runtime state; cache invalidation is handled
    by bump_org_cache_version which clears load_template_metrics / load_template_metric_records.
    """
    resolved_org = str(org_id or get_current_org_id() or "").strip() or "default"
    resolved_template = get_current_org_template()

    # Start from the hardcoded registry (lowest precedence)
    result: dict[str, MetricSpec] = dict(REGISTRY.metric_by_name)

    # Layer 2: template YAML expressions
    for name, expr in load_template_metrics(resolved_template).items():
        existing = result.get(name)
        if existing:
            result[name] = MetricSpec(
                metric=existing.metric,
                source_table=existing.source_table,
                expression=expr,
                default_aggregation=existing.default_aggregation,
                date_field=existing.date_field,
                grain=existing.grain,
                supported_dimensions=existing.supported_dimensions,
            )
        else:
            import re as _re
            match = _re.search(r"\bFROM\s+([A-Za-z_][A-Za-z0-9_]*)", expr, flags=_re.IGNORECASE)
            result[name] = MetricSpec(
                metric=name,
                source_table=match.group(1) if match else "",
                expression=expr,
                default_aggregation="sum",
                date_field=None,
                grain=[],
                supported_dimensions=[],
            )

    # Layer 3: file-based overrides (formula_expression only)
    file_metrics = load_override_payload(resolved_org).get("metrics") or {}
    for name, override in file_metrics.items():
        expr = str((override or {}).get("formula_expression") or "").strip()
        if not expr:
            continue
        existing = result.get(name)
        if existing:
            result[name] = MetricSpec(
                metric=existing.metric,
                source_table=existing.source_table,
                expression=expr,
                default_aggregation=existing.default_aggregation,
                date_field=existing.date_field,
                grain=existing.grain,
                supported_dimensions=existing.supported_dimensions,
            )

    # Layer 1 (highest): DB semantic overrides
    try:
        from semantic_overrides import load_latest_override
        db_override = load_latest_override(resolved_org)
        for name, override in (db_override.get("metrics") or {}).items():
            expr = str((override or {}).get("expression") or "").strip()
            if not expr:
                continue
            existing = result.get(name)
            if existing:
                result[name] = MetricSpec(
                    metric=existing.metric,
                    source_table=existing.source_table,
                    expression=expr,
                    default_aggregation=existing.default_aggregation,
                    date_field=existing.date_field,
                    grain=existing.grain,
                    supported_dimensions=existing.supported_dimensions,
                )
    except Exception:
        pass

    return result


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
    # Only seed from the static heavy_industry REGISTRY when the current request
    # context is for heavy_industry.  For all other templates the base is empty
    # so that their LLM prompt only sees the template-specific + VAS metrics
    # (loaded below via load_effective_metric_records), never the heavy ones.
    current_template = get_current_org_template()
    if current_template == "heavy_industry":
        catalog: dict[str, dict[str, Any]] = {
            name: {
                "source_table": spec.source_table,
                "expression": spec.expression,
                "date_field": spec.date_field,
                "grain": spec.grain,
                "supported_dimensions": spec.supported_dimensions,
            }
            for name, spec in sorted(REGISTRY.metric_by_name.items())
        }
    else:
        catalog = {}
    for item in load_effective_metric_records():
        name = str(item.get("name") or "").strip()
        expression = str(item.get("formula_expression") or "").strip()
        if not name or not expression:
            continue
        existing = catalog.get(name, {})
        source_table = str(existing.get("source_table") or "").strip()
        if not source_table:
            match = re.search(r"\bFROM\s+([A-Za-z_][A-Za-z0-9_]*)", expression, flags=re.IGNORECASE)
            source_table = match.group(1) if match else ""
        grain = item.get("grain") or existing.get("grain") or []
        if isinstance(grain, str):
            grain = [grain] if grain else []
        catalog[name] = {
            "source_table": source_table,
            "expression": expression,
            "date_field": existing.get("date_field"),
            "grain": grain,
            "supported_dimensions": existing.get("supported_dimensions") or [],
            "label": item.get("label") or name,
            "description": item.get("description") or "",
        }
    return catalog


def effective_metric_names() -> frozenset[str]:
    """Return the template-scoped set of metric names for the current request.

    Use this instead of REGISTRY.metric_by_name for has_metric_kpi checks so
    that non-heavy templates don't incorrectly treat heavy-only KPIs (e.g.
    'revenue', 'profit') as known metrics.
    """
    return frozenset(metric_prompt_catalog().keys())


def allowed_metric_names() -> set[str]:
    return set(REGISTRY.metric_by_name.keys()) | {
        str(item.get("name") or "").strip()
        for item in load_effective_metric_records()
        if str(item.get("name") or "").strip()
    }
