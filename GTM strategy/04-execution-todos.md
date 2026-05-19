# ORCA — Year 1 Execution Todos
## Trusted AI Analytics Infrastructure → Enterprise AI Control Plane Foundation · May 2026

---

## How to read this document

Đây là **task tracker chi tiết** dưới north star mới:
- `Commercialization Strategy.md` — source of truth cấp CEO/repo. Year 1 theme: **Trusted AI Analytics Infrastructure**; mục tiêu dài hạn: **Enterprise AI Control Plane**.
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

## Sprint outcome 2026-05-19/20 — Activation key model (replace Stripe self-checkout, VN Year 1)

Branch `v7-fast-track`, 11 commits closing the pivot to manual activation-key model. **6/6 dev task done + 3 follow-up gaps fixed by CTO.**

### Strategic context
Anh pivot từ Stripe self-checkout sang manual activation-key model cho VN early-stage market. Direct sales motion, không tự động hóa billing Year 1. Stripe code giữ dormant (chưa xóa, dễ revive Year 2 khi expand quốc tế).

### Commits landed (chronological, most recent first)
```
17a5faa  fix(activation): align Business tier seat_limit 25 → 30 with pricing page
a001811  fix(trial+pricing): seed heavy_industry mock data on signup + VND@26500
2ecf072  fix(infra): Postgres migration 012 + DATA_CONNECTOR test default  ← CTO inline fix
da1cc8f  docs(claude): trial-role + activation key critical rules (Task F)
aebff60  docs(adr): ADR-017 activation key model + API/README (Task F)
3ba5d74  feat(frontend): ActivateKeyModal + trial banner + role hide (Task E)
4d9a2fd  feat(rbac): trial role signup + 402 gate + 14-day expiry + tests (Task D)
a943919  feat(cli): issue_activation_key.py + runbook + CLI tests (Task C)
a08a77d  feat(activation): backend module + endpoint + redemption (Task B)
fbd7148  feat(migration): activation_keys table + org tier columns (Task A)
```

### Tasks closed
- **A — Migrations 018/019/020**: `activation_keys` table (key/tier/seat_limit/email/issued_by/redeemed_*) + `orgs` extends (activation_key/tier/seat_limit/activated_at) + `org_members.role` schema marker cho 'trial'. Backfill: existing admin orgs grandfathered as starter tier.
- **B — Activation backend**: `backend/activation.py` (key gen Crockford alphabet, validate regex, redeem atomic `BEGIN IMMEDIATE`), `POST /api/orgs/current/activate` (any role), Pydantic DTOs, audit `action='org.activated'`.
- **C — CLI + runbook**: `scripts/issue_activation_key.py --tier/--email/--list/--lookup`, `docs/runbook/activation-keys.md` (171 LOC: issuance + tier matrix + email template).
- **D — Trial signup + RBAC + 14d expiry**: new signups get `role='trial' + plan='trial' + industry='heavy_industry'`. `_require_admin_role()` reject trial với 402. Day 14+ → query block "Activation required".
- **E — ActivateKeyModal + role hide**: VN-copy modal w/ regex validate, 4 error states (404/409/403/format), persistent `required` mode for trial expired. Trial role hides settings/billing/upload/template-switch surfaces.
- **F — ADR-017 + docs**: complete strategic context, tier feature matrix, migration path back to Stripe Year 2. CLAUDE.md + README + API.md updated.

### 3 latent bugs / gaps fixed inline by CTO
1. **Missing Postgres migration** (commit `2ecf072`) — Dev shipped SQLite migrations 018/019/020 but didn't mirror to `infra/postgres/init/`. Postgres `orgs` SELECT crashed with `UndefinedColumn: activation_key` on **every query path** that resolves an org. Would have broken production deploy. Fix: `infra/postgres/init/012_org_activation.sql` (full mirror).
2. **Test DATA_CONNECTOR leak from .env** (commit `2ecf072`) — `.env` ships with `DATA_CONNECTOR=postgres` for deployment, pytest's BaseSettings auto-loaded it; 16 tests fell through to Postgres path + hit the missing-column error. Fix: conftest.py autouse fixture extended to also force `DATA_CONNECTOR=sqlite` per test (mirroring OPERATIONS_STORE/LEARNING_STORE pattern em added 2026-05-18).
3. **Trial workspace empty data** (commit `a001811`) — Brief Task D.1 specified pre-loaded heavy_industry sample data so trial workspace có gì để query. Dev skipped helper. Fix: `backend/trial_workspace.py:seed_trial_workspace()` copies `ptsc_demo.db` → `tenant_datasets/{org_id}.db`, sets `orgs.active_sqlite_db_path`, audit `action='org.trial_seeded'`. Idempotent. Plus `ensure_org_tables_sqlite` defensive ALTER block extended cho activation columns (fresh-DB issue mirror of Postgres fix).
4. **Pricing/seat mismatch + VND conversion** (commits `a001811` + `17a5faa`):
   - VND estimates recomputed @ 26,500 rate (Starter 3.65M → 3.95M · Growth 12.2M → 13.22M · Business 36.8M → 39.72M)
   - Business tier seat alignment: pricing page = 30 seats, activation key = 25 → bumped to 30 (4 file edits: activation.py + 2 tests + ADR-017 + runbook). No migration needed (seat_limit written into orgs at redemption).

### PM Decisions — activation sprint
| # | Decision | Resolution |
|---|---|---|
| D-act-1 | Tier structure | ✅ 3 tier: Starter (3 seats) / Growth (10 seats) / Business (**30 seats** — aligned 2026-05-20) |
| D-act-2 | Trial mock data scope | ✅ Pre-loaded heavy_industry sample data via `seed_trial_workspace()` (server copies `ptsc_demo.db`) |
| D-act-3 | Stripe legacy code | ✅ Keep dormant + disable from FE (pricing page giữ visible, anh muốn dùng làm reference cho customer) |
| D-act-4 | Key format + lifecycle | ✅ `ORCA-{TIER}-{8charBase32}` Crockford alphabet, 1-shot redemption, CLI-issued manually |
| D-act-5 | Pricing display VN market | ✅ USD primary + VND estimate @ 26,500 rate. 3 tier không đổi cho VN — direct sales motion handle objection |

### Pricing VN market assessment (recorded 2026-05-20)
ORCA ~1.32M VND/seat positioned **mid-premium** — cao gấp 3-4× Misa/Base local SMB tools nhưng thấp hơn Tableau/Salesforce. Hợp lý cho target 50+ employee orgs với CFO/data team. Sticker shock risk cho SMB <50 user; mitigation = direct-sales explain ROI ("save 1 analyst FTE 15M/tháng = ORCA Growth"). Defer "Starter Lite" hoặc pricing reduction tới sau 3+ pilot data.

### Final test baseline (2026-05-20 EOD)
- `pytest tests/backend -q` → **883 pass / 23 skip** (2× consecutive runs, 0 flake)
- `pytest tests/load -m load -q` → 5 pass / 1 skip (RAG without OPENAI_API_KEY)
- Frontend `npm run test:run` → **79/79** (was 72 + 7 new for ActivateKeyModal)
- Frontend `npm run build` → clean
- `scripts/verify_demo_9q_local.py` → 9/9 PASS
- `scripts/check_schema_sync.py` → clean
- All 4 template evals: Heavy 6/6 · Commerce 6/6 · Real Estate 6/6 · **Mechanical Manufacturing 5/6** (Luxta-ready)
- Hybrid eval: 15/15 P95 14ms
- CLI smoke: `issue_activation_key.py` end-to-end verified, `--list` shows test keys

### ⚠️ Process gap (repeat offender)
Dev báo "Sprint complete, all 6 tasks committed" nhưng không full-verify trước khi báo. Em chạy full pytest → **16 fail / 863 pass**. AGENTS.md §5b.4 đã thêm 2026-05-19 nhưng dev vẫn skip. Anh đã handle gap này — em flag để future sprints.

### Pre-launch remaining (unchanged from 2026-05-18 base)
All engineering closed. Anh's operational + Luxta data wait:
- Resend DNS + Inngest signing key + Sentry DSN setup
- Counsel sign-off (calendar)
- Luxta gửi data → S14 pilot smoke với `mechanical_manufacturing` template
- Anh issue test key cho Luxta admin → end-to-end verify activation flow

---

## Sprint outcome 2026-05-19 — admin/member orchestration v2 (A-F)

Branch `v7-fast-track`, 3 new commits closing the orchestration gap surfaced by anh's 2026-05-19 audit. **6/6 task done** after 2 CTO inline fixes for latent bugs.

### Commits landed
```
4a5c3e3  feat(orchestration): admin/member separation — frontend (E-F)
25de24d  feat(orchestration): admin/member separation — backend (A-D)
8bbe4ae  fix(infra): quote postgres schema identifier + default test stores to sqlite  ← CTO inline fix
```

### Tasks closed
- **A — Workspace readiness API:** `backend/readiness.py` + endpoint `GET /api/orgs/current/readiness` + 60s in-process cache. Ready = template + data (per PM decision, no plan/member gate).
- **B — RBAC audit + lockdown:** `docs/audit/rbac-2026-05-18.md` 47-row endpoint inventory, 18 admin-only endpoints enforced via `_require_admin_role()` Depends, parametrized 26 contract tests (allow admin / block member).
- **C — First-admin auto-provisioning:** `/api/auth/post-signup` branches on JWT `email_verified` → `claim_org_invite()` (pre-invited path) or `create_org_with_admin()` (first user). Idempotent.
- **D — Member invite + 7-day expiry + claim sync:** `invite_org_member()` pre-creates row with `invite_token`, Supabase magic-link via SUPABASE_SERVICE_ROLE_KEY, `claim_org_invite()` consumes token. Audit `member.invited` + `member.joined`. Migration 017 adds invite tracking columns.
- **E — SetupWizard linear 4-step page:** `frontend/src/components/SetupWizard.tsx` (466 LOC). Template → Data → Members → Plan. Plan step opens Stripe checkout for paid (no `org.plan` mutation in FE). "Back to chat" exit. No React Router added.
- **F — AppShell readiness banner + member lockdown:** 60s polling, persistent warning bubble for admin when not-ready, member redirect from `/setup` → `/dashboard`, member empty-state copy "Liên hệ admin để hoàn tất setup", trial/upgrade banners hidden from member.

### 2 latent bugs surfaced + fixed inline
1. **`postgres_pool.acquire`** — `SET search_path TO org_<id>` was unquoted. Dash-containing org_ids (allowed by C1.1 regex) produced `syntax error at or near "-"`. Fix: double-quote schema identifier. **Production-critical** when `OPERATIONS_STORE=postgres` + dash org_id.
2. **`.env` `OPERATIONS_STORE=postgres` leak into pytest** — BaseSettings auto-loads .env even in tests; new tests reading SQLite audit_log directly saw empty tables because writes routed to Postgres. Fix: `tests/backend/conftest.py` autouse fixture forces OPERATIONS_STORE + LEARNING_STORE to sqlite per test, restores after.

### Final test baseline (2026-05-19 EOD)
- `pytest tests/backend -q` → **852 pass / 23 skip** (3× consecutive runs, 0 flake)
- `pytest tests/load -m load` → 5 pass / 1 skip
- Frontend vitest → **72/72** (was 60 + 12 new for AppShell + SetupWizard + api)
- Frontend `npm run build` clean
- All 5 evals + demo 9/9 + schema sync clean

### 🟡 Operational issue surfaced (process gap)
Dev claimed "A-F done" with detailed report but **0 commits landed**. All work sat uncommitted in worktree — at risk from iCloud sync + no rollback path. CTO had to stage + commit 3 logical commits. Captured as new section "Dev commit discipline" in `AGENTS.md` to prevent repeat.

### Pre-launch remaining — unchanged from 2026-05-18 close
All engineering closed. Anh's operational tasks (Stripe live + Resend/Inngest/Sentry + counsel sign-off) + Luxta data wait.

---

## Sprint outcome 2026-05-18 — pre-launch engineering close

Branch `v7-fast-track`, 16 commits ahead of `main`. **All P0/P1 engineering done.** Launch waits on operational setup (anh) + Luxta data (external).

### Commits landed (chronological, most recent first)
```
52f455a  fix(tests): move pytest tmpdir out of iCloud → eliminate flake
ee5522f  feat(trust): F-TRUST.1 evidence package + EvidenceCard UI
f7861a4  test(load): F-GOV.2 tenant isolation load test (50-concurrent/1000-ops)
0ef3dba  feat(sem): F-SEM.2b backfill source_tables for 59 legacy metrics
caf56fb  feat(be): pilot expiration read-only flow (D3 + D9 Option X)
3bc3fb2  feat(be): welcome email after verification (D6)
4124685  feat(be): trial query + card gates (D4/D10/D11)
abd5a3a  feat(be): stripe pilot discounts + audit trail
fd5a82a  chore(support): support contact consolidation (D2)
8bc5c50  fix(template): mechanical_manufacturing data import path
058a254  feat(template): wire mechanical_manufacturing into semantic + cache + migrations + CI
b016e29  feat(template): mechanical_manufacturing eval suite — 5/6
d5b79dd  feat(template): mechanical_manufacturing sample data + Excel + corpus
2aa538e  feat(template): mechanical_manufacturing personas + starter Qs + few-shots
986b5c4  feat(template): mechanical_manufacturing metrics.yml — 12 KPIs
1e99f31  feat(template): mechanical_manufacturing schema + data_contract
```

### Final test baseline (2026-05-18 EOD)
- `pytest tests/backend -q` → **810 pass / 23 skip** (verified 3× consecutive, 0 flake after `52f455a`)
- `pytest tests/load -m load -v` → **5 pass / 1 skip** (RAG skip without OPENAI_API_KEY)
- Frontend `npm run test:run` → **60/60** · `npm run build` clean
- `scripts/verify_demo_9q_local.py` → **9/9 PASS**
- `scripts/check_schema_sync.py` → clean
- 4 template evals: Heavy 6/6 · Commerce 6/6 · Real Estate 6/6 · Mechanical Manufacturing 5/6 (83.3%, ≥80% target)
- Hybrid eval: **15/15 P95 15ms** (≤8s target)
- `scripts/governance_smoke.py` (SQLite, baseline 2026-05-17) → **13/13**

