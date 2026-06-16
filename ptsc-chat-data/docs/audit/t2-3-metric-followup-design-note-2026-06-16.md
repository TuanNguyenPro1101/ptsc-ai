# T2-3 design note — metric-followup for pilot templates

Date: 2026-06-16

Context:
- `_apply_metric_followup_to_fallback()` works for heavy_industry because many follow-up metrics are dimension-compatible with the previous scope.
- The naive pilot fix ("union `TEMPLATE_KPI_KEYWORDS` into metric detection") was reverted because it grafted a new metric onto an incompatible prior dimension.

Why the naive union is wrong:
- Topic switch bug: a fresh question like "OEE theo ngày..." must plan from scratch, not inherit a prior customer scope.
- Semantic mismatch: pilot metrics are not universally valid across dimensions.
  Example: `oee` + `customer_name` is nonsense; `downtime_hours` + `customer_name` is usually nonsense; `sales_revenue` + `machine_name` is sometimes okay only through specific modeled joins.

Required design direction:
- Introduce a template-aware `metric -> compatible dimensions` map.
- Only apply metric-followup when the previous plan's dimension is explicitly allowed for the newly mentioned metric.
- Otherwise, force a fresh re-plan instead of grafting onto the previous scope.

Suggested shape:
- Heavy and non-heavy profiles should both expose:
  - supported follow-up metrics
  - allowed dimensions per metric
  - optional fallback dimension when the metric is asked standalone
- This folds naturally into the later `profile_for(template)` consolidation (T2-5).

Acceptance for the later implementation:
- Preserves heavy follow-up behavior where dimension compatibility is valid.
- Keeps the round-4 topic-switch test green.
- Prevents invalid pilot combinations such as OEE-by-customer.
