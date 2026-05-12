# ORCA AI — Commercialization Strategy
## Investor-Grade Go-to-Market Framework · May 2026

---

## Context

ORCA AI is a Vietnamese-language, domain-specific chat-to-data analytics platform built initially for PTSC (oil & gas). The technical stack is production-grade for single-tenant Phase 2 deployment: FastAPI backend, React/Vite frontend, PostgreSQL + pgvector, multi-tier LLM routing (intent → SQL → reasoning), hybrid vector + BM25 RAG, RBAC row-level scoping, semantic SQL cache, streaming SSE responses, and a full audit/cost observability stack.

The platform's core moat is the combination of:
1. **Vietnamese NLP + domain KPI understanding** — not achievable with generic Copilot/ChatGPT
2. **Hybrid SQL + RAG fusion** (Phase 3 T3.21) — answering "what does this contract say AND what is the project's profit?" in a single response
3. **Schema validation + hallucination blocking** — ~80% SQL errors caught before execution
4. **Feedback loop → few-shot promotion** — the system gets measurably smarter per customer over time

Phase 2 pilot (10–20 F&A users) validates ROI before any commercialization spend. This strategy assumes Phase 2 succeeds and maps the path from that proof point to two parallel revenue tracks.

---

## Track 1 — Fast Track: Scalable SaaS Model

### 1.1 Product Positioning

**Category:** Embedded analytics co-pilot for mid-market enterprises in Vietnam and Southeast Asia
**Tagline:** "Ask your data in Vietnamese. Get boardroom-ready answers in seconds."
**Core promise:** Any finance, operations, or commercial analyst can query structured data + company documents without writing SQL, without waiting for IT, and without learning a BI tool.

**Differentiation vs incumbents:**

| Competitor | Gap ORCA fills |
|---|---|
| Power BI / Tableau | Requires trained users; no natural language; no Vietnamese; no document synthesis |
| ChatGPT / Copilot | Generic; no domain KPIs; no company-specific schema; hallucination risk on financials |
| ThoughtSpot / Sisense NLQ | English-only; no RAG; no document Q&A; expensive, US-centric |
| Local BI vendors (VN) | No NLP layer; no AI insights; no feedback loop |

### 1.2 Ideal Customer Segments

**Primary (Vietnam, Year 1):**
- Mid-market enterprises (200–2,000 employees): manufacturing, construction, oil & gas services, logistics, real estate development
- Finance & Accounting teams (5–50 users per org) who manage monthly reporting cycles in Excel
- Organizations already on ERP (SAP, Oracle, Bravo, MISA) but lacking an analytics layer

**Secondary (Vietnam, Year 1–2):**
- Project-driven companies: engineering/EPC firms, infrastructure contractors, energy companies
- Organizations with large contract/document repositories (procurement, legal, compliance)

**International (Year 2+):**
- Southeast Asia mid-market: Thailand, Indonesia, Philippines (adapt NLP layer per language)
- Vietnamese diaspora-owned businesses in US/Australia with Vietnam operations
- Global companies with Vietnam-based F&A or operations teams

**Exclusions (Fast Track):** Regulated financial institutions (banks, insurance), government entities — route these to Deep Track.

### 1.3 Onboarding Flow

