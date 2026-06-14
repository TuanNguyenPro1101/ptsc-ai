# Audit + Fix Plan — the "heavy-first default not template-scoped" bug class (2026-06-14)

**Author:** CTO. **Status:** audit complete; **no code changed by this doc** — fix plan for decision.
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

### Latent (found in this audit, NOT yet fixed)
| # | Location | Mechanism | Severity | Notes |
|---|---|---|---|---|
| **E** | `planner._apply_metric_followup` (planner.py:~360) | `mentioned_kpis` from heavy `KPI_KEYWORDS`; empty for non-heavy KPIs → returns fallback | **Med (UX gap)** | Safe-by-accident (no contamination), but the metric-followup feature ("còn OEE thì sao") **does not work for pilot KPIs**. Fix: union `TEMPLATE_KPI_KEYWORDS` like B. |
| **F** | Heavy demo-script plans on the shared planner path (`should_use_demo_script_plan` → `is_strict_demo_script_question` + `is_demo_q1..q9` heavy plans, planner.py:~500–700) | content-gated to exact heavy demo phrasings; **but `settings.DEMO_SCRIPT_MODE` forces it for ALL templates**, and the heavy demo plans sit on the pilot code path | **Med** | **Demo is demo-only — it must not be on the pilot path.** Gate the whole demo-plan block to `heavy_industry` (or `DEMO_SCRIPT_MODE`-only) so the pilot can never be served a canned heavy plan. |
| **G** (amplifier) | `sql_engine._validate_sql_result_against_plan` / `_required_columns_for_plan` | derives `required_columns` from `plan.coverage_profile`; a non-heavy builder whose columns ≠ the (heavy) coverage → regenerate via LLM → heavy SQL via `public` fallback | **Med–High** | This is what turned D into actual heavy SQL. Even with coverage fixed it's a fragile coupling. Fix: for non-heavy, derive required columns from the **builder's actual output** (or relax to dimension+ranking_metric), so a mismatch can't silently escalate to heavy regeneration. |
| **H** | `INTENT_PATTERN` assigns heavy intents (`customer`/`project`/`contract`) to non-heavy questions | heavy intent pulls heavy baggage (coverage map, dimension map) | **Low–Med** | Mostly benign (`customer_name` is cross-template) but it's the *entry point* that reaches the heavy defaults. Addressed structurally by Tier 2. |
| **I** (substrate) | tenant Postgres `search_path = "org_org_<id>", public`; heavy demo dataset in `public` | unqualified business-table refs resolve cross-schema from `public` → heavy SQL succeeds silently instead of failing loud | **Med** | The substrate that makes every other instance fail *silently*. Already filed as a background task. Removing it converts silent contamination into a loud error caught in testing. Also: schema name double-`org_` prefix (cosmetic provisioning bug). |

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
