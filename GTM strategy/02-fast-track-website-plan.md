# ORCA AI — Fast Track Website Plan
## Self-Service SaaS Onboarding · Next.js + Stripe · May 2026

---

## Context

Website này là **entry point duy nhất** cho Fast Track. Mục tiêu: từ lúc user click landing page đến khi hỏi câu đầu tiên trong app < 30 phút, zero human touch (no sales call, no demo booking).

**Tham chiếu:**
- Roadmap: `01-two-track-roadmap.md` (Common Foundation C1–C7 phải xong trước)
- Templates: `03-industry-templates-catalog.md`
- Strategy: `Commercialization Strategy.md` §1.3 Onboarding Flow + §1.4 Pricing

---

## Goal & Success Metrics

| Metric | Target (6 tháng đầu) | Target (12 tháng) |
|---|---|---|
| Signup → first query | <30 phút | <20 phút |
| Trial → paid conversion | ≥15% | ≥22% |
| Paying tenants | 30 | 80 |
| MRR | $8K | $30K |
| Activation rate (run 5+ queries in week 1) | 60% | 75% |
| 30-day retention | 70% | 85% |

---

## Tech Stack Recommendation

| Layer | Choice | Lý do |
|---|---|---|
| Frontend framework | Next.js 15 App Router + TypeScript | SSR cho SEO landing, ISR cho industry pages, RSC cho dashboard fast load |
| Styling | Tailwind + shadcn/ui | Đã có trong React app hiện tại, reuse components |
| Auth | Supabase Auth | $25/mo + $0.00325/MAU, có email magic link + OAuth Google/Microsoft + RLS Postgres |
| Billing | Stripe Checkout + Customer Portal | Standard SaaS, có Stripe Tax tự handle VAT VN |
| Database | Cloud SQL Postgres + pgvector | Reuse từ existing stack |
| Cache | Upstash Redis | Serverless, pay-per-request |
| Hosting | Vercel (Next.js) + GCP (backend FastAPI) | Vercel cho marketing+app, FastAPI vẫn chạy như hiện tại |
| Email | Resend (transactional) + Customer.io (marketing) | Resend $20/mo cho 50K emails, Customer.io cho drip campaigns |
| Analytics | PostHog (product) + Plausible (marketing) | PostHog self-host miễn phí, Plausible privacy-friendly |
| Error tracking | Sentry | Free tier đủ cho beta |
| File storage | GCS hoặc S3 | Pre-signed URLs cho user uploads |

**Repo strategy:** Monorepo turborepo với 3 packages:
- `apps/web` — Next.js website + dashboard
- `apps/backend` — existing FastAPI (move từ `ptsc-chat-data/`)
- `packages/shared` — TypeScript types, API client, design tokens

---

## Information Architecture (Site Map)

```
Marketing (public)
  /                          Landing page
  /pricing                   3-tier với CTA "Start trial"
  /industries/heavy-industry Industry landing (SEO)
  /industries/commerce       Industry landing
  /industries/real-estate    Industry landing
  /industries/financial      Industry landing (contact-sales focused)
  /blog                      Content marketing
  /blog/[slug]
  /docs                      Mintlify/Docusaurus standalone
  /case-studies              Customer stories (post-launch)
  /security                  Security & compliance overview
  /about
  /contact                   Form → HubSpot/Pipedrive

Auth
  /signup                    Form
  /login                     Form
  /forgot-password
  /verify-email              Magic link landing

App (authenticated)
  /dashboard                 Home (suggested questions + recent queries)
  /dashboard/chat            Main chat interface
  /dashboard/onboarding      8-step wizard (first-time users)
  /dashboard/data            Data sources & uploads
  /dashboard/data/upload     Upload wizard
  /dashboard/templates       Industry template management
  /dashboard/definitions     KPI + column definition editor
  /dashboard/team            Invite members + role management
  /dashboard/billing         Plan + invoices (embed Stripe portal)
  /dashboard/usage           Query count, cost saved, limits
  /dashboard/settings        Org settings, profile, API keys
```