```
Step 1 — Sign up (self-service, 2 minutes)
  → Email + company name + industry vertical + team size
  → Auto-provisioned workspace (org_id isolation, Postgres schema per tenant)
  → 14-day free trial, no credit card

Step 2 — Data connection (guided, <30 minutes)
  Option A: Upload Excel/CSV (FNA data contract template provided)
    → Auto-validation (fna_excel_importer.py + validate_fna_source.py)
    → Error report if schema mismatch → guided fix wizard
    → Import completes, semantic layer auto-generated from column names
  Option B: Connect PostgreSQL / DuckDB / data warehouse
    → Connection string + schema selector
    → Schema introspection → LLM auto-generates KPI definitions + table descriptions
    → Human review step: "Does this look right?" → approve or edit
  Option C: API push (for ERP integrations)
    → Webhook endpoint per org; customer pushes JSON batches
    → Schema validated on ingestion

Step 3 — Document ingestion (optional, 10 minutes)
  → Drag-and-drop PDF/DOCX/TXT (contracts, policies, reports)
  → Auto-tagged by doc_type (contract/policy/regulation/audit)
  → Department + project scope tagging for RBAC

Step 4 — First query (immediate value)
  → Suggested starter questions based on detected schema
  → "Try asking: Top 5 dự án theo doanh thu tháng này"
  → First answer < 10 seconds

Step 5 — Invite team (viral loop)
  → Admin invites analysts → email invite → role assignment (Viewer/Analyst/Admin)
  → Usage dashboard shows team activity

Step 6 — Upgrade prompt (Day 7 and Day 14)
  → Show query count, tokens used, ROI estimate ("~4 hours of analyst time saved")
  → Upgrade to paid plan with 1-click
```

### 1.4 Pricing Model

**Model: Seat-based subscription + usage overage (hybrid)**

Rationale: Seat-based is predictable for customers (budgetable), usage overage captures LLM cost pass-through without risk of margin compression.

```
┌─────────────────────────────────────────────────────────────────────┐
│  STARTER          │  GROWTH              │  BUSINESS              │
│  $149/month       │  $499/month          │  $1,499/month          │
│  (3 seats)        │  (10 seats)          │  (30 seats)            │
├───────────────────┼──────────────────────┼────────────────────────┤
│ 1 data source     │ 5 data sources       │ Unlimited sources      │
│ Excel/CSV only    │ + Postgres/DWH       │ + API push             │
│ 500 queries/mo    │ 2,000 queries/mo     │ 10,000 queries/mo      │
│ 10 RAG docs       │ 100 RAG docs         │ Unlimited RAG docs     │
│ 7-day log         │ 90-day log           │ 1-year log + export    │
│ Email support     │ Chat support         │ Dedicated CSM          │
│                   │ + Feedback loop      │ + Custom KPI config    │
│                   │ + Semantic cache     │ + White-label option   │
└───────────────────┴──────────────────────┴────────────────────────┘

ENTERPRISE: Custom pricing (see Track 2 for large orgs)

Overage: $0.08/query above plan limit (covers ~$0.03 LLM cost + margin)
Add-on seats: $39/seat/month (Starter), $29/seat (Growth), $25/seat (Business)

Vietnam pricing (VND): Apply ~0.85x USD rate, billed quarterly preferred
Annual discount: 20% off (improves CAC payback, reduces churn)
```

**Unit Economics Targets:**
- LLM cost per query (multi-tier routing + cache): ~$0.025–$0.04 average
- Semantic cache hit rate target: 35–45% (cuts LLM cost nearly in half)
- Gross margin target: 72–78% (software margin, not counting CSM for Business tier)
- Payback period: <6 months (Growth), <4 months (Starter)

### 1.5 Technical Architecture Assumptions (SaaS)

**Multi-tenancy model:** Schema-per-tenant in Postgres (not database-per-tenant) — balances isolation with operational cost. Each tenant gets `org_{id}.*` schema prefix. The `fna_data_contract.py` + `document_store.py` already use parameterized queries; adding `search_path = org_{id}` to the connection pool is the key change.

**Infrastructure stack:**
```
Frontend:  Vercel (Next.js wrapper) or CloudFlare Pages
Backend:   Kubernetes (GKE or EKS), 2–3 replicas minimum
Database:  Cloud SQL Postgres (managed) or Supabase + pgvector
Cache:     Redis Cloud (Upstash) for session + semantic SQL cache
LLM:       OpenAI API (multi-tier: nano → mini → standard)
Embeddings: OpenAI text-embedding-3-small (batch 64, cost-controlled)
Storage:   GCS / S3 for document blobs (pre-signed URLs)
Auth:      Auth0 or Supabase Auth (JWT → X-PTSC-User/Role headers)
Observability: Prometheus + Grafana (latency, cost, error rate per tenant)
```

