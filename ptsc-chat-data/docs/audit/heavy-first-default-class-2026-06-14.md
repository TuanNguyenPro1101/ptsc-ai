# Audit + Fix Plan — the "heavy-first default not template-scoped" bug class (2026-06-14)

> **UPDATE 2026-06-15 — Tier 1 (partial) SHIPPED + instance-I corrected.** Instances
> **F and G** are now **fixed + gated**; **E was reverted/deferred** (it conflicted with
> the round-4 topic-switch and grafted a machine metric onto a customer dimension — needs
> a metric-dimension map). See [heavy-first-tier1-fixes-2026-06-15.md](heavy-first-tier1-fixes-2026-06-15.md);
> cache `sql-v83-heavy-first-tier1-gates`. **Instance I was overstated here** — the
> business data-plane already runs tenant-only (`include_public=False`, commit
> `301cc57`, 2026-05-21, ~3 weeks before round-5) and is **already guarded** by
> `test_postgres_tenant_isolation.py`. No prod search_path change was made or needed;
> the round-5 "runtime search_path = tenant, public" was the inspector's connection,
> not the runtime. See the §Instances / instance-I notes below (annotated inline).

**Author:** CTO. **Status:** audit complete; Tier 1 (E/F/G) shipped 2026-06-15.
**Trigger:** five consecutive prod QA rounds (#1, M2, #6/#7) were all one class.

---

## The class

ORCA's planner / intent / session / insight layers were built **heavy-first**: `heavy_industry`
is the *implicit default*, and the three pilot templates (`mechanical_manufacturing`,
`commerce_logistics`, `real_estate_services`) are **overrides bolted onto specific decision
points**. A decision point that reads a heavy-global structure **without a template gate**
silently applies heavy logic to a non-heavy (pilot) tenant.

The heavy-globals: `KPI_KEYWORDS`, `INTENT_PATTERN`, `DETAIL_COVERAGE_BY_INTENT`,
`ENTITY_TYPE_TO_DIMENSION`, `REGISTRY`/`QUERY_COMPILER`, `SCHEMA_DDL`/`SCHEMA_COLUMNS`,
`ANALYTICS_PATTERN`, the demo-script plans. The template-aware counterpart that fixes them is
almost always **`TEMPLATE_KPI_KEYWORDS[template]`** (mirroring `detect_kpis`) or a
`get_current_org_template()` gate.

**Why it stayed hidden:** non-heavy mostly *works* because the heavy `customer` intent maps to
`customer_name` (valid cross-template) and "doanh thu" matches both heavy `revenue` and template
`sales_revenue`. It only breaks when a heavy default reaches a path with no template override —
and then it fails **silently** (no error), because the heavy demo tables live in `public` and
resolve via the tenant `search_path` fallback. Three rounds of diagnostics were invisible
because the app had **no root-logger config** (fixed round 4).

---

## Instances

### Fixed (rounds 3–5)
| # | Location | Mechanism | Round |
|---|---|---|---|
| A | `request_intent.ANALYTICS_PATTERN` + `_is_low_signal_question` | no mechanical vocab → short ops query → `greeting_or_help` | r3 (template-aware `_has_template_analytics_signal`) |
| B | `planner_intent.is_refinement_compatible_with_previous` | `mentioned_kpis` from heavy `KPI_KEYWORDS` only → topic-switch blind | r3 (union `TEMPLATE_KPI_KEYWORDS`) |
| C | `conversation_context.get_followup_context` topic-reset gate | explicit markers only → OEE-after-customer inherits customer scope | r4 (`_is_kpi_topic_switch`) |
| D | `planner_sql.build_coverage_profile` / `build_requested_fields` | heavy `DETAIL_COVERAGE_BY_INTENT` on non-heavy detail plan → heavy drill columns | r5 (template-aware) |

### Tier-1 status (updated 2026-06-15)
| # | Location | Mechanism | Severity | Notes |
|---|---|---|---|---|
| **E** ⏸️ | `planner._apply_metric_followup_to_fallback` (planner.py:~360) | `mentioned_kpis` from heavy `KPI_KEYWORDS`; empty for non-heavy KPIs → returns fallback | **Med (UX gap)** | ⏸️ **DEFERRED 2026-06-15** — the naive `TEMPLATE_KPI_KEYWORDS` union was implemented then **reverted**: it grafts the new metric onto the *previous* plan's scope, which (a) broke the round-4 topic-switch (disjoint "OEE theo ngày…" must plan FRESH, not graft onto customer) and (b) is semantically wrong (OEE-by-customer). Needs a metric→compatible-dimension map (Tier 2). Disjoint case already correct via round-4. No regression today. |
| **F** ✅ | Heavy demo-script plans on the shared planner path (`should_use_demo_script_plan` → `is_strict_demo_script_question` + `is_demo_q1..q9` heavy plans, planner.py:~500–700) | content-gated to exact heavy demo phrasings; **but `settings.DEMO_SCRIPT_MODE` forces it for ALL templates**, and the heavy demo plans sit on the pilot code path | **Med** | ✅ **FIXED 2026-06-15** — `should_use_demo_script_plan` now returns `False` unless `get_current_org_template()=="heavy_industry"`. No-context callers default to heavy → demo 9q + `DEMO_SCRIPT_MODE` unaffected. Demo is demo-only. |
| **G** ✅ (amplifier) | `sql_engine._required_columns_for_plan` / `_required_tables_for_plan` (the two `STRICT_SCHEMA_INTENTS` early-returns) | derives `required_columns`/`tables` from the heavy `REGISTRY` for any strict-intent detail plan → non-heavy mismatch → regenerate via LLM → heavy SQL | **Med–High** | ✅ **FIXED 2026-06-15** — gated both REGISTRY-derived branches to `heavy_industry` (the customer/project/contract branches were already gated). Non-heavy falls through to the template-aware coverage / `[dimension, metric]`. Defuses the whole class's silent-escalation. |
| **H** ✅ | `INTENT_PATTERN` assigns heavy intents (`customer`/`project`/`contract`) to non-heavy questions | heavy intent pulls heavy baggage (coverage map, dimension map) | **Low–Med** | ✅ **CLOSED 2026-06-16 (T2-2)** — `detect_intent` ([planner_intent.py:602-614](../../backend/planner_intent.py)) gates every `INTENT_PATTERN` match by `_supported_intents_for_template()` (intents derived from the tenant template's own schema DDL): an intent absent from the mechanical schema (`customer`/`project`/`contract`) is skipped → falls to `generic`; the refinement guard (:786-793) uses the same gate. **Was mis-labelled "Addressed by Tier 2" here until 2026-07-03 — the Fable adversarial audit caught the stale row.** |
| **I** ✅ (substrate) | tenant Postgres `search_path`; heavy demo dataset in `public` | — | **N/A (already closed)** | ✅ **ALREADY CLOSED — audit overstated this.** Business data-plane uses `include_public=False` (commit `301cc57`, 2026-05-21, in HEAD, ~3 weeks before round-5) → an unqualified heavy table ref **errors loudly**, not silently. **Guarded** by `test_postgres_tenant_isolation.py::test_tenant_data_queries_do_not_fall_through_to_public` (real `build_data_connector` path). The round-5 "search_path = tenant, public" was the *inspector's* psycopg connection, not the runtime. `org_org_<id>` is **not** a code bug (single-prefixed in `postgres_pool.py:140`; the org_id value carries its own `org_`). No prod change made or needed. |

---

## Fix plan (two tiers + the demo reframe)

### Tier 1 — Tactical template-gating (close E, F, G now)
Apply the proven pattern (template gate / `TEMPLATE_KPI_KEYWORDS`) to the remaining instances.
- **E:** union `TEMPLATE_KPI_KEYWORDS[template]` into `_apply_metric_followup`'s `mentioned_kpis` (1-line-class change, mirrors B). Restores metric-followup for the pilot.
- **F:** gate the demo-script-plan block to `heavy_industry`/`DEMO_SCRIPT_MODE`. Removes demo cruft from the pilot path; zero pilot risk.
- **G:** for non-heavy, make plan-validation derive `required_columns` from the deterministic builder's columns (or relax to `[dimension, ranking_metric]`) instead of the heavy coverage. Highest leverage — it's the amplifier; defuses the *whole class's* silent-escalation.

**Tradeoffs:** fast (≈1 sprint), surgical, low-risk, each independently shippable + testable. **But** it's whack-a-mole — the class survives; new heavy-first spots surface as the pilot exercises more paths (history: 5 rounds).

### Tier 2 — Strategic inversion to template-first (kill the class)
Introduce one **per-template planning profile** the whole pipeline reads from:
`profile_for(template)` → `{ kpi_vocab, intent→dimension, detail_coverage, allowed_metrics,
label_overrides, schema_ddl }`. Every consumer reads `profile_for(current_template).X` instead
of a heavy global. `heavy_industry` becomes **one profile entry**, not the implicit default.
`TEMPLATE_KPI_KEYWORDS` + the per-template `schema.sql` are already 60% of this — it's mostly
consolidation, done **incrementally behind the existing `get_current_org_template()` gates** so
each step is low-risk and independently verifiable.

**Tradeoffs:** a real refactor (≈1–2 sprints) on the hot planner path; needs per-template test
coverage (the eval suites already exist for all 4 templates). **But** it eliminates the class
permanently, makes template #5 trivial, and aligns the architecture with the pilot-first reality.

### When to start Tier 2 — the TRIGGER (owner decision, 2026-06-15)
Owner chose **priority = stability / reduce fire-drills** and **Tier 2 only when triggered**
(not now: the pilot is materially safer after Tier-1 G+F). Start the `profile_for(template)`
refactor when **ANY** of these fires — so the deferral is a decision with a defined exit, not drift:
1. **A 2nd template enters paid pilot** (commerce / real_estate) — heavy-first will bite hardest
   on a freshly-exercised template; the consolidation pays for itself there (template #5 trivial).
2. **The runtime heavy-leak detector fires on prod** for a real customer (a `heavy_leak:` log /
   Sentry event — see the stability net below) — i.e. a new instance actually reached production.
3. **The next QA / eval round surfaces a new heavy-first instance** (a 7th).

**Trigger status — verified 2026-07-03 (evidence, not assumption):** none has fired.
(1) No 2nd paid template in pilot yet. (2) **Sentry `alert_class:heavy_leak` query over the
detector's full life (2026-06-15 → 2026-07-03): the ONLY event is the synthetic self-test**
(`orca-failloud-selftest: simulated heavy_leak … tables=dim_contract`, 1 event, 2026-06-17 —
which itself *proves the detector→Sentry path works end-to-end*); **zero real production
`heavy_leak` events from tenant traffic.** (3) No new instance in QA — the 2026-07-03 Fable
adversarial review found H **closed** (row above), not a 7th. Deferral of Tier 2 remains valid
and is now evidenced rather than assumed.

### Interim stability net (shipped 2026-06-15, instead of Tier 2)
Rather than vá each remaining instance (whack-a-mole) or refactor now, the class was made
**fail LOUD** so the team discovers the next instance before the customer:
- **Runtime detector** — `detect_heavy_leak` / `_warn_if_heavy_leak` in
  [sql_engine.py](../../backend/sql_engine.py), hooked in `_execute_sql_query`: a non-heavy
  tenant whose executed SQL touches a heavy-only table emits a PII-safe `heavy_leak:` log +
  Sentry warning. **Detection only — never raises, zero behaviour change.** Covers the LLM path
  and prod's *imported* data that fixtures can't reproduce (the #6/#7 blind spot).
- **CI guard** — [test_no_heavy_leak_nonheavy.py](../../tests/backend/test_no_heavy_leak_nonheavy.py)
  drives each non-heavy template's bank through the deterministic path and asserts zero leak.
- This complements **G** (which *prevents* the known amplifier path); the net *detects* the rest.
  See [heavy-first-tier1-fixes-2026-06-15.md](heavy-first-tier1-fixes-2026-06-15.md).

### The demo reframe (per owner directive, 2026-06-14)
**`verify_demo_9q_local.py` (9 heavy questions) is a DEMO fixture, not an architectural
constraint.** Consequences for this plan:
- "Keep demo 9/9 green" must **not veto a pilot fix.** When a pilot fix changes heavy behavior,
  update the heavy **fixture/expectations** to match — do not revert the fix. (Heavy_industry is
  still a shipping template, so heavy *correctness* matters; but the canned demo-script answers
  are a fixture, distinct from heavy correctness.)
- Instance **F** is the concrete demo-on-pilot leak: the demo-script plans should be physically
  off the pilot path. Fixing F both removes a contamination vector and enforces the directive.
- CI keeps Demo V4 as a heavy regression signal, but the **4 per-template evals + the PG lane are
  the pilot gates** — weight those for pilot decisions.

---

## Recommendation & sequencing
1. **Now (Tier 1):** G (amplifier — defense-in-depth for the whole class) → F (demo off pilot path) → E (metric-followup parity). All low-risk, ship behind the existing template gates with per-template regression tests.
2. **Parallel (infra, the substrate I):** the already-filed background task — move heavy demo data out of `public` / restrict the tenant `search_path` so cross-schema business-table resolution can't happen; fix the double-`org_` schema name. Converts silent contamination → loud error.
3. **Then (Tier 2):** the `profile_for(template)` consolidation, phased. This is the durable end of the class.

**One-line verdict:** Tier 1 + I stops the bleeding this sprint and makes the next instance fail *loudly* instead of silently; Tier 2 is the cure. Treat the heavy demo as a fixture throughout.
