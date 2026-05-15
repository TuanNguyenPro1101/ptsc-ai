# ORCA AI — Two-Track Execution Roadmap
## Common Foundation · Fast Track (SaaS) · Deep Track (Enterprise) · May 2026

---

## Context

Tài liệu này là **execution layer** dưới `Commercialization Strategy.md`. Mục đích: chia mọi việc cần làm thành 3 nhóm để business team + tech team chạy song song mà không vướng nhau.

- **NOW — Common Foundation**: việc *cả 2 track đều cần*, làm xong trước thì cả 2 cùng unblock.
- **Fast Track**: việc *chỉ Fast Track (SaaS self-service) cần*. Mid-market, ACV $1.8K–$18K, sales cycle 1–4 tuần.
- **Deep Track**: việc *chỉ Deep Track (Enterprise consulting) cần*. Large corp / regulated, ACV $85K–$500K, sales cycle 3–9 tháng.

**Cách đọc:** Mỗi task có 2 cột — **Business** và **Tech** — để 2 team đọc cùng lúc thấy phần của mình.

**Tham chiếu:**
- North-star: `GTM strategy/Commercialization Strategy.md`
- Task ID (T2.x / T3.x): `ptsc-chat-data/docs/ptsc-rollout-roadmap.md`
- Website chi tiết: `02-fast-track-website-plan.md`
- Industry templates: `03-industry-templates-catalog.md`

---

## Track Overview Matrix

| Dimension | Fast Track | Deep Track |
|---|---|---|
| Target | SMB/Mid-market, 200–2,000 employees | Large corp 2,000+ / regulated / SOE |
| ACV | $1,800–$18,000/year | $85,000–$500,000+/year |
| Sales cycle | 1–4 tuần (self-service) | 3–9 tháng (enterprise) |
| Channel | Website → trial → upgrade | Direct sales + SI partners |
| Deployment | Multi-tenant cloud | On-prem / VPC / dedicated cloud |
| Sản phẩm chính | Template-driven SaaS | Custom platform + domain workshops |
| Team Year 1 | Marketing + 1 CSM + product eng | 1 AE + 1 SA + 1 Delivery Lead + delivery team |
| Investment Year 1 | $400K–$700K | $600K–$1M |
| Break-even | ~80–120 paying tenants | ~4–6 enterprise contracts |
| Gross margin (mature) | 72–78% | 45–60% |

---

## NOW — Common Foundation (3 tháng đầu)

Nguyên tắc: làm xong những việc dưới đây trước khi tách 2 track. Mỗi việc unblock cả Fast + Deep.

### C1. Multi-tenancy & Workspace Isolation

| Business | Tech |
|---|---|
| Quyết định boundary "1 tenant = ?": <br>• 1 công ty = 1 tenant (default) <br>• 1 BU/subsidiary = 1 tenant (cho corp lớn có nhiều entity) <br>Tác động pricing: nếu cho phép multi-BU trong 1 tenant, cần seat-based; nếu mỗi BU 1 tenant, cần volume discount. | Schema-per-tenant trong Postgres (`org_{id}.*` prefix). <br>Thay đổi: <br>• `backend/postgres_pool.py` → thêm `search_path = org_{id}` khi acquire connection <br>• Migration: thêm `tenant_id` column vào `audit_log`, `feedback`, `document_chunks`, `learning_*` <br>• `backend/data_connector.py` → inject tenant context vào mọi query <br>**Effort: 3–4 tuần engineering** |

### C2. Auth & Identity Foundation

| Business | Tech |
|---|---|
| Chọn auth vendor (gợi ý: Supabase Auth cho Fast, Auth0/WorkOS cho Deep). Cân nhắc: <br>• Supabase: $25/mo + $0.00325/MAU — phù hợp SaaS <br>• Auth0: $130/mo cho 7K MAU + SSO addon đắt <br>• WorkOS: free tier dùng tốt cho enterprise SSO | Giữ header-based auth làm internal contract (`X-PTSC-User`, `X-PTSC-Role`, `X-PTSC-Department`). Thêm lớp JWT mapping ở edge: <br>• JWT verifier middleware <br>• Map JWT claims → headers cho backend <br>**Effort: 2 tuần engineering** |

### C3. Billing Foundation (Stripe)

