# 15 · PM Product Upgrade Request to CTO — Template Dashboards, Incremental Data Operations, and Actionable Intelligence

**Date:** 2026-06-18
**Author:** Product Manager
**Sponsor:** Founder
**For:** CTO
**Status:** Product direction approved; CTO technical proposal and execution plan requested

---

## 1. Executive request

ORCA should evolve from a chat-first analytics product into a repeatable operating loop:

> **Monitor → Update data → Detect issues → Investigate drivers → Take action → Verify outcome**

The Founder has identified four connected product capabilities:

1. A curated, static-by-design dashboard for each industry template.
2. Daily/weekly incremental data updates without a full re-import.
3. Data-health findings that are more insightful and actionable.
4. A post-answer investigation workflow that identifies likely drivers and recommends evidence-backed next actions.

These initiatives may be developed in parallel on isolated branches, but must not touch or auto-deploy to production. `v7-fast-track` remains the production branch and is outside developer push scope. CTO owns technical sequencing, cross-branch integration, full gating, and the final merge recommendation.

This report locks product intent and MVP boundaries. It does not prescribe implementation details where CTO investigation is required.

---

## 2. Product problem

ORCA currently answers individual questions well, but the user journey is still episodic:

- A user must know what to ask before seeing value.
- A workspace becomes stale unless data is imported again.
- Data-quality findings often describe a technical defect without explaining business impact or remediation.
- Post-query insights explain the result, but do not consistently lead the user from an observed change to a ranked driver, supporting evidence, and an owned action.

The next product stage should optimize for recurring use, not query volume. The desired behavior is:

1. A leader opens ORCA and immediately sees the operational state.
2. New daily/weekly data can be added safely in minutes.
3. ORCA identifies what needs attention and why it matters.
4. The user can investigate, assign an action, and later verify whether the intervention worked.

---

## 3. Product principles

1. **One semantic truth.** Dashboards, chat, briefings, investigations, and exports must use the same metric registry and formulas. No KPI formula may be duplicated in frontend code.
2. **Evidence before narrative.** SQL and deterministic checks establish facts; the LLM explains and prioritizes them. Narrative must never invent a driver, impact, or action.
3. **Contributor is not automatically cause.** ORCA must distinguish observed facts, inferred relationships, and unknowns.
4. **Safe data operations.** Incremental updates must be previewable, idempotent, auditable, and reversible.
5. **Action closes the loop.** A finding without an owner, recommended next step, or recheck path is incomplete.
6. **Template-first, not heavy-first.** Each feature must resolve behavior from the active template; no implicit heavy-industry fallback.
7. **Pilot-safe delivery.** Feature flags, isolated branches, synthetic/test tenants, and independent full gates are mandatory before any production merge decision.

---

## 4. Initiative A — Curated dashboard per template

### Goal

Give each role immediate value before they formulate a chat question, while preserving chat as the drill-down and explanation interface.

### Product definition

“Static dashboard” means an opinionated, curated layout per template—not hardcoded data or frontend KPI formulas. Dashboard composition may be configuration-driven, but the first version does not need a user-facing dashboard builder.

Each dashboard should contain:

- 6–10 primary KPI cards.
- 3–5 decision-relevant charts.
- Current value, comparison period, absolute/percentage change, and freshness timestamp.
- Time filter and the most important template dimensions.
- Clear empty/partial-data states.
- Drill-down where supported.
- “Ask ORCA about this” and “Investigate” entry points that preserve metric, filters, period, and entity context.

### Recommended template content

| Template | Initial dashboard focus |
|---|---|
| `mechanical_manufacturing` | OEE, production output, downtime, defect rate, on-time delivery, revenue/margin, inventory/AR risk |
| `commerce_logistics` | Revenue/margin, orders/AOV, delivery performance, returns, inventory, customer/channel concentration |
| `real_estate_services` | Sales/bookings, occupancy/ADR where available, unit velocity, commission, receivables, service performance |
| `heavy_industry` | Project revenue/profit, billing gap, progress/SPI, project/customer risk, procurement and asset utilization |

Final KPI selection must be verified against each template’s current metric catalog and real design-partner priorities.

### MVP acceptance criteria