---

## Onboarding Wizard — 8-Step Flow

### Step 1 — Account creation (15 sec)

**User sees:**
- Email + password OR OAuth (Google/Microsoft)
- Checkbox: "Tôi đồng ý ToS + Privacy Policy"

**Backend:**
- Supabase Auth create user
- Send verify email via Resend
- Redirect → `/verify-email?next=/dashboard/onboarding`

### Step 2 — Org setup (30 sec)

**Form fields:**
- Company name
- Company size (1–50 / 50–200 / 200–1,000 / 1,000+)
- Industry vertical (4 dropdown groups — link to File 3)
- Country (default VN)
- Phone (optional, cho enterprise upsell prospect)

**Backend:**
- Create `orgs` row, generate `org_id`
- Provision Postgres schema `org_{id}` (run migration set)
- Assign user as org Admin
- Set `org.industry` field (drives template default)

### Step 3 — Plan selection (1 min)

**User sees:** 3 pricing cards (Starter / Growth / Business) + "Enterprise: Contact sales" link.

**Behavior:**
- Click "Start 14-day trial" → no credit card prompt
- Stripe Customer create với `subscription_status = trialing`
- Backend: set `org.plan = selected_plan`, `org.trial_ends_at = now + 14d`

**Note:** Strategy đề xuất no free tier, chỉ 14-day trial. Confirm với business team trước khi launch.

### Step 4 — Industry template selection (2 min)

**User sees:** 4 industry cards với preview modal mỗi card show:
- Schema diagram (small)
- 5 sample KPI names
- 5 sample starter questions
- "What you'll get: 12 KPIs, 8 sample documents, 10 starter questions"

**Behavior:**
- Click "Use this template" → backend ingest template vào tenant schema:
  - Insert `templates/<industry>/metrics.yml` → tenant semantic layer
  - Insert `templates/<industry>/sample_corpus/*.md` → RAG store (tenant-scoped)
  - Insert starter questions → suggestions table

**Detail:** xem `03-industry-templates-catalog.md`.

### Step 5 — Data upload (5 min, optional skip)

**User sees:**
- Drag-drop area: "Upload Excel hoặc CSV files"
- Link "Download template" → empty Excel với column headers theo industry
- Skip button: "Use sample data first"

**Upload flow:**
1. File hits backend → store trong GCS (signed URL)
2. Backend chạy `fna_excel_importer.py` (generic version)
3. Show schema preview table với inferred types
4. Allow user rename columns, mark PK/FK
5. Validation: type, FK integrity, value range, null rate (đã có C1 validators)
6. Inline error report nếu fail → fix suggestion
7. Success → insert vào tenant DB

**Limits per plan:**
- Starter: 50 MB per file, 1 data source
- Growth: 500 MB per file, 5 data sources
- Business: unlimited

### Step 6 — Custom definitions (3 min, optional skip)

**User sees:**
- 3-column layout: KPI list (left), definition editor (center), preview (right)
- Pre-loaded từ industry template — KPI defaults read-only nhưng có "Override" button
- Bottom panel: "Column descriptions" với 1 row per column trong uploaded data

**KPI editor fields:**
- KPI name (free text, default từ template)
- Definition (NL description — *"Doanh thu là tổng tiền thực thu trong kỳ, loại trừ VAT"*)
- Formula (optional SQL snippet, hoặc để empty cho LLM tự generate)
- Tags (multi-select)
- Owner (free text)
- Grain (month/quarter/year)

**Column description editor:**
- Column name (read-only, từ upload)
- Business description (free text — *"project_name = tên công trình theo HĐ ký với chủ đầu tư"*)
- "Auto-suggest" button: LLM gợi description từ column name + 5 sample rows

