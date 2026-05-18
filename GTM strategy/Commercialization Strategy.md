# ORCA — Commercialization Strategy & North Star
## Enterprise AI Control Plane for Vietnam & SEA · May 2026

---

## CEO Thesis

ORCA is not a chatbot company, a BI dashboard company, or a "better agent" company.

ORCA's strategic destination is to become the **Enterprise AI Control Plane**: the trusted operating layer that sits between AI agents and enterprise systems, giving organizations semantic consistency, governance, interoperability, memory, and verifiable execution.

The first wedge is Vietnamese chat-to-data analytics for Finance and Operations because it has urgent pain, measurable ROI, and high trust requirements. But analytics is the entry point, not the final category.

The market will not lack AI. Every SaaS product, department, workflow, and employee will have agents. The enterprise problem will become:

> How do we control, connect, govern, and trust hundreds of AI agents?

That is the opportunity ORCA is built for.

---

## North Star

In three years, ORCA should be the default AI middleware layer for Vietnamese and SEA enterprises:

- Every AI request can pass through ORCA before it touches enterprise data or tools.
- Every metric, entity, workflow, and policy has a governed semantic definition.
- Every agent has an identity, owner, permission set, reliability history, cost profile, and audit trail.
- Every answer can show source, lineage, confidence, policy compliance, and reproducibility.
- Every enterprise can plug in multiple models, agents, copilots, ERP tools, and internal workflows without losing control.

The strategic category is:

**Enterprise AI Operating Layer**

The customer-facing positioning can vary by maturity:

- Year 1: **Trusted AI Analytics Infrastructure**
- Year 2: **Enterprise AI Runtime**
- Year 3: **Enterprise AI Control Plane**

---

## Strategic Non-Goals

ORCA should not compete on commoditized surfaces:

- Not the prettiest chat UI.
- Not the cheapest BI dashboard.
- Not a generic RAG wrapper.
- Not a prompt library.
- Not the "best agent" in one narrow workflow.
- Not a race to build 100 shallow connectors.

Those layers will be copied quickly. ORCA's moat must sit deeper: semantics, governance, institutional memory, orchestration, and trust.

---

## The Six Moats

### 1. Enterprise Semantic Graph

This is the core moat.

Generic AI understands the word "revenue". ORCA must understand whether a customer means recognized revenue, invoiced revenue, contract value, billing progress, project-level revenue, BU-level revenue, or adjusted management revenue.

The semantic graph includes:

- Business ontology: KPI, entity, workflow, glossary, formula, grain, time logic, owner.
- Relationship graph: project to customer, vendor to contract, invoice to procurement, employee to BU.
- Policy graph: who can read, ask, approve, export, or execute under which conditions.
- Operational graph: system dependencies, workflow chains, approval hierarchy, ownership.

Repo implication:

- `metric_registry`, semantic YAML/templates, tenant overrides, schema allowlists, prompt contracts, and SQL validators are strategic assets.
- Any change to KPI logic, planner behavior, SQL generation, or cache semantics must be treated as a semantic change, verified through demo/eval scripts, and versioned deliberately.

### 2. AI Governance Runtime

Future enterprises will fear shadow AI: employees connecting generic agents to databases, agents sending emails, AI querying payroll, or copilots hallucinating contract clauses.

ORCA should become the controlled runtime where AI actions are authorized, traced, and governed.

The runtime must handle:

- Auth, SSO, RBAC, and row-level security.
- Audit logs and execution tracing.
- Semantic permissions.
- Approval workflow.
- Prompt filtering and output validation.
- Tool gating and rate limits.
- Cost controls.

Repo implication:

- Security, audit, RBAC, row-level scoping, cost observability, and policy enforcement are product primitives, not enterprise afterthoughts.
- Public UI and onboarding can be light, but runtime trust cannot be optional.

### 3. Shared Institutional Memory

When enterprises have many agents, the failure mode is duplicated context and inconsistent answers.

ORCA's memory layer should become shared organizational cognition:

- Project history.
- Vendor behavior.
- KPI lineage.
- Prior decisions.
- Feedback-approved examples.
- Operational patterns.
- Known exceptions and adjustment rules.

Repo implication:

- Few-shot learning, semantic SQL cache, feedback loops, audit history, and future memory stores should converge into a governed institutional memory layer.
- Memory must be scoped, explainable, and permission-aware.

### 4. Cross-Agent Orchestration Graph

The future enterprise will run OpenAI agents, Claude agents, ERP copilots, internal workflows, and vendor AI tools. ORCA should coordinate them.

Example:

```text
CEO asks:
"Tại sao margin giảm?"

ORCA routes to:
1. Finance agent
2. Procurement agent
3. Contract agent
4. PMO agent
5. Risk agent

ORCA then:
- merges evidence
- resolves conflicts
- validates semantics
- explains provenance
```