**Key SaaS build items (6–8 weeks post-Phase 2):**
1. Multi-org workspace isolation (org_id in all DB queries)
2. SSO/OIDC via Auth0 (replaces header-based auth)
3. Stripe billing integration (metered + seat subscription)
4. Self-service onboarding wizard (schema validator + guided fix)
5. dbt YAML semantic layer (replace hardcoded KPI_DEFINITIONS)
6. K8s Helm chart + CI/CD pipeline
7. Admin dashboard (usage, cost, user management per org)

### 1.6 Scalability and Automation Strategy

**LLM cost control (already in codebase):**
- Multi-tier routing: 70% of queries → nano model ($0.001/1K tokens), 20% → mini, 10% → standard
- Semantic SQL cache: identical/similar questions reuse cached SQL (pgvector similarity search)
- Few-shot promotion: high-rating queries promoted to few-shot bank → reduces tokens needed per query

**Operational automation targets:**
- Onboarding: 100% self-service (no human touch for Starter/Growth)
- Support: AI-first (FAQ bot handles schema questions, pricing, data format issues)
- Data refresh: Customer manages via upload or scheduled API push (no ORCA ops involvement)
- Incident response: Auto-alert on LLM error rate >5%, latency p95 >8s, cost anomaly >2x baseline

**Scaling triggers:**
- 50 tenants: Add dedicated read replica for analytics queries
- 200 tenants: Shard by tenant size (heavy users → dedicated Postgres instance)
- 500 tenants: Consider Qdrant for vector store (offload pgvector at scale)

### 1.7 Customer Acquisition Channels

**Vietnam (Year 1):**
1. **Direct outbound (highest ROI early):** Target CFOs/Finance Directors at EPC, O&G services, manufacturing companies. LinkedIn Sales Navigator + warm intros via PTSC network. 20 pilot prospects → 5 paid.
2. **Partner channel:** Vietnamese ERP/accounting software vendors (MISA, Bravo, Fast) — white-label integration. MISA has 300,000+ SME customers; a native integration is a force multiplier.
3. **Content marketing (Vietnamese):** YouTube tutorials ("Hỏi dữ liệu tài chính không cần SQL"), LinkedIn thought leadership, VietnamWorks/CafeBiz placement. Target searches: "phân tích dữ liệu không cần kỹ thuật", "AI báo cáo tài chính".
4. **Industry events:** Vietnam Oil & Gas Forum, Finance Innovation Vietnam, Vietnam ERP Summit.
5. **Free tier / trial:** 14-day trial with guided onboarding drives organic signups.

**International (Year 2+):**
1. **Product Hunt launch** (English UI + demo video)
2. **G2 / Capterra listing** (BI and Analytics Tools category)
3. **SEA-focused VC / accelerator networks** (e.g., Iterative, 500 Global SEA)
4. **Partner with regional SIs** (Deloitte SEA, PwC Vietnam, local digital transformation firms)

### 1.8 Retention and Upsell Mechanisms

**Retention:**
- **Feedback loop stickiness:** Every thumbs-up trains the customer's own few-shot bank. The longer they use it, the more accurate it gets for their specific data. Switching cost grows over time.
- **Weekly digest email:** "Your team asked 47 questions this week. Top insight: Project X revenue down 18% vs last month." (auto-generated from query logs)
- **Health score monitoring:** Track query volume, cache hit rate, error rate per tenant. Auto-trigger CSM intervention if weekly queries drop >30%.
- **Semantic cache ROI report:** Monthly "Your team saved ~X hours and $Y in LLM costs this month via ORCA's smart caching."

**Upsell triggers:**
- Query limit approaching: in-app nudge + email 3 days before overage
- New domain detected in questions (PMO, Procurement): "Looks like you're asking about project timelines — connect your PMO data to unlock deeper answers"
- Document uploads nearing limit: upgrade prompt to unlock unlimited RAG
- Team growing: "Add 3 more analysts for $87/month"

### 1.9 Localization Considerations