**Storage:**
- Save vào `tenant_overrides/<org_id>.yml`
- Effective semantic layer = `merge(template_default, tenant_override)`
- Bump `CACHE_KEY_VERSION` tenant-scoped để invalidate cache

### Step 7 — First query (immediate value)

**User sees:**
- Chat interface với 5 suggested starter questions (từ template)
- "Try asking: 'Top 5 dự án doanh thu tháng này?'"
- Sample data toggle: "Dùng dữ liệu mẫu" (nếu skip step 5)

**Behavior:**
- User clicks suggested question → query chạy, answer + chart hiện trong <10s
- Show "Bạn vừa tiết kiệm ~30 phút phân tích thủ công" (rough ROI signal)

### Step 8 — Invite team (optional, viral loop)

**Form:**
- Email + role (Viewer / Analyst / Admin)
- Bulk invite via paste emails
- Send invite via Resend

**Limits:**
- Starter: 3 seats (incl. admin)
- Growth: 10 seats
- Business: 30 seats

---

## Plan Selection & Payment Flow

### Stripe Integration

**Products + Prices setup (1-time, manual):**

```
Product: ORCA Starter
  Price: $149/mo USD recurring monthly
  Price: $1,432/yr USD recurring yearly (20% discount)
  Price: 3,654,000₫/mo VND recurring monthly
  Price: 35,078,000₫/yr VND recurring yearly

Product: ORCA Growth
  (similar: $499/mo, $4,790/yr, etc.)

Product: ORCA Business
  (similar: $1,499/mo, $14,390/yr, etc.)

Metered prices (overage):
  - $0.08/query above plan limit
  - $39/seat for Starter, $29 for Growth, $25 for Business
```

**Tax:**
- Enable Stripe Tax → tự handle VAT VN, GST regional cho international

**Payment methods:**
- MVP: Card (Visa/MC/Amex)
- Q3 2026: VNPay (cho VN customers prefer ATM card)
- Apple Pay / Google Pay via Stripe (auto-enabled)

### Trial → Paid State Machine

```
[signup]
    ↓
trialing (14 ngày, no card)
    ↓
  Day 11: email "Trial kết thúc sau 3 ngày, thêm card để tiếp tục"
  Day 14:
    ├─ user thêm card → active
    └─ no card → trial_ended → read-only (xem được data nhưng không query)
                  ↓
              Day 21: account suspended (delete sau 30 ngày)

active
  ↓
  payment fails 3 lần (dunning) → past_due
                                      ↓
                                  Day 7: canceled → read-only → delete
```

**Webhook handlers cần build:**
- `customer.subscription.created` → org enabled
- `customer.subscription.updated` → tier change → update org limits
- `customer.subscription.trial_will_end` → trigger reminder email
- `customer.subscription.deleted` → org disabled
- `invoice.payment_failed` → trigger dunning
- `invoice.paid` → reset usage counters cho period mới

### Customer Portal

**Stripe-hosted (default):**
- View invoices
- Update card
- Cancel subscription
- Change billing email

**Custom UI (built in-app):**
- Change plan tier (trigger Stripe upgrade flow)
- Add/remove seats
- View usage vs limit
- Annual prepay toggle

---

## File Upload & Template Customization (Core Feature Detail)

### Upload Component

**Library:** `react-dropzone` + `xlsx` (parsing client-side cho preview, server-side cho validation)

**UX:**
```
┌─────────────────────────────────────────────┐
│   📁  Drop your Excel/CSV files here        │
│       hoặc click để chọn file               │
│                                              │
│   Template: heavy-industry/template.xlsx ⬇  │
└─────────────────────────────────────────────┘

After drop:
┌─────────────────────────────────────────────┐
│ ✓ contracts.xlsx        2.3 MB    ✓ Valid   │
│ ⚠ projects.csv          1.1 MB    3 issues  │
│   └ Column "value" có 12 null trên 200 row │
│     [Fix] [Ignore]                          │
│ ✓ billing.xlsx          800 KB    ✓ Valid   │
│                                              │
│        [Cancel]      [Import 3 files →]     │
└─────────────────────────────────────────────┘
```