Repo implication:

- Connector abstraction, MCP gateway work, agent registry, tool schemas, and workflow graphs are part of the long-term platform, even when the first product experience is a single chat screen.

### 5. Trust & Verifiability Layer

Enterprise AI cannot stop at "the answer sounds right".

Every meaningful response should move toward:

- Source.
- Confidence.
- Lineage.
- Policy compliance.
- Reproducibility.
- Approval status where needed.
- Explanation of ambiguity or missing data.

Example target response shape:

```text
Margin giảm 12%.

Confidence: 91%
Sources:
- ERP billing
- procurement costs
- project delay logs

Verified against:
- approved KPI definition v3.2
```

Repo implication:

- Narrative insight, chart config, SQL, retrieved documents, and audit records should be treated as one evidence package.
- UX should make trust inspectable without turning the app into a compliance maze.

### 6. AI Identity & Capability Registry

Enterprises will need inventory and governance for hundreds of agents.

ORCA should know:

- Which agent exists.
- What it can do.
- Which systems it can access.
- Who owns it.
- How reliable it is.
- How much it costs.
- What it did historically.

Target registry shape:

```text
Agent: FinanceVarianceAgent

Permissions:
- revenue.read
- billing.read

Restrictions:
- cannot export raw payroll

Reliability:
92%

Owner:
Finance Data Office
```

Repo implication:

- Agent capability registry and policy-aware tool execution should be designed as first-class platform concepts, not bolted on after multi-agent adoption arrives.

---

## Product Doctrine

Every roadmap item should strengthen at least one moat.

| Question | Decision Rule |
|---|---|
| Does it improve semantic correctness? | Prioritize if it compounds across customers or domains. |
| Does it improve governance or trust? | Prioritize for enterprise readiness even if it is not flashy. |
| Does it create reusable institutional memory? | Prioritize if it is scoped and auditable. |
| Does it improve interoperability with enterprise systems or agents? | Prioritize if it avoids one-off connector sprawl. |
| Is it only UI polish, generic prompting, or shallow RAG? | Do only when needed for conversion, demo quality, or trust. |
| Does it require touching prompts, planner logic, SQL allowlists, cache keys, or schema semantics? | Treat as high-impact. Verify with evals and demo scripts before calling it done. |

---

## Current Wedge

The current implementation in `ptsc-chat-data/` is the wedge:

**Vietnamese question → planned intent → guarded SQL/RAG → rows + charts + narrative insight**

This is strategically valuable because Finance/Ops analytics forces ORCA to solve hard enterprise problems early:

- Vietnamese business language.
- Ambiguous KPI definitions.
- Messy ERP and Excel data.
- RBAC and row-level scoping.
- Auditability.
- SQL safety.
- Cost control.
- Feedback-based learning.
- Executive-grade trust.

The wedge should be sold as:

**Conversational operational intelligence with enterprise-grade governance**

Not:

**Chatbot BI**

---

## Commercial Strategy

ORCA has two near-term motions, but one strategy.

### Motion 1 — Strategic Enterprise Pilots

Purpose:

- Prove ORCA can handle real enterprise data, politics, security, and governance.
- Build the semantic graph from messy institutional reality.
- Establish executive trust and referenceable outcomes.

Ideal customers:

- EPC, oil & gas services, manufacturing, logistics, infrastructure, energy, large VN enterprises.
- Initial buyer: CFO, COO, CIO, CDO, or Finance Transformation sponsor.
- First domain: Finance and Operations analytics.

Year 1 targets:

- 5-10 enterprise pilots.
- 3-5 paying enterprise customers.
- $80k-$250k ACV per serious enterprise account depending on scope.
- Strong preference for lighthouse accounts over high-volume low-trust logos.

Packaging baseline:

| Package | Scope | Target ACV |
|---|---|---|
| Foundation | One domain, semantic registry, governed deployment, KPI catalog, audit, training | $40k-$100k |
| Expansion | 2-4 domains, connectors, RBAC matrix, document corpus, domain ontology | $100k-$220k |
| Enterprise Control | SSO, governance runtime, trust layer, hybrid SQL/RAG, SLA, compliance posture | $220k-$500k+ |

### Motion 2 — Productized Fast Track

Purpose:

- Create a low-friction public funnel.
- Standardize onboarding, templates, and tenant isolation.
- Generate usage data and learn repeatable patterns.
- Serve mid-market customers without custom delivery.

This motion is useful only if it strengthens the platform. It must not pull ORCA into a generic self-serve BI race.

Year 1 targets:

- 30-50 SaaS tenants.
- Clear onboarding funnel from public site to first useful query.
- Starter/Growth/Business packaging can remain as a market test.
- Product learnings should feed semantic templates, connector runtime, and trust UX.

Pricing baseline:

| Plan | Price | Strategic Purpose |
|---|---:|---|
| Starter | $149/month | Validate self-serve onboarding and small-team usage. |
| Growth | $499/month | Main mid-market learning tier. |
| Business | $1,499/month | Bridge to enterprise sales when governance needs increase. |

### Motion 3 — Partnerships

Purpose:

- Turn ORCA into infrastructure inside existing enterprise ecosystems.
- Reduce distribution friction.
- Let SIs deliver implementation while ORCA owns the runtime and semantic layer.

Priority partners:

- ERP/accounting: MISA, Bravo, Fast, SAP Vietnam, Oracle Vietnam.
- System integrators: FPT, CMC, Deloitte, KPMG, PwC.
- Cloud and government/SOE channels: FPT Cloud, Viettel IDC, VNPT, relevant industry associations.

Partner rule:

ORCA can share services revenue, but should not give away the semantic registry, governance runtime, policy engine, or trust layer as mere implementation artifacts. Those are the platform.

---

## 3-Year Roadmap

### Year 1 — Win The Right To Exist

Theme:

**Trusted AI Analytics Infrastructure**

Strategic goal:

- Validate enterprise value.
- Build the semantic moat.
- Prove governance and trust.
- Avoid premature mass-market scaling.

Commercial targets:

- 5-10 enterprise pilots.
- 3-5 paying enterprise customers.
- 30-50 SaaS tenants.
- $150k-$400k ARR equivalent.

Product priorities:

1. **Enterprise Semantic Registry v1**
   - Metrics, aliases, formula, grain, source tables, owners, definitions, approval status.
   - Must support tenant/domain overrides without losing source-of-truth discipline.

2. **Governance Runtime v1**
   - RBAC, row-level security, audit, execution tracing, semantic permissions, approval workflow.
   - Every AI action should be observable.

3. **Connector Runtime v1**
   - Do not build 100 connectors.
   - Prioritize PostgreSQL, SQL Server, Excel, SharePoint, MISA, Bravo.
   - Standardize data contracts and semantics over connector count.

4. **Trust Layer v1**
   - Source, confidence, SQL visibility where appropriate, lineage, reproducibility.
   - Make answers boardroom-usable, not merely conversational.

5. **Agent Capability Registry v0**
   - Begin modeling agents, tools, permissions, owners, reliability, and cost profile.

6. **MCP Gateway v0/v1**
   - Prepare for external agents to call ORCA runtime rather than enterprise systems directly.

GTM priorities:

- Lead with Finance + Operations analytics.
- Sell to enterprises where trust matters more than novelty.
- Use public Fast Track as a lead-gen and productization lab, not as the company identity.
- Build 1-2 ERP/SI relationships, but do not depend on channels for Year 1 survival.

Year 1 success means:

ORCA is known as an **AI analytics infrastructure company**, not a chatbot startup.

### Year 2 — Become AI Middleware

Theme:

**Connect and Govern Enterprise AI**

Strategic goal:

- Move from analytics platform to enterprise AI runtime.
- Let other agents, copilots, and workflows call ORCA for governed access to enterprise data and tools.

Commercial targets:

- 20-40 enterprise customers.
- 200+ AI-enabled users per large organization.
- $1M-$3M ARR equivalent.
- At least one meaningful ERP vendor, one SI partner, and one large enterprise ecosystem using ORCA as AI layer.

Product priorities:

1. **ORCA MCP Platform**
   - MCP-compatible gateway.
   - Standardized tool execution.
   - Policy-aware orchestration.

2. **Organizational Memory Layer**
   - Project history, vendor behavior, KPI lineage, prior decisions, operational patterns.
   - Permission-aware and explainable.

3. **Cross-Agent Orchestration**
   - Workflow graph, capability routing, conflict resolution, evidence merge.

4. **AI Observability Platform**
   - AI cost, agent reliability, hallucination risk, execution graph, tool usage, policy violations.

5. **AI Policy Engine**
   - Example: sensitive financial query requires approval before raw export or external action.

GTM priorities:

- Enterprise runtime sales: governance, orchestration, trust, and AI infrastructure.
- ERP partnerships: ORCA as the controlled runtime for ERP copilots.
- SI ecosystem: train partners to deliver deployment while ORCA owns platform license and architecture.

Year 2 success means:

ORCA is no longer just where users ask questions. It is where enterprise AI requests are governed.

### Year 3 — Become The AI Operating Layer

Theme:

**Trusted AI Layer for Enterprise Operations**

Strategic goal:

- Become the default semantic, governance, and execution layer for enterprise AI in Vietnam and SEA.