| Business | Tech |
|---|---|
| Rà soát pricing trong Commercialization Strategy §1.4: <br>• Confirm 3 tier Starter/Growth/Business <br>• VND pricing: áp 0.85x USD hay tinh chỉnh? <br>• Annual discount: 20% (default) hay khác? <br>• Free tier hay 14-day trial only? (strategy hiện đề xuất trial) | Stripe setup: <br>• Tạo Products + Prices (3 tier x 2 currency x 2 cycle = 12 prices) <br>• Webhook handler: subscription state → org tier enforcement <br>• Usage counter: query count / RAG docs / seat count per org <br>• Stripe Tax cho VN VAT <br>**Effort: 2–3 tuần engineering** |

### C4. dbt-style YAML Semantic Layer (T3.2)

| Business | Tech |
|---|---|
| Draft 1 template `metrics.yml` để show structure cho team SME industry sau này dùng làm tham chiếu. <br>Decide: workflow review (PR-based hay UI-based?). | Thay `KPI_DEFINITIONS` hardcoded trong `backend/semantic.py` bằng YAML loader. <br>• Mỗi tenant load: `templates/<industry>/metrics.yml` + `tenant_overrides/<org_id>.yml` <br>• Merge logic: tenant override > template default <br>• Cache invalidation khi đổi <br>• Reuse `backend/metric_registry.py` làm base <br>**Effort: 2 tuần engineering** |

### C5. Hybrid SQL+RAG Fusion (T3.21) — Capability Moat

| Business | Tech |
|---|---|
| Chuẩn bị 5 câu hỏi hybrid để eval/demo: <br>vd: *"Hợp đồng X có quy định gì về thanh toán, và dự án này hiện tại đã thu được bao nhiêu %?"* — cần cả contract clause (RAG) + billing data (SQL). | Response fusion module trong `backend/planner.py`: <br>• Khi intent ambiguous giữa analytics + document → chạy cả 2 pipelines song song <br>• Merge response: SQL answer + RAG citations + insight narrative integrate <br>• UI: extend `RagAnswerCard` để show kèm SQL chart <br>**Effort: 3 tuần engineering** |

### C6. Public Website Marketing Foundation

| Business | Tech |
|---|---|
| • Confirm domain name (orcaai.io? orca-ai.com? ...) <br>• Copywriting landing page (VN + EN) <br>• SEO keyword research: "phân tích dữ liệu không cần SQL", "AI chat với dữ liệu doanh nghiệp", "Vietnamese BI alternative" <br>• Hire/contract: 1 content writer VN + 1 designer | Next.js + Tailwind, host Vercel. <br>• Landing page <br>• Pricing page <br>• /industries/[slug] (4 industry pages cho SEO) <br>• Blog với MDX <br>• Docs site (Mintlify hoặc Docusaurus) <br>**Detail trong `02-fast-track-website-plan.md`** |

### C7. Compliance Baseline

| Business | Tech |
|---|---|
| • Privacy policy (VN: Nghị định 13/2023/NĐ-CP) <br>• ToS, DPA template <br>• Cookie policy <br>• Data residency disclosure (cloud region) <br>• Hire/contract: legal review VN-licensed | • PII masking module (regex + LLM-based detection) <br>• Audit log retention 90 ngày (đã có via A5) <br>• Data export endpoint (GDPR/NĐ13 portability) <br>• Data deletion endpoint (right to erasure) <br>**Effort: 2 tuần engineering** |

**Common total effort: ~14–16 tuần engineering, 2–3 FTE business (PM, content, legal-coordinator). Có thể chạy parallel để xong trong 3 tháng calendar.**

---

## FAST TRACK — Self-Serve SaaS

Mục tiêu: 30 paying tenants trong 6 tháng đầu launch. Target customer: F&A, ops, commercial analyst tại mid-market (manufacturing, EPC, retail, real estate).

### F1. Self-service Signup Wizard

| Business | Tech |
|---|---|
| Viết email templates: <br>• Welcome (verify email) <br>• Day 3 check-in ("Bạn đã thử query đầu tiên chưa?") <br>• Day 7 upgrade prompt <br>• Day 11 trial-ending reminder <br>• Day 14 trial-ended | Wizard 8-step (detail trong `02-fast-track-website-plan.md`): <br>signup → email verify → org setup → plan select → industry template → upload → custom definitions → first query → invite team <br>**Effort: 3 tuần engineering** |

### F2. Industry Template Selection

| Business | Tech |
|---|---|
| Review template content với 1 SME per industry (4 industries × 1 SME × 1 tuần). <br>Track templates feedback: cập nhật KPI list nếu SME report thiếu. | Backend: <br>• Template loader đọc `templates/<industry>/` <br>• Khi user chọn industry trong wizard → ingest template metrics.yml + sample RAG corpus + starter questions vào tenant schema <br>UI: 4 industry cards với preview modal <br>**Detail trong `03-industry-templates-catalog.md`** |

