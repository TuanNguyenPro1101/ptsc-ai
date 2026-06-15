# Heavy-first bug class — Tier-1 fixes + instance-I finding (2026-06-15)

**Author:** CTO. **Status:** implemented + gated; deploy pending verification.
**Scope:** the Tier-1 plan from [heavy-first-default-class-2026-06-14.md](heavy-first-default-class-2026-06-14.md)
— instances **G**, **F**, **E** — plus the substrate **instance I** investigation.
**Cache:** `sql-v82-nonheavy-detail-coverage` → `sql-v83-heavy-first-tier1-gates`.

All five prod QA rounds were already closed (round-5 #6/#7 confirmed by QA on
2026-06-15, [prod-retest-results-2026-06-15-r5.md](../qa/prod-retest-results-2026-06-15-r5.md)).
This batch hardens the *remaining latent instances* of the same class so the next
one fails loudly instead of silently.

---

## G — plan-validation amplifier (the highest-leverage fix)

**File:** [backend/sql_engine.py](../../backend/sql_engine.py) — `_required_columns_for_plan`,
`_required_tables_for_plan`.

**Mechanism:** when `_validate_sql_result_against_plan` finds a missing required
column/table it regenerates SQL via the LLM with that demand. Two branches derived
the requirement from the **heavy `REGISTRY`** for any `STRICT_SCHEMA_INTENTS`
detail plan *regardless of template*:
- `_required_columns_for_plan` → heavy `entity_spec.default_detail_fields`
- `_required_tables_for_plan` → heavy `entity_spec.table`

On a non-heavy tenant that demanded heavy columns/tables (e.g. `dim_employee`,
`department`) → the LLM regenerated heavy SQL. (Round-5 fixed the *coverage_profile*
branch — instance D — but these REGISTRY branches were still heavy-unconditional.)
The customer/project/contract table branches were already `is_heavy`-gated by a
prior round; this extends the same gate to the two strict-intent early-returns.

**Fix:** both branches now require `get_current_org_template() == "heavy_industry"`.
Non-heavy falls through to the (template-aware) coverage_profile / `[dimension, metric]`,
so the validator can never demand a heavy artifact and trigger heavy-SQL regeneration.
This is **defense-in-depth for the whole class** — even a future non-heavy builder
whose columns drift from coverage can no longer silently escalate to heavy SQL.

**Test:** [test_validation_amplifier_template_gate.py](../../tests/backend/test_validation_amplifier_template_gate.py)
— non-heavy strict-intent detail demands none of the heavy `dim_employee`/`department`
artifacts (columns, tables, *and* end-to-end via `_validate_sql_result_against_plan`);
heavy strict-intent unchanged.

---

## F — demo-script plans off the pilot path

**File:** [backend/planner_intent.py](../../backend/planner_intent.py) — `should_use_demo_script_plan`.

**Mechanism:** the q1..q9 demo plans hardcode heavy intents/KPIs. The gate was
`DEMO_SCRIPT_MODE or is_strict_demo_script_question(question)` — **no template
gate** — so the heavy canned plans sat on the shared planner path; a pilot tenant
matching a strict phrasing (or any question under `DEMO_SCRIPT_MODE`) could be
served a heavy plan. **Demo is demo-only.**

**Fix:** the gate now returns `False` unless `get_current_org_template() ==
"heavy_industry"`. No-context callers default to heavy_industry (documented in
`get_current_org_template`), so the **demo 9q script + DEMO_SCRIPT_MODE demos are
unaffected** — only real non-heavy tenants are gated out.

**Test:** [test_demo_script_heavy_only.py](../../tests/backend/test_demo_script_heavy_only.py)
— strict demo Q1 fires for heavy, gated for all three pilot templates; `DEMO_SCRIPT_MODE`
does not force a demo plan on a pilot tenant; no-context (the demo script) still fires.
**Heavy demo 9q: 9/9 PASS** (plans still resolve as `heuristic-demo-q1..q9`).

---

## E — metric follow-ups for pilot KPIs — **DEFERRED (not shipped)**

**File:** [backend/planner.py](../../backend/planner.py) — `_apply_metric_followup_to_fallback`
(only a NOTE comment added marking it deferred; no behavior change).

**Mechanism:** the follow-up metric ("còn OEE thì sao") is detected from the heavy
`KPI_KEYWORDS` only → empty for pilot KPIs → the metric-followup graft silently does
nothing for the pilot. Safe-by-accident (no contamination) but a real UX gap.