Commercial targets:

- $5M-$15M ARR potential.
- 100+ enterprise customers.
- Thousands of active agents and workflows governed through ORCA.
- Distribution increasingly driven by ERP/SI ecosystems.

Product priorities:

1. **AI OS / Control Plane**
   - Enterprise-wide AI topology.
   - AI identity management.
   - Capability governance.
   - Orchestration fabric.

2. **Autonomous Enterprise Workflows**
   - Example: procurement anomaly → investigate → validate contract → check vendor history → estimate financial impact → draft escalation → request approval.

3. **Enterprise Knowledge Graph**
   - Move beyond metrics into people graph, process graph, dependency graph, decision graph, and operational graph.

4. **Multi-Model Runtime**
   - OpenAI, Claude, Gemini, local models, domain-specific models.
   - Customer avoids model lock-in while ORCA preserves governance and semantics.

5. **AI Compliance Layer**
   - Auditability, explainability, reproducibility, regulatory reporting, policy compliance.

Year 3 success means:

ORCA has evolved from product to platform to ecosystem layer.

---

## Metrics That Matter

### Strategic Metrics

- Number of governed enterprise AI interactions.
- Number of approved semantic definitions.
- Number of domains mapped into the semantic graph.
- Number of systems and agents connected through ORCA runtime.
- Percentage of responses with source, lineage, confidence, and reproducibility.
- Policy violations caught before execution.
- Reusable memory objects created from feedback, audit, and decisions.

### Commercial Metrics

- Enterprise pilot-to-paid conversion.
- ACV and expansion ACV by domain.
- Gross margin after delivery effort and LLM/tool cost.
- Sales cycle by segment.
- Partner-sourced pipeline.
- Tenant activation rate and first-query success rate.
- Retention by weekly active teams and recurring executive workflows.

### Product Quality Metrics

- Query accuracy against accepted KPI definitions.
- SQL validation catch rate.
- Cache hit rate where semantics are stable.
- Cost per governed interaction.
- P95 response latency for analytics queries.
- Audit completeness.
- Evaluation pass rate for demo and customer-specific suites.

---

## Key Risks

| Risk | Why It Matters | Response |
|---|---|---|
| ORCA is perceived as "just a chatbot" | Commoditized category, weak budget authority | Lead with trusted AI infrastructure, governance, semantic layer, and operational intelligence. |
| Product over-indexes on SaaS self-service | Pulls roadmap toward shallow onboarding and away from moat | Keep Fast Track as productization lab; enterprise trust remains the strategy. |
| Semantic layer becomes customer-specific consulting artifact | Moat fails to compound | Build reusable registry, templates, overrides, versioning, and governance workflow. |
| Connector roadmap becomes sprawl | Delivery burden rises without defensibility | Prioritize connector runtime and data contracts over connector count. |
| Governance is delayed until "enterprise later" | Trust gap blocks serious buyers | Treat audit, RBAC, policy, traceability, and cost controls as core runtime. |
| Agents commoditize faster than expected | Single-agent product loses value | Build registry, MCP gateway, orchestration, and control plane before customers have hundreds of agents. |
| Model/vendor dependency | Margin and reliability risk | Keep ORCA model-agnostic; governance and semantics sit above model choice. |

---

## Repository Decision Standard

This document is the north star for the repo.

When a roadmap, ADR, UI plan, security guide, or implementation task conflicts with this strategy, prefer the option that deepens:

1. Enterprise semantic graph.
2. AI governance runtime.
3. Shared institutional memory.
4. Cross-agent orchestration.
5. Trust and verifiability.
6. AI identity and capability registry.

Execution docs remain useful, but they are subordinate:

- [01-two-track-roadmap.md](01-two-track-roadmap.md) — execution planning across common, Fast Track, Deep Track.
- [02-fast-track-website-plan.md](02-fast-track-website-plan.md) — public onboarding and SaaS funnel details.
- [03-industry-templates-catalog.md](03-industry-templates-catalog.md) — reusable semantic template direction.
- [04-execution-todos.md](04-execution-todos.md) — operational task backlog.
- [06-security-implementation-guide.md](06-security-implementation-guide.md) — governance and trust hardening.
- [07-ui-scope-freeze-report.md](07-ui-scope-freeze-report.md) — public UI release state.

If a future task improves conversion but weakens trust, semantics, or governance, it is probably not worth doing.

If a future task makes ORCA a stronger control plane even before customers ask for it explicitly, it deserves serious consideration.

---

## Final Strategic Sentence

AI apps will explode. AI agents will commoditize. Enterprises will not lack AI; they will lack coherence, governance, interoperability, semantic consistency, and trusted execution.

ORCA wins by becoming that layer.