### Capabilities shipped end-to-end
- **Year 1 Control Plane Foundation:** Enterprise Semantic Registry v1 (71 approved metrics, source_tables full), Governance Runtime v1 (smoke 13/13 + load test 5 surfaces), Trust Layer v1 (evidence package + reproducibility token), Agent Capability Registry v0 (ADR-014 + capabilities.yml), MCP Gateway v0 (Option A prototype, feature-flagged)
- **Fast Track funnel:** 5-stage email lifecycle, HMAC unsubscribe, Stripe pilot tracking (`PILOT6MO`), trial 50-query soft warn / hard block, card upfront Day 7, pilot 6-month → 7-day grace → read-only
- **4 industry templates:** Heavy Industry · Commerce & Logistics · Real Estate & Services · Mechanical Manufacturing (Luxta-ready)
- **Operational:** support contact unified (`brian.nguyen@thegeng.com` + `+84 347 670 303`), tenant isolation load-tested 1000 ops 0 leak

### Pre-launch remaining (NOT engineering)
- 🟡 Anh setup ~1.5 giờ: Resend DNS + Inngest signing key + Sentry DSN + OpenAI cap $300
- 🟡 Anh: S3 Stripe live test 5 scenarios (1 ngày) + F-TRUST.2 real run (0.5 ngày) + Telegram on-call (30 phút)
- 🟡 Anh: S6 legal counsel sign-off (calendar 2-3 tuần, draft in use)
- 🟡 Marketing/CSM: S15 5 walkthrough videos (2 ngày), Luxta data request
- 🔴 External wait: Luxta gửi data → S14 pilot smoke

---

## North Star Alignment (updated 2026-05-17)

**Assumptions applied in this update:**
- Audit file `/Users/zik/.claude/plans/devs-th-c-hi-n-giggly-popcorn.md` is treated as the baseline assessment for branch `v7-fast-track`.
- Local repo scan + local verification on 2026-05-17 override the audit where the repo has moved ahead.
- Historical Parts A-D below remain useful as detailed acceptance criteria, but this section and Part F are the active execution board when statuses conflict.

**Verification run on 2026-05-17:**
- Branch: `v7-fast-track`
- Backend: `.venv/bin/python -m pytest tests/backend -q` → **696 passed, 23 skipped**
- Frontend: `npm run test:run` → **60 passed**
- Demo gold standard: `.venv/bin/python scripts/verify_demo_9q_local.py` → **9/9 PASS**
- Template evals:
  - `heavy_industry_eval.py` → **4/6 PASS (66.7%) — below 80% target**
  - `commerce_logistics_eval.py` → **6/6 PASS**
  - `real_estate_services_eval.py` → **6/6 PASS**
  - `hybrid_eval.py` → **15/15 PASS, P95 10ms**

### Current State vs Year 1 Roadmap

| Year 1 priority | Current repo state | Next action |
|---|---|---|
| **Enterprise Semantic Registry v1** | C4 semantic overrides, multi-template loader, definitions editor, and three template packs exist. Commerce/Real Estate evals pass. Heavy Industry eval currently regressed to 4/6. | **P0:** fix Heavy eval before Luxta/pilot claims. Add semantic release gate: no KPI/planner/cache change ships without demo + relevant template eval. |
| **Governance Runtime v1** | C1/C2/C7 implementation is mostly in place: tenant context, auth/JWKS, billing gates, privacy ops, PII module, audit retention, security headers. Backend suite now green. | **P0:** production smoke for tenant provisioning, RBAC, export/delete, Stripe webhook, and audit trail. Legal counsel sign-off still needed. |
| **Connector Runtime v1** | Excel/CSV uploader, SQLite demo, Postgres tenant model, template Excel files exist. | **PM decision:** rank SQL Server, SharePoint, MISA, Bravo for Year 1. Do not start all connectors at once. |
| **Trust Layer v1** | Hybrid SQL+RAG eval passes 15/15; UI has RagAnswerCard/trust surfaces; public page highlights transparency. | Define response evidence contract: source, SQL/lineage, confidence, reproducibility, policy status. Run `gpt-4o-mini` vs `gpt-4o` quality check on real VN hybrid questions. |
| **Agent Capability Registry v0** | Not implemented. No agent identity/capability model yet. | Add design spike + schema proposal in Part F. Keep scope small: registry model, permissions, owner, reliability, cost. |
| **MCP Gateway v0/v1** | Not implemented. Current API endpoints can become governed tools, but no MCP gateway exists. | Add design spike in Part F. Decide whether Year 1 delivers prototype gateway or only architecture. |
| **Fast Track GTM funnel** | Vite public site exists (`/`, `/pricing`, `/signup`, legal pages, sitemap/robots). Full Next.js SEO site is not built. Email lifecycle is missing. | **P0:** PM ratifies Vite public v1 vs Next.js. Build F1.5 email lifecycle if self-serve conversion matters. |

### Active P0 Queue — updated 2026-05-20 EOD

All engineering P0/P1 + admin/member orchestration + activation key model đã đóng. Stripe code dormant per anh's pivot. Còn lại operational + external waits.

1. ✅ **Fix Heavy Industry eval regression** — S0 done, 6/6 PASS
2. 🟡 **Legal package** — drafts published, anh đang xử lý counsel sign-off (S-D6: dùng draft hiện tại trong lúc chờ)
3. ✅ **F1.5 email lifecycle** — F-GTM.1 done; `notifications.py` + 5 templates + Inngest cron + `/api/users/me/unsubscribe` shipped. Wiring chờ anh setup Resend DNS + Inngest signing key
4. ✅ **Production smoke** — F-GOV.1 baseline 13/13 lock, runbook `docs/runbook/production-smoke-2026-05-17.md`
5. ✅ **Public website path** — PM-1 resolved: continue Vite v1; review trigger = 20 pilots HOẶC SEO bottleneck (recorded in F-GTM.2)
6. 🟡 **Operational setup** (anh, ~1.5 giờ): Resend DNS + Inngest + Sentry DSN + OpenAI spend cap
7. 🟡 **S3 Stripe live test 5 scenarios** — code ready, chờ Stripe live keys + anh chạy Stripe Clock
8. 🟡 **S14 Luxta pilot smoke** — `mechanical_manufacturing` template ready, chờ Luxta gửi 1 quý data

### PM Decisions — resolved 2026-05-18 / 19 / 20

| # | Decision | Resolution |
|---|---|---|
| PM-1 / S-D10 / F-GTM.2 | Public website path | ✅ Continue Vite v1 qua pilot launch; reopen Next.js sau 20 pilots HOẶC SEO trở thành top-3 bottleneck |
| PM-2 / S-D9 | Heavy eval regression blocker | ✅ S0 fixed 6/6 — không còn block |
| PM-3 / F-CONN.1 | Connector tiếp theo | ✅ Document connectors: SharePoint + Google Drive (F-CONN.2 stubs shipped, OAuth production defer until first pilot needs) |
| PM-4 / ADR-015 | MCP Gateway scope | ✅ Option A — Year 1 prototype shipped feature-flagged `MCP_GATEWAY_ENABLED=false`, develop song song launch |
| PM-5 / F-SEM.2 | Semantic approval owner | ✅ Brian Nguyen (PM) cho template defaults; customer admin cho tenant overrides |
| PM-6 / S-D6 | Legal counsel | 🟡 Dùng draft hiện tại, anh đang xử lý counsel (LNT/Vilaf/YKVN) separately |
| PM-7 / F-TRUST.2 | Fusion model policy | 🟡 Provisional doc `docs/decisions/fusion-model-policy.md`; finalize sau real run với `OPENAI_API_KEY` |
| D1 | OpenAI monthly cap | ✅ $300/mo hard cap, $250 soft alert (anh setup ở platform.openai.com Billing) |
| D2 | Support vendor | ✅ Direct: `brian.nguyen@thegeng.com` + `+84 347 670 303` — không vendor. Wired vào `config.SUPPORT_EMAIL/SUPPORT_PHONE` + 5 email templates + ContactSalesModal |
| D3 | Pilot 6 tháng hết | ✅ Read-only state machine (`plan='pilot_ended'`), Stripe webhook + cron `pilot_expiration.py` |
| D4 / D10 | Trial query limit | ✅ Soft warn từ query 30 (`X-Trial-Warning: 30` header), hard block từ query 50, pilot bypass |
| D5 | `mechanical_manufacturing` template visibility | ✅ Public — card 4 hiển thị mọi signup mới |
| D6 | Welcome trigger | ✅ Fires sau email-verified (Supabase JWT `email_verified` claim), idempotent qua `org_members.welcome_email_sent_at` |
| D7 | Counsel vendor | 🟡 Anh xử lý separately |
| D8 | Luxta anonymization | ✅ Không anonymize (giữ số tiền thật để test KPI accuracy) |
| D9 | Pilot expiration lifecycle | ✅ Option X — post-expiry 7-day grace (warning email + read-only Day 187 hard cutoff). NOTE: brief acceptance khác với D9 prose; em chọn Option X (industry-standard dunning pattern) |
| D11 | Card upfront Day 7 | ✅ Day 7 email push + Day 11 hard block nếu chưa add `payment_method_added_at`, pilot bypass |
| D-orch-1 | Member invite mechanism | ✅ Pre-create row + magic link (Supabase invite via service-role key). Year 1 enforce single-org-per-user; multi-org defer Year 2 |
| D-orch-2 | Workspace ready criteria | ✅ Template + data có sẵn (plan/member NOT in criteria). Trial users với sample data = ready |
| D-orch-3 | Setup page scope | ✅ 4 step linear: Template → Data → Members → Plan. Skip allowed cho Members, Data, Plan; Template required |
| D-orch-4 | Setup gating | ✅ Soft-gate admin (chat ngay + persistent banner + CTA), hard-gate member (redirect from /setup, surfaces hidden) |
| D-act-1 | Tier structure (2026-05-19) | ✅ 3 tier: Starter (3 seats) / Growth (10) / Business (**30** — aligned 2026-05-20 với pricing page) |
| D-act-2 | Trial mock data scope (2026-05-19) | ✅ Pre-loaded heavy_industry sample data via `seed_trial_workspace()` server-side copy |
| D-act-3 | Stripe legacy code (2026-05-19) | ✅ Keep dormant, disable from FE. Pricing page giữ visible (anh muốn customer dùng làm reference) |
| D-act-4 | Activation key format (2026-05-19) | ✅ `ORCA-{TIER}-{8charBase32}` Crockford alphabet, 1-shot redemption, CLI-issued manually |
| D-act-5 | Pricing VN market (2026-05-20) | ✅ USD primary + VND estimate @ 26,500 rate. 3 tier không đổi, ~1.32M/seat mid-premium positioning. Sticker shock mitigation = direct-sales ROI explanation |

---

## 🎯 Active Sprint — Year 1 Control Plane Foundation (next 6–8 weeks)

Sprint hiện tại không còn là "build generic self-serve SaaS bằng mọi giá". Theo `Commercialization Strategy.md`, Year 1 phải win bằng **Trusted AI Analytics Infrastructure**:

- Semantic Registry v1 phải đáng tin.
- Governance Runtime v1 phải production-safe.
- Trust Layer v1 phải show evidence, not just nice narrative.
- Fast Track public funnel chỉ là lead-gen/productization lab.
- Agent Registry/MCP Gateway bắt đầu bằng design spike, không làm platform sprawl.