**Vietnam:**
- Vietnamese NLP is the core product — already built (query planner, SQL prompt, insight generation all in Vietnamese)
- UI: full Vietnamese + English toggle
- Currency: VND pricing with quarterly billing (preferred by Vietnamese CFOs)
- Data residency: Option to deploy on-premise or Vietnam-based cloud (FPT Cloud, Viettel IDC) for sensitive data policy compliance
- Support: Vietnamese-language chat support + documentation
- Compliance: Nghị định 13/2023/NĐ-CP (personal data protection) — PII masking required before Phase 3

**International:**
- Language layer abstraction: `INTENT_MODEL`, `SQL_SYSTEM_PROMPT`, `INSIGHT_SYSTEM_PROMPT` already parameterized by language. Adding English/Thai/Bahasa requires prompt localization + embedding model validation.
- English UI: already available (frontend language toggle)
- Payment: Stripe (USD/EUR) with automatic tax (Stripe Tax)
- Data residency: Multi-region Postgres (US-East, Singapore, EU) with tenant-level region assignment

---

## Track 2 — Deep Track: Enterprise Consulting Model

### 2.1 Enterprise Sales Approach

**Target profile:**
- Large enterprises (2,000+ employees) and state-owned enterprises (SOEs) in Vietnam
- Regulated industries: banking (Vietcombank, BIDV, VP Bank), insurance, energy (PetroVietnam group), infrastructure, government-adjacent entities
- International: Regional headquarters of MNCs with Vietnam/SEA operations requiring local-language analytics

**Sales motion: "Land and expand" via proof-of-value pilot**
```
Stage 1 — Discovery (2–4 weeks)
  → Executive sponsor identification (CFO, CIO, or CDO)
  → Pain mapping: current reporting cycle time, analyst headcount, data silos
  → Demo: live on customer's sample data (3 questions, 20 minutes)
  → Output: preliminary solution scope + ROI estimate

Stage 2 — Scoping (2–4 weeks)
  → Technical discovery: ERP/DWH landscape, data quality, security requirements
  → Stakeholder map: IT, Finance, Compliance, Legal sign-off
  → Output: Solution Design Document (SDD) + Statement of Work (SOW)

Stage 3 — Pilot (4–8 weeks)
  → Limited deployment: 1 domain (F&A), 10–20 users, controlled data
  → Success criteria agreed in SOW (e.g., 80% query accuracy, <5s P95 latency)
  → Weekly steering committee review
  → Output: Pilot report + expansion proposal

Stage 4 — Expansion contract (post-pilot)
  → Expand to 2–5 domains, 50–500 users
  → Annual license + support retainer
  → Strategic partnership framework (preferred vendor status)
```

**Sales team composition (Year 1):**
- 1 Enterprise Account Executive (Vietnam-focused)
- 1 Solution Architect (pre-sales technical demos + SDD)
- 1 Delivery Lead (post-contract, manages implementation)
Target: 3–5 enterprise contracts in Year 1 at $80,000–$200,000 ACV each

### 2.2 Service Packaging

**Package A — Foundation ($40,000–$80,000, 8–12 weeks)**
For organizations starting from scratch with one domain (F&A):
- Data architecture review + FNA contract mapping
- Platform deployment (on-premise or private cloud)
- Schema configuration + KPI definitions (up to 20 KPIs)
- RBAC policy design + implementation
- 1 domain document corpus ingestion (up to 500 documents)
- End-user training (2 workshops, up to 20 users)
- 3-month hypercare support
- Deliverables: SDD, KPI catalog, user guide, acceptance test report

**Package B — Expansion ($80,000–$150,000, 12–20 weeks)**
For organizations adding 2–4 domains (PMO, Procurement, Asset, Manpower):
- Everything in Foundation plus:
- Domain ontology design for each new domain
- ERP/DWH API integration (read connector to SAP/Oracle/Bravo)
- Custom semantic layer (dbt YAML) + version control workflow
- Advanced RBAC (department/project/BU multi-level scoping)
- Document corpus: up to 2,000 documents with metadata tagging
- Change management workshop (managers + IT)
- 6-month support retainer
- Deliverables: integration specs, semantic layer repo, change management plan

