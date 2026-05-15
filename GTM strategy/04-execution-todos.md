# ORCA AI — Execution Todos
## Common Foundation + Fast Track + Industry Templates #1–#3 · 6-tháng plan · May 2026

---

## How to read this document

Đây là **task tracker chi tiết** dưới 3 file strategy:
- `01-two-track-roadmap.md` — track matrix + sequencing
- `02-fast-track-website-plan.md` — wizard + Stripe + website detail
- `03-industry-templates-catalog.md` — template content + format

Mỗi task có cấu trúc:

```
### <ID> — <Title>
**Owner:** <Business | Tech-role>  **Status:** <⚪ Not started | 🟡 In progress | ✅ Done>
**Effort:** <X days>   **Depends on:** <task IDs>
**Standards applied:** <code(s) — xem §Standards Registry>

Acceptance criteria
- [ ] testable bullet
- [ ] ...

How-to
1. concrete step
2. ...
```

**Quy ước:**
- ID prefix: `C` = Common Foundation, `F` = Fast Track, `T1/T2/T3` = Template Heavy/Commerce/Real Estate, `X` = cross-cutting
- "Owner" indicates *primary* responsibility. Business tasks không cần dev unless explicitly stated.
- "Status" được dev/PM cập nhật inline mỗi sprint.
- Effort = engineering days hoặc business days, dùng cho capacity planning, không phải deadline.

**Đọc cùng với:**
- [CLAUDE.md](../CLAUDE.md) §Coding Principles (Karpathy 4 rules) — apply mọi tech task
- [ptsc-chat-data/docs/ptsc-rollout-roadmap.md](../ptsc-chat-data/docs/ptsc-rollout-roadmap.md) cho T2.x/T3.x technical task IDs (đã có)

---

## Status snapshot (May 2026)

### What devs đã làm (uncommitted on `v6-public-demo` branch)

| Area | Files added/modified | Maps to task | % done |
|---|---|---|---|
| Multi-tenant schema (Postgres) | `backend/tenant_provisioner.py`, `infra/postgres/init/005_multi_tenant_columns.sql` | C1.1, C1.2 | 70% |
| Multi-tenant migration (SQLite) | `backend/sqlite_migrations.py` | C1.4 | 60% |
| Connection pool tenant-aware | `backend/postgres_pool.py` (acquire accepts `org_id`) | C1.3 | 60% |
| Generic Excel uploader | `backend/data_uploader.py`, `scripts/generate_excel_template.py` | F3.1, F3.4 | 80% |
| YAML semantic layer | `backend/metric_registry.py` (`load_template_metrics`), `backend/semantic.py` (merge YAML+hardcoded) | C4.1, C4.4 | 50% |
| Heavy Industry template | `templates/heavy_industry/{schema.sql, data_contract.py, metrics.yml, starter_questions.json, excel_template.xlsx, sample_corpus/*16, landing/{hero,faq}.md}` | T1.* | 90% |
| Cache version bump | `backend/cache.py` (`CACHE_KEY_VERSION="sql-v15-multi-template"`) | C4.3 | 100% |