### Schema Preview & Mapping

Sau upload, show table với:
- Inferred column type (string/integer/decimal/date)
- Allow override
- Allow mark PK / FK với dropdown chọn referenced table.column
- Sample values (5 rows)

### Template + Override Merging

```python
# Conceptual merge logic
effective_metrics = deep_merge(
    template_default,        # templates/heavy_industry/metrics.yml
    tenant_override,         # tenant_overrides/{org_id}/metrics.yml
)

# Conflict resolution: tenant override always wins
# UI shows: "Bạn đã override 3 KPIs: doanh_thu, du_an, cong_no"
```

**Storage:**
- Template defaults: read-only files trong repo
- Tenant overrides: row trong Postgres table `tenant_semantic_overrides`
- Effective merged config: cached trong Redis với key `semantic:{org_id}:v{version}`

### Definition Editor UI

**KPI editor:**
```
┌────────────────────┬─────────────────────────────────┐
│ KPIs               │  Edit: doanh_thu                │
│                    │                                  │
│ ▸ doanh_thu  ✏️    │  Name: Doanh thu                │
│   tien_lai         │  Definition (NL):                │
│   tien_lo          │  ┌─────────────────────────────┐│
│   chi_phi          │  │ Tổng tiền thực thu trong kỳ │ │
│   thanh_toan       │  │ loại trừ VAT...             │ │
│   thu_no           │  └─────────────────────────────┘│
│                    │  Formula (optional):             │
│ + Thêm KPI mới     │  ┌─────────────────────────────┐│
│                    │  │ SUM(fact_revenue.amount)    │ │
│                    │  │ WHERE invoice_status='paid' │ │
│                    │  └─────────────────────────────┘│
│                    │  Grain: [month ▼]                │
│                    │  Owner: [F&A Team]               │
│                    │  Tags: [revenue] [financial]     │
│                    │                                  │
│                    │     [Cancel]      [Save]         │
└────────────────────┴─────────────────────────────────┘

Bạn đã custom 3 KPIs khác với template default. [View diff]
```

---

## Industry Template Selection UX

4 cards trên selection screen. Mỗi card show:
- Industry icon (gear cho Heavy, truck cho Commerce, building cho Real Estate, bank cho Financial)
- Headline ("Cho công ty O&G, EPC, sản xuất nặng")
- 3 KPI examples
- "12 KPI · 8 documents · 10 starter questions"
- CTA "Use this template"

**Switch later:** Disclaimer dưới: "Bạn có thể đổi template bất kỳ lúc nào trong Settings. Data đã upload sẽ không bị mất."

**Detail content** xem `03-industry-templates-catalog.md`.

---

## Backend Changes Required

| Capability | Module | Detail |
|---|---|---|
| Multi-tenant schema bootstrap | `backend/tenant_provisioner.py` (mới) | Function `provision_tenant(org_id)` chạy DDL trong `org_{id}` schema |
| Generic Excel uploader | `backend/fna_excel_importer.py` → rename `data_uploader.py` | Decouple từ FNA columns, parameterize bằng template schema |
| Template loader | `backend/template_loader.py` (mới) | Load `templates/<industry>/*`, merge với tenant override |
| Semantic layer YAML | `backend/semantic_layer.py` (mới) | Replace `KPI_DEFINITIONS` hardcoded |
| Stripe webhook handler | `backend/billing.py` (mới) | Route subscription events → org tier change |
| Usage tracker | `backend/usage_tracker.py` (mới) | Increment counters, enforce limits |
| Email service abstraction | `backend/notifications.py` (mới) | Resend SDK wrapper |
| Onboarding state tracker | `backend/onboarding_store.py` (mới) | Track which step user is on cho resume |

---

## Build Sequence (12-week MVP)

