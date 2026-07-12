# QA re-test fixes (2026-07-12) — audited-deterministic authority (cache v97)

Follow-up to the v96 QA batch. The v96 re-test came back **6/7 PASS**; the one open
item (C5 OTD) plus a side-finding ("OEE tháng 5" no-year → empty) were both traced to
the **same root class**: the runtime LLM-planner diverging from the offline-correct
deterministic builders.

## Root cause (CTO diagnosis)

`build_query_plan` returns the heuristic (deterministic) plan only when
`_heuristic_confidence > 0.9`; otherwise it calls the LLM planner. And even a
deterministic plan can be flipped to `strategy="llm"` by the temporal-refinement→llm
path in `run_pipeline`. On either path the LLM re-plans an audited mechanical KPI into a
divergent answer:
- **C5:** OTD computed as a 0–1 ratio (`0.50`) on a different on-time count, instead of
  the builder's dashboard-equivalent `44.4` (0–100 points). The v96 F3 fail-loud guard
  (`otd_pct` must be 0–100) correctly caught it → honest abstain, but the number was
  still wrong on that path.
- **Side-finding:** "OEE theo máy tháng 5" (no year) returned empty on the LLM path
  (wrong-year period), while "tháng 5 2026" worked.

This is why the offline gates stayed green (they test the deterministic layer, which is
correct) and the symptom only appeared live.

## Fixes

1. **Audited-deterministic authority (the lever).** `run_pipeline` now forces
   `strategy="deterministic"` at the last decision point before SQL generation
   (`_should_force_audited_deterministic`) whenever the plan's primary KPI is a mechanical
   metric with an audited builder (`MECHANICAL_AUDITED_DETERMINISTIC_KPIS` = oee,
   defect_rate, downtime_hours_by_reason, otd_pct, late_order_rate, order_lead_time_days,
   ar_days_outstanding). This covers **both** divergence paths (LLM planner + refinement
   flip). `build_deterministic_sql` returns `None`→LLM fallback for anything it can't
   build, so this never forces an empty result. Scoped to the audited set + mechanical
   template (the current pilot) — revenue/margin keep their existing routing (QA C1/C7/D2
   passed), and nuanced/unmatched questions still reach the LLM. Single source of truth
   for the KPI set, shared with the `_heuristic_confidence` boost.

2. **Period parsing.** `_extract_explicit_month` now:
   - accepts a **plain space** between month and year ("tháng 5 2026"), not only
     "/"/"năm"/"year" — the most common phrasing, previously unparsed;
   - resolves a **bare "tháng N"** (no year) to the current year + month N, so a month
     always resolves to a concrete period on every path (empty → #7 latest-period
     fallback), instead of an all-time query or an LLM wrong-year period.

3. **OEE builder honors an explicit month.** The by-machine OEE builder now applies
   `_explicit_month_filter(plan, "pr.run_date")` like the OTD/revenue builders (it
   previously ignored the period entirely).

## Not changed
- No new fail-loud guards (v96's `otd_pct` 0–100 + `downtime_hours_by_reason` reason_code
  guards stay — they are the belt; this batch fixes the number so the belt rarely fires).
- Revenue/margin routing, other templates — untouched (scoped to the pilot).

## Verification
- New `test_c5_audited_deterministic_authority.py`: the guard decision (forced for audited
  KPIs even when `strategy="llm"`, NOT forced for revenue / non-mechanical), period
  parsing (plain-space year, bare month, no false-positive on "top 5"), OEE month filter.
- Cache bumped `sql-v96`→`sql-v97-audited-deterministic-authority` (routing/period
  semantics changed).
- Gates: ruff 0, backend full suite, PG lane (fresh vol), demo 9/9, schema clean.

## QA follow-up
Re-test C5/C4 live on v97: OTD should now render ~44% (deterministic, = dashboard), and
"OEE tháng 5" (no year) should return data.