- One dashboard is available for each template, with Mechanical delivered and validated first.
- Every displayed KPI resolves through the canonical metric/semantic layer.
- Dashboard and chat return numerically equivalent values for the same metric, period, and filters.
- Every card shows data freshness and comparison scope.
- Missing data produces an honest locked/partial state, never zero presented as fact.
- Clicking a metric opens chat or investigation with the exact context preserved.
- Responsive desktop/tablet layout; mobile may use a simplified stacked layout.

### Explicitly out of MVP

- Drag-and-drop dashboard builder.
- Arbitrary custom formulas in the browser.
- Cross-template dashboards.
- Dozens of persona-specific layouts before the first dashboard is validated.

---

## 5. Initiative B — Incremental Data Operations

### Goal

Allow customers to expand or refresh their dataset daily/weekly without deleting and re-importing the full workspace.

### Required update modes

1. **Append:** insert genuinely new events or transactions.
2. **Upsert:** insert new rows and update existing rows using stable business keys.
3. **Replace period:** replace a declared date/week/month partition without replacing unrelated history.

CTO must determine which modes are safe for each table/grain. The UI must not offer an unsafe mode merely for consistency.

### Required preview contract

Before commit, show:

- Tables and periods affected.
- Rows to insert, update, leave unchanged, reject, or skip as duplicates.
- Unresolved dimension/business keys with sample values.
- Schema/mapping changes relative to the prior successful batch.
- Estimated KPI/dashboard impact where deterministically calculable.
- Whether the operation can be rolled back.

### Required safety model

- Stable business-key definition per table.
- Idempotency: uploading the same file twice must not double-count.
- Batch-level lineage and audit history.
- Transactional commit or explicit partial-failure semantics.
- Rollback to the previous active dataset/batch.
- Cache rotation/invalidation after successful commit.
- Tenant isolation for staging, mapping plans, batches, and rollback.
- Existing-tenant schema convergence before copy/upsert.
- No silent cascade deletion of fact data.

### MVP acceptance criteria

- A Mechanical workspace can ingest an initial dataset, then a daily/weekly delta without full replacement.
- Replaying an identical file produces zero duplicate facts.
- Updating an existing business key changes the intended row and no unrelated row.
- Replace-period affects only the declared partition.
- Preview counts match committed counts.
- Failed commits do not leave the active dataset partially updated.
- User can inspect batch history and roll back the latest successful incremental batch.
- Dashboards, chat, readiness, and investigations reflect the new batch immediately after commit.

### Post-MVP

Only after manual incremental upload is reliable:

- Scheduled ingestion.
- Google Sheets, SFTP, database, or ERP-export connector selected from partner evidence.
- Notifications on failed or stale refreshes.

Do not build several connectors speculatively. Choose the first connector from actual design-partner source systems and update cadence.

---

## 6. Initiative C — Actionable Data Health

### Goal

Transform technical validation findings into prioritized business-impact issues that a user can understand, fix, assign, and recheck.

### Required issue model

Each issue should contain:

- Clear title and severity.
- Affected table, field, period, and entity scope.
- Number and percentage of impacted rows.
- Sample offending values or records, safely masked where needed.
- Affected KPIs, dashboard cards, starter questions, or investigations.
- Estimated business impact where deterministic; otherwise say impact is unknown.
- Likely technical cause.
- Recommended remediation steps.
- Owner, status, created/resolved timestamps, and audit trail.
- Actions: download affected rows, open the relevant import/mapping step, accept risk, or recheck.

### Product language

Bad:

> 18 FK rows dropped from fact_sales_order.

Expected:

> 18 sales orders cannot contribute to revenue because 7 SKU codes do not exist in the product master. June revenue may be understated. Download the missing SKU list, add them to the product sheet, upload the corrected batch, then run this check again.

### MVP acceptance criteria

- Every critical issue states what happened, business impact, evidence, and next action.
- Issues link to the exact import batch and affected data.
- A user can recheck an issue after uploading a correction.
- Resolved issues retain audit history.
- ORCA never estimates monetary impact unless the calculation is deterministic and traceable.
- Issue severity is based on impact and coverage, not only raw error count.
- Data Quality artifacts and Workspace Readiness reuse one issue model rather than diverging copies.

---

## 7. Initiative D — Post-answer Investigation

### Goal

After a user receives an analytical answer, let them move from “what happened?” to “which drivers contributed, what evidence supports them, and what should we do next?”

### Entry point