**Đề nghị ưu tiên (Week 1):**
1. Commit dev work hiện tại theo task ID (1 commit/task) để track rõ ràng — xem [§Commit hygiene](#commit-hygiene) ở cuối doc.
2. Bổ sung test coverage cho 3 module mới (tenant_provisioner, sqlite_migrations, data_uploader) → 70% rồi mới mở task tiếp theo.
3. Re-run `python scripts/verify_demo_9q_local.py` sau khi merge YAML semantic layer để chắc PTSC demo không regression — đây là gold standard per CLAUDE.md.

### What's NOT started

- C2 Auth & Identity, C3 Stripe Billing, C5 Hybrid SQL+RAG Fusion, C6 Public Website, C7 Compliance baseline
- F1–F8: tất cả Fast Track features
- Template #2 Commerce, Template #3 Real Estate (chỉ có schema design trong doc, chưa có file)

---

## Standards Registry (referenced throughout)

| Code | Standard | Where applied | Source/version |
|---|---|---|---|
| **NĐ13** | Nghị định 13/2023/NĐ-CP — Bảo vệ Dữ liệu Cá nhân (VN PDPD) | C7 (privacy, deletion, consent), F1 (signup) | Có hiệu lực 01/07/2023 |
| **NĐ123** | Nghị định 123/2020/NĐ-CP + TT 78/2021/TT-BTC — Hóa đơn điện tử | C3.6 (e-invoice cho VN customers) | — |
| **NĐ10** | Nghị định 10/2020/NĐ-CP — Kinh doanh vận tải | Template #2 Commerce regulations | — |
| **Luật QC** | Luật Quảng cáo số 16/2012/QH13 Art.7 — Quảng cáo qua email | F1.5 (marketing emails, opt-in/opt-out) | — |
| **NIST-800-63B** | NIST Digital Identity Guidelines — Authentication | C2 (password rules, MFA) | Rev. 4 (2024) |
| **OAuth2** | RFC 6749 + RFC 8252 (PKCE for SPA) | C2.1, C2.3 | — |
| **OIDC** | OpenID Connect Core 1.0 | C2.1 | — |
| **JWT** | RFC 7519 | C2.2 | — |
| **TOTP** | RFC 6238 | C2.6 (MFA) | — |
| **OWASP-T10** | OWASP Top 10 2021 | All web code | — |
| **OWASP-API** | OWASP API Security Top 10 2023 | Backend endpoints | — |
| **SOC2** | AICPA TSC 2017 (security, availability, confidentiality criteria) | C1 (tenant isolation), C7 (audit), D6 (future) | — |
| **ISO27001** | ISO/IEC 27001:2022 Annex A | C7 control mapping | — |
| **PCI-DSS-A** | PCI DSS SAQ-A (card data never touches our server) | C3 (Stripe iframe only) | v4.0 |
| **WCAG** | Web Content Accessibility Guidelines 2.1 AA | All UI components | — |
| **BCP47** | IETF BCP 47 — Language Tags | F7 (i18n: `vi`, `en`, future `th`, `id`) | — |
| **RFC4180** | Common Format for CSV Files | F3.1, F3.3 | — |
| **ISO29500** | Office Open XML (xlsx) | F3.1, F3.4, T*.excel | — |
| **ISO8601** | Date/time representation | F3 validation rules | — |
| **GDPR-A17** | GDPR Article 17 — Right to erasure | C7.4 (data deletion endpoint) | EU Reg. 2016/679 |
| **GDPR-A20** | GDPR Article 20 — Data portability | C7.3 (export endpoint) | EU Reg. 2016/679 |
| **IFRS15** | Revenue from Contracts with Customers | Template #1 `revenue_recognized`, Template #3 RE sales | IFRS 15 (2018) |
| **PMBOK-EVM** | Earned Value Management — PMBOK 7th | Template #1 `project_progress_vs_plan` | — |
| **ISO22400** | OEE definitions (Overall Equipment Effectiveness) | Template #1 customization tips (manufacturing) | ISO 22400-2 |
| **GS1** | GS1 GTIN/SKU standards | Template #2 product master | — |
| **STR** | Smith Travel Research metrics (ADR, RevPAR, OCC) | Template #3 hospitality KPIs | — |
| **CAN-SPAM** | US email marketing law | F1.5 unsubscribe + identification | 15 U.S.C. §7701 |

---

# PART A — Common Foundation (C1–C7)

Đây là phần *cả Fast + Deep đều cần*. Phải xong (hoặc ≥80%) trước khi tách track. Effort tổng: ~16 tuần engineering · ~3 tháng calendar với 2 BE + 1 FE + 0.5 SRE.

## C1 — Multi-tenancy & Workspace Isolation

**Strategy ref:** `01-two-track-roadmap.md` §C1. Total effort: 3–4 tuần engineering.

### C1.1 — Tenant schema provisioning
**Owner:** Tech (Backend) **Status:** 🟡 In progress **Effort:** 1 day remaining (3 done)
**Depends on:** — **Standards applied:** SOC2 CC6.1

Acceptance criteria
- [ ] `provision_tenant(org_id)` creates Postgres schema `org_{id}` idempotent + registers row in `public.orgs`
- [ ] `drop_tenant(org_id)` removes schema CASCADE + deletes orgs row
- [ ] `tenant_exists(org_id)` returns bool
- [ ] org_id validation regex `[a-zA-Z0-9_-]{1,63}` enforced server-side (SQL injection prevention)
- [ ] SQLite mode: provision = no-op + warning log; demo path unaffected
- [ ] Integration test `tests/backend/test_tenant_provisioner.py` covers provision → list → drop + 3 concurrent provisions

How-to
1. Dev đã có [tenant_provisioner.py](../ptsc-chat-data/backend/tenant_provisioner.py) — đọc kỹ trước khi sửa.
2. Thêm SQLite branch: `if settings.DATA_CONNECTOR == "sqlite": logger.warning("tenant provisioning skipped on SQLite mode"); return`.
3. Test: `pytest tests/backend/test_tenant_provisioner.py -q`. Mock Postgres bằng `testcontainers` (đã có trong existing deps?) hoặc dùng `pg_temp` schema.
4. Verify: chạy `python scripts/verify_demo_9q_local.py` → 9/9 PASS (no regression).

### C1.2 — `tenant_id` columns + indexes (Postgres + SQLite)
**Owner:** Tech (Backend) **Status:** 🟡 In progress **Effort:** 0.5 day remaining
**Depends on:** — **Standards applied:** SOC2 CC6.1

Acceptance criteria
- [ ] Postgres migration `005_multi_tenant_columns.sql` runs cleanly on existing DB (DEFAULT `'default'` preserves backward compat)
- [ ] SQLite migration `_m001_tenant_id` reaches same end state on local demo DB
- [ ] Indexes `(tenant_id, created_at)` exist on `audit_log`, `feedback` and `(tenant_id)` on `document_chunks`, `documents`, `few_shot_examples`, `semantic_sql_cache`
- [ ] `_schema_migrations` table tracks applied migrations (SQLite); migration manager refuses to re-apply

How-to
1. Files đã có: [005_multi_tenant_columns.sql](../ptsc-chat-data/infra/postgres/init/005_multi_tenant_columns.sql), [sqlite_migrations.py](../ptsc-chat-data/backend/sqlite_migrations.py).
2. Verify Postgres: spin up local docker postgres, mount `infra/postgres/init/`, confirm columns exist.
3. Verify SQLite: `python -c "from sqlite_migrations import run_migrations; print(run_migrations('ptsc_demo.db'))"` — first run prints `['001_tenant_id']`, second run prints `[]`.
4. Hook run_migrations vào startup: thêm vào `backend/main.py` lifespan startup ngay sau `mock_data.init_db()`.

### C1.3 — Tenant context propagation (request → query)
**Owner:** Tech (Backend) **Status:** 🟡 In progress **Effort:** 2 days remaining
**Depends on:** C1.1, C1.2, C2.2 (JWT middleware) **Standards applied:** OWASP-API #1 (BOLA), SOC2 CC6.1

Acceptance criteria
- [ ] `RequestContext` dataclass holds `{org_id, user_id, role, department}` per request, populated by middleware from `X-PTSC-*` headers or JWT
- [ ] `postgres_pool.acquire(org_id)` sets `search_path = org_{id}, public` (✅ đã có) + bonus: `audit_log` writes include `tenant_id`
- [ ] `data_connector.py` queries injected with tenant context — direct cross-tenant query attempts return 0 rows or raise
- [ ] Negative test: tenant A user query `SELECT * FROM org_B.dim_customer` is blocked (allowlist + search_path)

How-to
1. Today `postgres_pool.acquire(org_id)` đã set search_path — extend to: also inject `SET LOCAL app.tenant_id = '{org_id}'` for use in audit triggers.
2. Add `backend/request_context.py` (~30 LOC) — `contextvars.ContextVar` based, set in middleware, read in cache/query/audit modules.
3. Add cross-tenant attack test: `tests/backend/test_tenant_isolation.py` — provision org_a + org_b, insert data, swap headers, assert org_b never sees org_a rows.
4. **Critical reading:** OWASP API #1 BOLA (Broken Object Level Authorization) — make sure org_id never comes from request body/path, only from authenticated JWT claim.

### C1.4 — Audit log, feedback, cache: tenant-scoped writes
**Owner:** Tech (Backend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** C1.3 **Standards applied:** SOC2 CC7.2 (system monitoring)

Acceptance criteria
- [ ] Every INSERT into `audit_log`, `feedback`, `few_shot_examples`, `semantic_sql_cache`, `document_chunks` writes `tenant_id` = current request context org
- [ ] Read queries filter `WHERE tenant_id = $1` — verified via grep that no read on these tables omits the filter
- [ ] Semantic SQL cache: cache key now includes `org_id` to prevent cross-tenant cache poisoning

How-to
1. Grep `INSERT INTO audit_log`, etc. → add `tenant_id` column.
2. Grep `SELECT ... FROM audit_log` (and 5 other tables) → add `WHERE tenant_id = ...`.
3. In [cache.py](../ptsc-chat-data/backend/cache.py) `_normalize_cache_meta` → include `org_id` in cache key derivation.
4. Bump `CACHE_KEY_VERSION` to `sql-v16-tenant-scoped` to invalidate stale entries.

### C1.5 — RAG vector store tenant-scoped
**Owner:** Tech (Backend) **Status:** ⚪ Not started **Effort:** 2 days
**Depends on:** C1.3, C1.4 **Standards applied:** SOC2 CC6.1

Acceptance criteria
- [ ] `document_chunks.tenant_id` indexed; ingestion writes tenant_id from request context
- [ ] Vector search query has `WHERE tenant_id = $org_id` (pgvector) or appropriate metadata filter
- [ ] Negative test: tenant A indexes doc X, tenant B vector-searches → never matches doc X even if cosine similarity high

How-to
1. Update `backend/rag/*` (search file containing pgvector cosine query) to add tenant filter.
2. Add metadata filter to in-memory FAISS fallback path if present.
3. Test fixture in `tests/backend/test_rag_isolation.py`.

### C1.6 — Tenant isolation test suite (security regression)
**Owner:** Tech (Backend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** C1.1–C1.5 **Standards applied:** OWASP-API, SOC2 CC6.1

Acceptance criteria
- [ ] `tests/backend/test_tenant_isolation.py` runs in CI on every PR
- [ ] Covers: cross-tenant SQL, cache, RAG, audit, feedback, cost tracker
- [ ] Tests fail loudly (not silently) if a tenant filter is missed in future

How-to
1. Create fixture `two_tenants(org_a, org_b)` with sample data in each.
2. For each module, assert org_a query never returns org_b row.
3. Add to default `pytest tests/backend -q` (already in CLAUDE.md verification flow).

---

## C2 — Auth & Identity Foundation

**Strategy ref:** `01-two-track-roadmap.md` §C2 + `02-fast-track-website-plan.md` §Step 1. Default vendor: **Supabase Auth** (Fast Track). Effort: 2 tuần.

### C2.1 — Supabase project setup + base config
**Owner:** Tech (Backend + DevOps) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** — **Standards applied:** OAuth2, OIDC

Acceptance criteria
- [ ] Supabase project created (free tier OK for staging); dashboard URL documented in `docs/runbook/auth.md`
- [ ] OAuth providers enabled: Google + Microsoft (mandatory), Email magic link
- [ ] JWT signing key documented in 1Password (shared with team)
- [ ] Local `.env` template updated: `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_JWT_SECRET`
- [ ] Webhook for `user.created` → POST to backend `/api/auth/post-signup` (provisions org + assigns Admin role)

How-to
1. Sign up at supabase.com; project name `orca-ai-prod` + `orca-ai-staging`.
2. Auth settings: enable Email confirmation, set redirect URL to `https://app.orcaai.io/auth/callback` (placeholder until C6.1 domain finalized).
3. Add to `ptsc-chat-data/.env.example` + Vercel envs.
4. Document in `ptsc-chat-data/docs/runbook/auth.md` (new file).

### C2.2 — JWT verifier middleware (backend)
**Owner:** Tech (Backend) **Status:** ⚪ Not started **Effort:** 2 days
**Depends on:** C2.1 **Standards applied:** JWT (RFC 7519), OWASP-API #2 (Broken Auth)

Acceptance criteria
- [ ] Middleware verifies JWT signature against `SUPABASE_JWT_SECRET`, rejects expired / wrong-issuer tokens with 401
- [ ] On success, maps JWT claims → existing `X-PTSC-User`, `X-PTSC-Role`, `X-PTSC-Department` headers (keep internal contract unchanged)
- [ ] Backwards compat: if `Authorization: Bearer` absent AND `X-PTSC-User` present (legacy demo mode), allow request (gated by `settings.AUTH_MODE` flag)
- [ ] Tests cover: valid token, expired token, wrong signature, missing token, demo mode

How-to
1. New file `backend/auth_middleware.py` (~80 LOC). Use `python-jose[cryptography]` for verification.
2. Claims mapping: `email → X-PTSC-User`, `user_metadata.role → X-PTSC-Role`, `app_metadata.org_id → X-PTSC-Org-Id`.
3. Add `org_id` to JWT app_metadata on user signup (via supabase admin SDK or Postgres trigger).
4. Wire into [main.py](../ptsc-chat-data/backend/main.py) FastAPI middleware stack BEFORE existing header injector.
5. Configure CORS to whitelist `app.orcaai.io` + `localhost:5173`.

### C2.3 — Frontend login + signup + magic link
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 2 days
**Depends on:** C2.1 **Standards applied:** OWASP-T10 #7 (Auth Failures), WCAG

Acceptance criteria
- [ ] `/login`, `/signup`, `/forgot-password` pages render với form validation
- [ ] Supabase JS client (`@supabase/supabase-js`) handles token exchange + session persistence
- [ ] OAuth Google + Microsoft buttons functional
- [ ] After signup, redirect to `/verify-email` → magic link landing `/auth/callback?token=...` → exchange + redirect to `/dashboard/onboarding`
- [ ] Rate limit: signup attempts/IP ≤ 5/min (Supabase has built-in, verify enabled)
- [ ] Password strength meter on signup form (zxcvbn library); NIST-800-63B compliant: min 8 chars, no max <64, no required rotation

How-to
1. App lives at `ptsc-chat-data/frontend/` per CLAUDE.md critical rules — NEVER touch root `/src/`.
2. Add route `src/pages/auth/Login.tsx` etc. Use existing Tailwind + shadcn/ui patterns.
3. Session in `localStorage` (default Supabase) is OK; httpOnly cookie path for Deep Track later.
4. WCAG: aria-labels on inputs, focus visible, error messages associated with input via `aria-describedby`.

### C2.4 — Session refresh + logout
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** C2.3 **Standards applied:** OWASP-T10 #7

Acceptance criteria
- [ ] Auto refresh token before expiry (Supabase handles by default; verify enabled)
- [ ] Logout button clears session + redirects to `/login`
- [ ] Idle timeout: 24h default; configurable per org later

### C2.5 — Org membership + role assignment
**Owner:** Tech (Backend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** C1.1, C2.2 **Standards applied:** SOC2 CC6.3

Acceptance criteria
- [ ] New table `public.org_members(org_id, user_id, role, invited_by, joined_at)` with composite PK
- [ ] Roles: `admin | analyst | viewer` (per Fast Track spec)
- [ ] First signup of an org → user becomes `admin`
- [ ] Invite endpoint `POST /api/orgs/{org_id}/members` + email via Resend (placeholder; full F8.1)
- [ ] Role gate: `analyst` can query but not change KPI definitions; `viewer` read-only

How-to
1. Migration `006_org_members.sql` similar to 005.
2. Role enforcement in backend: dependency injection — `require_role("admin" | "analyst")` decorator on route.
3. Frontend: `/dashboard/team` page lists members + invite button.

### C2.6 — Password policy + MFA (TOTP, optional)
**Owner:** Tech (Backend + Frontend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** C2.3 **Standards applied:** NIST-800-63B, RFC 6238 (TOTP)

Acceptance criteria
- [ ] Password: ≥8 chars, no max length cap below 64, allow paste (NIST-800-63B), no forced rotation
- [ ] MFA opt-in for admin role only (Supabase phase 1); enforced for Enterprise/Deep Track later
- [ ] MFA enrollment UI shows QR code (TOTP secret) + 6-digit verify
- [ ] Recovery codes generated (10 codes, single-use)

How-to
1. Supabase has built-in MFA — enable in dashboard, expose to frontend via `@supabase/supabase-js` `mfa.enroll()`.
2. Frontend page `/dashboard/settings/security`.

---

## C3 — Billing Foundation (Stripe)

**Strategy ref:** `01-two-track-roadmap.md` §C3 + `02-fast-track-website-plan.md` §Stripe Integration. Default: **3 tiers × 2 currencies × 2 cycles = 12 prices, 14-day trial no card upfront, annual discount 20%, 0.85× USD→VND**. Effort: 2–3 tuần.

### C3.1 — Stripe products + prices catalog setup
**Owner:** Business (Finance/PM) + Tech (Backend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** — **Standards applied:** NĐ123 (VN e-invoice), PCI-DSS-A

Acceptance criteria
- [ ] Stripe account created (Vietnam business entity for VN VAT); test mode keys in `.env.example`
- [ ] 3 Products created: `ORCA Starter`, `ORCA Growth`, `ORCA Business`
- [ ] 12 Prices (3 product × 2 currency × 2 cycle):
  - Starter: $149/mo, $1,432/yr (20% off), 3,654,000₫/mo, 35,078,000₫/yr
  - Growth: $499/mo, $4,790/yr, 12,234,000₫/mo, 117,448,000₫/yr
  - Business: $1,499/mo, $14,390/yr, 36,732,000₫/mo, 352,659,000₫/yr
- [ ] Metered prices for overage: `$0.08/query`, seat addons `$39/$29/$25` by tier
- [ ] All prices have `metadata: {tier, currency, cycle}` for backend routing
- [ ] Documented in `docs/runbook/billing.md` with screenshot of dashboard

How-to
1. Use Stripe CLI: `stripe products create --name "ORCA Starter" --metadata 'tier=starter'`.
2. Repeat for prices (use [api ref](https://stripe.com/docs/api/prices/create)).
3. Tax: enable Stripe Tax → set up VN VAT registration (10% standard rate). Stripe handles invoice numbering compatible with NĐ123 — verify with VN tax accountant nếu cần (Open Decision #4 below).

### C3.2 — Stripe Checkout integration
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 1.5 days
**Depends on:** C3.1, C2.5 **Standards applied:** PCI-DSS-A

Acceptance criteria
- [ ] `/pricing` page CTA "Start 14-day trial" → POST `/api/billing/create-checkout-session` → returns Stripe Checkout URL
- [ ] No CC required on trial start (Stripe `subscription_data: { trial_period_days: 14, trial_settings: { end_behavior: 'pause' } }`)
- [ ] Currency auto-selected from `org.country` (VN → VND, otherwise USD)
- [ ] Success URL → `/dashboard/onboarding?step=4` (template selection); Cancel URL → `/pricing`
- [ ] Idempotency: `client_reference_id = org_id` prevents duplicate subscriptions

How-to
1. Backend `POST /api/billing/create-checkout-session`: load org tier choice + currency, call Stripe SDK.
2. Frontend: redirect via `window.location = session.url`.
3. Critical security: never expose `STRIPE_SECRET_KEY` to frontend; only publishable key.

### C3.3 — Webhook handler (subscription lifecycle)
**Owner:** Tech (Backend) **Status:** ⚪ Not started **Effort:** 2 days
**Depends on:** C3.1 **Standards applied:** OWASP-T10 #8 (Software & Data Integrity Failures)

Acceptance criteria
- [ ] `POST /api/webhooks/stripe` verifies `Stripe-Signature` header (rejects unsigned)
- [ ] Handlers for: `customer.subscription.created/updated/deleted`, `customer.subscription.trial_will_end`, `invoice.payment_failed`, `invoice.paid`
- [ ] On `subscription.created`: set `orgs.plan = tier`, `orgs.trial_ends_at`, `orgs.stripe_customer_id`
- [ ] On `subscription.updated` (upgrade/downgrade): update `orgs.plan` + propagate plan limits
- [ ] On `invoice.payment_failed`: trigger dunning email (Day 0, 3, 7 retry per Stripe default)
- [ ] Idempotency: webhook handler stores `stripe_event_id` to prevent replay
- [ ] All events logged to `audit_log` with `tenant_id`

How-to
1. New file `backend/billing.py` (~150 LOC).
2. Use Stripe SDK `stripe.Webhook.construct_event(payload, sig_header, webhook_secret)`.
3. Add `idempotency_keys` table for replay protection.
4. Webhook URL: `https://api.orcaai.io/api/webhooks/stripe` — config in Stripe dashboard.
5. Local dev: `stripe listen --forward-to localhost:8000/api/webhooks/stripe`.

### C3.4 — Customer Portal embed + custom plan management UI
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 1.5 days
**Depends on:** C3.3 **Standards applied:** WCAG, PCI-DSS-A

Acceptance criteria
- [ ] `/dashboard/billing` shows current plan, next invoice, payment method
- [ ] "Manage subscription" → Stripe Customer Portal session URL (Stripe hosts UI; we just redirect)
- [ ] Custom UI for: plan tier change (calls our backend → Stripe subscription update), add/remove seats (metered price increment)
- [ ] Annual discount toggle visible; previewed before commit

How-to
1. Backend `POST /api/billing/create-portal-session` returns `session.url`.
2. Frontend page wraps embed in iframe? No — redirect, Stripe hosts the full UI for compliance simplicity.

### C3.5 — Usage tracker (queries / docs / seats per org)
**Owner:** Tech (Backend) **Status:** ⚪ Not started **Effort:** 1.5 days
**Depends on:** C3.3 **Standards applied:** —

Acceptance criteria
- [ ] Table `usage_counters(org_id, period_start, queries, rag_docs, seats_used, llm_tokens, llm_cost_cents)`
- [ ] Counters increment on each chat query / doc upload / member invite
- [ ] Plan limits enforced: Starter 100 q/mo + 10 docs + 3 seats; Growth 2,000 q + 100 docs + 10 seats; Business unlimited
- [ ] When 80% reached → emit event for in-app banner (F6.2); 100% → block + show upgrade modal
- [ ] Reset counters monthly via cron job aligned with Stripe billing period
- [ ] Metered overage charges pushed to Stripe daily via `subscription_items.usage_records`

How-to
1. New file `backend/usage_tracker.py` (~120 LOC).
2. Increment hook in chat endpoint + doc upload endpoint.
3. Cron via Inngest (per F2 of decisions in `02-fast-track-website-plan.md`) — daily job to push usage records.

### C3.6 — VN tax compliance (e-invoice + VAT)
**Owner:** Business (Finance) + Tech (Backend) **Status:** ⚪ Not started **Effort:** 2 days (mostly business)
**Depends on:** C3.1 **Standards applied:** NĐ123, TT 78/2021/TT-BTC

Acceptance criteria
- [ ] Stripe Tax enabled for VN — auto-applies 10% VAT on VND prices
- [ ] Invoice template includes: company tax code (mã số thuế), buyer info, line-item VAT separated
- [ ] E-invoice (HĐĐT) integration: Stripe → bridge service (e.g., MISA meInvoice / Viettel SInvoice via webhook) emits compliant XML
- [ ] Business: register tax code with cơ quan thuế; review one e-invoice with accountant before launch
- [ ] Edge case documented: customer requests "không xuất hóa đơn" — flag, do not honor (NĐ123 requires e-invoice for all)

How-to
1. Business owns the bridge vendor selection (MISA recommended for SaaS). Cost ~2–5M VND/yr.
2. Tech: implement webhook handler that listens to `invoice.paid` → POST to MISA API → store returned e-invoice number in our `invoices` table.
3. Consult VN-licensed accountant — out-of-scope for engineering.

### C3.7 — Trial → paid state machine
**Owner:** Tech (Backend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** C3.3 **Standards applied:** —

Acceptance criteria
- [ ] State enum: `trialing → trial_ended (read-only) → active → past_due → canceled → suspended → deleted`
- [ ] Transitions driven by Stripe webhooks (C3.3)
- [ ] Read-only mode: chat endpoint returns "Subscription required" instead of running queries
- [ ] Email triggers tied to states (handover to F1.5)

How-to
- See state diagram in `02-fast-track-website-plan.md` §Trial → Paid State Machine. Mirror as code: `class SubscriptionStateMachine` (~80 LOC).

---

## C4 — dbt-style YAML Semantic Layer

**Strategy ref:** `01-two-track-roadmap.md` §C4. Dev đã làm 50%. Total effort: 2 tuần.

### C4.1 — Tenant-scoped metric override storage
**Owner:** Tech (Backend) **Status:** 🟡 In progress (load_template_metrics ✓; override not yet) **Effort:** 1.5 days
**Depends on:** C1.4 **Standards applied:** —

Acceptance criteria
- [ ] Table `tenant_semantic_overrides(org_id, template, override_yaml TEXT, version INT, updated_at, updated_by)`
- [ ] Atomic update with optimistic locking (`UPDATE ... WHERE version = $current_version` returning new version)
- [ ] Versions retained: keep last 10 versions per org for rollback
- [ ] CRUD API: `GET/PUT /api/orgs/{org_id}/semantic` (gated by `admin | analyst` role)

How-to
1. Migration `007_tenant_semantic_overrides.sql`.
2. Backend `backend/semantic_overrides.py` (~80 LOC) — load + save + diff.
3. YAML format mirrors `metrics.yml` but only the keys user changed (partial override, merged at runtime).

### C4.2 — Effective metrics merge (template + override)
**Owner:** Tech (Backend) **Status:** 🟡 Partial (semantic.py merges YAML+hardcoded but not yet tenant override) **Effort:** 1 day
**Depends on:** C4.1 **Standards applied:** —

Acceptance criteria
- [ ] `get_effective_metrics(org_id) → dict[str, MetricSpec]` returns merged dict
- [ ] Precedence (highest wins): tenant override > template default > legacy hardcoded
- [ ] LRU cache (per-process, invalidated by C4.3) — sub-1ms lookup
- [ ] Unit test with sample template + sample override demonstrates each precedence level

How-to
1. Extend [metric_registry.py](../ptsc-chat-data/backend/metric_registry.py) — add `load_tenant_overrides(org_id)` and `get_effective_metrics(org_id)`.
2. Replace direct reads of `KPI_DEFINITIONS` in `semantic.py` with `get_effective_metrics(get_current_org_id())`.
3. Keep `KPI_DEFINITIONS` as fallback const (compatibility).

### C4.3 — Cache invalidation on override change
**Owner:** Tech (Backend) **Status:** 🟡 Cache version bumped globally; per-tenant TBD **Effort:** 0.5 day
**Depends on:** C4.2 **Standards applied:** —

Acceptance criteria
- [ ] When tenant override is saved → bump `tenant.semantic_version` int → cache key incorporates this version
- [ ] Cache key format: `semantic:{org_id}:v{template_version}:{override_version}` (matches `02-fast-track-website-plan.md`)
- [ ] In-process LRU cleared via signal or version-keying

How-to
1. Extend cache key in [cache.py](../ptsc-chat-data/backend/cache.py) `_normalize_cache_meta` to read `org.semantic_version` from request context.
2. On override save (C4.1), `UPDATE orgs SET semantic_version = semantic_version + 1`.

### C4.4 — Multi-template loader
**Owner:** Tech (Backend) **Status:** 🟡 Hardcoded to heavy_industry; need parameterize **Effort:** 0.5 day
**Depends on:** C4.2 **Standards applied:** —

Acceptance criteria
- [ ] `load_template_metrics(template_name)` works for `heavy_industry`, `commerce_logistics`, `real_estate_services`
- [ ] On org provision, `orgs.industry` value drives template selection
- [ ] Switching template (changing `orgs.industry`) triggers cache invalidation + warns "data may be incompatible"

How-to
1. Already partially in [metric_registry.py](../ptsc-chat-data/backend/metric_registry.py). Just needs no hardcoded "heavy_industry" in [semantic.py](../ptsc-chat-data/backend/semantic.py) `_load_kpi_definitions`.
2. Replace with: `from_yaml = load_template_metrics(get_current_org_template())` where helper reads from `orgs.industry`.

---

## C5 — Hybrid SQL+RAG Fusion (Moat Feature)

**Strategy ref:** `01-two-track-roadmap.md` §C5 (T3.21). Effort: 3 tuần. Đây là **differentiator** chính cho Business+ tier.

### C5.1 — Intent ambiguity detector
**Owner:** Tech (Backend + AI) **Status:** ⚪ Not started **Effort:** 3 days
**Depends on:** — **Standards applied:** —

Acceptance criteria
- [ ] Existing intent classifier extended to emit `confidence: float` + `secondary_intent` field
- [ ] When primary < 0.7 OR secondary_intent within 0.15 → route to hybrid pipeline (C5.2)
- [ ] 5 demo questions correctly trigger hybrid mode (eval suite)
- [ ] Latency impact <50ms

How-to
1. Extend `backend/intent_classifier.py` (or wherever current router lives — grep for `classify_intent`).
2. Add second softmax pass for hybrid detection.

### C5.2 — Parallel SQL + RAG pipeline executor
**Owner:** Tech (Backend) **Status:** ⚪ Not started **Effort:** 4 days
**Depends on:** C5.1 **Standards applied:** —

Acceptance criteria
- [ ] When hybrid mode triggers: run SQL planner+executor AND RAG retrieval+answer in `asyncio.gather`
- [ ] Timeout: SQL 30s, RAG 15s; if either fails, return the other with a degraded flag
- [ ] Streaming envelope (existing SSE) supports interleaved SQL + RAG chunks

How-to
1. Refactor `backend/planner.py` main `plan_and_execute` to spawn both as async coroutines.
2. Add envelope event types: `sql_chunk`, `rag_chunk`, `fusion_narrative`.

### C5.3 — Response fusion module
**Owner:** Tech (Backend + AI) **Status:** ⚪ Not started **Effort:** 3 days
**Depends on:** C5.2 **Standards applied:** —

Acceptance criteria
- [ ] LLM call (GPT-4o or equivalent) takes SQL result + RAG passages + user question → coherent narrative answer
- [ ] Narrative cites both data source ("doanh thu Q1 là 4.2 tỷ") AND document source ("theo hợp đồng PVN Bình Minh §3.2, điều khoản thanh toán net 60")
- [ ] Hallucination guard: if RAG passages have no relevant content, fusion call returns SQL-only answer + flag
- [ ] Eval: 5 hybrid demo questions answered correctly ≥80%

How-to
1. New file `backend/fusion.py` (~100 LOC).
2. Prompt template: "Given user question, SQL result (with column meta), and 3 RAG passages, produce a narrative answer in Vietnamese that cites both." — version-locked.
3. Bump `CACHE_KEY_VERSION` since this changes answer semantics.

### C5.4 — UI: RagAnswerCard + SQL chart in same response
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 2 days
**Depends on:** C5.3 **Standards applied:** WCAG

Acceptance criteria
- [ ] Existing `RagAnswerCard` component extended to render alongside `ChartCard` in `ChatMessage`
- [ ] Streaming: each chunk type displayed as it arrives (skeletons → content)
- [ ] Citations clickable → open document detail panel

### C5.5 — Hybrid eval suite
**Owner:** Tech (QA + AI) **Status:** ⚪ Not started **Effort:** 2 days
**Depends on:** C5.3 **Standards applied:** —

Acceptance criteria
- [ ] 5 hybrid questions per template (15 total) in `tests/eval/hybrid_fixture.json`
- [ ] Eval script measures: correctness (manual rubric initially) + latency + citation accuracy
- [ ] Acceptance baseline: ≥80% correct, P95 latency ≤8s
- [ ] CI runs eval on every PR touching `backend/fusion.py` or `backend/planner.py`

---

## C6 — Public Website Marketing Foundation

**Strategy ref:** `01-two-track-roadmap.md` §C6 + `02-fast-track-website-plan.md` (full doc). Effort: 4–6 tuần. Default tech: **Next.js 15 App Router + TypeScript + Tailwind + shadcn/ui + Vercel**.

### C6.1 — Domain + DNS + Vercel deployment
**Owner:** Business (PM) + Tech (DevOps) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** — **Standards applied:** —

Acceptance criteria
- [ ] Domain registered (default: `orcaai.io`, alternates `orca-ai.com`, `orcaai.vn` — **Open Decision #1**)
- [ ] Subdomains: `www`, `app`, `api`, `docs`
- [ ] DNS: Cloudflare or Vercel-managed, DNSSEC enabled
- [ ] SSL: Let's Encrypt via Vercel (auto)
- [ ] Vercel project linked to repo `apps/web/`
- [ ] `apex` → `www` redirect

### C6.2 — Monorepo scaffold + base Next.js app
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 2 days
**Depends on:** C6.1 **Standards applied:** —

Acceptance criteria
- [ ] Turborepo created at repo root level above `ptsc-chat-data/`
- [ ] `apps/web/` (Next.js 15 App Router) + `apps/backend/` (move from `ptsc-chat-data/`) + `packages/shared/` (TS types)
- [ ] Vercel preview deploys per PR
- [ ] Lighthouse score on landing page ≥90 mobile + desktop
- [ ] `pnpm` workspace; CI builds both apps; passing

How-to
1. Decide: keep `ptsc-chat-data/` as-is and add sibling `apps/web/`, OR full monorepo restructure. Recommend incremental (sibling) to avoid disrupting current dev.
2. Turborepo init: `pnpm dlx create-turbo@latest --skip-install`.
3. Move existing `ptsc-chat-data/frontend/` into monorepo eventually (Phase 2; not blocker for launch).

### C6.3 — Landing page (Vietnamese-first)
**Owner:** Business (Marketing + Designer) + Tech (Frontend) **Status:** ⚪ Not started **Effort:** 5 days (split)
**Depends on:** C6.2 **Standards applied:** WCAG, SEO

Acceptance criteria
- [ ] Hero: tagline `"Hỏi dữ liệu bằng tiếng Việt. Nhận câu trả lời sẵn sàng cho ban điều hành trong vài giây."` + CTA `"Bắt đầu thử nghiệm 14 ngày"`
- [ ] Sections: Problem, Solution demo (GIF/video), Features (4 cards: chat-to-data, hybrid RAG, Vietnamese NLP, hallucination guard), Industries, Pricing teaser, Social proof (logos — PTSC pilot), FAQ, Footer
- [ ] Lighthouse ≥90 (LCP <2.5s, CLS <0.1, INP <200ms)
- [ ] Open Graph + Twitter card images
- [ ] EN version at `/en/` with same content translated

How-to
1. Hire/contract: 1 VN content writer (3–5 ngày) + 1 designer for hero illustration (2 ngày).
2. SEO keyword target: `phân tích dữ liệu không cần SQL`, `AI chat dữ liệu doanh nghiệp`, `chatbot BI tiếng Việt`. Use Ahrefs/Semrush to confirm.

### C6.4 — Pricing page
**Owner:** Business (PM) + Tech (Frontend) **Status:** ⚪ Not started **Effort:** 2 days
**Depends on:** C3.1, C6.3 **Standards applied:** WCAG

Acceptance criteria
- [ ] 3 tier cards (Starter / Growth / Business) + "Enterprise: Contact sales"
- [ ] Currency toggle (USD ↔ VND) + cycle toggle (Monthly ↔ Annual, default Annual with 20% saved badge)
- [ ] Feature comparison table (~15 rows): queries/mo, seats, docs, integrations, support SLA, SOC2
- [ ] FAQ section: 8 Q&A (trial, refund, VAT, custom plan, security, data location, SOC2, cancel)
- [ ] CTA `"Bắt đầu thử nghiệm"` → `/signup?plan={tier}`

### C6.5 — Industry landing pages (4 pages for SEO)
**Owner:** Business (Marketing + SME) + Tech (Frontend) **Status:** ⚪ Not started **Effort:** 3 days (1/page × 4 = 4 days actually, parallelize)
**Depends on:** C6.2, T1/T2/T3 landing copy **Standards applied:** WCAG, SEO

Acceptance criteria
- [ ] `/industries/heavy-industry`, `/industries/commerce-logistics`, `/industries/real-estate-services`, `/industries/financial-services`
- [ ] Each page: industry hero, KPI list (10–15), starter questions (5), customer story placeholder, CTA `"Dùng template"` → signup with `?industry={slug}`
- [ ] Schema markup (JSON-LD `Product` + `Organization`)
- [ ] Auto-generated sitemap.xml + robots.txt

How-to
1. Reuse `templates/<industry>/landing/hero.md` content (Heavy Industry đã có).
2. Generate Commerce + Real Estate landing copy as part of T2/T3 tasks.
3. Financial: badge "⚠ Regulated — Contact sales" per `03-industry-templates-catalog.md`.

### C6.6 — Blog + MDX setup
**Owner:** Tech (Frontend) + Business (Marketing) **Status:** ⚪ Not started **Effort:** 2 days
**Depends on:** C6.2 **Standards applied:** —

Acceptance criteria
- [ ] `/blog` route with paginated list, `/blog/[slug]` with MDX
- [ ] Categories: Product, Industry insights, Engineering, Case studies
- [ ] RSS feed at `/blog/rss.xml`
- [ ] 3 launch posts ready Day 1: "Why Vietnamese NLP for analytics", "PTSC pilot results", "How hybrid SQL+RAG works"

### C6.7 — Docs site
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 2 days
**Depends on:** C6.2 **Standards applied:** WCAG

Acceptance criteria
- [ ] Docusaurus or Mintlify deployed at `docs.orcaai.io`
- [ ] Sections: Getting started, Industries, Customization, API, Security, FAQ
- [ ] Search powered by Algolia DocSearch (free for open docs)
- [ ] 20+ pages on launch (most can be auto-generated from existing `ptsc-chat-data/docs/`)

### C6.8 — Analytics + error tracking
**Owner:** Tech (DevOps) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** C6.2 **Standards applied:** NĐ13 (cookie consent)

Acceptance criteria
- [ ] PostHog (cloud, free MVP) installed; cookieless mode for EU/UK
- [ ] Plausible installed (privacy-friendly, no consent banner needed in many jurisdictions)
- [ ] Sentry installed (frontend + backend), free tier
- [ ] Cookie consent banner (C7.5) controls PostHog opt-in
- [ ] Funnel events tracked: `landing_view`, `pricing_view`, `signup_start`, `signup_complete`, `template_selected`, `first_query`, `trial_paid`

---

## C7 — Compliance Baseline

**Strategy ref:** `01-two-track-roadmap.md` §C7. Effort: 2 tuần engineering + ~1 tuần legal. Focus VN PDPD now; SOC2 deferred to D6.

### C7.1 — Privacy policy + Terms of Service + DPA
**Owner:** Business (Legal counsel) + Business (PM review) **Status:** ⚪ Not started **Effort:** 5 days (legal)
**Depends on:** — **Standards applied:** NĐ13, GDPR-A17/A20

Acceptance criteria
- [ ] Privacy Policy covers: data categories collected, purposes, retention, recipients, user rights (NĐ13 Art.9 — quyền chủ thể dữ liệu)
- [ ] Terms of Service: SaaS standard (uptime targets, liability cap, IP, termination, governing law VN)
- [ ] DPA (Data Processing Agreement) template for enterprise customers
- [ ] Cookie Policy (separate from Privacy)
- [ ] All published at `/privacy`, `/terms`, `/dpa`, `/cookies` + linked from footer
- [ ] VN-licensed legal review sign-off

How-to
1. Engage VN-licensed firm (LNT & Partners, Vilaf, YKVN). Budget 30–80M VND for templates.
2. Reference: NĐ13/2023/NĐ-CP, Bộ thủ tục cho ngành CNTT.
3. Bilingual VN + EN (VN authoritative for VN customers).

### C7.2 — PII detection + masking module
**Owner:** Tech (Backend + AI) **Status:** ⚪ Not started **Effort:** 3 days
**Depends on:** — **Standards applied:** NĐ13 Art.16 (xử lý dữ liệu nhạy cảm), GDPR principle 5(1)(c)

Acceptance criteria
- [ ] `backend/pii.py` — detects: email, phone (VN +84 format), CCCD/CMND (12-digit), tax code (10-13 digit), credit card, IBAN, IP address
- [ ] Two modes: `mask` (replace with `***`) and `detect` (return spans without mutation)
- [ ] LLM-based detector fallback for unusual patterns (low precision, high recall)
- [ ] Hooks: ingestion (auto-mask if doc tagged sensitive), prompts to LLM (mask before send), logs (mask before write)
- [ ] Unit tests for each pattern + Vietnamese-specific (e.g., `Nguyễn Văn A, CCCD: 001234567890`)

How-to
1. Regex-first approach (~150 LOC). VN-specific patterns documented in code comments.
2. For LLM fallback, use cheap model (Haiku 4.5) — only on demand, not every request.

### C7.3 — Data export endpoint (right to portability)
**Owner:** Tech (Backend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** C1, C2 **Standards applied:** GDPR-A20, NĐ13 Art.9.7

Acceptance criteria
- [ ] `POST /api/orgs/{org_id}/export` — generates ZIP with: all org tables (CSV), uploaded docs (original), audit log (CSV), KPI defs (YAML)
- [ ] Async — initiated, returns job ID + email when ready (or signed URL)
- [ ] Rate limit: 1 export/org/day
- [ ] Admin role required
- [ ] Logged in audit_log

### C7.4 — Data deletion endpoint (right to erasure)
**Owner:** Tech (Backend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** C1 **Standards applied:** GDPR-A17, NĐ13 Art.16

Acceptance criteria
- [ ] `DELETE /api/orgs/{org_id}` — initiates deletion (soft for 30 days, then hard)
- [ ] Hard delete: drops `org_{id}` Postgres schema, deletes documents from object storage, anonymizes audit_log (`tenant_id` set to `'deleted_<hash>'`, keep for compliance log retention)
- [ ] Admin role required + email confirmation (re-auth)
- [ ] Logged in compliance log (separate from audit_log)
- [ ] User can also self-delete their own user account (separate from org)

### C7.5 — Cookie consent banner
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** C6.2 **Standards applied:** NĐ13, ePrivacy (EU visitors)

Acceptance criteria
- [ ] Banner displays on first visit, sticky bottom
- [ ] 3 options: Accept all / Necessary only / Customize
- [ ] Necessary: Supabase session cookie (allowed without consent — strictly necessary)
- [ ] Analytics (PostHog): blocked until consent
- [ ] Preferences persisted in `localStorage` + can be revoked from footer "Cookie settings"
- [ ] Library: react-cookie-consent or Klaro (Klaro is GDPR-strict)

### C7.6 — Audit log retention policy
**Owner:** Tech (Backend) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** C1.4 **Standards applied:** SOC2 CC7.2, NĐ13 Art.16.4

Acceptance criteria
- [ ] Default retention: 90 days (Fast Track); 5 years for Financial Services (Deep Track override later)
- [ ] Cron job archives logs >90d to cold storage (GCS Coldline) then deletes from hot DB
- [ ] Per-org config field `org.audit_retention_days` (admin can extend but not shorten below 90 for compliance)

### C7.7 — Security headers + TLS configuration
**Owner:** Tech (DevOps) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** C6.1 **Standards applied:** OWASP-T10 #5 (Security Misconfiguration)

Acceptance criteria
- [ ] HTTPS only (Vercel auto), HSTS preload (max-age=31536000, includeSubDomains, preload)
- [ ] CSP header: default-src 'self', script-src 'self' + Supabase + Stripe, no inline scripts
- [ ] X-Frame-Options: DENY (clickjacking prevention)
- [ ] X-Content-Type-Options: nosniff
- [ ] Referrer-Policy: strict-origin-when-cross-origin
- [ ] Permissions-Policy: camera=(), microphone=(), geolocation=()
- [ ] TLS 1.3 minimum; weak ciphers disabled
- [ ] Mozilla Observatory score ≥A

How-to
1. Add `next.config.js` headers block.
2. Test: `curl -I https://orcaai.io` shows all headers; Mozilla Observatory scan ≥A.

---

# PART B — Fast Track (F1–F8)

Đây là phần *chỉ Fast Track cần*. Build sau Common ≥80% done. Effort: 14.5 tuần engineering + 6–8 tuần business = ~3–4 tháng calendar.

## F1 — Self-service Signup Wizard

**Strategy ref:** `01-two-track-roadmap.md` §F1 + `02-fast-track-website-plan.md` §Step 1–8. Effort: 3 tuần.

### F1.1 — Signup form (step 1)
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** C2.3 **Standards applied:** WCAG, NĐ13 (consent)

Acceptance criteria
- [ ] Email + password OR OAuth Google/Microsoft
- [ ] Explicit consent checkbox: "Tôi đồng ý với [Điều khoản] và [Chính sách bảo mật]" (NĐ13 requires unambiguous consent)
- [ ] Marketing opt-in (separate checkbox, defaulted OFF) — required per NĐ13 + Luật QC
- [ ] Mobile-responsive
- [ ] Honeypot field for bot prevention (no CAPTCHA on signup; rate limit instead)

### F1.2 — Email verification + magic link landing
**Owner:** Tech (Frontend + Backend) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** F1.1 **Standards applied:** —

Acceptance criteria
- [ ] After signup, redirect to `/verify-email` page with "Check your inbox" message + "Resend link" button (rate limited 1/min)
- [ ] Magic link `/auth/callback?token=xxx` exchanges to session, redirects to `/dashboard/onboarding`
- [ ] Token expiry: 24h; expired → clear error + resend option

### F1.3 — Org setup form (step 2)
**Owner:** Tech (Frontend + Backend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** F1.2, C1.1 **Standards applied:** WCAG

Acceptance criteria
- [ ] Form fields: company name, company size dropdown (1-50 / 50-200 / 200-1k / 1k+), industry vertical (4 groups), country (default VN), phone optional
- [ ] On submit: backend calls `provision_tenant(org_id)` (C1.1), creates `orgs` row, sets `org_members.role = admin` for current user
- [ ] org_id derived from company name slug + random suffix (e.g., `acme-corp-x7q2`); UI shows generated slug + lets user edit if collides

### F1.4 — Plan selection (step 3)
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** C3.1, F1.3 **Standards applied:** —

Acceptance criteria
- [ ] Same as `/pricing` cards but with "Continue with trial" CTA (no Stripe Checkout yet — trial activates on backend)
- [ ] On select: POST `/api/orgs/{org_id}/plan` → sets `org.plan = trial_<tier>`, `trial_ends_at = now + 14d`
- [ ] Confirmation: "Bạn có 14 ngày dùng thử Growth plan. Thêm thẻ thanh toán bất kỳ lúc nào để tiếp tục sau ngày X."

### F1.5 — Email lifecycle (welcome, day 3/7/11/14)
**Owner:** Business (Marketing) + Tech (Backend) **Status:** ⚪ Not started **Effort:** 3 days
**Depends on:** F1.4, C3.7 **Standards applied:** CAN-SPAM, Luật QC, NĐ13

Acceptance criteria
- [ ] 5 email templates designed (text+HTML) in Resend:
  - **Welcome** (immediate after verify): brand intro + "Get started" CTA
  - **Day 3**: "Đã thử query đầu chưa?" + 3 starter questions + link to docs
  - **Day 7**: usage stats + ROI estimate (e.g., "Bạn đã chạy 12 queries — tiết kiệm ~6 giờ phân tích thủ công") + upgrade nudge
  - **Day 11**: "Trial kết thúc sau 3 ngày" + CTA Add Payment Method
  - **Day 14**: "Trial đã kết thúc" + read-only mode notice + upgrade CTA + cancel reason survey
- [ ] All emails include: unsubscribe link (CAN-SPAM + Luật QC Art.7), physical sender address, sender identification
- [ ] Triggered by Inngest cron job querying `orgs.created_at + N days`
- [ ] Unsubscribe writes `users.marketing_opt_in = false`; transactional emails still sent

How-to
1. Business writes copy in `templates/emails/` (markdown source).
2. Tech: Resend templates created from markdown → HTML. `backend/notifications.py` (~80 LOC) wraps Resend SDK.
3. Cron: Inngest function `daily_email_lifecycle` queries pending sends.
4. A/B test: 2 variants per email at launch (different subject lines), measure open rate.

---

## F2 — Industry Template Selection

**Strategy ref:** `01-two-track-roadmap.md` §F2 + `02-fast-track-website-plan.md` §Step 4 + `03-industry-templates-catalog.md`. Effort: 1.5 tuần (most done via Templates section).

### F2.1 — Template selection UI (step 4)
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 1.5 days
**Depends on:** F1.3, T1/T2/T3 ready **Standards applied:** WCAG

Acceptance criteria
- [ ] 4 cards rendered (Heavy / Commerce / Real Estate / Financial)
- [ ] Each card: icon, headline, 3 KPI examples, "12 KPIs · 8 docs · 10 Q" meta
- [ ] Preview modal: schema diagram (image or react-flow), full KPI list, full starter questions
- [ ] "Use this template" → POST `/api/orgs/{org_id}/template` → backend ingests
- [ ] Financial card has badge "⚠ Regulated — Contact sales for production" + click → routes to contact-sales form
- [ ] "Bỏ qua step này" button → blank tenant (advanced user)

### F2.2 — Template ingestion backend
**Owner:** Tech (Backend) **Status:** ⚪ Not started **Effort:** 2 days
**Depends on:** C4.4, T1/T2/T3 **Standards applied:** —

Acceptance criteria
- [ ] `POST /api/orgs/{org_id}/template { template: "heavy_industry" }` runs:
  1. Insert `templates/<industry>/schema.sql` into `org_{id}` schema (if not exists)
  2. Insert sample corpus from `templates/<industry>/sample_corpus/*.md` into RAG store (tagged `template=true`)
  3. Insert starter questions into `org_{id}.suggested_questions`
  4. Set `orgs.industry = <slug>` + bump `orgs.semantic_version`
- [ ] Idempotent: re-running with same template is no-op
- [ ] Switching template: requires explicit "wipe data" or "keep data" choice (UI in F2.4)

### F2.3 — Preview modal (template content viewer)
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** F2.1 **Standards applied:** WCAG

Acceptance criteria
- [ ] Modal shows: schema diagram (SVG or react-flow), full KPI list (collapsible), 10 starter questions, list of sample docs with download
- [ ] Lazy-load: data fetched only when modal opens

### F2.4 — Switch template flow
**Owner:** Tech (Frontend + Backend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** F2.2 **Standards applied:** —

Acceptance criteria
- [ ] Settings page: "Change template" → warning modal explaining schema may be incompatible
- [ ] 2 radio buttons: "Keep my data (advanced)" / "Start fresh (recommended)"
- [ ] "Start fresh": drops + recreates `org_{id}` schema; preserves user profile/billing/feedback history
- [ ] "Keep data": only swaps metrics + corpus; warns on conflicting schema

---

## F3 — Excel/CSV Upload Wizard

**Strategy ref:** `01-two-track-roadmap.md` §F3 + `02-fast-track-website-plan.md` §Step 5. Effort: 2 tuần. Dev đã làm 80%.

### F3.1 — Upload UI (drag-drop)
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** F1.4 **Standards applied:** ISO29500, RFC4180, WCAG

Acceptance criteria
- [ ] `/dashboard/data/upload` route with `react-dropzone`
- [ ] Accepts `.xlsx` + `.csv` only; rejects others with clear error
- [ ] Multi-file upload; per-file progress bar
- [ ] Per-plan limits: Starter 50MB/file & 1 source, Growth 500MB/file & 5 sources, Business unlimited
- [ ] Client-side preview (first 5 rows) via `xlsx` library before backend round-trip

### F3.2 — Schema preview + mapping
**Owner:** Tech (Frontend + Backend) **Status:** ⚪ Not started **Effort:** 2 days
**Depends on:** F3.1, data_uploader.py (dev's WIP) **Standards applied:** —

Acceptance criteria
- [ ] After upload, show table per sheet with: column name, inferred type (string/integer/decimal/date), 5 sample values
- [ ] User can: rename column, change type, mark PK/FK with dropdown referencing other table.column
- [ ] Save mapping in `tenant_overrides/<org_id>/column_mappings.yml`

### F3.3 — Validation + inline error report
**Owner:** Tech (Backend) **Status:** 🟡 Partial (data_uploader.py exists; validators TBD) **Effort:** 2 days
**Depends on:** F3.2 **Standards applied:** ISO8601, RFC4180

Acceptance criteria
- [ ] Validators per column: type match, FK integrity, value range (template-defined), null rate
- [ ] Errors grouped by sheet + column with row numbers
- [ ] Each error has "Fix" suggestion when possible (e.g., "12 rows have non-ISO date — try YYYY-MM-DD")
- [ ] Critical errors block import; warnings let user proceed with confirmation
- [ ] Validation runs server-side (cannot bypass via client tampering)

How-to
1. Extend [data_uploader.py](../ptsc-chat-data/backend/data_uploader.py) — devs đã có skeleton.
2. Validators live in `templates/<industry>/data_contract.py` (Pydantic) — reuse pattern from existing `fna_data_contract.py`.
3. Frontend: error report component with virtualized list for large files.

### F3.4 — Excel template download + sample data toggle
**Owner:** Tech (Backend + Frontend) **Status:** 🟡 Partial (script exists, UI TBD) **Effort:** 1 day
**Depends on:** T1.5 (Heavy excel template) **Standards applied:** ISO29500

Acceptance criteria
- [ ] `/dashboard/data/upload` shows "Download empty template" link → `templates/<industry>/excel_template.xlsx`
- [ ] "Use sample data" button → skips upload, instead populates tenant DB from `templates/<industry>/sample_data.sql` (mirror of demo seed)
- [ ] Plan limit check happens before upload starts (not after)

How-to
1. [generate_excel_template.py](../ptsc-chat-data/scripts/generate_excel_template.py) đã có. Verify it produces valid xlsx with headers matching schema.sql columns.
2. Endpoint `GET /api/templates/{industry}/excel` streams the file with proper content-disposition.

---

## F4 — In-app Customization (Definitions + Descriptions)

**Strategy ref:** `01-two-track-roadmap.md` §F4 + `02-fast-track-website-plan.md` §Step 6 + Wireframe. Effort: 3 tuần.

### F4.1 — KPI editor UI
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 3 days
**Depends on:** C4.1, F2.2 **Standards applied:** WCAG

Acceptance criteria
- [ ] `/dashboard/definitions/kpi` 3-column layout per wireframe in `02-fast-track-website-plan.md`
- [ ] KPI list (left): template defaults + user-added, badge for overridden
- [ ] Editor (center): name, label, NL description (textarea), formula (optional SQL with monospace + syntax highlight), grain dropdown, owner free text, tags multi-select, aliases multi-input
- [ ] Preview (right): "When user asks X, ORCA will run SQL Y" — live SQL generated from definition
- [ ] "Reset to default" + "Save" + "Cancel" buttons; unsaved changes warning on navigation
- [ ] Inline syntax check on SQL formula (no DDL/DML, only SELECT-able expressions)

### F4.2 — Column description editor
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 1.5 days
**Depends on:** F4.1 **Standards applied:** WCAG

Acceptance criteria
- [ ] `/dashboard/definitions/columns` lists every column in tenant's tables (from schema introspection)
- [ ] Each row: column name (readonly), inferred type, sample values, business description (editable)
- [ ] Description stored in `tenant_overrides/<org_id>/column_descriptions.yml`
- [ ] Used as context in SQL generation prompt → improves accuracy

### F4.3 — Auto-suggest (LLM)
**Owner:** Tech (Backend + AI) **Status:** ⚪ Not started **Effort:** 1.5 days
**Depends on:** F4.2 **Standards applied:** —

Acceptance criteria
- [ ] `POST /api/definitions/auto-suggest { table, column }` → LLM (Haiku 4.5) generates description from column name + 5 sample rows
- [ ] Description shown in editor; user can accept, edit, or reject
- [ ] Rate limit: 50/org/day (cost control)

### F4.4 — Diff view (template vs override)
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** F4.1 **Standards applied:** WCAG

Acceptance criteria
- [ ] Header banner: "Bạn đã tùy chỉnh 3 KPIs khác với template default. [View diff]"
- [ ] Click → modal shows side-by-side: template (left, gray) vs override (right, highlighted)
- [ ] "Revert all to template" button (confirms before action)

---

## F5 — Stripe Self-Checkout + Plan Management

(Most of this is covered by Common C3.2–C3.4; F5 is mainly the frontend wiring.)

### F5.1 — Trial UI in dashboard
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** C3.7 **Standards applied:** —

Acceptance criteria
- [ ] Header banner: "Bạn đang dùng thử Growth — còn N ngày" with progress bar
- [ ] Day 11+: changes color to warning amber; Day 14: red
- [ ] CTA "Add payment method" → Stripe Checkout (subscription update mode)

### F5.2 — Read-only mode (trial expired)
**Owner:** Tech (Frontend + Backend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** C3.3, C3.7 **Standards applied:** —

Acceptance criteria
- [ ] When `org.plan == 'trial_ended'`: all data viewable but chat returns "Subscription required" + Add Payment Method CTA
- [ ] No data deleted during read-only (24+ day grace, per state machine in C3.7)
- [ ] Settings page shows account status

---

## F6 — Usage Dashboard + Upgrade Prompts

### F6.1 — Usage dashboard UI
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** C3.5 **Standards applied:** WCAG

Acceptance criteria
- [ ] `/dashboard/usage` shows: queries this period (X / Y limit), RAG docs (X / Y), seats used (X / Y), LLM cost saved estimate, top queries, top users
- [ ] Charts (Recharts) for trends — last 30 days
- [ ] Export usage report as CSV (admin only)

### F6.2 — In-app upgrade prompts
**Owner:** Business (Marketing copy) + Tech (Frontend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** F6.1 **Standards applied:** —

Acceptance criteria
- [ ] Banner appears when ≥80% of any limit reached
- [ ] Copy varies by limit: queries vs docs vs seats — A/B test 2 variants each (PostHog feature flag)
- [ ] Banner dismissible (per session); not annoying
- [ ] CTA links to `/dashboard/billing/upgrade`

### F6.3 — Cost saved estimate calculation
**Owner:** Tech (Backend) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** C3.5 **Standards applied:** —

Acceptance criteria
- [ ] Formula: `cost_saved = (cache_hit_rate × queries × $0.03) + (queries × 0.5h × $25/h)` (placeholder; refine with PM)
- [ ] Displayed as soft signal, not contractual — e.g., "Ước tính tiết kiệm: ~4 giờ phân tích thủ công tuần này"

---

## F7 — Multi-language UI (VN + EN)

### F7.1 — i18n library setup
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** C6.2 **Standards applied:** BCP47

Acceptance criteria
- [ ] `next-intl` installed (chosen per `02-fast-track-website-plan.md` decisions)
- [ ] Routing: `/` (vi default) and `/en/...`
- [ ] Locale persists in cookie + URL
- [ ] Fallback: missing key falls back to vi, then key string (so it's never broken)

### F7.2 — Audit VN translation completeness
**Owner:** Business (Content review) + Tech (Frontend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** F7.1 **Standards applied:** —

Acceptance criteria
- [ ] All visible strings extracted to `messages/vi.json`
- [ ] Zero hardcoded user-facing strings in tsx components (lint rule via `eslint-plugin-i18next`)
- [ ] Review session with native VN speaker (1h)

### F7.3 — EN translation
**Owner:** Business (Native EN reviewer) + Tech (Frontend) **Status:** ⚪ Not started **Effort:** 1.5 days
**Depends on:** F7.2 **Standards applied:** —

Acceptance criteria
- [ ] `messages/en.json` complete (every key from vi.json translated)
- [ ] Native speaker review (1h)
- [ ] Marketing copy in EN reviewed separately by content writer (cultural adaptation, not literal)

### F7.4 — Locale switcher
**Owner:** Tech (Frontend) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** F7.1 **Standards applied:** WCAG

Acceptance criteria
- [ ] Switcher in header (globe icon + "VI / EN")
- [ ] Switching preserves current route + query params

---

## F8 — Self-service Support (FAQ bot, docs)

### F8.1 — Docs site + content (30 FAQ + 5 videos)
**Owner:** Business (Content + PM) + Tech (Frontend) **Status:** ⚪ Not started **Effort:** 5 days (parallel work)
**Depends on:** C6.7 **Standards applied:** WCAG

Acceptance criteria
- [ ] 30 FAQs categorized: Pricing/Billing/Refund (5), Data Upload (5), KPI Customization (5), Security/Privacy (5), Troubleshooting (10)
- [ ] 5 walkthrough videos (1 min each, VN voiceover, EN subtitles): signup, upload, KPI edit, first query, invite team
- [ ] Each video has transcript page (SEO + accessibility)
- [ ] Search powered by Algolia DocSearch

How-to
- Hire VN voice-over artist via UpWork or Voices.com (~$200/video including editing).
- Use Tella or Loom for screen recordings.

### F8.2 — In-app FAQ bot (RAG over docs)
**Owner:** Tech (Backend + Frontend) **Status:** ⚪ Not started **Effort:** 2 days
**Depends on:** F8.1, existing RAG **Standards applied:** —

Acceptance criteria
- [ ] Chat widget in dashboard footer ("Cần trợ giúp?")
- [ ] Reuses RAG engine — indexes `/docs` content into a special tenant `_orca_docs`
- [ ] Out-of-scope questions ("how do I deploy on-prem?") suggest contacting sales (link form)

### F8.3 — Support email + ticket integration
**Owner:** Business (CS lead) + Tech (Backend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** — **Standards applied:** —

Acceptance criteria
- [ ] `support@orcaai.io` set up; routes to Help Scout (or Front)
- [ ] In-app "Email support" button opens prefilled email with org_id + last error context
- [ ] SLA: first response <8 business hours (publicly stated)

---

# PART C — Industry Templates #1–#3

Templates dùng cho F2 selection + C6.5 SEO. Template #4 Financial deferred to Deep Track (only sandbox demo on Fast).

## Template #1 — Heavy Industry & EPC

**Strategy ref:** `03-industry-templates-catalog.md` §Template #1. **Status:** Dev đã làm 90%. Effort còn lại: 2 ngày polish + eval.

### T1.1 — Schema + data contract
**Owner:** Tech (Data Eng) **Status:** ✅ Done (dev đã có schema.sql + data_contract.py) **Effort:** 0
**Standards applied:** IFRS15, PMBOK-EVM

Acceptance criteria
- [x] [templates/heavy_industry/schema.sql](../ptsc-chat-data/templates/heavy_industry/schema.sql) — runs clean on Postgres + SQLite
- [x] [templates/heavy_industry/data_contract.py](../ptsc-chat-data/templates/heavy_industry/data_contract.py) — Pydantic validators per column

### T1.2 — metrics.yml (12 KPIs)
**Owner:** Tech + SME review **Status:** ✅ Done (dev đã có) **Effort:** 0
**Standards applied:** IFRS15 (revenue recognition), PMBOK-EVM, ISO22400 (OEE — customization)

Verify
- [ ] Open `templates/heavy_industry/metrics.yml` → ensure ≥12 metrics with `description ≥30 chars`
- [ ] Aliases include Vietnamese terms (`doanh thu`, `chi phí`, etc.)
- [ ] 1 SME review session with PTSC F&A team or external EPC consultant (1.5h)

### T1.3 — Sample RAG corpus (8 docs)
**Owner:** Business (LLM-assisted gen + SME fact-check) **Status:** ✅ Done (16 docs in `sample_corpus/`) **Effort:** 0
**Standards applied:** —

Acceptance criteria
- [x] ≥6 docs with `# Title`, metadata block, body
- [ ] Manifest README updated to reflect 16 docs (currently exists, verify content)

### T1.4 — Starter questions (10)
**Owner:** Business (Content) **Status:** ✅ Done **Effort:** 0
**Standards applied:** —

Verify
- [ ] [templates/heavy_industry/starter_questions.json](../ptsc-chat-data/templates/heavy_industry/starter_questions.json) has ≥10 questions
- [ ] Each has `expected_intent` label (analytics_query / document_lookup / hybrid)

### T1.5 — Excel template file
**Owner:** Tech (Data Eng) **Status:** ✅ Done **Effort:** 0
**Standards applied:** ISO29500

Verify
- [ ] [templates/heavy_industry/excel_template.xlsx](../ptsc-chat-data/templates/heavy_industry/excel_template.xlsx) opens correctly
- [ ] Headers match `schema.sql` columns
- [ ] Re-runnable via `python scripts/generate_excel_template.py`

### T1.6 — Eval suite (≥80% accuracy)
**Owner:** Tech (QA) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** T1.1–T1.5 **Standards applied:** —

Acceptance criteria
- [ ] `tests/eval/heavy_industry_eval.py` runs all 10 starter questions through full pipeline
- [ ] Pass criteria: ≥80% return correct intent + correct table/metric reference
- [ ] Output to `docs/demo-results/heavy_industry_eval_<date>.json` (similar to existing 9q demo)

### T1.7 — Landing copy + industry page assets
**Owner:** Business (Marketing) **Status:** 🟡 Partial (`landing/{hero,faq}.md` exist, case study TBD) **Effort:** 1 day
**Depends on:** C6.5 **Standards applied:** —

Acceptance criteria
- [ ] [templates/heavy_industry/landing/hero.md](../ptsc-chat-data/templates/heavy_industry/landing/hero.md) — ready
- [ ] [templates/heavy_industry/landing/faq.md](../ptsc-chat-data/templates/heavy_industry/landing/faq.md) — ready
- [ ] `landing/case_study.md` — PTSC pilot result placeholder (anonymize until customer permission)
- [ ] Hero illustration: 1 designer day

---

## Template #2 — Commerce & Logistics

**Status:** 🟡 Partial — schema in catalog doc, need to generate files. Effort: ~3 ngày (per `03-industry-templates-catalog.md` runbook).

### T2.1 — schema.sql
**Owner:** Tech (Data Eng) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** — **Standards applied:** GS1 (SKU)

Acceptance criteria
- [ ] `templates/commerce_logistics/schema.sql` with tables: `dim_product`, `dim_warehouse`, `dim_customer`, `dim_route`, `dim_driver`, `fact_inventory`, `fact_sales`, `fact_shipment`, `fact_delivery`
- [ ] FKs declared; runs clean on both Postgres + SQLite
- [ ] SKU column constrained `VARCHAR(14)` (GS1 GTIN-14 max)

How-to
1. Mirror structure from `templates/heavy_industry/schema.sql`.
2. Reference `03-industry-templates-catalog.md` §Template #2 Schema.

### T2.2 — data_contract.py
**Owner:** Tech (Data Eng) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** T2.1 **Standards applied:** RFC4180, ISO8601

Acceptance criteria
- [ ] Pydantic models per table with column-level validators (type, range, FK)
- [ ] `COMMERCE_LOGISTICS_IMPORT_CONTRACT` exported as `dict` keyed by table name

### T2.3 — metrics.yml (13 KPIs)
**Owner:** Tech + SME (1 retail/logistics consultant) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** T2.1 **Standards applied:** NRF retail KPIs

Acceptance criteria
- [ ] 13 KPIs from catalog §Template #2 written in YAML format
- [ ] Each has: name, label (VN), description (VN, ≥30 chars), formula.expression, grain, owner, tags, aliases
- [ ] Standard definitions for NRF KPIs cited where applicable (aov, inventory_turnover, dio, etc.)

### T2.4 — Sample RAG corpus (6 docs)
**Owner:** Business (LLM-gen + SME) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** — **Standards applied:** NĐ10

Acceptance criteria
- [ ] 6 markdown docs in `sample_corpus/` per catalog list:
  1. `chinh_sach_doi_tra.md`
  2. `hop_dong_3pl.md`
  3. `sla_tai_xe.md`
  4. `nghi_dinh_10_2020_van_tai.md` (real VN regulation excerpt — may copy fair-use snippet + cite gov source)
  5. `dieu_khoan_khach_hang.md`
  6. `quy_che_kho_van.md`
- [ ] README.md manifest
- [ ] All docs have `# Title` + metadata block (doc_type, department, project tags)

How-to
1. Use Claude/GPT to draft each doc (1 hour LLM time per doc).
2. SME fact-check: 1 person × 2 hours total.
3. Legal: extract from NĐ10/2020 is public — cite source URL in metadata.

### T2.5 — starter_questions.json (10 Qs)
**Owner:** Business (Content) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** T2.3, T2.4 **Standards applied:** —

Acceptance criteria
- [ ] 10 questions per catalog §Template #2
- [ ] Each has `expected_intent`, `expected_metric` or `expected_doc_type`

### T2.6 — Excel template file
**Owner:** Tech (Data Eng) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** T2.2 **Standards applied:** ISO29500

Acceptance criteria
- [ ] Extend `scripts/generate_excel_template.py` to accept `--template commerce_logistics`
- [ ] Empty xlsx generated with sheets: products, sales, inventory, shipments
- [ ] Sample row in each sheet (so user sees expected format)

### T2.7 — Eval suite
**Owner:** Tech (QA) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** T2.1–T2.6 **Standards applied:** —

Acceptance criteria
- [ ] `tests/eval/commerce_logistics_eval.py` ≥80% accuracy on 10 questions
- [ ] Sample data needed: provide via `templates/commerce_logistics/sample_data.sql`

### T2.8 — Landing copy
**Owner:** Business (Marketing) **Status:** ⚪ Not started **Effort:** 0.5 day
**Depends on:** — **Standards applied:** —

Acceptance criteria
- [ ] `templates/commerce_logistics/landing/hero.md` + `faq.md`
- [ ] Hero illustration: designer

---

## Template #3 — Real Estate & Services

**Status:** 🟡 Partial. Effort: ~3 ngày. Tasks mirror T2 structure.

### T3.1 — schema.sql
**Owner:** Tech (Data Eng) **Status:** ⚪ Not started **Effort:** 0.5 day
**Standards applied:** IFRS15 (sales contracts)

Acceptance criteria
- [ ] `templates/real_estate_services/schema.sql` with tables per catalog §Template #3
- [ ] Handles 4 sub-segments (residential dev, hospitality, F&B, services) — initially common subset, allow override per tenant

### T3.2 — data_contract.py
**Owner:** Tech (Data Eng) **Status:** ⚪ Not started **Effort:** 0.5 day

Acceptance criteria (same pattern as T2.2)

### T3.3 — metrics.yml (12 KPIs)
**Owner:** Tech + SME **Status:** ⚪ Not started **Effort:** 0.5 day
**Standards applied:** STR (ADR, RevPAR, OCC), IFRS15

Acceptance criteria
- [ ] 12 KPIs per catalog §Template #3
- [ ] Hospitality KPIs use STR-standard formulas (cite definition in metric description)
- [ ] F&B same-store-sales-growth follows industry convention (CAGR over comparable stores ≥12 months old)

### T3.4 — Sample RAG corpus (6 docs)
**Owner:** Business (LLM-gen + SME) **Status:** ⚪ Not started **Effort:** 1 day

Acceptance criteria (same pattern as T2.4) — 6 docs per catalog list.

### T3.5 — starter_questions.json (10 Qs)
**Owner:** Business (Content) **Status:** ⚪ Not started **Effort:** 0.5 day

### T3.6 — Excel template
**Owner:** Tech **Status:** ⚪ Not started **Effort:** 0.5 day

Acceptance criteria
- [ ] Multi-segment selector — user picks sub-segment, gets relevant sheets only (residential / hospitality / F&B / services)
- [ ] Alternative: 4 separate xlsx files in `templates/real_estate_services/`

### T3.7 — Eval suite
**Owner:** Tech (QA) **Status:** ⚪ Not started **Effort:** 0.5 day

### T3.8 — Landing copy
**Owner:** Business (Marketing) **Status:** ⚪ Not started **Effort:** 0.5 day

---

# PART D — Cross-Cutting (X-tasks)

## X1 — CI/CD pipeline updates
**Owner:** Tech (DevOps) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** —

Acceptance criteria
- [ ] GitHub Actions: lint + typecheck + pytest + npm test on every PR
- [ ] Auto-deploy `main` → Vercel prod (frontend) + GCP Cloud Run (backend)
- [ ] Branch protection: require passing CI + 1 review
- [ ] Required eval: `verify_demo_9q_local.py` passes 9/9 (CLAUDE.md gold standard)

## X2 — Observability tenant-scoped
**Owner:** Tech (Backend) **Status:** ⚪ Not started **Effort:** 1 day
**Depends on:** C1.3

Acceptance criteria
- [ ] All logs include `org_id` in JSON structured log
- [ ] Metrics labels include `org_id` (Prometheus/Datadog later)
- [ ] Error tracking (Sentry) tags `org_id` so customer issues can be filtered

## X3 — Beta program with 3 friendly customers
**Owner:** Business (CS + PM) **Status:** ⚪ Not started **Effort:** Ongoing
**Depends on:** F1–F6 functional

Acceptance criteria
- [ ] 3 customers signed (1 per industry: Heavy / Commerce / Real Estate)
- [ ] Weekly check-in calls (30 min) for 4 weeks
- [ ] Feedback log in `docs/beta-feedback/<customer>.md`
- [ ] At least 5 bugs filed + fixed; 3 UX improvements implemented

## X4 — Launch checklist
**Owner:** Business (PM) + Tech (Tech Lead) **Status:** ⚪ Not started **Effort:** Ongoing review
**Depends on:** All Common + Fast tasks

- [ ] All Common Foundation ≥90% done
- [ ] Fast Track F1–F6 functional (F7 i18n EN can lag; F8 docs ≥80%)
- [ ] Templates #1 done, #2 + #3 ≥80%
- [ ] All NĐ13/GDPR endpoints (export, delete) verified
- [ ] Mozilla Observatory ≥A (security headers)
- [ ] Lighthouse landing ≥90 mobile + desktop
- [ ] 3 beta customers ≥1 month positive feedback
- [ ] Pricing page A/B test instrumented (PostHog)
- [ ] Launch blog post + LinkedIn announcement drafted
- [ ] Stripe live mode enabled + first $0.01 test transaction works
- [ ] Status page (statuspage.io) — set up for Deep Track but Fast Track can use it from Day 1
- [ ] Postmortem template + on-call rotation defined

---

# Sequencing & Critical Path (6-month plan)

```
Month 1  ████████████ Common Foundation Sprint 1
         ├── C1 multi-tenancy finalize (dev's WIP → done)
         ├── C2 Auth (Supabase wiring + JWT middleware)
         ├── C4 semantic layer finalize (tenant overrides + multi-template)
         └── C6 domain + Next.js scaffold + landing

Month 2  ████████████ Common Foundation Sprint 2
         ├── C3 Stripe (products + checkout + webhook)
         ├── C5 hybrid SQL+RAG fusion
         ├── C6 pricing + industry pages + docs site
         └── C7 compliance (privacy policy + PII + export/delete)

Month 3  ████████████ Fast Track Sprint 1
         ├── F1 signup wizard (steps 1–4)
         ├── F2 template selection UI
         ├── F3 upload wizard (extends data_uploader.py)
         ├── T2 Commerce template generated
         └── T3 Real Estate template generated

Month 4  ████████████ Fast Track Sprint 2
         ├── F4 definition editor
         ├── F5 Stripe self-checkout + trial UI
         ├── F6 usage dashboard + upgrade prompts
         ├── F7 i18n VN/EN complete
         └── F8 docs site + 30 FAQs + 5 videos

Month 5  ░░░░░░░░░░░░ Beta + Polish
         ├── X3 beta with 3 customers
         ├── Bug fixes from beta feedback
         ├── Performance: Lighthouse ≥90, P95 <8s
         └── Eval: all 3 templates ≥80% accuracy

Month 6  ░░░░░░░░░░░░ Launch
         ├── X4 launch checklist
         ├── Marketing campaign (LinkedIn, blog, paid)
         ├── First 30 paying tenants target
         └── Retrospective + Phase 2 (Deep Track) kickoff
```

**Critical-path dependencies (must not skip):**
1. **C1 → F2, F3, F4** — multi-tenant blocks every tenant-aware UI
2. **C2 → F1, F5** — auth required before signup and Stripe
3. **C3 → F5** — Stripe foundation before plan management UI
4. **C4 → F4** — YAML semantic layer before definition editor
5. **C5 → C5.5 demo eval** — fusion is the moat; must hit ≥80% accuracy before pricing claims
6. **T2 + T3 → F2.1** — template selection UI cannot ship missing 2 of 4 cards
7. **C7.1 (privacy/ToS) → C7.5 (cookie consent) → launch** — legal blocker

---

# Open Decisions (need owner + deadline)

These are unresolved from the 3 source docs. Tracking here for daily triage.

| # | Decision | Default applied | Owner | Deadline | Status |
|---|---|---|---|---|---|
| 1 | Domain name | `orcaai.io` | PM | Week 1 | ⚪ Open |
| 2 | Auth vendor for Fast Track | **Supabase Auth** | Tech Lead | Week 1 | ⚪ Applied as default |
| 3 | Tenant boundary | **1 org = 1 tenant** | PM + CFO | Week 1 | ⚪ Applied (matches dev's schema) |
| 4 | Free tier vs trial-only | **14-day trial only, no free tier** | PM | Week 1 | ⚪ Applied |
| 5 | VND pricing rate | **0.85× USD** | CFO | Week 2 | ⚪ Applied |
| 6 | Annual discount % | **20%** | CFO | Week 2 | ⚪ Applied |
| 7 | First 3 case studies | TBD | Marketing | Month 3 | ⚪ Open |
| 8 | E-invoice bridge vendor (NĐ123) | MISA meInvoice candidate | Finance | Week 4 | ⚪ Open |
| 9 | Email service vendor | **Resend** | Tech | Week 1 | ⚪ Applied |
| 10 | i18n library | **next-intl** | Frontend | Week 1 | ⚪ Applied |
| 11 | File storage | **GCS** (Vercel + GCP synergy) | DevOps | Week 2 | ⚪ Applied |
| 12 | Background jobs | **Inngest** (free tier MVP) | Backend | Week 2 | ⚪ Applied |
| 13 | Cookie consent library | **Klaro** (GDPR-strict) | Frontend | Week 3 | ⚪ Applied |
| 14 | Sub-template (Heavy → O&G specific)? | **No, 1 level for Year 1** | PM | Week 4 | ⚪ Applied |
| 15 | Marketplace template (community) | **Deferred to Year 2** | PM | — | ⚪ Applied |
| 16 | Legal counsel (privacy/ToS) | TBD (recommended LNT, Vilaf, YKVN) | PM | Week 2 | ⚪ Open |

**Defaults applied** = matches recommendation in source docs; can be changed by owner but execution proceeds on default.

---

# Commit Hygiene (for dev's current uncommitted work)

Dev has the following uncommitted files on `v6-public-demo`. Suggested commit plan (1 logical change per commit, with task ID in subject):

```
1. feat(c1): add multi-tenant Postgres provisioner + migration

   - ptsc-chat-data/backend/tenant_provisioner.py (new)
   - ptsc-chat-data/infra/postgres/init/005_multi_tenant_columns.sql (new)
   - ptsc-chat-data/backend/postgres_pool.py (acquire accepts org_id)
   Task: C1.1, C1.2, C1.3 (partial)

2. feat(c1): SQLite tenant_id migration runner

   - ptsc-chat-data/backend/sqlite_migrations.py (new)
   Task: C1.2 (SQLite branch)

3. feat(c4): YAML semantic layer loader + heavy_industry metrics

   - ptsc-chat-data/backend/metric_registry.py (load_template_metrics)
   - ptsc-chat-data/backend/semantic.py (merge YAML+hardcoded)
   - ptsc-chat-data/backend/cache.py (bump CACHE_KEY_VERSION)
   - ptsc-chat-data/templates/heavy_industry/metrics.yml (new)
   Task: C4.2, C4.4, T1.2

4. feat(f3): generic Excel uploader (template-parameterized)

   - ptsc-chat-data/backend/data_uploader.py (new)
   - ptsc-chat-data/scripts/generate_excel_template.py (new)
   - ptsc-chat-data/templates/heavy_industry/{schema.sql, data_contract.py,
     excel_template.xlsx, starter_questions.json, landing/*, sample_corpus/*}
   Task: F3.1 (partial), T1.*

5. chore: refresh demo verification artifacts

   - ptsc-chat-data/docs/demo-9q-local-verify.json
   - ptsc-chat-data/docs/demo-9q-local-verify-sqlite.json
   Task: verify CLAUDE.md gold standard still passes
```

**Verify before commit:**
```bash
cd ptsc-chat-data
pytest tests/backend -q                    # all green
python scripts/verify_demo_9q_local.py     # 9/9 PASS
cd frontend && npm run test:run            # all green
```

Per CLAUDE.md: NEVER amend or `--no-verify`. If pre-commit hook fails, fix the issue and create a NEW commit.

---

# Quick Reference

**Project root:** `/Users/zik/Library/Mobile Documents/com~apple~CloudDocs/[local] ORCA AI/`

**Source-of-truth docs:**
- Strategy: [Commercialization Strategy.md](Commercialization%20Strategy.md)
- Roadmap: [01-two-track-roadmap.md](01-two-track-roadmap.md)
- Website: [02-fast-track-website-plan.md](02-fast-track-website-plan.md)
- Templates: [03-industry-templates-catalog.md](03-industry-templates-catalog.md)
- This todo: [04-execution-todos.md](04-execution-todos.md)
- Tech rollout: [ptsc-chat-data/docs/ptsc-rollout-roadmap.md](../ptsc-chat-data/docs/ptsc-rollout-roadmap.md)

**Tracker rhythm (suggested):**
- Daily standup: review In-progress + blockers
- Weekly: PM updates status column + closes Open Decisions
- Monthly: review Sequencing alignment; re-baseline if >15% slippage