| Week | Track | Deliverable |
|---|---|---|
| 1 | Setup | Monorepo turborepo, Next.js skeleton, Vercel deploy, Supabase Auth wired |
| 2 | Marketing | Landing page, pricing page (no checkout yet), 4 industry pages |
| 3 | Onboarding | Signup wizard step 1–3 (account, org, plan select with trial) |
| 4 | Onboarding | Step 4 template selection + backend template loader |
| 5 | Data | Step 5 generic file uploader + schema preview |
| 6 | Customization | Step 6 definition editor + tenant override merge logic |
| 7 | Chat | Step 7 first query + integration với existing FastAPI backend |
| 8 | Team | Step 8 invite + team management |
| 9 | Billing | Stripe Checkout complete + Customer Portal embed + webhook handlers |
| 10 | Usage | Usage tracking + plan enforcement + in-app upgrade prompts |
| 11 | Email | Resend integration + 5 email templates (welcome, day 3, day 7, day 11, day 14) |
| 12 | Polish | Beta test với 3 friendly customers (1 per industry), bug fix, copy polish |

**Resource:** 1 senior full-stack + 1 mid full-stack + 0.5 designer + 0.5 product. ~12 tuần calendar.

---

## Open Decisions for Business Team

| # | Decision | Owner | Default | Deadline |
|---|---|---|---|---|
| 1 | Domain name (orcaai.io? orca-ai.com?) | PM | TBD | Week 1 |
| 2 | VND exact rate (0.85x USD?) | CFO | 0.85x | Week 2 |
| 3 | VNPay timing (MVP/post?) | PM | Post-MVP Q3 2026 | Week 2 |
| 4 | Free tier hay 14-day trial only? | PM | Trial only | Week 1 |
| 5 | Annual discount % | CFO | 20% | Week 2 |
| 6 | First 3 case studies for landing | Marketing | TBD | Week 3 |
| 7 | Email service contract (Resend vs SendGrid) | Tech + PM | Resend | Week 1 |
| 8 | Privacy policy + ToS draft | Legal | TBD | Week 4 |

---

## Open Decisions for Tech Team

| # | Decision | Owner | Default | Deadline |
|---|---|---|---|---|
| 1 | Monorepo turborepo hay tách 2 repo? | Tech Lead | Monorepo turborepo | Week 1 |
| 2 | i18n library (next-intl vs react-i18next) | Frontend | next-intl | Week 1 |
| 3 | PostHog self-host vs cloud | DevOps | Cloud cho MVP, self-host khi >10K MAU | Week 2 |
| 4 | Sentry free vs paid | DevOps | Free tier MVP | Week 2 |
| 5 | File storage GCS vs S3 | DevOps | GCS (Vercel + GCP) | Week 2 |
| 6 | Background job runner (BullMQ/Inngest/Trigger.dev) | Backend | Inngest free tier | Week 3 |

---

## Wireframe — Onboarding Step 4 (Template Selection)

```
┌────────────────────────────────────────────────────────────┐
│ Step 4/8                              ━━━━━━━━━━━━━━━━━━░░ │
│                                                             │
│ Chọn template ngành của bạn                                │
│ ORCA sẽ pre-load KPIs, sample data, và câu hỏi gợi ý       │
│                                                             │
│ ┌──────────────┐  ┌──────────────┐                         │
│ │ ⚙️ Heavy     │  │ 🚚 Commerce  │                         │
│ │ Industry &   │  │ & Logistics  │                         │
│ │ EPC          │  │              │                         │
│ │              │  │              │                         │
│ │ O&G, manuf,  │  │ Retail, ecom,│                         │
│ │ EPC contract │  │ wholesale,3PL│                         │
│ │              │  │              │                         │
│ │ 12 KPIs · 8  │  │ 13 KPIs · 6  │                         │
│ │ docs · 10 Q  │  │ docs · 10 Q  │                         │
│ │              │  │              │                         │
│ │ [Preview]    │  │ [Preview]    │                         │
│ │ [Use this →] │  │ [Use this →] │                         │
│ └──────────────┘  └──────────────┘                         │
│                                                             │
│ ┌──────────────┐  ┌──────────────┐                         │
│ │ 🏢 Real      │  │ 🏦 Financial │                         │
│ │ Estate & Svc │  │ Services     │                         │
│ │              │  │ ⚠ Regulated  │                         │
│ │ ...          │  │ ...          │                         │
│ └──────────────┘  └──────────────┘                         │
│                                                             │
│ [← Quay lại]              [Bỏ qua step này →]              │
└────────────────────────────────────────────────────────────┘
```