Show **“Điều tra nguyên nhân”** only when the result has a valid investigation baseline, such as:

- Period-over-period change.
- Actual versus plan/target.
- Entity comparison or concentration.
- Anomaly or threshold breach.

If the baseline is ambiguous, ask the user to choose, for example: previous period, plan, target, or peer cohort.

### Investigation workflow

1. Establish the observed change and comparison baseline.
2. Decompose the change across compatible template dimensions.
3. Rank contributors by magnitude and share of the change.
4. Run data-health checks to exclude data defects as the explanation.
5. Retrieve relevant operational documents, incident records, SOPs, or notes where RAG evidence exists.
6. Produce a small set of calibrated hypotheses.
7. Recommend prioritized actions, owner roles, and measurable verification signals.
8. Save the result as an investigation artifact and allow task creation or a deeper follow-up.

### Required output structure

1. **Observed:** direct numerical facts.
2. **Drivers:** ranked contributors and contribution percentages.
3. **Evidence:** SQL lineage, supporting documents, and missing evidence.
4. **Confidence:** high/medium/low with reasons.
5. **Actions:** priority, recommended owner, next step, and success measure.
6. **Unknowns:** what additional data would confirm or reject the hypotheses.

### Causality guardrail

Use three explicit evidence classes:

- **Observed:** directly measured.
- **Inferred:** supported relationship or contributor, not confirmed causality.
- **Unknown:** insufficient evidence.

Use “contributed to,” “associated with,” or “hypothesis to verify” unless operational evidence confirms the cause. Do not label correlation as root cause.

### MVP acceptance criteria

- Mechanical template first.
- Single-hop decomposition across 2–3 compatible dimensions.
- All headline values and contribution calculations come from guarded SQL.
- At most three primary drivers, three hypotheses, and three recommended actions.
- Investigation never mixes incompatible metric/dimension grain.
- Each claim links to SQL evidence, document evidence, or an explicit “inferred/unknown” label.
- User can save the investigation, create an action, investigate one driver further, or re-run after new data arrives.
- Cost, query count, and timeout are bounded; failure degrades to the original answer without corrupting it.

### Post-MVP

- Multi-hop investigations.
- Counterfactual analysis.
- Automated recurring investigations.
- Intervention outcome tracking across periods.

These require real usage evidence before investment.

---

## 8. End-to-end experience

The four initiatives must behave as one workflow:

1. Dashboard highlights a negative change.
2. User opens Investigation with metric/filter context preserved.
3. Investigation finds that a data defect may affect the result.
4. Actionable Data Health links to the exact bad records and remediation.
5. User uploads an incremental correction batch.
6. ORCA rechecks the issue and refreshes the dashboard.
7. User re-runs the investigation and records the operational action.

CTO should reject implementations that create four disconnected feature islands.

---

## 9. Delivery strategy

### Vertical slice first

Deliver the complete loop for `mechanical_manufacturing` before generalizing dashboards and investigation to all templates. Mechanical is closest to the active design-partner context and exercises production, downtime, quality, sales, inventory, and receivables.

The vertical slice should prove:

- A dashboard identifies an issue.
- A delta file updates the workspace safely.
- Data health explains a data problem and how to correct it.
- Investigation identifies evidence-backed contributors and actions.

After user validation, generalize the configuration/contracts to the other three templates.

### Parallel workstreams

| Workstream | Product scope | Dependency |
|---|---|---|
| A — Dashboard | Mechanical curated dashboard, then template expansion | Canonical metric API and freshness metadata |
| B — Data Operations | Batch model, append/upsert/replace-period, rollback | Highest-risk foundation; schema/data design first |
| C — Actionable Intelligence | Shared issue model, Data Health UX, Investigation v1 | Uses batch lineage, coverage, metric metadata, artifacts |

Suggested branch names, created from current `v7-fast-track` HEAD at execution time:

- `feature/template-dashboards-2026-06`
- `sprint/incremental-data-ops-2026-06`
- `feature/actionable-intelligence-2026-06`

CTO may adjust branch boundaries after dependency analysis. No branch pushes directly to `v7-fast-track`; no work here auto-deploys production.

### Production isolation