### F3. Excel/CSV Upload Wizard

| Business | Tech |
|---|---|
| Viết hướng dẫn upload (3-min video) cho mỗi industry. <br>Template Excel mẫu cho user download trước khi upload. | Generic Excel uploader (extend `backend/fna_excel_importer.py`): <br>• Decouple từ FNA-specific column names <br>• Detect schema từ template selected <br>• Validation: column type, FK integrity, value range, null-rate (đã có via C1) <br>• Inline error report với fix suggestion <br>**Effort: 2 tuần engineering** |

### F4. In-app Customization (Definitions + Descriptions)

| Business | Tech |
|---|---|
| Viết best-practice guide "Cách viết KPI definition tốt" (5 examples, anti-patterns). | UI editor: <br>• KPI editor: name, formula (NL or SQL snippet), tags, owner, grain <br>• Column description editor (free text) <br>• "Auto-suggest" button: LLM gợi description từ column name + sample data <br>• Tenant override file: `tenant_overrides/<org_id>.yml` <br>• Show diff view: "Bạn đã custom 3 KPI / 5 description" <br>**Effort: 3 tuần engineering** |

### F5. Stripe Self-Checkout + Plan Management

| Business | Tech |
|---|---|
| Confirm: <br>• Trial logic: 14 ngày, không thu credit card upfront <br>• Dunning policy (3 retry over 7 days) <br>• Refund policy (no refund mid-month, pro-rate downgrade) <br>• Annual prepay discount (default 20%) | • Pricing page với CTA "Start 14-day trial" <br>• Stripe Checkout integration (subscription mode) <br>• Customer Portal embed cho plan change, card update, invoices <br>• Webhook: trialing → active → past_due → canceled state machine <br>• VNPay sau MVP (Q3 2026) <br>**Effort: 2 tuần engineering** |

### F6. Usage Dashboard + Upgrade Prompts

| Business | Tech |
|---|---|
| Copy cho upgrade nudges: <br>• "Bạn còn 50 queries trong tháng. Nâng cấp Growth để có 2,000 queries?" <br>• "Team bạn đang dùng 8/10 seats. Thêm Analyst?" <br>A/B test 2–3 variants. | Per-org usage panel: <br>• Queries this month (vs plan limit) <br>• RAG docs uploaded (vs limit) <br>• Seats used (vs limit) <br>• Cost saved estimate (cache hit rate × $0.03) <br>• In-app banner khi đạt 80% limit <br>**Effort: 1.5 tuần engineering** |

### F7. Multi-language UI (VN + EN)

| Business | Tech |
|---|---|
| Review EN copy với native speaker. <br>Plan Thai + Bahasa Indonesia cho Year 2. | i18n existing React app (đã có VN/EN toggle, cần audit completeness). <br>Library: next-intl hoặc react-i18next. <br>**Effort: 1 tuần engineering** |

### F8. Self-service Support (FAQ bot, docs)

| Business | Tech |
|---|---|
| Viết FAQ 30 câu: <br>• Pricing, billing, refund (5) <br>• Data upload formats (5) <br>• KPI customization (5) <br>• Security & privacy (5) <br>• Troubleshooting (10) <br>+ 5 video walkthrough (1 min each) | • Docs site (Mintlify/Docusaurus) <br>• FAQ bot tái dùng RAG engine: index FAQ + docs corpus, render trong widget chat <br>• Support email integration (Help Scout hoặc Front) <br>**Effort: 2 tuần engineering** |

**Fast Track total: ~14.5 tuần engineering + 6–8 tuần business (sau Common Foundation). Calendar: ~3–4 tháng để launch.**

---

## DEEP TRACK — Enterprise Consulting

Mục tiêu Year 1: 3–5 enterprise contracts at $80K–$200K ACV. Target: PVN group, Vingroup, FPT, banking (Vietcombank, BIDV, VP Bank), insurance, regulated SOE.

### D1. On-prem / VPC Deployment

| Business | Tech |
|---|---|
| Deployment checklist + SOW template. <br>Negotiate FPT Cloud + Viettel IDC partnership pricing (10–20% reseller margin). | • Helm chart cho K8s (GKE/EKS/Azure AKS) <br>• Terraform module cho infra-as-code <br>• Air-gapped install script (cho regulated, no internet) <br>• Runbook: deploy, upgrade, rollback, backup/restore <br>**Effort: 4 tuần engineering** |