---

## Wireframe — Onboarding Step 6 (Definition Editor)

```
┌────────────────────────────────────────────────────────────┐
│ Step 6/8 — Tùy chỉnh KPI và mô tả      ━━━━━━━━━━━━━━━░░░ │
│                                                             │
│ ┌──────────┬─────────────────────────┬──────────────────┐ │
│ │ KPIs     │ Đang sửa: doanh_thu     │ Preview          │ │
│ │          │                          │                   │ │
│ │ doanh_thu│ Tên hiển thị:           │ ORCA sẽ hiểu:    │ │
│ │  ✏️ ← bạn│ [Doanh thu_______]      │                   │ │
│ │  đã sửa  │                          │ "Doanh thu tháng │ │
│ │ tien_lai │ Định nghĩa (NL):        │ này" sẽ trả về:  │ │
│ │ tien_lo  │ ┌──────────────────┐    │                   │ │
│ │ chi_phi  │ │Tổng tiền thực thu│   │ SUM(amount)       │ │
│ │ thanh_toa│ │trong kỳ, loại trừ│   │ FROM fact_revenue │ │
│ │ thu_no   │ │VAT...            │   │ WHERE invoice =   │ │
│ │          │ └──────────────────┘    │   'paid' AND     │ │
│ │ + Thêm   │                          │ MONTH(date)=NOW  │ │
│ │   KPI mới│ Formula SQL (optional):  │                   │ │
│ │          │ ┌──────────────────┐    │                   │ │
│ │ ─────── │ │SUM(fact_revenue. │   │                   │ │
│ │ Column   │ │amount) WHERE...  │   │                   │ │
│ │ descrip- │ └──────────────────┘    │                   │ │
│ │ tions    │                          │                   │ │
│ │ (15)     │ Grain: [month ▼]        │                   │ │
│ │          │ Owner: [F&A Team___]    │                   │ │
│ │          │ Tags: [revenue] [+]     │                   │ │
│ │          │                          │                   │ │
│ │          │ [Reset to default]      │                   │ │
│ │          │ [Cancel]    [Save ✓]    │                   │ │
│ └──────────┴─────────────────────────┴──────────────────┘ │
│                                                             │
│ Bạn đã tùy chỉnh 3 KPI khác với template. [View diff]      │
│                                                             │
│ [← Quay lại]    [Bỏ qua →]    [Lưu và tiếp tục →]         │
└────────────────────────────────────────────────────────────┘
```

---

## Post-launch Roadmap (Month 4+)

- **Month 4**: VNPay integration cho VN customers
- **Month 5**: Connector framework — user tự connect Postgres/MySQL/BigQuery thay vì chỉ upload Excel
- **Month 6**: Mobile app (React Native) — chat-only UI cho C-level on-the-go
- **Month 7**: API access tier — Business+ customers có programmatic access
- **Month 8**: Marketplace template — user share custom templates với community
- **Month 9+**: SEA expansion (Thai, Bahasa Indonesia)
- **Year 2**: White-label tier cho fast track (mid-market với branding requirement nhẹ)

---

## Success Criteria (12-month review)

- ≥80 paying tenants
- ≥$30K MRR
- Activation rate ≥75%
- 30-day retention ≥85%
- NPS ≥40
- CAC payback ≤6 tháng cho Growth tier