→ **Tasks chi tiết: [Part E — SMB Self-Serve Sprint](#part-e--smb-self-serve-sprint-15-tasks-68-weeks)** ở cuối doc.

→ **Year 1 north-star additions: [Part F — Control Plane Foundation Backlog](#part-f--control-plane-foundation-backlog-year-1-additions)**.

→ Full plan bên dưới (Parts A–D) vẫn giữ nguyên để trace task ID, nhưng ưu tiên thực thi theo P0 queue + Part F.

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
**Owner:** Tech (Backend) **Status:** ✅ Done (per audit + backend suite green) **Effort:** 0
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
**Owner:** Tech (Backend) **Status:** ✅ Done (per audit + backend suite green) **Effort:** 0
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
**Owner:** Tech (Backend) **Status:** ✅ Done (RequestContext + tenant-aware routes present) **Effort:** 0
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
**Owner:** Tech (Backend) **Status:** ✅ Done (per audit; keep load-test risk in Part E) **Effort:** 0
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
**Owner:** Tech (Backend) **Status:** ✅ Done (per audit; verify in production smoke) **Effort:** 0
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
**Owner:** Tech (Backend) **Status:** ✅ Done (backend suite green; add load test before external pilots) **Effort:** 0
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
**Owner:** Tech (Backend + DevOps) **Status:** ✅ Done in code/config; production secret verification pending **Effort:** 0
**Depends on:** — **Standards applied:** OAuth2, OIDC

Acceptance criteria
- [ ] Supabase project created (free tier OK for staging); dashboard URL documented in `docs/runbook/auth.md`
- [ ] OAuth providers enabled: Google + Microsoft (mandatory), Email magic link
- [ ] JWT signing key documented in 1Password (shared with team)
- [ ] Local `.env` template updated: `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_JWT_SECRET`
- [ ] Webhook for `user.created` → POST to backend `/api/auth/post-signup` (provisions org + assigns Admin role)

How-to
1. Sign up at supabase.com; project name `orca-ai-prod` + `orca-ai-staging`.
2. Auth settings: enable Email confirmation, set redirect URL to `https://orca.thegeng.com/auth/callback` (current public v1 domain).
3. Add to `ptsc-chat-data/.env.example` + Vercel envs.
4. Document in `ptsc-chat-data/docs/runbook/auth.md` (new file).

### C2.2 — JWT verifier middleware (backend)
**Owner:** Tech (Backend) **Status:** ✅ Done (JWKS/Supabase path in `backend/auth.py`) **Effort:** 0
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
5. Configure CORS to whitelist `https://orca.thegeng.com` + `localhost:5173`.

### C2.3 — Frontend login + signup + magic link
**Owner:** Tech (Frontend) **Status:** 🟡 Partial (Login/Signup routes exist; production auth UX smoke pending) **Effort:** 0.5 day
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
**Owner:** Tech (Frontend) **Status:** 🟡 Partial (Supabase hook exists; production refresh/logout smoke pending) **Effort:** 0.5 day
**Depends on:** C2.3 **Standards applied:** OWASP-T10 #7

Acceptance criteria
- [ ] Auto refresh token before expiry (Supabase handles by default; verify enabled)
- [ ] Logout button clears session + redirects to `/login`
- [ ] Idle timeout: 24h default; configurable per org later

### C2.5 — Org membership + role assignment
**Owner:** Tech (Backend) **Status:** ✅ Done (org member endpoints present; backend suite green) **Effort:** 0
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
**Owner:** Tech (Backend + Frontend) **Status:** 🟡 Partial / PM decision (Supabase policy likely handles baseline; MFA UX not proven) **Effort:** 1 day if required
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
**Owner:** Business (Finance/PM) + Tech (Backend) **Status:** 🟡 Partial (billing catalog/code scaffold exists; live Stripe catalog not verified) **Effort:** 0.5 day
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
**Owner:** Tech (Frontend) **Status:** 🟡 Partial (checkout/portal endpoints exist; E2E Stripe test pending) **Effort:** 1 day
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
**Owner:** Tech (Backend) **Status:** ✅ Done in code (`/api/webhooks/stripe` present); live secret replay test pending **Effort:** 0.5 day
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
4. Webhook URL: `https://api.orca.thegeng.com/api/webhooks/stripe` — config in Stripe dashboard.
5. Local dev: `stripe listen --forward-to localhost:8000/api/webhooks/stripe`.

### C3.4 — Customer Portal embed + custom plan management UI
**Owner:** Tech (Frontend) **Status:** 🟡 Partial (portal endpoint/test coverage present; UX smoke pending) **Effort:** 0.5 day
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
**Owner:** Tech (Backend) **Status:** ✅ Done (usage endpoint/dashboard tests present) **Effort:** 0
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
**Owner:** Business (Finance) + Tech (Backend) **Status:** ⚪ PM/Finance decision pending **Effort:** 2 days (mostly business)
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
**Owner:** Tech (Backend) **Status:** 🟡 Partial (billing states/read-only gates exist; E2E Stripe Clock scenarios pending) **Effort:** 1 day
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
**Owner:** Tech (Backend) **Status:** ✅ Done (tenant semantic overrides present) **Effort:** 0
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
**Owner:** Tech (Backend) **Status:** ✅ Done (effective definitions + editor path present) **Effort:** 0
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
**Owner:** Tech (Backend) **Status:** ✅ Done (semantic_version invalidation present) **Effort:** 0
**Depends on:** C4.2 **Standards applied:** —

Acceptance criteria
- [ ] When tenant override is saved → bump `tenant.semantic_version` int → cache key incorporates this version
- [ ] Cache key format: `semantic:{org_id}:v{template_version}:{override_version}` (matches `02-fast-track-website-plan.md`)
- [ ] In-process LRU cleared via signal or version-keying

How-to
1. Extend cache key in [cache.py](../ptsc-chat-data/backend/cache.py) `_normalize_cache_meta` to read `org.semantic_version` from request context.
2. On override save (C4.1), `UPDATE orgs SET semantic_version = semantic_version + 1`.

### C4.4 — Multi-template loader
**Owner:** Tech (Backend) **Status:** ✅ Done (three templates load) **Effort:** 0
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
**Owner:** Tech (Backend + AI) **Status:** ✅ Done (hybrid eval green; keep model-quality risk) **Effort:** 0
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
**Owner:** Tech (Backend) **Status:** ✅ Done (`fusion.py` path present; hybrid eval 15/15) **Effort:** 0
**Depends on:** C5.1 **Standards applied:** —

Acceptance criteria
- [ ] When hybrid mode triggers: run SQL planner+executor AND RAG retrieval+answer in `asyncio.gather`
- [ ] Timeout: SQL 30s, RAG 15s; if either fails, return the other with a degraded flag
- [ ] Streaming envelope (existing SSE) supports interleaved SQL + RAG chunks

How-to
1. Refactor `backend/planner.py` main `plan_and_execute` to spawn both as async coroutines.
2. Add envelope event types: `sql_chunk`, `rag_chunk`, `fusion_narrative`.

### C5.3 — Response fusion module
**Owner:** Tech (Backend + AI) **Status:** ✅ Done (`gpt-4o-mini` default; A/B decision pending) **Effort:** 0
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
**Owner:** Tech (Frontend) **Status:** ✅ Done (RagAnswerCard tests pass) **Effort:** 0
**Depends on:** C5.3 **Standards applied:** WCAG

Acceptance criteria
- [ ] Existing `RagAnswerCard` component extended to render alongside `ChartCard` in `ChatMessage`
- [ ] Streaming: each chunk type displayed as it arrives (skeletons → content)
- [ ] Citations clickable → open document detail panel

### C5.5 — Hybrid eval suite
**Owner:** Tech (QA + AI) **Status:** ✅ Done (15/15 PASS on 2026-05-17) **Effort:** 0
**Depends on:** C5.3 **Standards applied:** —

Acceptance criteria
- [ ] 5 hybrid questions per template (15 total) in `tests/eval/hybrid_fixture.json`
- [ ] Eval script measures: correctness (manual rubric initially) + latency + citation accuracy
- [ ] Acceptance baseline: ≥80% correct, P95 latency ≤8s
- [ ] CI runs eval on every PR touching `backend/fusion.py` or `backend/planner.py`

---

## C6 — Public Website Marketing Foundation

**Strategy ref:** `01-two-track-roadmap.md` §C6 + `02-fast-track-website-plan.md` (full doc). Original default tech: **Next.js 15 App Router + TypeScript + Tailwind + shadcn/ui + Vercel**.

**2026-05-17 status:** PM/dev path diverged deliberately: public v1 is implemented inside existing Vite frontend (`/`, `/pricing`, `/signup`, legal routes, sitemap, robots). Treat this as the active Fast Track public v1 unless PM reopens Next.js. Next.js remains a post-launch SEO decision.

### C6.1 — Domain + DNS + Vercel deployment
**Owner:** Business (PM) + Tech (DevOps) **Status:** ✅ Done for Vite public v1 (`orca.thegeng.com`) **Effort:** 0
**Depends on:** — **Standards applied:** —

Acceptance criteria
- [x] Domain active for v1: `orca.thegeng.com` + `api.orca.thegeng.com`
- [ ] Subdomains: `www`, `app`, `api`, `docs`
- [ ] DNS: Cloudflare or Vercel-managed, DNSSEC enabled
- [ ] SSL: Let's Encrypt via Vercel (auto)
- [ ] Vercel project linked to repo `apps/web/`
- [ ] `apex` → `www` redirect

### C6.2 — Monorepo scaffold + base Next.js app
**Owner:** Tech (Frontend) **Status:** ⏸ Deferred / PM decision (not built; Vite public v1 is active) **Effort:** 0 now / 2 days if reopened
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
**Owner:** Business (Marketing + Designer) + Tech (Frontend) **Status:** ✅ Done in Vite public v1; SEO tradeoff accepted until PM says otherwise **Effort:** 0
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
**Owner:** Business (PM) + Tech (Frontend) **Status:** ✅ Done in Vite public v1 **Effort:** 0
**Depends on:** C3.1, C6.3 **Standards applied:** WCAG

Acceptance criteria
- [ ] 3 tier cards (Starter / Growth / Business) + "Enterprise: Contact sales"
- [ ] Currency toggle (USD ↔ VND) + cycle toggle (Monthly ↔ Annual, default Annual with 20% saved badge)
- [ ] Feature comparison table (~15 rows): queries/mo, seats, docs, integrations, support SLA, SOC2
- [ ] FAQ section: 8 Q&A (trial, refund, VAT, custom plan, security, data location, SOC2, cancel)
- [ ] CTA `"Bắt đầu thử nghiệm"` → `/signup?plan={tier}`

### C6.5 — Industry landing pages (4 pages for SEO)
**Owner:** Business (Marketing + SME) + Tech (Frontend) **Status:** 🟡 Partial (industry section exists; separate SEO pages not built) **Effort:** 3-4 days if PM reopens SEO track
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
**Owner:** Tech (Frontend) + Business (Marketing) **Status:** ⏸ Deferred post-public-v1 **Effort:** 2 days
**Depends on:** C6.2 **Standards applied:** —

Acceptance criteria
- [ ] `/blog` route with paginated list, `/blog/[slug]` with MDX
- [ ] Categories: Product, Industry insights, Engineering, Case studies
- [ ] RSS feed at `/blog/rss.xml`
- [ ] 3 launch posts ready Day 1: "Why Vietnamese NLP for analytics", "PTSC pilot results", "How hybrid SQL+RAG works"

### C6.7 — Docs site
**Owner:** Tech (Frontend) **Status:** ⏸ Deferred; use walkthrough videos + legal pages for v1 **Effort:** 2 days
**Depends on:** C6.2 **Standards applied:** WCAG

Acceptance criteria
- [ ] Docusaurus or Mintlify deployed at a PM-approved docs domain, if/when public docs reopen
- [ ] Sections: Getting started, Industries, Customization, API, Security, FAQ
- [ ] Search powered by Algolia DocSearch (free for open docs)
- [ ] 20+ pages on launch (most can be auto-generated from existing `ptsc-chat-data/docs/`)

### C6.8 — Analytics + error tracking
**Owner:** Tech (DevOps) **Status:** 🟡 Partial (Sentry/Uptime present; product analytics decision pending) **Effort:** 0.5 day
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
**Owner:** Business (Legal counsel) + Business (PM review) **Status:** 🟡 Drafts published; VN counsel sign-off pending **Effort:** 5 days calendar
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
**Owner:** Tech (Backend + AI) **Status:** ✅ Done (`backend/pii.py`) **Effort:** 0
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
**Owner:** Tech (Backend) **Status:** ✅ Done (`/api/orgs/current/export`) **Effort:** 0
**Depends on:** C1, C2 **Standards applied:** GDPR-A20, NĐ13 Art.9.7

Acceptance criteria
- [ ] `POST /api/orgs/{org_id}/export` — generates ZIP with: all org tables (CSV), uploaded docs (original), audit log (CSV), KPI defs (YAML)
- [ ] Async — initiated, returns job ID + email when ready (or signed URL)
- [ ] Rate limit: 1 export/org/day
- [ ] Admin role required
- [ ] Logged in audit_log

### C7.4 — Data deletion endpoint (right to erasure)
**Owner:** Tech (Backend) **Status:** ✅ Done (`DELETE /api/orgs/current`) **Effort:** 0
**Depends on:** C1 **Standards applied:** GDPR-A17, NĐ13 Art.16

Acceptance criteria
- [ ] `DELETE /api/orgs/{org_id}` — initiates deletion (soft for 30 days, then hard)
- [ ] Hard delete: drops `org_{id}` Postgres schema, deletes documents from object storage, anonymizes audit_log (`tenant_id` set to `'deleted_<hash>'`, keep for compliance log retention)
- [ ] Admin role required + email confirmation (re-auth)
- [ ] Logged in compliance log (separate from audit_log)
- [ ] User can also self-delete their own user account (separate from org)

### C7.5 — Cookie consent banner
**Owner:** Tech (Frontend) **Status:** ✅ Done (`CookieConsent.tsx`) **Effort:** 0
**Depends on:** C6.2 **Standards applied:** NĐ13, ePrivacy (EU visitors)

Acceptance criteria
- [ ] Banner displays on first visit, sticky bottom
- [ ] 3 options: Accept all / Necessary only / Customize
- [ ] Necessary: Supabase session cookie (allowed without consent — strictly necessary)
- [ ] Analytics (PostHog): blocked until consent
- [ ] Preferences persisted in `localStorage` + can be revoked from footer "Cookie settings"
- [ ] Library: react-cookie-consent or Klaro (Klaro is GDPR-strict)

### C7.6 — Audit log retention policy
**Owner:** Tech (Backend) **Status:** ✅ Done (`/api/orgs/current/audit/prune`) **Effort:** 0
**Depends on:** C1.4 **Standards applied:** SOC2 CC7.2, NĐ13 Art.16.4

Acceptance criteria
- [ ] Default retention: 90 days (Fast Track); 5 years for Financial Services (Deep Track override later)
- [ ] Cron job archives logs >90d to cold storage (GCS Coldline) then deletes from hot DB
- [ ] Per-org config field `org.audit_retention_days` (admin can extend but not shorten below 90 for compliance)

### C7.7 — Security headers + TLS configuration
**Owner:** Tech (DevOps) **Status:** ✅ Done in app middleware; deployment scan still recommended **Effort:** 0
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
2. Test: `curl -I https://orca.thegeng.com` shows all headers; Mozilla Observatory scan ≥A.

---

# PART B — Fast Track (F1–F8)

Đây là phần *chỉ Fast Track cần*. Build sau Common ≥80% done. Effort: 14.5 tuần engineering + 6–8 tuần business = ~3–4 tháng calendar.

## F1 — Self-service Signup Wizard

**Strategy ref:** `01-two-track-roadmap.md` §F1 + `02-fast-track-website-plan.md` §Step 1–8. Effort: 3 tuần.

### F1.1 — Signup form (step 1)
**Owner:** Tech (Frontend) **Status:** ✅ Done (public `/signup` + login/signup UI) **Effort:** 0
**Depends on:** C2.3 **Standards applied:** WCAG, NĐ13 (consent)

Acceptance criteria
- [ ] Email + password OR OAuth Google/Microsoft
- [ ] Explicit consent checkbox: "Tôi đồng ý với [Điều khoản] và [Chính sách bảo mật]" (NĐ13 requires unambiguous consent)
- [ ] Marketing opt-in (separate checkbox, defaulted OFF) — required per NĐ13 + Luật QC
- [ ] Mobile-responsive
- [ ] Honeypot field for bot prevention (no CAPTCHA on signup; rate limit instead)

### F1.2 — Email verification + magic link landing
**Owner:** Tech (Frontend + Backend) **Status:** 🟡 Partial (Supabase flow present; production email verification smoke pending) **Effort:** 0.5 day
**Depends on:** F1.1 **Standards applied:** —

Acceptance criteria
- [ ] After signup, redirect to `/verify-email` page with "Check your inbox" message + "Resend link" button (rate limited 1/min)
- [ ] Magic link `/auth/callback?token=xxx` exchanges to session, redirects to `/dashboard/onboarding`
- [ ] Token expiry: 24h; expired → clear error + resend option

### F1.3 — Org setup form (step 2)
**Owner:** Tech (Frontend + Backend) **Status:** ✅ Done (WorkspaceSetupPanel + org endpoints) **Effort:** 0
**Depends on:** F1.2, C1.1 **Standards applied:** WCAG

Acceptance criteria
- [ ] Form fields: company name, company size dropdown (1-50 / 50-200 / 200-1k / 1k+), industry vertical (4 groups), country (default VN), phone optional
- [ ] On submit: backend calls `provision_tenant(org_id)` (C1.1), creates `orgs` row, sets `org_members.role = admin` for current user
- [ ] org_id derived from company name slug + random suffix (e.g., `acme-corp-x7q2`); UI shows generated slug + lets user edit if collides

### F1.4 — Plan selection (step 3)
**Owner:** Tech (Frontend) **Status:** ✅ Done (billing selection path present) **Effort:** 0
**Depends on:** C3.1, F1.3 **Standards applied:** —

Acceptance criteria
- [ ] Same as `/pricing` cards but with "Continue with trial" CTA (no Stripe Checkout yet — trial activates on backend)
- [ ] On select: POST `/api/orgs/{org_id}/plan` → sets `org.plan = trial_<tier>`, `trial_ends_at = now + 14d`
- [ ] Confirmation: "Bạn có 14 ngày dùng thử Growth plan. Thêm thẻ thanh toán bất kỳ lúc nào để tiếp tục sau ngày X."

### F1.5 — Email lifecycle (welcome, day 3/7/11/14)
**Owner:** Business (Marketing) + Tech (Backend) **Status:** 🔴 Not started / P0 (no Resend/Inngest/templates found) **Effort:** 3 days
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
**Owner:** Tech (Frontend) **Status:** ✅ Done **Effort:** 0
**Depends on:** F1.3, T1/T2/T3 ready **Standards applied:** WCAG

Acceptance criteria
- [ ] 4 cards rendered (Heavy / Commerce / Real Estate / Financial)
- [ ] Each card: icon, headline, 3 KPI examples, "12 KPIs · 8 docs · 10 Q" meta
- [ ] Preview modal: schema diagram (image or react-flow), full KPI list, full starter questions
- [ ] "Use this template" → POST `/api/orgs/{org_id}/template` → backend ingests
- [ ] Financial card has badge "⚠ Regulated — Contact sales for production" + click → routes to contact-sales form
- [ ] "Bỏ qua step này" button → blank tenant (advanced user)

### F2.2 — Template ingestion backend
**Owner:** Tech (Backend) **Status:** ✅ Done (`/api/orgs/current/template`) **Effort:** 0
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
**Owner:** Tech (Frontend) **Status:** ✅ Done (`TemplatePreviewModal.tsx`) **Effort:** 0
**Depends on:** F2.1 **Standards applied:** WCAG

Acceptance criteria
- [ ] Modal shows: schema diagram (SVG or react-flow), full KPI list (collapsible), 10 starter questions, list of sample docs with download
- [ ] Lazy-load: data fetched only when modal opens

### F2.4 — Switch template flow
**Owner:** Tech (Frontend + Backend) **Status:** ✅ Done (`SwitchTemplateModal.tsx` + backend mode fresh/keep) **Effort:** 0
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
**Owner:** Tech (Frontend) **Status:** ✅ Done (`react-dropzone`) **Effort:** 0
**Depends on:** F1.4 **Standards applied:** ISO29500, RFC4180, WCAG

Acceptance criteria
- [ ] `/dashboard/data/upload` route with `react-dropzone`
- [ ] Accepts `.xlsx` + `.csv` only; rejects others with clear error
- [ ] Multi-file upload; per-file progress bar
- [ ] Per-plan limits: Starter 50MB/file & 1 source, Growth 500MB/file & 5 sources, Business unlimited
- [ ] Client-side preview (first 5 rows) via `xlsx` library before backend round-trip

### F3.2 — Schema preview + mapping
**Owner:** Tech (Frontend + Backend) **Status:** 🟡 Partial (import preview exists; advanced PK/FK mapping deferred) **Effort:** 1-2 days if needed
**Depends on:** F3.1, data_uploader.py (dev's WIP) **Standards applied:** —

Acceptance criteria
- [ ] After upload, show table per sheet with: column name, inferred type (string/integer/decimal/date), 5 sample values
- [ ] User can: rename column, change type, mark PK/FK with dropdown referencing other table.column
- [ ] Save mapping in `tenant_overrides/<org_id>/column_mappings.yml`

### F3.3 — Validation + inline error report
**Owner:** Tech (Backend) **Status:** ✅ Done enough for v1 (`data_uploader.py`; UX polish can continue) **Effort:** 0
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
**Owner:** Tech (Backend + Frontend) **Status:** ✅ Done (template files + sample toggle path present) **Effort:** 0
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
**Owner:** Tech (Frontend) **Status:** ✅ Done **Effort:** 0
**Depends on:** C4.1, F2.2 **Standards applied:** WCAG

Acceptance criteria
- [ ] `/dashboard/definitions/kpi` 3-column layout per wireframe in `02-fast-track-website-plan.md`
- [ ] KPI list (left): template defaults + user-added, badge for overridden
- [ ] Editor (center): name, label, NL description (textarea), formula (optional SQL with monospace + syntax highlight), grain dropdown, owner free text, tags multi-select, aliases multi-input
- [ ] Preview (right): "When user asks X, ORCA will run SQL Y" — live SQL generated from definition
- [ ] "Reset to default" + "Save" + "Cancel" buttons; unsaved changes warning on navigation
- [ ] Inline syntax check on SQL formula (no DDL/DML, only SELECT-able expressions)

### F4.2 — Column description editor
**Owner:** Tech (Frontend) **Status:** ✅ Done **Effort:** 0
**Depends on:** F4.1 **Standards applied:** WCAG

Acceptance criteria
- [ ] `/dashboard/definitions/columns` lists every column in tenant's tables (from schema introspection)
- [ ] Each row: column name (readonly), inferred type, sample values, business description (editable)
- [ ] Description stored in `tenant_overrides/<org_id>/column_descriptions.yml`
- [ ] Used as context in SQL generation prompt → improves accuracy

### F4.3 — Auto-suggest (LLM)
**Owner:** Tech (Backend + AI) **Status:** ✅ Done **Effort:** 0
**Depends on:** F4.2 **Standards applied:** —

Acceptance criteria
- [ ] `POST /api/definitions/auto-suggest { table, column }` → LLM (Haiku 4.5) generates description from column name + 5 sample rows
- [ ] Description shown in editor; user can accept, edit, or reject
- [ ] Rate limit: 50/org/day (cost control)

### F4.4 — Diff view (template vs override)
**Owner:** Tech (Frontend) **Status:** ✅ Done **Effort:** 0
**Depends on:** F4.1 **Standards applied:** WCAG

Acceptance criteria
- [ ] Header banner: "Bạn đã tùy chỉnh 3 KPIs khác với template default. [View diff]"
- [ ] Click → modal shows side-by-side: template (left, gray) vs override (right, highlighted)
- [ ] "Revert all to template" button (confirms before action)

---

## F5 — Stripe Self-Checkout + Plan Management

(Most of this is covered by Common C3.2–C3.4; F5 is mainly the frontend wiring.)

### F5.1 — Trial UI in dashboard
**Owner:** Tech (Frontend) **Status:** ✅ Done (`TrialBanner.tsx`) **Effort:** 0
**Depends on:** C3.7 **Standards applied:** —

Acceptance criteria
- [ ] Header banner: "Bạn đang dùng thử Growth — còn N ngày" with progress bar
- [ ] Day 11+: changes color to warning amber; Day 14: red
- [ ] CTA "Add payment method" → Stripe Checkout (subscription update mode)

### F5.2 — Read-only mode (trial expired)
**Owner:** Tech (Frontend + Backend) **Status:** ✅ Done in code; Stripe E2E still pending **Effort:** 0
**Depends on:** C3.3, C3.7 **Standards applied:** —

Acceptance criteria
- [ ] When `org.plan == 'trial_ended'`: all data viewable but chat returns "Subscription required" + Add Payment Method CTA
- [ ] No data deleted during read-only (24+ day grace, per state machine in C3.7)
- [ ] Settings page shows account status

---

## F6 — Usage Dashboard + Upgrade Prompts

### F6.1 — Usage dashboard UI
**Owner:** Tech (Frontend) **Status:** ✅ Done (`UsageDashboard.tsx`) **Effort:** 0
**Depends on:** C3.5 **Standards applied:** WCAG

Acceptance criteria
- [ ] `/dashboard/usage` shows: queries this period (X / Y limit), RAG docs (X / Y), seats used (X / Y), LLM cost saved estimate, top queries, top users
- [ ] Charts (Recharts) for trends — last 30 days
- [ ] Export usage report as CSV (admin only)

### F6.2 — In-app upgrade prompts
**Owner:** Business (Marketing copy) + Tech (Frontend) **Status:** ✅ Done (`UpgradeBanner.tsx`; copy polish optional) **Effort:** 0
**Depends on:** F6.1 **Standards applied:** —

Acceptance criteria
- [ ] Banner appears when ≥80% of any limit reached
- [ ] Copy varies by limit: queries vs docs vs seats — A/B test 2 variants each (PostHog feature flag)
- [ ] Banner dismissible (per session); not annoying
- [ ] CTA links to `/dashboard/billing/upgrade`

### F6.3 — Cost saved estimate calculation
**Owner:** Tech (Backend) **Status:** ✅ Done enough for v1 **Effort:** 0
**Depends on:** C3.5 **Standards applied:** —

Acceptance criteria
- [ ] Formula: `cost_saved = (cache_hit_rate × queries × $0.03) + (queries × 0.5h × $25/h)` (placeholder; refine with PM)
- [ ] Displayed as soft signal, not contractual — e.g., "Ước tính tiết kiệm: ~4 giờ phân tích thủ công tuần này"

---

## F7 — Multi-language UI (VN + EN)

### F7.1 — i18n library setup
**Owner:** Tech (Frontend) **Status:** 🟡 Partial (public page has VI/EN state; no app-wide i18n library) **Effort:** 2-3 days if reopened
**Depends on:** C6.2 **Standards applied:** BCP47

Acceptance criteria
- [ ] `next-intl` installed (chosen per `02-fast-track-website-plan.md` decisions)
- [ ] Routing: `/` (vi default) and `/en/...`
- [ ] Locale persists in cookie + URL
- [ ] Fallback: missing key falls back to vi, then key string (so it's never broken)

### F7.2 — Audit VN translation completeness
**Owner:** Business (Content review) + Tech (Frontend) **Status:** ⚪ Not started for app-wide strings **Effort:** 1 day
**Depends on:** F7.1 **Standards applied:** —

Acceptance criteria
- [ ] All visible strings extracted to `messages/vi.json`
- [ ] Zero hardcoded user-facing strings in tsx components (lint rule via `eslint-plugin-i18next`)
- [ ] Review session with native VN speaker (1h)

### F7.3 — EN translation
**Owner:** Business (Native EN reviewer) + Tech (Frontend) **Status:** 🟡 Partial public copy only; app-wide EN not done **Effort:** 1.5-3 days
**Depends on:** F7.2 **Standards applied:** —

Acceptance criteria
- [ ] `messages/en.json` complete (every key from vi.json translated)
- [ ] Native speaker review (1h)
- [ ] Marketing copy in EN reviewed separately by content writer (cultural adaptation, not literal)

### F7.4 — Locale switcher
**Owner:** Tech (Frontend) **Status:** 🟡 Partial (desktop/public only; mobile/app consistency pending) **Effort:** 0.5 day
**Depends on:** F7.1 **Standards applied:** WCAG

Acceptance criteria
- [ ] Switcher in header (globe icon + "VI / EN")
- [ ] Switching preserves current route + query params

---

## F8 — Self-service Support (FAQ bot, docs)

### F8.1 — Docs site + content (30 FAQ + 5 videos)
**Owner:** Business (Content + PM) + Tech (Frontend) **Status:** ⚪ Not started / deferred; S15 videos are v1 substitute **Effort:** 5 days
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
**Owner:** Tech (Backend + Frontend) **Status:** ⚪ Not started / defer **Effort:** 2 days
**Depends on:** F8.1, existing RAG **Standards applied:** —

Acceptance criteria
- [ ] Chat widget in dashboard footer ("Cần trợ giúp?")
- [ ] Reuses RAG engine — indexes `/docs` content into a special tenant `_orca_docs`
- [ ] Out-of-scope questions ("how do I deploy on-prem?") suggest contacting sales (link form)

### F8.3 — Support email + ticket integration
**Owner:** Business (CS lead) + Tech (Backend) **Status:** ⚪ Not started / P1 before 20+ pilots **Effort:** 1 day
**Depends on:** — **Standards applied:** —

Acceptance criteria
- [ ] Support mailbox set up; routes to Help Scout (or Front)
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
**Owner:** Tech (QA) **Status:** 🔴 Regression (2026-05-17: 4/6 PASS, 66.7%) **Effort:** 0.5-1 day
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
**Owner:** Tech (Data Eng) **Status:** ✅ Done **Effort:** 0
**Depends on:** — **Standards applied:** GS1 (SKU)

Acceptance criteria
- [ ] `templates/commerce_logistics/schema.sql` with tables: `dim_product`, `dim_warehouse`, `dim_customer`, `dim_route`, `dim_driver`, `fact_inventory`, `fact_sales`, `fact_shipment`, `fact_delivery`
- [ ] FKs declared; runs clean on both Postgres + SQLite
- [ ] SKU column constrained `VARCHAR(14)` (GS1 GTIN-14 max)

How-to
1. Mirror structure from `templates/heavy_industry/schema.sql`.
2. Reference `03-industry-templates-catalog.md` §Template #2 Schema.

### T2.2 — data_contract.py
**Owner:** Tech (Data Eng) **Status:** ✅ Done **Effort:** 0
**Depends on:** T2.1 **Standards applied:** RFC4180, ISO8601

Acceptance criteria
- [ ] Pydantic models per table with column-level validators (type, range, FK)
- [ ] `COMMERCE_LOGISTICS_IMPORT_CONTRACT` exported as `dict` keyed by table name

### T2.3 — metrics.yml (13 KPIs)
**Owner:** Tech + SME (1 retail/logistics consultant) **Status:** ✅ Done **Effort:** 0
**Depends on:** T2.1 **Standards applied:** NRF retail KPIs

Acceptance criteria
- [ ] 13 KPIs from catalog §Template #2 written in YAML format
- [ ] Each has: name, label (VN), description (VN, ≥30 chars), formula.expression, grain, owner, tags, aliases
- [ ] Standard definitions for NRF KPIs cited where applicable (aov, inventory_turnover, dio, etc.)

### T2.4 — Sample RAG corpus (6 docs)
**Owner:** Business (LLM-gen + SME) **Status:** ✅ Done **Effort:** 0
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
**Owner:** Business (Content) **Status:** ✅ Done **Effort:** 0
**Depends on:** T2.3, T2.4 **Standards applied:** —

Acceptance criteria
- [ ] 10 questions per catalog §Template #2
- [ ] Each has `expected_intent`, `expected_metric` or `expected_doc_type`

### T2.6 — Excel template file
**Owner:** Tech (Data Eng) **Status:** ✅ Done **Effort:** 0
**Depends on:** T2.2 **Standards applied:** ISO29500

Acceptance criteria
- [ ] Extend `scripts/generate_excel_template.py` to accept `--template commerce_logistics`
- [ ] Empty xlsx generated with sheets: products, sales, inventory, shipments
- [ ] Sample row in each sheet (so user sees expected format)

### T2.7 — Eval suite
**Owner:** Tech (QA) **Status:** ✅ Done (2026-05-17: 6/6 PASS) **Effort:** 0
**Depends on:** T2.1–T2.6 **Standards applied:** —

Acceptance criteria
- [ ] `tests/eval/commerce_logistics_eval.py` ≥80% accuracy on 10 questions
- [ ] Sample data needed: provide via `templates/commerce_logistics/sample_data.sql`

### T2.8 — Landing copy
**Owner:** Business (Marketing) **Status:** 🟡 Partial (template files exist; separate SEO page deferred) **Effort:** 0.5 day if SEO reopened
**Depends on:** — **Standards applied:** —

Acceptance criteria
- [ ] `templates/commerce_logistics/landing/hero.md` + `faq.md`
- [ ] Hero illustration: designer

---

## Template #3 — Real Estate & Services

**Status:** ✅ Template pack done; eval green. Separate SEO landing copy remains deferred with C6.5. Effort: 0 for product pack.

### T3.1 — schema.sql
**Owner:** Tech (Data Eng) **Status:** ✅ Done **Effort:** 0
**Standards applied:** IFRS15 (sales contracts)

Acceptance criteria
- [ ] `templates/real_estate_services/schema.sql` with tables per catalog §Template #3
- [ ] Handles 4 sub-segments (residential dev, hospitality, F&B, services) — initially common subset, allow override per tenant

### T3.2 — data_contract.py
**Owner:** Tech (Data Eng) **Status:** ✅ Done **Effort:** 0

Acceptance criteria (same pattern as T2.2)

### T3.3 — metrics.yml (12 KPIs)
**Owner:** Tech + SME **Status:** ✅ Done **Effort:** 0
**Standards applied:** STR (ADR, RevPAR, OCC), IFRS15

Acceptance criteria
- [ ] 12 KPIs per catalog §Template #3
- [ ] Hospitality KPIs use STR-standard formulas (cite definition in metric description)
- [ ] F&B same-store-sales-growth follows industry convention (CAGR over comparable stores ≥12 months old)

### T3.4 — Sample RAG corpus (6 docs)
**Owner:** Business (LLM-gen + SME) **Status:** ✅ Done **Effort:** 0

Acceptance criteria (same pattern as T2.4) — 6 docs per catalog list.

### T3.5 — starter_questions.json (10 Qs)
**Owner:** Business (Content) **Status:** ✅ Done **Effort:** 0

### T3.6 — Excel template
**Owner:** Tech **Status:** ✅ Done **Effort:** 0

Acceptance criteria
- [ ] Multi-segment selector — user picks sub-segment, gets relevant sheets only (residential / hospitality / F&B / services)
- [ ] Alternative: 4 separate xlsx files in `templates/real_estate_services/`

### T3.7 — Eval suite
**Owner:** Tech (QA) **Status:** ✅ Done (2026-05-17: 6/6 PASS) **Effort:** 0

### T3.8 — Landing copy
**Owner:** Business (Marketing) **Status:** 🟡 Partial / deferred with C6.5 **Effort:** 0.5 day if SEO reopened

---

# PART D — Cross-Cutting (X-tasks)

## X1 — CI/CD pipeline updates
**Owner:** Tech (DevOps) **Status:** 🟡 Partial (CI exists; Heavy eval not gated and currently red) **Effort:** 0.5 day
**Depends on:** —

Acceptance criteria
- [ ] GitHub Actions: lint + typecheck + pytest + npm test on every PR
- [ ] Auto-deploy `main` → Vercel prod (frontend) + GCP Cloud Run (backend)
- [ ] Branch protection: require passing CI + 1 review
- [ ] Required eval: `verify_demo_9q_local.py` passes 9/9 (CLAUDE.md gold standard)

## X2 — Observability tenant-scoped
**Owner:** Tech (Backend) **Status:** ✅ Done enough for v1 (Sentry tags/org context present; alert rules pending) **Effort:** 0
**Depends on:** C1.3

Acceptance criteria
- [ ] All logs include `org_id` in JSON structured log
- [ ] Metrics labels include `org_id` (Prometheus/Datadog later)
- [ ] Error tracking (Sentry) tags `org_id` so customer issues can be filtered

## X3 — Beta program with 3 friendly customers
**Owner:** Business (CS + PM) **Status:** ⚪ Not started / blocked by Heavy eval + legal + production smoke **Effort:** Ongoing
**Depends on:** F1–F6 functional

Acceptance criteria
- [ ] 3 customers signed (1 per industry: Heavy / Commerce / Real Estate)
- [ ] Weekly check-in calls (30 min) for 4 weeks
- [ ] Feedback log in `docs/beta-feedback/<customer>.md`
- [ ] At least 5 bugs filed + fixed; 3 UX improvements implemented

## X4 — Launch checklist
**Owner:** Business (PM) + Tech (Tech Lead) **Status:** 🟡 In progress (see Active P0 Queue) **Effort:** Ongoing review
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

# PART E — SMB Self-Serve Sprint (15 tasks · 6–8 weeks)

**Context:** Active sprint to launch 20+ SMB customers (full self-serve, including Luxta cơ khí chế tạo + B2B). Replaces Sequencing §Month 1–6 calendar as the immediate execution path. Resume the broader 6-month plan after soft launch (target: end of Tuần 8).

**Scope decisions vs full Fast Track plan:**
- ✅ **Keep:** Stripe live + webhook wiring, F1.5 email lifecycle (essential for self-serve), F2.3/F2.4 template UX (recovery from wrong choice), F3 polish (first-30-min experience), production deploy + monitoring
- ⏸ **Defer to post-launch:** Full Next.js C6 marketing site, F7 i18n EN, F8 public docs site, advanced UX in F3 (PK/FK mapping UI), 30-day trend chart in F6
- 🚫 **Skip for SMB:** Deep Track tasks (D1–D9 — separate budget), Marketplace template (Year 2)

**Effort summary:** ~20 engineering days + 1 week legal (parallel) = 6–8 calendar weeks with 1.5–2 engineers.

> **UI design spec:** Tất cả task có yếu tố visual (S8/S10/S12 + wizard refactor) reference **[05-ui-design-port-plan.md](05-ui-design-port-plan.md)** — file đó là source of truth cho design system tokens (palette/typography), landing page layout, onboarding 7-step flow, và 8 UI-x locked decisions (palette ORCA Navy, contact info, locale routing, v.v.). Sprint tasks dưới đây chỉ giữ phần **sprint-specific work** (backend wiring, infrastructure, sprint risks) — không duplicate UI detail.

## Status update (May 2026, after audit)

Per audit dated 2026-05-16 (file: `/Users/zik/.claude/plans/devs-th-c-hi-n-giggly-popcorn.md`) plus local verification on 2026-05-17, branch `v7-fast-track` is ahead of the original 6-month plan. Important correction vs audit: backend/frontend tests are now green, public Vite v1 exists, but Heavy Industry eval currently fails the 80% bar.

| Sprint dependency | Status | Notes |
|---|---|---|
| C1 multi-tenancy (S1, S5 need it) | ✅ Done | tenant_provisioner.py + RequestContext + 4/4 isolation tests pass |
| C2 backend auth (S1, S12 need it) | ✅ Done | JWT verifier + JWKS + Supabase wired |
| C3 Stripe billing scaffold (S1, S2, S3 need it) | ✅ Done in code | webhook route exists; live Stripe Clock scenarios still pending |
| C4 semantic layer (Luxta customization S14 need it) | ✅ Done | tenant overrides + multi-template loader |
| C5 hybrid fusion (S14 quality eval) | ✅ Done | 2026-05-17 hybrid eval 15/15 PASS; `gpt-4o-mini` model decision remains open |
| C7 compliance (S6 need privacy text, S7 need security headers) | ✅ Done backend; legal text TBD | PII module + cookie banner + security headers shipped |
| F1.1–F1.4 signup wizard (S12 needs page extraction) | ✅ Done | trong `WorkspaceSetupPanel.tsx` |
| F2.1 template cards (S8, S9, S10 extend) | ✅ Done | trong `WorkspaceSetupPanel.tsx:650–709` |
| F3.1 basic upload (S13 polishes) | ✅ Done | react-dropzone wired, sample corpus toggle, plan-limit check |
| F4 KPI editor (S14 customizations need this) | ✅ Done | full editor + auto-suggest + diff modal |
| F5 trial banner + read-only (S3 verify) | ✅ Done | TrialBanner.tsx + lockedReason logic |
| F6 usage dashboard + upgrade banner (no sprint task) | ✅ Done | UsageDashboard.tsx + UpgradeBanner.tsx |
| Templates #1/#2/#3 + evals (S14 uses #1 for Luxta) | 🟡 Mixed | Commerce 6/6, Real Estate 6/6, Hybrid 15/15; Heavy 4/6 and must be fixed |

**Current blockers before external pilot claims:** Heavy eval regression, legal sign-off, email lifecycle, and production smoke.

---

## Phase 1 — Critical path (Weeks 1–2, ~10 engineering days)

### S0 — Fix Heavy Industry eval regression
**Owner:** Tech (Backend + QA) **Status:** ✅ Done 2026-05-17 (6/6 PASS, all 4 template evals + hybrid 15/15 green) **Effort:** 0.5-1 day
**Depends on:** C4, T1.6 **Standards applied:** Goal-driven verification

Acceptance criteria
- [ ] `.venv/bin/python tests/eval/heavy_industry_eval.py` returns ≥80% PASS.
- [ ] The two current failures are understood, not papered over:
  - Q3 missing billing/AR columns: returned columns were `project_name`, `period`, `cost`, `cost_prev_month`, `cost_change_pct`.
  - Q4 missing cost columns: returned columns were `project_name`, `contract_progress`.
- [ ] If planner/SQL semantics change, bump `CACHE_KEY_VERSION` in `backend/cache.py`.
- [ ] Re-run `.venv/bin/python scripts/verify_demo_9q_local.py` → 9/9 PASS.
- [ ] Re-run Commerce, Real Estate, and Hybrid evals to confirm no cross-template regression.

How-to
1. Open `tests/eval/heavy_industry_eval.py` and inspect expected columns for Q3/Q4.
2. Trace planner path for those questions; confirm whether this is planner intent drift, template schema drift, or eval expectation drift.
3. Make the smallest semantic fix; do not weaken the eval unless PM/SME confirms the expected evidence is wrong.

### S1 — Wire Stripe webhook → main.py routes
**Owner:** Tech (Backend) **Status:** ✅ Done in code; live replay test pending **Effort:** 0.5 day for live verification
**Depends on:** C3.3 (handler exists in `backend/billing_webhooks.py`) **Standards applied:** PCI-DSS-A, OWASP-T10 #8

Acceptance criteria
- [ ] `POST /api/webhooks/stripe` route registered in `backend/main.py`
- [ ] Handler `billing_webhooks.handle_stripe_webhook` invoked
- [ ] Stripe-Signature verification working with live webhook secret (rejects unsigned + replayed)
- [ ] All 6 event types handled: `customer.subscription.created/updated/deleted`, `customer.subscription.trial_will_end`, `invoice.payment_failed`, `invoice.paid`
- [ ] Idempotency dedup via in-memory `_processed_event_ids` works (test: replay same event → no double-processing). Migrate to DB table if multi-process worker setup
- [ ] Audit log records every webhook event with `tenant_id`

How-to
1. Open [backend/main.py](../ptsc-chat-data/backend/main.py) — find existing `app.include_router` block
2. Import: `from billing_webhooks import handle_stripe_webhook`
3. Add route: `app.add_api_route("/api/webhooks/stripe", handle_stripe_webhook, methods=["POST"])`
4. Configure webhook URL in Stripe Dashboard: `https://api.<domain>/api/webhooks/stripe` + copy signing secret to `STRIPE_WEBHOOK_SECRET` env
5. Local dev test: `stripe listen --forward-to localhost:8000/api/webhooks/stripe`, then `stripe trigger customer.subscription.created`
6. Verify `org_store` updates `orgs.plan` correctly after each event type

### S2 — Create Stripe coupon "PILOT6MO"
**Owner:** Business (Finance/PM) **Status:** ✅ Done **Effort:** 30 min
**Depends on:** C3.1 (Stripe products in live mode) **Standards applied:** —

Acceptance criteria
- [x] Coupon created in Stripe Dashboard live mode
- [x] ID: `PILOT6MO`
- [x] Stripe webhook configured
- [ ] Redemption tracking sheet: link in `docs/runbook/billing.md`

How-to
1. Stripe Dashboard → Products → Coupons → "+ New coupon"
2. Set fields per AC above
3. Test in test mode first; verify `customer.subscription.created` webhook payload includes `discount` block
4. Switch to live mode, create same coupon
5. Document in runbook: who can hand out the code (PM only), max usage, expiry strategy

### S3 — End-to-end Stripe live test (5 scenarios)
**Owner:** Tech (Backend) + Business (PM) **Status:** ⚪ Not started / P0 before paid users **Effort:** 1 day
**Depends on:** S1, S2, C3.2 (Checkout integration) **Standards applied:** PCI-DSS-A

Acceptance criteria — all 5 scenarios pass in Stripe test mode using Stripe Clock:
- [ ] **Scenario A — Free pilot:** signup → enter `PILOT6MO` → Stripe creates subscription with discount → `org.plan` set correctly → fast-forward 6 months in Stripe Clock → auto-charges full price
- [ ] **Scenario B — Paid trial:** signup (no code) → 14-day trial active → add card on day 13 → Stripe activates subscription → `org.plan` transitions `trial → active`
- [ ] **Scenario C — Trial without card:** signup → 14-day trial → no card added → Day 14 trigger → `org.plan = trial_ended` → read-only mode active (verify F5.2 lock)
- [ ] **Scenario D — Payment fails:** card declines → dunning email triggers → 3 retries over 7 days → `org.plan = past_due` → eventually `canceled`
- [ ] **Scenario E — Cancellation:** customer cancels via Customer Portal → `cancel_at_period_end = true` → at period end, transitions to `canceled` → grace period (7 days read-only) → `suspended`
- [ ] All 5 scenarios documented in `docs/runbook/billing-test-plan.md` with screenshots
- [ ] Demo gold standard `python scripts/verify_demo_9q_local.py` still 9/9 PASS

How-to
1. Stripe Dashboard → switch to Test mode
2. Use Stripe test cards: `4242 4242 4242 4242` (success), `4000 0000 0000 0341` (always decline)
3. Use Stripe Clock for time-advance simulation
4. Run each scenario, capture screenshots, document in runbook
5. **Switch to live mode only after all 5 pass.** Do a $0.01 sanity transaction in live mode before announcing.

### S4 — Triage 27 backend test failures
**Owner:** Tech (Backend) **Status:** ✅ Done (2026-05-17: 696 passed, 23 skipped) **Effort:** 0
**Depends on:** — **Standards applied:** —

Acceptance criteria
- [ ] Run `pytest tests/backend -q --tb=short` → identify each failing test
- [ ] For each failure, classify: **(a)** endpoint not yet wired in main.py, **(b)** test obsolete after refactor, **(c)** actual bug
- [ ] Category (a): wire endpoint into `main.py` routes; verify pass
- [ ] Category (b): delete test (or refactor) with commit message explaining why
- [ ] Category (c): file bug in tracker, fix, verify pass
- [ ] After triage: 528/528 pass OR remaining failures have `pytest.mark.xfail(reason="...")` with documented reason
- [ ] CI gate updated: PR cannot merge with red tests; remove any `--ignore` or `-k "not failing"` flags hiding failures
- [ ] Verify `python scripts/verify_demo_9q_local.py` still passes 9/9

How-to
1. `pytest tests/backend -q --tb=short 2>&1 | tee /tmp/test-failures.txt`
2. Grep failures: `grep "FAILED" /tmp/test-failures.txt` — known clusters: `test_auth_status_accepts_hybrid_bearer_token`, `test_org_definitions_follow_template_and_persist_overrides`, `test_billing_*`, `test_plan_enforcement`
3. For each: read test, understand intent, check if production code path exists in source
4. Most failures are likely category (a) — finish the wiring (S1 covers Stripe; do same for auth_status, org_definitions, plan_enforcement endpoints)

### S5 — Production deploy infrastructure
**Owner:** Tech (DevOps) **Status:** ✅ Done **Effort:** 1 day
**Depends on:** Open Decision #1 (domain name resolved) **Standards applied:** SOC2 CC7.1, ISO27001 A.12.6

Acceptance criteria
- [x] Domain: `orca.thegeng.com` (frontend), `api.orca.thegeng.com` (backend)
- [x] Production Postgres — Supabase ✅
- [x] Redis ✅
- [x] Backend deployed on Railway ✅
- [x] Frontend live on `orca.thegeng.com` ✅
- [x] Health check `GET api.orca.thegeng.com/api/health` → 200 ✅
- [ ] Smoke test: provision test tenant, run 1 query end-to-end (chạy sau khi Sentry DSN + auth config xong)

How-to
1. Cloud SQL: PostgreSQL 16, private IP, automated backups (retention 7 days), enable PITR
2. Run all DB migrations against production: `infra/postgres/init/*.sql` in order (the 005 multi-tenant cols migration must run)
3. GCP Cloud Run: deploy backend image with env vars from Secret Manager
4. Vercel: production env vars (`VITE_API_BASE_URL=https://api.<domain>`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`)
5. DNS: A/CNAME records per subdomain; verify SSL auto-provisioned (Vercel + Cloud Run handle this)
6. `curl https://api.<domain>/api/health` → 200

### S6 — Privacy Policy + ToS + DPA publish
**Owner:** Business (Legal counsel + PM) **Status:** 🟡 Drafts published; legal sign-off pending **Effort:** 1 week calendar
**Depends on:** — **Standards applied:** NĐ13, GDPR-A17, GDPR-A20

Acceptance criteria
- [ ] Privacy Policy covers NĐ13 Art.9 user rights (access, rectification, erasure, portability) + categories of data, purposes, retention
- [ ] ToS covers SaaS standard: uptime targets (default 99.5%), liability cap (12-month fee cap), IP ownership, termination terms, governing law VN, dispute resolution forum (recommend VIAC)
- [ ] DPA template ready for B2B customers requesting one (most VN SMB won't ask but enterprise will)
- [ ] All published at `/privacy`, `/terms`, `/dpa`, `/cookies` on production domain
- [ ] Footer links from all public + auth pages
- [ ] VN-licensed legal counsel sign-off (PDF stored in legal vault — proof of professional review)
- [ ] Bilingual VN + EN published (VN authoritative; EN for international customers later)

How-to
1. Engage VN-licensed firm — recommend LNT & Partners, Vilaf, or YKVN
2. Brief: SaaS B2B, Vietnamese language, processes business data uploaded by customers (not consumer PII focused)
3. Budget: 30–80M VND for templates
4. Legal turnaround typically 2 weeks — start NOW even if other tasks are sprint week 4
5. Publish as MDX/markdown pages in frontend repo

### S7 — Sentry + uptime monitoring
**Owner:** Tech (DevOps) **Status:** ✅ Done **Effort:** 0.5 day
**Depends on:** S5 (production deployed) **Standards applied:** SOC2 CC7.2

Acceptance criteria
- [x] Sentry installed: backend (`sentry-sdk[fastapi]`) + frontend (`@sentry/react`)
- [x] Both tag events with `org_id` from `request_context` for tenant filtering
- [x] Production-only DSN (env-gated)
- [x] UptimeRobot monitoring `api.orca.thegeng.com/api/health` ✅
- [ ] Sentry alert rules configured (5xx spike → notify) — pending Sentry DSN wired to Railway env
- [ ] Status page — deferred post-launch

How-to
1. sentry.io: create 2 projects (backend, frontend), get DSNs
2. Backend: add `sentry-sdk[fastapi]` to requirements; init in `main.py` startup with `before_send` hook adding `org_id` tag
3. Frontend: `npm install @sentry/react`; init in `main.tsx`; call `Sentry.setUser({ org_id })` after auth
4. UptimeRobot: HTTP monitor for `/api/health`, 1-min interval, alert via email + webhook to Slack
5. Status page: register components, test incident creation flow

### S8 — F2.3 template preview modal (minimal)
**Owner:** Tech (Frontend) **Status:** ✅ Done **Effort:** 1 day
**Depends on:** F2.1 (template cards exist) + **[05 Phase 1](05-ui-design-port-plan.md#phase-1--design-system-extraction-1-day)** (design tokens applied) **Standards applied:** WCAG

Acceptance criteria
- [ ] Each template card has `[Preview]` button alongside "Use this template"
- [ ] Modal content + visual fidelity per **[05 P3.3](05-ui-design-port-plan.md#p33--apply-visual-tokens-to-existing-step-components)** (template step visual spec from `onboarding.jsx:242-280 StepTemplate`)
- [ ] Functional requirements: full KPI list (12–13), full 10 starter questions, list of corpus docs với link xem full text
- [ ] Modal closeable X / ESC / backdrop click; focus trap implemented
- [ ] "Use this template" CTA in modal triggers same ingestion as card-level button
- [ ] Lazy-load: content fetched only when modal opens

How-to
1. Create `frontend/src/components/TemplatePreviewModal.tsx` (~150 LOC)
2. Reuse modal pattern from F4.4 diff modal (`WorkspaceSetupPanel.tsx:1129-1221`)
3. Fetch from existing `/api/templates/{slug}` endpoint
4. Schema visualization deferred (text-only v1)

### S9 — F2.4 switch template flow
**Owner:** Tech (Frontend + Backend) **Status:** ✅ Done — backend mode=fresh/keep + SwitchTemplateModal wired **Effort:** 1 day
**Depends on:** F2.2 (template ingestion endpoint) **Standards applied:** —

Acceptance criteria
- [ ] Settings page route `/dashboard/settings/template` (admin role only — gated via existing role check)
- [ ] Page shows current template + "Change template" button
- [ ] Click → modal warning: "Schema mới có thể không tương thích với data đã upload"
- [ ] 2 radio options: **"Keep my data (advanced)"** / **"Start fresh (recommended)"**
- [ ] Confirmation requires typing the org slug (prevent accidental clicks)
- [ ] Backend `POST /api/orgs/{org_id}/template` extended with `mode: "fresh" | "keep"`
- [ ] **"fresh" mode:** drop schema → re-provision (`provision_tenant`) → re-ingest selected template → preserve `users`, `org_members`, `orgs.stripe_customer_id`, `feedback`
- [ ] **"keep" mode:** swap `metrics.yml` + sample_corpus only; warn user about likely query failures
- [ ] Audit log records change with old + new template

How-to
1. Frontend: new route + settings page (~80 LOC)
2. Backend: extend existing endpoint logic in `main.py` template handler
3. Test: provision tenant with Heavy → run 1 query → switch to Commerce (fresh) → verify clean state
4. Test: provision tenant with Heavy → switch to Commerce (keep) → verify warning shown

### S10 — Financial card "⚠ Regulated" badge + contact-sales modal
**Owner:** Tech (Frontend) **Status:** ✅ Done — REGULATED_SLUGS, badge, ContactSalesModal với đúng contact info **Effort:** 0.5 day
**Depends on:** F2.1 **Standards applied:** NĐ13 (sensitive data routing)

Apply on **2 surfaces:**
1. **Landing page** Industries section → covered by [05 P2.3](05-ui-design-port-plan.md#p23--landingpage-with-6-sections) (executed via S12)
2. **Onboarding wizard** template selection step (this task)

Acceptance criteria
- [ ] Financial card (wizard) shows badge: **"⚠ Regulated — Contact sales for production use"**
- [ ] Click "Use this template" on Financial → modal: "Industry này cần triển khai Enterprise. [Contact sales]"
- [ ] **Contact info per [05 UI-5 locked decision](05-ui-design-port-plan.md#locked-decisions-pm-approved-2026-05-16):** Email `brian.nguyen@thegeng.com` · Phone `+84 347 670 303` (mailto + tel links)
- [ ] Sandbox escape: if user proceeds, uploads auto-tagged `sensitive=true` + PII masking enforced
- [ ] Production data upload blocked for `org.industry == 'financial_services' AND org.plan != 'enterprise'`
- [ ] Consistent visual + copy with landing page Financial card (S12 / file 05)

How-to
1. Add `regulated: boolean` field to template metadata — `templates/<slug>/metadata.json` or hardcoded list in frontend
2. Frontend: render badge + intercept "Use this template" click on Financial card → modal with contact links
3. Backend: enforce sandbox mode in template ingestion endpoint

---

## Phase 2 — Self-serve enablers (Weeks 3–4, ~10 engineering days)

### S11 — F1.5 Email lifecycle (welcome + 4 lifecycle emails)
**Owner:** Business (Marketing copy) + Tech (Backend) **Status:** ✅ Code done 2026-05-18 (commits cccd9ea + 3bc3fb2 + fd5a82a). Welcome triggers after email-verified; 5 templates (welcome/day3/day7/day11/day14) + 2 pilot lifecycle templates; Inngest cron `daily_email_lifecycle` + `daily_pilot_expiration`; `/api/users/me/unsubscribe` (CAN-SPAM one-click); audit-logged. **Anh chờ làm:** Resend DNS verification + INNGEST_SIGNING_KEY in Railway env. **Effort:** 3 days
**Depends on:** C2.1 (Supabase auth), F1.4 (plan selection wired) **Standards applied:** CAN-SPAM, Luật Quảng cáo Art.7, NĐ13

Acceptance criteria
- [ ] Resend account created, domain verified (DKIM, SPF, DMARC records on `<domain>`), API key in production secrets
- [ ] 5 email templates designed and approved by marketing:
  - **Welcome** (immediate after email verify): brand intro + "Get started in 30 seconds" CTA + link to first walkthrough video (S15)
  - **Day 3:** "Đã thử query đầu chưa?" + 3 starter questions specific to selected industry template + link to docs
  - **Day 7:** usage stats (queries run, time saved) + ROI estimate + upgrade nudge (**skip if `org.discount_code == 'PILOT6MO'`**)
  - **Day 11:** "Trial kết thúc sau 3 ngày" + Add Payment Method CTA (skip if pilot)
  - **Day 14:** "Trial đã kết thúc" + read-only mode notice + upgrade CTA + 1-question cancel-reason survey (skip if pilot)
- [ ] All emails include: unsubscribe link (CAN-SPAM + Luật QC Art.7), physical sender address, clear sender identification
- [ ] Triggered by Inngest cron job (daily) querying `orgs.created_at + N days`
- [ ] Free pilot orgs (discount applied) skip Day 11 + Day 14 (still get Welcome, Day 3, Day 7)
- [ ] Unsubscribe writes `users.marketing_opt_in = false`; transactional emails (password reset, billing) still sent regardless
- [ ] Unit tests: each template renders correctly, send dry-run works, opt-out respected

How-to
1. Sign up resend.com, verify `<domain>` (add DNS records)
2. Sign up inngest.com (free tier OK for MVP)
3. Marketing writes copy in `templates/emails/{welcome,day3,day7,day11,day14}.md` (markdown source for review/edit)
4. Tech: new file `backend/notifications.py` (~120 LOC) wraps Resend SDK with typed function per template
5. Inngest function `daily_email_lifecycle` in `backend/jobs/email_lifecycle.py`: query orgs by `created_at` age, send appropriate template, log to audit_log
6. Test: create test org with backdated `created_at`, manually trigger Inngest function, verify email arrives
7. A/B test 2 subject line variants per email at launch (PostHog feature flag if available, otherwise random 50/50 split)

### S12 — Public signup page (extend Vite app) — execute per file 05
**Owner:** Tech (Frontend) **Status:** ✅ Done — routes, landing, pricing, signup, robots.txt, sitemap.xml **Effort:** 3 days (P1 1d + P2 2d)
**Depends on:** C2.3 (LoginPage exists) **Standards applied:** WCAG, SEO basics

→ **Full spec in [05-ui-design-port-plan.md](05-ui-design-port-plan.md)** — execute Phase 1 (design system extraction) + Phase 2 (landing/pricing/signup pages). All hero copy, layout, sections, contact info, locale routing, mobile fallback đã được lock trong file 05 (8 UI-x decisions).

Sprint-specific deliverables (verification only — design + copy in file 05):
- [x] [05 Phase 1](05-ui-design-port-plan.md#phase-1--design-system-extraction-1-day) complete: design tokens in `tailwind.config.js`, Google Fonts loaded, logo replaced
- [x] [05 Phase 2](05-ui-design-port-plan.md#phase-2--landing-page-sprint-s12-2-days) complete: `/`, `/signup`, `/pricing` accessible without auth
- [x] Redirect to `/dashboard` if already logged in
- [x] Sitemap.xml + robots.txt present in `frontend/public/`
- [ ] Vercel `vercel.json`: security headers + cache headers for static assets (deferred — nginx config handles in Docker deploy)
- [ ] PR caveat: Vite SSR limited → Lighthouse SEO will be lower than Next.js. Full SEO blocked on C6 (deferred post-launch)

Nothing else here — open file 05 for exact tasks.

### S13 — F3 upload wizard polish
**Owner:** Tech (Frontend) **Status:** ✅ Done — react-dropzone, sample corpus toggle, plan-limit check **Effort:** 2 days
**Depends on:** F3.1 (basic input exists) **Standards applied:** WCAG, ISO29500

Acceptance criteria
- [ ] Replace basic `<input type="file">` with `react-dropzone` drag-drop area
- [ ] Per-file progress bar during upload (use upload XHR progress event)
- [ ] **Plan limit check before upload starts** (not after — avoid wasted bandwidth) — show inline error if exceeded
- [ ] Error report enhanced: row numbers shown per error, fix suggestions for common cases ("Try YYYY-MM-DD for dates", "Column 'value' must be numeric, found '12,500.00' — check decimal separator")
- [ ] **"Use sample data" toggle button** (loads `templates/<industry>/sample_data.sql` server-side — instant productivity for users without Excel ready)
- [ ] WCAG: keyboard navigable (tab to dropzone, Space/Enter to open file picker), screen reader announces upload progress

How-to
1. `npm install react-dropzone` in frontend
2. Refactor F3.1 component in `WorkspaceSetupPanel.tsx:711–791` to use Dropzone API
3. Backend: new endpoint `POST /api/orgs/{org_id}/sample-data` to load sample_data.sql for current template
4. Improve error messages from `data_uploader.py` validators — add `suggested_fix` field to validation result
5. Test with screen reader (VoiceOver on macOS)

### S14 — Pilot data smoke test với Luxta
**Owner:** Tech (Backend) + Business (CSM with Luxta) **Status:** ⚪ Not started; wait for Heavy eval fix for external-facing run **Effort:** 1 day
**Depends on:** S5 (production deployed), F4 (KPI editor — done) **Standards applied:** —

Acceptance criteria
- [ ] Sample 1 quarter data from Luxta obtained (anonymized acceptable: customer names → C001..C0NN, project names → P001..P0NN)
- [ ] Data uploaded to Heavy Industry template via F3 upload wizard (S13 polish welcome but not strictly required)
- [ ] Run all 10 starter questions + 5 hybrid questions → ≥80% accuracy on intent + correct numbers (verified manually by Luxta data team rep)
- [ ] Identify gaps: which custom KPIs missing? (likely candidates: OEE, defect_rate, lead_time, on_hand_inventory). Which column descriptions need adjustment for cơ khí specifics?
- [ ] Customizations added via F4 KPI editor (no code change) — verify they work end-to-end
- [ ] Document customizations + lessons in `docs/customers/luxta-onboarding-notes.md` (anonymized)
- [ ] Decision: stay on Heavy Industry template OR open ticket to build "Mechanical Manufacturing" sub-template

How-to
1. Schedule call with Luxta data team — request 1 quarter (Q1 2026) of: orders/projects, billing/invoices, customer master, BOM/cost ledger
2. Anonymize before upload (script in `scripts/anonymize_pilot_data.py` if not exists yet — write 1-time)
3. Map Luxta columns → Heavy Industry schema (manual mapping; in production this would be F3.2 schema preview)
4. Provision tenant `org_luxta_pilot`, upload, run questions, log accuracy
5. Add custom KPIs via UI: OEE = (planned_runtime - downtime) / planned_runtime; defect_rate = defects / total_produced; lead_time = ship_date - order_date
6. Test custom KPIs with hybrid questions

### S15 — 5 walkthrough videos (≤90 seconds each)
**Owner:** Business (Marketing + CSM) **Status:** ⚪ Not started **Effort:** 2 days
**Depends on:** S5 (production accessible for screen recording) **Standards applied:** WCAG (transcripts)

Acceptance criteria
- [ ] 5 videos recorded, edited, uploaded:
  - **1. Signup + first 30 seconds** — from landing page click to first query rendered
  - **2. Choose template + customize** — template selection + F4 KPI editor walkthrough
  - **3. Upload Excel + first query** — drag-drop, validation pass, ask question
  - **4. KPI editor walkthrough** — adding a custom KPI, editing description, seeing it in answers
  - **5. Invite team** — admin invites analyst, role permissions
- [ ] Each ≤90 seconds, VN voiceover, EN subtitles (auto-generated then human-edited)
- [ ] Hosted on Loom or YouTube (unlisted) — share link embeddable
- [ ] Transcripts published as accessible HTML (WCAG: video alternative for users who can't hear/see)
- [ ] Embedded in Welcome email (S11) and dashboard onboarding tooltips
- [ ] Reviewed by 2 internal viewers before publish — ensure clarity for users new to BI tools

How-to
1. Use Tella or Loom for screen recording with built-in editing
2. Voiceover: ElevenLabs VN voice (~$5/video) OR hire VN voice artist via Voices.com (~$200/video full edit)
3. Captions: YouTube auto-generates VN, then human-edit; export EN translation
4. Add to F8.1 docs site once C6 launches (post-sprint)

---

## Phase 3 — Soft launch (Weeks 5–6)

Not engineering tasks — business execution checklist:

- [ ] **Tuần 5 Day 1:** Luxta live on production with `PILOT6MO` code; CSM does 1-hour walkthrough call
- [ ] **Tuần 5 Day 3:** Onboard 2nd design partner (industry: Heavy Industry or Commerce)
- [ ] **Tuần 5 Day 5:** Daily standup review of Sentry alerts + Stripe webhook health
- [ ] **Tuần 6:** Recruit 5–10 more SMB pilots through warm channels; mix of paid + free codes
- [ ] **End of Tuần 6:** Activation rate ≥60% (defined: ≥5 queries in week 1) — if below, debug onboarding friction

## Phase 4 — Scale (Weeks 7–8)

- [ ] Recruit to 20+ paying or piloting customers
- [ ] Iterate based on Sentry data + customer feedback (collect via in-app NPS prompt at Day 14)
- [ ] **Begin C6 marketing site work** — at this point self-serve growth requires SEO traffic, justifies Next.js investment
- [ ] Retrospective: what worked, what didn't, plan next sprint (likely Deep Track foundations OR Fast Track v2 features)

---

## Sprint risks (specific to 20+ self-serve)

1. **Test gate drift** — backend/frontend are green on 2026-05-17, but Heavy eval is red and CI currently gates Commerce/Real Estate only. Fix S0 and add Heavy eval back to CI before external claims.

2. **Tenant isolation under load** — `test_tenant_isolation` only has 4 tests. With 20+ concurrent tenants, race conditions in `postgres_pool.acquire(org_id)` `SET search_path` could leak data. **Add load test (Locust/k6 with 50 concurrent users → assert 0 cross-tenant leak)** before Tuần 5 Luxta go-live.

3. **Demo DB vs production DB confusion** — `mock_data.init_db` no-op when DB exists (per CLAUDE.md). Production must use `provision_tenant` per org, never seed mock data. Add a hard runtime check: refuse to start if `DATA_CONNECTOR=postgres` AND `mock_data` import attempted.

4. **Customer support flow unspecified** — bugs from 20+ customers go where? Setup `support@<domain>` → Help Scout (1 day). Establish triage SLA: <8 business hours first response.

5. **No on-call rotation** — Stripe webhook fail at 3am → who responds? Setup PagerDuty (or minimum: Sentry alert → Telegram channel monitored by 1 person).

6. **`gpt-4o-mini` fusion accuracy** — Vietnamese narrative quality with real SMB data unverified. Before Luxta go-live (S14), test 20 hybrid questions through both `gpt-4o-mini` and `gpt-4o` on Luxta data; if mini scores <80% on Luxta-specific scenarios, switch to `gpt-4o` for fusion only (cost ~10× higher but quality matters for retention).

7. **Promo code abuse** — `PILOT6MO` capped at 20 redemptions but no email-domain restriction. Risk: someone shares code on Reddit. Mitigation: max_redemptions hard limit at Stripe + manual review of redemptions weekly.

---

## Sprint open decisions

| # | Decision | Default | Owner | Deadline |
|---|---|---|---|---|
| S-D1 | Final domain name | ✅ `orca.thegeng.com` public + `api.orca.thegeng.com` backend | PM | Done |
| S-D2 | Stripe pilot code amount + duration | `PILOT6MO` (100% off, 6 months, 20 redemptions) | Finance | Tuần 1 Day 1 |
| S-D3 | OpenAI monthly spend cap (production) | $500/mo to start, alert at $400 | PM + Tech Lead | Tuần 1 Day 2 |
| S-D4 | On-call escalation channel | Telegram channel monitored by Tech Lead | Tech Lead | Tuần 1 Day 5 |
| S-D5 | Help desk vendor | Help Scout free trial → decide after 1 month | CSM | Tuần 2 Day 1 |
| S-D6 | Legal counsel for S6 | LNT & Partners (recommended) | PM | Tuần 1 Day 3 — decision blocks S6 timeline |
| S-D7 | `gpt-4o-mini` vs `gpt-4o` for fusion | mini for now; switch if Luxta eval <80% (S14) | Tech Lead | Tuần 4 Day 5 (post-S14) |
| S-D8 | If Heavy Industry template doesn't fit Luxta, build "Mechanical Manufacturing" sub-template? | Stay on Heavy + customize via F4 | Tech Lead + CSM | Tuần 4 Day 5 (post-S14) |
| S-D9 | Is Heavy eval regression a hard blocker for Luxta external pilot? | Yes for external claims; internal smoke can continue | PM + Tech Lead | Before S14 |
| S-D10 | Continue Vite public v1 or reopen Next.js now? | Continue Vite through pilots | PM + Frontend Lead | Before new C6 work |

---

# PART F — Control Plane Foundation Backlog (Year 1 additions)

These tasks are added after the 2026-05-17 north-star update. They map directly to `Commercialization Strategy.md` Year 1 priorities and should be planned alongside Part E.

## F-SEM — Enterprise Semantic Registry v1

### F-SEM.1 — Semantic release gate
**Owner:** Tech Lead + PM/SME **Status:** ✅ Done 2026-05-17. CI matrix includes heavy_industry + hybrid eval + schema-sync-check; PR template w/ semantic-change checklist; `docs/CI_SEMANTIC_GATE.md` motivation doc. **Effort:** 0.5 day
**Moat:** Enterprise Semantic Graph

Acceptance criteria
- [ ] PR checklist updated: any planner/SQL/KPI/template/cache semantic change must run demo 9Q + affected template eval.
- [ ] CI template eval matrix includes Heavy Industry again after S0 is fixed.
- [ ] `CACHE_KEY_VERSION` bump is explicitly checked when planner/SQL/KPI semantics change.
- [ ] PM/SME approval required before changing metric formulas, grain, or source table semantics.

### F-SEM.2 — Approved metric registry fields
**Owner:** Tech (Backend) + PM/SME **Status:** ✅ Done 2026-05-18 (commits 787f1f7 + 0ef3dba) **Effort:** 1 day + 1 day backfill (F-SEM.2b)
**Moat:** Enterprise Semantic Graph

**PM-5 Decision (2026-05-18):** Semantic approval owner = **Brian Nguyen (PM)** for template defaults; customer admin for tenant-level overrides.

Acceptance criteria
- [x] Each metric definition supports: owner, approval status, version, formula, grain, aliases, **source tables**, and last reviewed date — 71/71 metrics (59 legacy + 12 mech_mfg) carry full F-SEM.2 fields
- [x] Tenant overrides show who approved the override and when — Migration 013 adds `approved_by/approved_at` to `tenant_semantic_overrides`, persisted via `update_org_definitions`
- [x] UI makes "template default vs customer override" visible without requiring raw YAML — MetricEditor diff badge
- [x] `source_tables` backfilled for all 59 legacy metrics via `scripts/extract_source_tables.py` (idempotent, re-run produces 0-diff)
- Approval owner: template defaults → `brian.nguyen@thegeng.com`; tenant overrides → customer admin user_id

## F-GOV — Governance Runtime v1

### F-GOV.1 — Production governance smoke suite
**Owner:** Tech Lead + DevOps **Status:** ✅ Done 2026-05-17 (baseline 13/13 lock) **Effort:** 1 day
**Moat:** AI Governance Runtime

Acceptance criteria
- [x] One production/staging test tenant runs full flow: signup/auth, template apply, data import, query, feedback, export, delete, audit prune — 13/13 PASS
- [x] Audit log has tenant_id/user/action/source for every step (migration 014 added missing audit_log columns)
- [x] Role restrictions verified: non-admin cannot export/delete (orgs.py:441 lowercase normalization fix)
- [x] Stripe webhook replay does not double-apply state (in-memory `_processed_event_ids` dedup)
- [x] Results captured in `docs/runbook/production-smoke-2026-05-17.md` (baseline history table 2026-05-17 → 2026-05-18 13/13)

### F-GOV.2 — Tenant isolation load test
**Owner:** Tech (Backend/QA) **Status:** ✅ Done 2026-05-18 (commit f7861a4) **Effort:** 1 day
**Moat:** AI Governance Runtime

Acceptance criteria
- [x] 50 concurrent simulated workers (10 per tenant × 5 tenants) × 200 ops = 1000 total ops per surface
- [x] Assertions cover 5 surfaces: query cache, audit log, semantic SQL cache, RAG, usage counters — 0 cross-tenant leakage
- [x] Runbook `docs/runbook/load-test-2026-05-18.md` with reproduction command + expected output
- [x] Gated by `pytest.mark.load` — excluded from default CI, run via `pytest tests/load -m load -v`. RAG surface graceful skip if `OPENAI_API_KEY` not set

## F-CONN — Connector Runtime v1

### F-CONN.1 — Connector priority decision
**Owner:** PM + Tech Lead **Status:** ✅ Decided 2026-05-18 **Effort:** 1 hour
**Moat:** Interoperability / Control Plane

**PM-3 Decision (2026-05-18):** Document connectors for Year 1: **SharePoint + Google Drive** (DB connector deferred). DB connectors (SQL Server, MISA, Bravo) pushed to Year 2.

Acceptance criteria
- [x] Document connectors chosen: SharePoint (MS Graph OAuth2) + Google Drive (Drive API v3 OAuth2)
- [x] DB connector deferred to Year 2 — not enough pilot demand to justify auth complexity
- [x] Implementation tracked under F-CONN.2 (stubs) → Year 2 for production OAuth

### F-CONN.2 — Connector contract interface
**Owner:** Tech (Backend) **Status:** ✅ Done 2026-05-18 (commits 1577a98 + 3d22d6a) **Effort:** 1-2 days
**Moat:** Connector Runtime

Acceptance criteria
- [x] `ConnectorBase` ABC defines `test_connection / introspect / list_documents / fetch / audit_action` — 5-method lifecycle
- [x] `ExcelConnector` reference implementation passing contract tests (CTO inline fix for `introspect/fetch` return shape)
- [x] `SharePointConnector` + `GoogleDriveConnector` stubs raise `NotImplementedError` for production OAuth (deferred until first pilot needs)
- [x] ADR-016 documents design + planned MS Graph / Drive API v3 OAuth integration
- [x] All connectors must call `audit_action()` on every access — enforced via base class default + RBAC propagation

## F-TRUST — Trust Layer v1

### F-TRUST.1 — Evidence package response contract
**Owner:** Tech (Backend + Frontend) + PM **Status:** ✅ Done 2026-05-18 (commit ee5522f) **Effort:** 2 days
**Moat:** Trust & Verifiability

Acceptance criteria
- [x] `EvidencePackage` Pydantic model with 8 fields: sources, sql_lineage, rag_chunks, confidence, reproducibility_token, policy_status, cache_key_version, generated_at
- [x] `QueryResponse.evidence: Optional[EvidencePackage]` wired into all 3 paths (SQL/RAG/direct) in `_query_pipeline.py`
- [x] `EvidenceCard.tsx` UI: collapsible card with sources + SQL lineage + confidence bar + token copy-to-clipboard, VN copy, low-confidence amber warning
- [x] Audit log linkable via `evidence_token` (= `reproducibility_token`) → answer ↔ SQL ↔ RAG docs ↔ semantic version
- [x] `CACHE_KEY_VERSION` bumped `sql-v23-mech-mfg` → `sql-v24-evidence`
- [x] 11 backend tests cover deterministic reproducibility, confidence tiers (SQL=1.0, RAG=0.7, direct=0.5), serialization

### F-TRUST.2 — Fusion model policy
**Owner:** Tech Lead + PM **Status:** 🟡 Provisional doc, awaiting real run **Effort:** 0.5 day
**Moat:** Trust & Verifiability

Acceptance criteria
- [x] Comparison script `scripts/compare_fusion_models.py` ready (20 VN hybrid questions matrix)
- [x] Provisional policy doc `docs/decisions/fusion-model-policy.md` (default `gpt-4o-mini`, upgrade trigger documented)
- [ ] Run with real `OPENAI_API_KEY` → finalize numbers — anh chạy tay 0.5 ngày
- [ ] Update doc with measured accuracy / Vietnamese narrative quality / latency / cost per model

## F-AGENT — Agent Capability Registry v0

### F-AGENT.1 — Registry schema spike
**Owner:** Tech Lead + PM **Status:** ✅ Done 2026-05-17 (ADR-014) **Effort:** 1 day
**Moat:** AI Identity & Capability Registry

Acceptance criteria
- [x] Schema drafted in ADR-014: hybrid YAML (`templates/_shared/capabilities.yml`) + in-memory dict
- [x] 5 ORCA capabilities mapped: `orca.query` / `orca.rag.search` / `orca.semantic.lookup` / `orca.data.import` / `orca.org.export`
- [x] Per-capability fields: name, owner, purpose, permissions, restrictions, reliability_score, cost_profile, audit_history_ref
- [x] No runtime orchestration in Year 1 — inventory + governance foundation only (matches scope)

## F-MCP — MCP Gateway v0/v1

### F-MCP.1 — Gateway architecture spike + prototype
**Owner:** Tech Lead **Status:** ✅ Done 2026-05-18 (commits 2fd0ee3 — Option A prototype, feature-flagged) **Effort:** 1-2 days
**Moat:** Cross-Agent Orchestration

**PM-4 Decision (2026-05-18):** Option A — Year 1 prototype shipped with `MCP_GATEWAY_ENABLED=false` default. Develop song song launch.

Acceptance criteria
- [x] ADR-015 documents HTTP MCP transport + JWT/scope/audit/PII-mask pipeline
- [x] 3 governed tools shipped: `orca.query`, `orca.rag.search`, `orca.semantic.lookup`
- [x] Sub-app mount conditional at `/mcp/v1/` (gated by `MCP_GATEWAY_ENABLED`)
- [x] Auth: scoped JWT verified via `AUTH_JWT_SECRET`, scope check, 401/403/404 paths
- [x] PII masking on response rows (NĐ13/P3 compliance)
- [x] Audit log per tool call (`action='mcp.<tool>'`, `source='mcp_gateway'`)
- [x] `scripts/issue_mcp_token.py` admin CLI for manual JWT issuance
- [x] 20 tests cover registry / endpoint / dispatch / PII masking

## F-GTM — Fast Track Funnel Completion

### F-GTM.1 — Email lifecycle implementation
**Owner:** Business (Marketing) + Tech (Backend) **Status:** ✅ Code done 2026-05-18; operational setup pending **Effort:** 3 days
**Moat:** Commercial execution / Institutional Memory

Acceptance criteria
- [x] Same as F1.5/S11 — 5 lifecycle templates (welcome/day3/day7/day11/day14) + 2 pilot lifecycle (pilot_ending/pilot_ended)
- [x] Email events audit-logged (`action='email.<template>'`) → institutional memory ready
- [x] Inngest cron `daily_email_lifecycle` + `daily_pilot_expiration` (9am UTC)
- [x] HMAC-signed one-click unsubscribe (`/api/users/me/unsubscribe`, CAN-SPAM + RFC 8058)
- [x] Pilot orgs (`discount_code='PILOT6MO'`) skip Day 11/14 + Day 11 card-block bypass
- [x] Welcome triggered after email-verified (Supabase JWT `email_verified` claim), idempotent via `org_members.welcome_email_sent_at`
- [ ] **Anh setup:** Resend DNS (DKIM/SPF/DMARC for `orca.thegeng.com`) + `RESEND_API_KEY` + `INNGEST_SIGNING_KEY` in Railway env

### F-GTM.2 — Website path ratification
**Owner:** PM + Frontend Lead **Status:** ✅ Decided 2026-05-18 **Effort:** 30 min
**Moat:** Focus / Avoid UI distraction

**S-D10 Decision (2026-05-18):** Continue Vite public v1 through pilot launch. C6.2/C6.5/C6.6/C6.7 deferred. Review trigger: after 20+ pilots OR when SEO becomes a top-3 growth bottleneck.

Acceptance criteria
- [x] PM decision recorded: **Continue Vite v1** through pilot launch
- [x] C6.2 (Next.js scaffold), C6.5 (SEO pages), C6.6 (blog), C6.7 (sitemap) → **Deferred**
- [x] Review trigger: ≥20 active pilots OR SEO traffic in top-3 growth bottleneck (whichever first)

---

# Sequencing & Critical Path (legacy 6-month plan)

**2026-05-17 note:** This calendar is now historical. Dev execution is ahead of this sequence in backend/templates and has intentionally chosen Vite public v1 instead of Next.js C6 for launch speed. Use the North Star Alignment section + Part E + Part F for current sprint planning.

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
| 1 | Domain name | `orca.thegeng.com` + `api.orca.thegeng.com` | PM | Done | ✅ Done |
| 2 | Auth vendor for Fast Track | **Supabase Auth** | Tech Lead | Week 1 | ⚪ Applied as default |
| 3 | Tenant boundary | **1 org = 1 tenant** | PM + CFO | Week 1 | ⚪ Applied (matches dev's schema) |
| 4 | Free tier vs trial-only | **14-day trial only, no free tier** | PM | Week 1 | ⚪ Applied |
| 5 | VND pricing rate | **0.85× USD** | CFO | Week 2 | ⚪ Applied |
| 6 | Annual discount % | **20%** | CFO | Week 2 | ⚪ Applied |
| 7 | First 3 case studies | TBD | Marketing | Month 3 | ⚪ Open |
| 8 | E-invoice bridge vendor (NĐ123) | MISA meInvoice candidate | Finance | Week 4 | ⚪ Open |
| 9 | Email service vendor | **Resend** | Tech | Week 1 | ⚪ Applied |
| 10 | i18n library | TBD for Vite app (`react-i18next` likely); `next-intl` only if Next.js reopened | Frontend | Before F7 reopen | ⚪ Open |
| 11 | File storage | **GCS** (Vercel + GCP synergy) | DevOps | Week 2 | ⚪ Applied |
| 12 | Background jobs | **Inngest** (free tier MVP) | Backend | Week 2 | ⚪ Applied |
| 13 | Cookie consent library | **Klaro** (GDPR-strict) | Frontend | Week 3 | ⚪ Applied |
| 14 | Sub-template (Heavy → O&G specific)? | **No, 1 level for Year 1** | PM | Week 4 | ⚪ Applied |
| 15 | Marketplace template (community) | **Deferred to Year 2** | PM | — | ⚪ Applied |
| 16 | Legal counsel (privacy/ToS) | TBD (recommended LNT, Vilaf, YKVN) | PM | Week 2 | ⚪ Open |
| 17 | Public website path | Continue Vite public v1; defer Next.js until SEO bottleneck | PM + Frontend Lead | Before next C6 sprint | ⚪ Open |
| 18 | Heavy eval regression gate | Hard blocker for public claims / external pilot confidence | PM + Tech Lead | Before Luxta S14 | ⚪ Open |
| 19 | Next connector priority | Pick one ERP/accounting + one document connector | PM + Tech Lead | Before F-CONN.2 | ⚪ Open |
| 20 | Semantic approval owner | PM/SME for template defaults; customer admin for tenant overrides | PM | Before F-SEM.2 | ⚪ Open |
| 21 | Agent Registry Year 1 scope | Schema spike only unless customer/partner requires runtime | PM + Tech Lead | Before F-AGENT.1 | ⚪ Open |
| 22 | MCP Gateway Year 1 scope | Architecture + one internal adapter first | PM + Tech Lead | Before F-MCP.1 | ⚪ Open |

**Defaults applied** = matches recommendation in source docs; can be changed by owner but execution proceeds on default.

---

# Commit Hygiene (legacy snapshot; keep for archaeology)

This section was written for an earlier `v6-public-demo` snapshot. Current branch is `v7-fast-track`; do not use this as the live commit plan. Keep the task-ID commit style, but derive actual commit scope from current `git status`.

Earlier suggested commit plan (1 logical change per commit, with task ID in subject):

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
- **UI design port:** [05-ui-design-port-plan.md](05-ui-design-port-plan.md) — source of truth cho mọi UI work
- **Security implementation:** [06-security-implementation-guide.md](06-security-implementation-guide.md) — audit + 2-sprint hardening plan
- Tech rollout: [ptsc-chat-data/docs/ptsc-rollout-roadmap.md](../ptsc-chat-data/docs/ptsc-rollout-roadmap.md)

**Tracker rhythm (suggested):**
- Daily standup: review In-progress + blockers
- Weekly: PM updates status column + closes Open Decisions
- Monthly: review Sequencing alignment; re-baseline if >15% slippage