### D2. SSO/OIDC + AD Group Mapping (T3.6)

| Business | Tech |
|---|---|
| Pre-sales questionnaire cho IT khách: <br>• AD/Entra/Okta? <br>• MFA requirement? <br>• Group naming convention? <br>• SCIM provisioning? | • Azure AD / Entra OIDC connector <br>• Okta connector <br>• AD-group → role mapping config (per-tenant YAML) <br>• SCIM v2 provisioning endpoint <br>**Effort: 3 tuần engineering** |

### D3. Custom ERP Connectors

| Business | Tech |
|---|---|
| List 3 ERP ưu tiên dựa trên Year 1 pipeline. <br>Đề xuất default order: <br>1. SAP (banking + corp lớn) <br>2. Oracle EBS (PVN, Vingroup) <br>3. Bravo / MISA / Fast (mid-market expand từ Fast Track) | Connector framework: <br>• Read connector abstraction (extend `backend/data_connector.py`) <br>• Per-ERP module: schema introspection + extraction logic <br>• Sync scheduling (cron-based) <br>• Idempotent upsert <br>**Effort: 2 tuần per ERP × 3 = 6 tuần** |

### D4. Custom KPI Workshop & Delivery Templates

| Business | Tech |
|---|---|
| Workshop kit: <br>• Miro board template (KPI discovery 2-hour session) <br>• KPI catalog spreadsheet template <br>• Stakeholder interview guide <br>• Train delivery team chạy workshop (2-day curriculum) | • metrics.yml generator script (Excel KPI catalog → YAML) <br>• KPI dependency visualizer <br>• Validation: cảnh báo nếu KPI duplicate hoặc circular <br>**Effort: 1.5 tuần engineering** |

### D5. White-label Branding

| Business | Tech |
|---|---|
| Brand guidelines template gửi khách: logo specs, color tokens, product name guidance. | Tenant config: <br>• Logo URL (light + dark mode) <br>• Color palette (CSS variables) <br>• Product name override (e.g., "PTSC Insight" thay "ORCA") <br>• Email from-address per tenant <br>**Effort: 2 tuần engineering** |

### D6. SOC2 / Compliance Documentation

| Business | Tech |
|---|---|
| • Thuê SOC2 auditor (Drata + auditor = ~$15–25K Year 1) <br>• Prepare evidence binder <br>• Quarterly access review process <br>• Vendor risk assessment workflow | Control mapping: <br>• Encryption at rest (Postgres TDE) + in transit (TLS 1.3) <br>• Audit log (đã có via D1 trong roadmap) <br>• Access review automation <br>• Backup verification <br>**Effort: 3 tuần engineering** (Drata handles ~70% automated) |

### D7. DR/BCP + SLA

| Business | Tech |
|---|---|
| SLA contract templates: <br>• Standard: 99.5% uptime, <5s P95, 24h support <br>• Premium: 99.9% uptime, <3s P95, 4h support <br>• Enterprise: 99.95% uptime, dedicated channel, 1h support | • Cross-region Postgres replica (RPO <4h) <br>• Automated failover (RTO <1h) <br>• Runbook: incident response, escalation, post-mortem <br>• Status page (statuspage.io) <br>**Effort: 3 tuần engineering** |

### D8. Customer-specific Fine-tuning

| Business | Tech |
|---|---|
| Pricing add-on: <br>• Fine-tuning project: $30K one-time + $12K/year retainer <br>Data agreement: ai own fine-tuned model? <br>Default: customer owns weights, ORCA owns framework. | • Training pipeline: feedback corpus per tenant → fine-tune <br>• Opt-in only (compliance) <br>• Eval suite: shadow test vs baseline before promote <br>• Rollback capability <br>**Effort: 3 tuần engineering (Phase 3 R&D)** |

### D9. Cross-encoder Reranker (T3.19)

| Business | Tech |
|---|---|
| Positioning point cho Package C ($150K+): "Enterprise-grade RAG accuracy" — 15–25% improvement vs baseline. | • Cross-encoder model (BAAI/bge-reranker-large hoặc tương đương) <br>• Latency budget: thêm <500ms <br>• Eval suite trên 8-câu Vietnamese RAG fixture (đã có via B7) <br>**Effort: 1.5 tuần engineering** |

**Deep Track total: ~27 tuần engineering (parallel-izable to ~12 tuần calendar with 2–3 engineers).**

---

## Sequencing & Dependencies