**Why deferred:** the naive fix (union `TEMPLATE_KPI_KEYWORDS` into the detector)
was implemented, then **reverted** because it caused a real regression and a
semantic bug:
1. **Collides with the round-4 topic-switch gate.** `_apply_metric_followup_to_fallback`
   *grafts* the new metric onto the **previous** plan's scope. The cue regex includes
   `theo`, so "OEE theo ngày trong tháng gần nhất" (a *standalone* question that must
   plan FRESH per round-4) matched the cue, detected `oee`, and grafted it onto the
   previous **customer** plan → `intent=customer`. This broke
   `test_refinement_topic_switch.py::test_topic_switch_plans_fresh_oee_trend`.
2. **Semantically wrong graft.** OEE is a machine metric; grafting it onto a *customer*
   dimension ("OEE by customer") is nonsense. The heavy metric-followup only works
   because heavy demo metrics (revenue/profit/cost) are all dimension-compatible.

**Correct fix needs a metric→compatible-dimension map** (graft only when the new
metric fits the previous dimension; otherwise let the round-4 topic-switch gate plan
fresh) — out of scope for this batch. The **disjoint case is already handled
correctly** by `conversation_context._is_kpi_topic_switch` (round 4): a follow-up KPI
disjoint from the previous plan plans fresh. So the only real gap is the
*compatible-metric* pivot, deferred to Tier 2 (the `profile_for(template)` work, which
would carry the metric-dimension map). **No regression, no contamination today.**

---

## I — substrate: ALREADY CLOSED + GUARDED (audit correction)

**Finding (read-only investigation + git history):** the audit overstated this
instance. The tenant business data-plane **does not** fall through to `public`.

- Every business-data `acquire()` uses `include_public=False`
  ([data_connector.py:138](../../backend/data_connector.py), `_query_pipeline.py:86`,
  `sql_engine.py` coverage helpers, readiness, uploader, agents). The drill path
  (`chart_drill.py → run_pipeline → _execute_sql_query → data_connector`) is on the
  same connector. Only control-plane stores (no `org_id`) intentionally see `public`.
- This was fixed by **`301cc57` "fix(tenant): data queries scoped to tenant schema
  only — no public fallthrough" (2026-05-21)** — in HEAD and **~3 weeks before** the
  round-5 #6/#7 observation.
- It is **already guarded** by a real-path Postgres test:
  [test_postgres_tenant_isolation.py](../../tests/backend/test_postgres_tenant_isolation.py)
  `::test_tenant_data_queries_do_not_fall_through_to_public` creates `public.dim_business_unit`,
  then asserts a tenant query via the real `build_data_connector(...).execute(...)`
  **raises "does not exist"** (cannot see public). Cross-tenant isolation is also guarded.

**Correction to the round-5 root-cause narrative:** the round-5 doc's "runtime
`search_path = tenant, public`" was the **inspector's** fresh psycopg connection
(Postgres default `$user, public`), not the runtime connector. An unqualified heavy
table ref from a mechanical tenant already **errors loudly** on the business path —
it did not silently resolve from `public`. The real #6/#7 mechanism was the
coverage/amplifier chain (D + G) producing heavy column **labels/aliases** on
mechanical data, which the template-aware coverage fix (D) resolved and G now
backstops.

**`org_org_<id>` schema name:** the double `org_` is **not** a code bug — the schema
suffix is single-prefixed (`postgres_pool.py:140` builds `"org_{suffix}"`). The
observed `org_org_…` means the org_id value itself already carries an `org_` prefix.
Cosmetic; left as-is.

**Decision:** **no prod search_path change** — it is already correct and changing it
would be gratuitous risk. The heavy demo dataset deliberately stays in `public`
(reachable only by control-plane/`default` connections, which never run tenant
business SQL). The background task chip for "harden tenant search_path" is dismissed
as already-done. Value delivered: the audit correction above + confirming the guard
is green on the PG lane.

---

## Shipped this batch

- **G** (sql_engine amplifier gate) — shipped.
- **F** (demo-script plans gated to heavy) — shipped.
- **E** — **deferred/reverted** (see above). Only a NOTE comment remains in planner.py.
- **I** — **no change** (already closed + guarded; audit corrected).

## Gates (all green, 2026-06-15)

- ruff `E,F,W` (changed files): **0**
- backend suite: **1646 passed, 33 skipped, 0 failed** (1636 baseline + 10 new G/F tests)
- Postgres lane (`-m postgres`): **68 passed** incl. `test_tenant_data_queries_do_not_fall_through_to_public` (instance-I guard)
- demo 9q (heavy regression): **9/9** (plans still resolve `heuristic-demo-q1..q9`)
- schema sync: **clean** (39 tables, 4 templates)

**No FE changes.** **No Stripe files touched.** **Cache:** `sql-v82` → `sql-v83-heavy-first-tier1-gates`.