- All new behavior behind explicit feature flags or tenant allowlists.
- Test only with synthetic data or dedicated throwaway workspaces until CTO acceptance.
- No production schema or feature-flag change without owner approval.
- Each workstream gated independently; a merge-all green result is insufficient.
- Cache, prompt, schema, and migration cascade rules in AGENTS.md/CLAUDE.md remain mandatory.

---

## 10. Recommended sequencing

### Phase 0 — CTO discovery and technical design

Before implementation, CTO returns:

- Current-component reuse map.
- Data model and migration strategy for incremental batches and rollback.
- Canonical dashboard metric contract.
- Shared actionable-issue contract.
- Investigation orchestration and cost/safety boundaries.
- API and UX flow diagrams.
- Cross-workstream dependency and risk matrix.
- Sprint/branch breakdown with estimates and gates.

Any proposed schema, metric, prompt, or migration change must be surfaced for owner approval before coding.

### Phase 1 — Mechanical vertical slice

1. Incremental batch foundation and preview.
2. Shared actionable issue model.
3. Mechanical curated dashboard.
4. Data-health remediation and recheck.
5. Investigation v1 from a dashboard/chat result.
6. Save artifact/create action/re-run loop.

Dashboard UI may progress in parallel using existing read-only data, but production acceptance depends on the data-operation and evidence contracts.

### Phase 2 — Design-partner validation

- Use realistic daily/weekly delta files.
- Observe users without prescribing exact question wording.
- Record dashboard usage, update failures, issue resolution, and investigation-to-action conversion.
- Revise the Mechanical vertical slice before template expansion.

### Phase 3 — Template expansion and first connector

- Generalize to commerce, real estate, and heavy industry.
- Select one scheduled connector from partner evidence.
- Do not add a fifth template in this program.

---

## 11. Success metrics

### Activation

- Time from workspace creation to first correct dashboard.
- Percentage of workspaces reaching “ready” without engineering intervention.

### Data operations

- Incremental update success rate.
- Median time to preview and commit.
- Duplicate fact rate: target zero for idempotent replay.
- Rollback success rate.

### Data health

- Percentage of critical issues with a user action taken.
- Median time from detection to resolution.
- Recheck pass rate after remediation.

### Investigation

- Investigation start rate from eligible answers.
- Investigation-to-action/task conversion.
- Percentage of driver claims confirmed by users or operational evidence.
- Repeat investigation after new data/action.

### Product retention

- Weekly active workspaces.
- Percentage of workspaces updated at least weekly.
- Saved dashboard/investigation revisit rate.
- Number of confirmed business decisions supported per workspace per week.

Query volume alone is not a success metric.

---

## 12. Founder decisions required before final implementation

CTO should prepare recommendations for these decisions rather than choosing silently:

1. Confirm Mechanical as the first vertical slice.
2. Select the initial dashboard persona: CEO/general manager, COO/operations, or a combined executive view.
3. Define default incremental mode by table and which modes users may override.
4. Choose rollback retention and batch-history retention.
5. Decide whether actions remain internal ORCA tasks or integrate with an external task system later.
6. Select the first scheduled connector only after design-partner source discovery.
7. Decide which investigation actions may be suggested automatically versus requiring an admin-approved playbook.

---

## 13. Explicitly out of scope

- Fifth industry template.
- General-purpose dashboard builder.
- Unbounded autonomous or multi-agent investigation.
- Multiple speculative connectors.
- Web-search expansion.
- Billing/Stripe expansion.
- Large planner or god-module refactors unless required by an approved design and separately authorized.
- Direct production rollout during feature development.

---

## 14. CTO handoff request

CTO is requested to:

1. Audit current reusable components and identify genuine gaps for all four initiatives.
2. Produce the Phase 0 technical design and risk report.
3. Recommend branch/workstream boundaries, sprint sequence, estimates, and feature flags.
4. Identify every danger-zone file and required owner approval before implementation.
5. Define end-to-end tests at the real workflow altitude: initial import → incremental update → dashboard → issue → investigation → action → correction → recheck.
6. Confirm Postgres, tenant-isolation, cache-versioning, migration, rollback, and observability gates.
7. Return open product decisions to Founder/PM; do not resolve them silently in code.
8. After approval, execute only on isolated sprint/feature branches and hand back per-task commit SHAs plus exact gate results.

**Requested CTO output:** a decision-ready technical plan—not code—followed by implementation only after Founder/PM approves the architecture, sequencing, and MVP trade-offs.
