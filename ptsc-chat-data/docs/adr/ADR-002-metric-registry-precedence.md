# ADR-002: Metric Registry as single source of truth with 3-level precedence

- **Status:** Accepted
- **Date:** 2026-05-17 (codified retroactively; established during template enrichment v2)
- **Deciders:** Brian Nguyen

## Context

KPI formulas (`revenue_recognized`, `spi`, `pipeline_coverage`, etc.) are touched by many parts of the system: the SQL planner picks deterministic templates, the LLM SQL fallback needs them as prompt context, the insight generator labels columns, the schema validator checks `ALLOWED_TABLES`, and tenants may want to override a formula for their reporting style.

Initially these definitions lived in a hardcoded Python `REGISTRY` dict (`backend/metadata_registry.py`). When we shipped the multi-industry template initiative, each template needed its own metric catalog — `heavy_industry/metrics.yml`, `commerce_logistics/metrics.yml`, `real_estate_services/metrics.yml`. A shared **VAS TT200 overlay** added 5 cross-template accounting metrics. Tenants started asking for **per-org formula overrides** (different definition of "revenue" or "margin" by accounting policy).

Without a clear precedence order, "what is the active formula for `revenue_recognized` for org X right now?" became unanswerable, and silent precedence inversions caused several hard-to-debug regressions.

## Decision

The runtime metric resolution lives in `backend/metric_registry.py` and applies a strict **4-level precedence** (highest wins):

1. **DB semantic override** — `tenant_semantic_overrides` table (loaded via `semantic_overrides.load_latest_override(org_id)`)
2. **File-based tenant override** — YAML in tenant-overrides directory (loaded via `tenant_overrides.load_override_payload(org_id)`)
3. **Template YAML** — `templates/<industry>/metrics.yml`, merged with `templates/_shared/vas_metrics.yml` (template-level wins on name collision so shared VAS metrics don't override an industry-specific metric of the same name)
4. **Legacy hardcoded `REGISTRY`** in `metadata_registry.py` (lowest precedence; preserved for backwards compatibility)

Three runtime entry points read this stack:

- `load_template_metrics(template_name)` — name → SQL expression map (LRU-cached)
- `load_template_metric_records(template_name)` — full metadata (label, description, grain, owner, tags, aliases) for UI
- `load_effective_metric_records(org_id=...)` — merged records with override flag, for the metric catalog UI
- `get_effective_metrics(org_id=...)` — final `dict[str, MetricSpec]` used by the SQL planner

All LRU caches are registered with `cache.register_lru_clear_hook(...)` so `bump_org_cache_version(org_id)` cascades into a metric-registry flush. This pairs with ADR-001.

## Consequences

**Positive:**
- One canonical answer to "what formula is active for org X" — the resolution function returns it
- Tenants can override formulas without forking the template
- The VAS overlay can ship 5 shared metrics without breaking industry-specific ones
- Schema validator (`semantic.ALLOWED_TABLES`) and planner share the same source of truth, so adding a new metric in YAML doesn't require code change in both

**Negative / cost:**
- 4 layers means 4 places to look when debugging "why is this formula wrong?". Mitigation: `load_effective_metric_records` returns an `overridden: bool` flag.
- Hardcoded `REGISTRY` at the bottom is dead weight for new metrics. We accept it for backwards compat; new metrics go in YAML.
- LRU cache + hook plumbing adds indirection; clearing requires bumping the org cache version (ADR-001).

**Neutral / future work:**
- A diagnostic endpoint `GET /api/orgs/{id}/metrics/effective` showing the resolved layer for each metric would speed up debugging. Not yet built.
- Migrating hardcoded `REGISTRY` entries into a template-level "default" YAML would let us delete `metadata_registry.py`. Defer until a fork-and-burn need arises.

## Alternatives considered

1. **Single hardcoded REGISTRY only** — what we started with. Doesn't scale to 3 templates × N tenants.
2. **YAML only, no Python REGISTRY** — would force migration of inherited definitions; risky during template v2 shipping.
3. **DB-only metrics catalog** — every metric lives in `tenant_semantic_overrides`. Rejected: makes new-tenant provisioning heavy and template forking impossible.
4. **Inverted precedence (template wins over tenant override)** — rejected. Tenants must be able to fix incorrect inherited formulas without a code release.

## References

- `backend/metric_registry.py` — implementation
- `backend/metadata_registry.py` — legacy hardcoded `REGISTRY` + `MetricSpec` dataclass
- `backend/semantic_overrides.py` — DB-level override loader
- `backend/tenant_overrides.py` — file-level override loader
- `templates/{heavy_industry,commerce_logistics,real_estate_services}/metrics.yml`
- `templates/_shared/vas_metrics.yml`
- Related: ADR-001 (cache invalidation), ADR-003 (templates as source of truth)