**Package C — Enterprise Platform ($150,000–$350,000+, 20–36 weeks)**
For large/regulated organizations requiring full governance:
- Everything in Expansion plus:
- SSO/OIDC integration (Azure AD / Entra, Google Workspace)
- Audit trail + compliance reporting (SOC2-ready config, data residency)
- LLM governance: prompt version control, A/B testing, shadow deployment, rollback
- Hybrid SQL + RAG fusion (contract clause Q&A + financial metrics in one answer)
- Custom model fine-tuning on customer feedback corpus
- White-label branding (customer's product name, logo, color scheme)
- DR/BCP setup (RPO <4h, RTO <1h, cross-region)
- SLA: 99.5% uptime, <5s P95, dedicated support channel
- Deliverables: full system documentation, runbook, governance charter, DR plan

**Add-on services (sold separately):**
- Additional domain configuration: $15,000–$30,000 per domain
- Document corpus expansion: $5,000 per 1,000 documents
- Custom KPI/formula development: $8,000–$15,000
- Training workshop: $3,500/day
- Annual optimization retainer: $24,000–$60,000/year
- Model evaluation + quarterly accuracy report: $12,000/year

### 2.3 Delivery Methodology

**Based on a 3-phase iterative model:**

```
Phase A — Design (2–4 weeks)
  Sprint 1: Discovery, data audit, stakeholder alignment
  Sprint 2: Architecture design, KPI catalog workshop, RBAC matrix
  Gate: SDD sign-off by CIO + Finance Director

Phase B — Build & Validate (6–16 weeks)
  Sprint 3–4: Core platform setup, data pipeline, schema configuration
  Sprint 5–6: KPI validation with finance team (weekly review)
  Sprint 7–8: RBAC testing, security review, penetration test (if required)
  Sprint 9+: Domain expansion (if Package B/C)
  Gate: UAT sign-off, accuracy benchmark vs SOW success criteria

Phase C — Operate & Optimize (ongoing)
  Month 1–3: Hypercare (daily monitoring, <4h response SLA)
  Month 4–6: Optimization cycle (feedback loop review, few-shot bank curation)
  Year 2+: Annual model review, domain expansion proposals, contract renewal
```

**Quality gates at each sprint:** Demo to customer, acceptance criteria checklist, sign-off required before next sprint begins. This reduces scope creep and protects delivery margin.

### 2.4 Team Structure and Required Capabilities

**Core delivery team (Year 1, shared across 3–5 projects):**

| Role | Headcount | Key Skills |
|---|---|---|
| Solution Architect | 1 | ERP data modeling, DWH design, LLM prompt engineering, Vietnamese business domain |
| Data Engineer | 2 | Postgres, dbt, Python (ETL scripts already in codebase: `fna_excel_importer.py`, `seed_postgres_fna.py`) |
| AI/ML Engineer | 1 | LLM fine-tuning, RAG optimization, embedding evaluation |
| Frontend Engineer | 1 | React/Vite, white-label customization |
| Project Manager | 1 | Vietnamese enterprise PM experience, change management |
| Customer Success | 1 | Post-delivery adoption, training, renewal |

**Year 2 expansion:** Add domain specialists (Finance, PMO, Procurement) as "knowledge engineers" who own KPI catalog design. These are typically hired from the industry (ex-CFOs, finance directors) rather than from engineering.

### 2.5 Partnership Opportunities

**Tier 1 — System Integrators (highest leverage):**
- FPT Software, CMC Technology, VNG (Vietnam's largest tech firms)
- Deloitte Vietnam, PwC Vietnam, KPMG Vietnam (for regulated/banking sector)
- Model: ORCA provides platform license + training; SI delivers implementation. Revenue split: 60% ORCA / 40% SI on license; SI keeps consulting fees.

**Tier 2 — ERP/Software vendors:**
- SAP Vietnam, Oracle Vietnam: co-sell agreements (ORCA as analytics layer on top of their ERP)
- MISA, Bravo, Fast Accounting: OEM integration (embed ORCA chat in their product → white-label SaaS)

**Tier 3 — Industry associations:**
- Vietnam Oil & Gas Association (PVEP network)
- Vietnam CFO Club (Finance Director community)
- VNPT/Viettel: potential government/SOE channel

**Partnership economics:**
- SI referral fee: 15–20% of first-year contract value
- OEM revenue share: 30–40% of subscription revenue to ERP partner
- Co-sell with SAP/Oracle: access to enterprise pipeline, ORCA provides technical validation

### 2.6 Pricing Structure

```
License component (annual, per org):
  Platform license:         $30,000–$60,000/year (includes up to 50 seats)
  Additional seats:         $500/seat/year (above 50)
  Additional domains:       $8,000/domain/year
  Document corpus:          $2,000/1,000 docs/year

Implementation (one-time):
  Package A (Foundation):   $40,000–$80,000
  Package B (Expansion):    $80,000–$150,000
  Package C (Enterprise):   $150,000–$350,000+

Support retainer (annual, post-hypercare):
  Standard (email + SLA 24h): $15,000/year
  Premium (dedicated CSM + SLA 4h): $36,000/year
  Enterprise SLA (99.5%, dedicated Slack + SLA 1h): $60,000+/year

Total ACV range:
  Package A + Standard support: $85,000–$115,000
  Package B + Premium support:  $150,000–$220,000
  Package C + Enterprise SLA:   $240,000–$500,000+
```

### 2.7 Expansion Strategy — Large Enterprises and Regulated Industries

**Within an enterprise ("land and expand"):**
- Land in F&A (fastest ROI, clearest data, fewest stakeholders)
- Expand to PMO (project tracking), Procurement (vendor analysis), Asset (utilization KPIs)
- Each domain expansion is a new SOW at $40,000–$80,000
- Average 3–5 domain expansions per enterprise customer over 3 years → $200,000–$600,000 LTV per customer

**Regulated industries (banking, insurance):**
- Requires: on-premise or VPC deployment (no data leaving organization), PII masking, SOC2 report or equivalent
- Premium pricing (1.5–2x standard): security + compliance overhead is real but creates moat
- Entry point: Compliance/audit document Q&A (RAG-only, no customer transaction data) → lower risk, faster buy-in
- Expansion: Internal credit risk reporting, branch performance analytics

**Government/SOE (Vietnam):**
- Procurement via official tender (đấu thầu) — requires Vietnamese company entity
- Partner with FPT Software or CMC who have existing government relationships
- Focus: Ministry of Finance reporting tools, SOE (PetroVietnam, EVN, Vingroup) internal analytics

---

## Track Comparison

| Dimension | Fast Track (SaaS) | Deep Track (Enterprise) |
|---|---|---|
| **Revenue model** | Recurring subscription + usage overage | Implementation fees (one-time) + annual license + support retainer |
| **ACV per customer** | $1,800–$18,000 | $85,000–$500,000 |
| **Gross margin** | 72–78% (at scale, >200 tenants) | 45–60% (implementation heavy) |
| **Gross margin Year 1** | 40–55% (high fixed infra, low tenant count) | 50–65% (services-heavy, but high-value) |
| **Sales cycle** | 1–4 weeks (self-service) | 3–9 months (enterprise procurement) |
| **Scalability** | High — each new tenant adds marginal cost only | Low — headcount-constrained (1 SA handles 2–3 projects simultaneously) |
| **Required ops resources** | Infrastructure + SRE + customer success automation | Delivery team (SA, Data Eng, PM, CSM) — 5–7 FTEs per 3 active projects |
| **Revenue predictability** | High (subscription, monthly churn metric) | Medium (project-based one-time + renewal risk) |
| **CAC** | $500–$3,000 (content + trial-driven) | $15,000–$40,000 (enterprise sales team cost) |
| **CAC payback** | 4–8 months | 8–18 months |
| **Key risk** | Churn if onboarding friction too high; LLM cost exceeds pricing | Long sales cycles burn runway; delivery risk on complex projects |
| **Key barrier** | Multi-tenancy + SSO build (6–8 weeks); trust for cloud data hosting | Relationship-dependent; requires Vietnamese enterprise credibility |
| **Competitive moat** | Feedback loop stickiness + Vietnamese NLP accuracy compounding | Deep domain customization + knowledge of customer's data model |
| **SEA expansion** | High — self-service scales across borders with language localization | Medium — each new country requires local SI partnerships + legal entity |
| **Global expansion** | Medium — strong for Vietnamese diaspora + SEA; harder in US/EU without English NLP parity | Low near-term — language + relationship barrier |
| **Investment required (Year 1)** | $400,000–$700,000 (infra + engineering + growth) | $600,000–$1,000,000 (delivery team + enterprise sales) |
| **Break-even (customer count)** | ~80–120 paying tenants (Growth plan average) | ~4–6 enterprise contracts (Package B average) |
| **5-year revenue potential** | $5M–$20M ARR (if 500–2,000 tenants) | $3M–$8M ARR (if 15–30 enterprise clients, high ACV + renewal) |

---

## Recommended Execution Sequence

**Months 1–3 (Phase 2 — Validate):**
- Run PTSC F&A pilot (10–20 users, 50+ queries/week)
- Instrument: accuracy rate, query volume, feedback ratio, cost per query
- Begin scoping 3–5 enterprise prospects in parallel (Deep Track pipeline building)
- Do NOT build SaaS multi-tenancy yet — validate product-market fit first

**Months 4–6 (Post-pilot — Build SaaS foundations):**
- Multi-org workspace isolation (schema-per-tenant)
- Auth0 SSO integration
- Stripe billing + self-service trial
- Self-service onboarding wizard (schema validator + guided fix)
- Deploy first 3 paying SaaS customers (Fast Track)
- Close first enterprise contract (Deep Track, Package A)

**Months 7–12 (Scale both tracks):**
- SaaS: reach 30–50 paying tenants, optimize onboarding funnel, activate MISA/Bravo partnership
- Enterprise: 2–3 active implementations, 1 expansion in progress
- Build hybrid SQL + RAG fusion (T3.21) — this is the enterprise moat feature
- Raise seed/Series A based on PTSC pilot results + first SaaS MRR + enterprise ACV pipeline

**Year 2 — Expand:**
- SaaS: SEA language localization (Thai, Bahasa Indonesia), Product Hunt launch, G2 listing
- Enterprise: First SOE/banking client (Tier 1 regulated), FPT/Deloitte SI partnership active
- Both tracks: PMO + Procurement domain go live (doubles addressable data per customer)

---

## Key Assumptions and Risks

| Assumption | Risk if wrong | Mitigation |
|---|---|---|
| Phase 2 pilot achieves ≥80% query accuracy | Product doesn't meet bar; delays commercialization by 3–6 months | Run eval suite weekly; use feedback loop to improve before launch |
| Vietnamese enterprises willing to host data on cloud | On-premise requirement slows SaaS adoption | Offer FPT Cloud / VPC deployment option for Vietnam |
| LLM cost per query stays at $0.025–$0.04 | OpenAI price increase compresses margin | Multi-tier routing + semantic cache already reduce exposure; add Gemini/Claude API as fallback |
| MISA/Bravo partnership is achievable | Channel takes 12+ months to activate | Run direct sales in parallel; don't rely on channel for Year 1 revenue |
| Hybrid SQL + RAG (T3.21) ships in Phase 3 | Key enterprise moat delayed | Fast Track can sell without it; it's an upsell feature, not a prerequisite |
| Enterprise sales cycle < 9 months | Pipeline dries up; cash burn too high | Prioritize Package A (smaller deal, faster close) for first 3 enterprise clients |

---

## Files Modified by This Plan

None — this is a strategy document only, not a code change. No files in the repository are modified.