```
Month 1-3:  ████████████ NOW Common Foundation (C1-C7)
Month 4-6:  ░░░░░░ Fast Track build (F1-F8) ─┐
Month 4-9:  ░░░░░░░░░░░░ Deep Track build (D1-D9) ┐
                                                   │
Month 7:    Fast Track launch ─────────────────────┘
Month 9-12: Deep Track first 3 enterprise contracts close
```

**Critical path:**
1. **C1 → F1/F4**: multi-tenancy là blocker cho mọi tenant-aware UI
2. **C2 → F5 + D2**: auth foundation cần cho cả Stripe (Fast) và SSO (Deep)
3. **C4 → F4 + D4**: semantic layer YAML cần cho cả user customization (Fast) và workshop output (Deep)
4. **C5 → D9**: hybrid SQL+RAG là moat feature cho Deep Track Package C
5. **C7 → D6**: compliance baseline trước SOC2 audit
6. **F2 → 03-industry-templates-catalog.md ready**: templates phải xong content trước khi launch wizard

---

## Team & Effort (Year 1)

| Role | FTE Year 1 | Primary track |
|---|---|---|
| Tech Lead / Solution Architect | 1 | Common + Deep |
| Backend Engineer | 2 | Common + Fast + Deep |
| Frontend Engineer | 1 | Common + Fast |
| Data Engineer | 1 | Deep (ERP connectors) |
| DevOps / SRE | 0.5 | Common + Deep (on-prem) |
| AI/ML Engineer | 0.5 | Common (semantic layer, hybrid) |
| Product Manager | 1 | Common + Fast + Deep |
| Marketing / Content | 1 | Fast |
| Designer | 0.5 | Fast |
| Enterprise AE | 1 | Deep |
| Customer Success | 0.5 | Both |
| **Total** | **~10 FTE** | |

**Engineering effort summary:**
- Common Foundation: ~14–16 tuần engineering (3 tháng calendar với 2 engineers)
- Fast Track: ~14.5 tuần engineering (3 tháng calendar với 1.5 engineers)
- Deep Track: ~27 tuần engineering (3–6 tháng calendar với 2–3 engineers)

---

## Cross-track Reuse Map (what serves both)

| Capability | Fast Track use | Deep Track use |
|---|---|---|
| Multi-tenancy (C1) | tenant per customer org | tenant per business unit |
| Semantic layer YAML (C4) | template-driven defaults | workshop-output configs |
| Stripe Billing (C3) | self-service subscription | annual invoice + PO |
| Hybrid SQL+RAG (C5) | Business tier feature | core differentiator Package B/C |
| Compliance baseline (C7) | trust signal on landing page | SOC2 audit-ready foundation |
| Marketing site (C6) | conversion funnel | sales enablement, case studies |

---

## Open Decisions (need owner + deadline)

| # | Decision | Owner | Default | Deadline |
|---|---|---|---|---|
| 1 | Tenant boundary (org vs BU) | PM + CFO | 1 org = 1 tenant | Week 1 |
| 2 | Auth vendor (Supabase/Auth0/WorkOS) | Tech Lead | Supabase (Fast) + WorkOS (Deep) | Week 2 |
| 3 | Free tier (yes/no) | PM | 14-day trial only, no free tier | Week 2 |
| 4 | VND pricing exact rate | CFO | 0.85x USD | Week 3 |
| 5 | Annual discount % | CFO | 20% | Week 3 |
| 6 | First 3 ERP connectors order | Sales lead | SAP → Oracle → Bravo | Week 4 |
| 7 | Domain name | PM | TBD (orcaai.io candidate) | Week 1 |
| 8 | SOC2 timeline | CFO + Tech Lead | Q4 2026 | Week 4 |
| 9 | VNPay support timing | PM | Post-MVP (Q3 2026) | Month 2 |
| 10 | Data residency policy (VN cloud mandatory?) | Legal + CFO | Default cloud SG, VN option Premium tier | Month 1 |

---

## Verification (when this roadmap is "done")

- Mọi task trong `Commercialization Strategy.md` execution sections đều mapped vào một trong NOW/Fast/Deep
- 2 team (business + tech) đều có thể tự pickup task từ bảng 2 cột mà không cần hỏi thêm
- Critical path dependencies rõ ràng — không có task Fast/Deep nào start trước Common foundation cần thiết
- Effort estimates align với strategy investment Year 1 ($400K–$700K Fast + $600K–$1M Deep)
- 10 open decisions có owner + deadline rõ ràng
