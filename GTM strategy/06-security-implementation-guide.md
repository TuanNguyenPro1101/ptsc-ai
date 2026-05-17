# ORCA AI — Security Implementation Guide
## Audit + Action Plan for Production Hardening · 2026-05-16

---

## Context

Production đã LIVE từ 2026-05-16:
- **Frontend:** `orca.thegeng.com` (Vercel, nginx static + Vite SPA)
- **Backend:** `api.orca.thegeng.com` (Railway, FastAPI, region asia-southeast1-eqsg3a Singapore)
- **DB:** Supabase Postgres prod + Redis
- **Payments:** Stripe live mode (coupon `PILOT6MO` active, webhook signing secret deployed)
- **Monitoring:** UptimeRobot pinging `/api/health`

Tài liệu này = **security audit + execution plan**. Audit hôm nay tìm thấy **29 issues** (5 Critical · 9 High · 8 Medium · 7 Low/Info). Phần lớn foundation TỐT (auth design, multi-tenant isolation, SQL allowlist, audit logging). Gaps chủ yếu ở **operational** (distributed rate limit, secret rotation) và **compliance** (PII trước LLM, MFA cho data export). Có thể fix toàn bộ trong 2 sprint.

**Đọc cùng:**
- [04-execution-todos.md](04-execution-todos.md) Part E sprint hiện tại
- [05-ui-design-port-plan.md](05-ui-design-port-plan.md) UI port
- [01-two-track-roadmap.md](01-two-track-roadmap.md) §C7 + §D6 compliance roadmap (Deep Track)

**Standards reference** (Registry tham chiếu — chi tiết trong [04-execution-todos.md §Standards Registry](04-execution-todos.md)):
- **NĐ13/2023/NĐ-CP** — VN PDPD (data protection)
- **NIST SP 800-63B** — auth guidelines
- **OWASP Top 10 2021** — web app risks
- **OWASP API Security Top 10 2023** — backend API risks
- **PCI-DSS SAQ-A** — Stripe iframe scope
- **SOC2 TSC 2017** — security/availability criteria (audit-ready, not yet certified)
- **ISO/IEC 27001:2022** — InfoSec management baseline

---

## TL;DR — Có đủ secure để scale chưa?

**Trả lời ngắn:** ✅ **OK cho 5–20 paying VN SMB customers** (current Sprint Part E target). ❌ **KHÔNG đủ cho 50+ customers, regulated industries, hoặc enterprise contracts** mà không fix Top 5 priorities dưới đây.

**Verdict by use case:**

| Use case | Sẵn sàng? | Tại sao |
|---|---|---|
| 5–20 hand-recruited SMB pilot | ✅ Yes | Foundation đủ; risks là acceptable với volume nhỏ + relationship-based |
| 20–50 self-serve SMB | 🟡 Conditional | Cần fix SEC-1, SEC-2, SEC-7 (rate limit, idempotency) trước khi mở public |
| 50+ self-serve scale | ❌ No | Cần fix toàn bộ Critical + High |
| Financial Services SMB | ❌ No | NĐ13 PII compliance gap (SEC-3) — không được upload data nhạy cảm |
| Enterprise / regulated SOE | ❌ No | Cần SOC2 (D6) + SSO (D2) + on-prem option (D1) — Deep Track |
| EU/UK customers | ❌ No | Data residency (data leaves VN/SG via OpenAI US) + GDPR Art.17 grace period thiếu |

---

## Top 5 priorities (fix trong 2 tuần)

Đây là việc **bắt buộc làm trước khi mở traffic >20 customers** hoặc onboard customer thứ 21.

### 🔴 P1 — Lock production AUTH_MODE to JWT-only (eliminate header fallback)
**Effort:** 2h · **Severity:** Critical · **Standards:** OWASP-T10 #7, NIST-800-63B

**Vấn đề:** [backend/auth.py:189–202](../ptsc-chat-data/backend/auth.py#L189) `principal_from_headers()` accept `X-PTSC-User`, `X-PTSC-Org-Id` headers. Nếu reverse proxy không strip these headers ở edge, attacker spoofing được. Đặc biệt nguy hiểm với hybrid AUTH_MODE.

**Fix:**
1. Trong [backend/config.py](../ptsc-chat-data/backend/config.py) validator: production mode phải reject `AUTH_MODE="hybrid"` hoặc `AUTH_MODE="headers"`. Chỉ allow `AUTH_MODE="jwt"`.
2. Trong [backend/auth.py](../ptsc-chat-data/backend/auth.py): khi `settings.PRODUCTION_MODE=True`, `principal_from_headers()` return `None` ngay — chỉ JWT path mới được dùng.
3. Verify Railway env: `PRODUCTION_MODE=true` và `AUTH_MODE=jwt`.
4. Verify Vercel nginx/edge: KHÔNG forward `X-PTSC-*` headers từ client (chỉ backend internal set).

**Test:**
```bash
# Should return 401, NOT 200
curl -H "X-PTSC-User: attacker@evil.com" \
     -H "X-PTSC-Org-Id: victim_org" \
     https://api.orca.thegeng.com/api/orgs/current
```

### 🔴 P2 — Move rate limit + Stripe webhook idempotency to Redis
**Effort:** 6h · **Severity:** High · **Standards:** OWASP-API #4 (Resource Exhaustion), OWASP-T10 #8

**Vấn đề:**
- [backend/main.py:181](../ptsc-chat-data/backend/main.py#L181) `_RATE_LIMIT_EVENTS` là per-process dict. Railway có thể spawn nhiều worker (mặc định Gunicorn 4 workers) → mỗi worker có bucket riêng → attacker round-robin các worker bypass limit
- [backend/billing_webhooks.py:17–21](../ptsc-chat-data/backend/billing_webhooks.py#L17) `_processed_event_ids` cũng là in-memory set → Stripe webhook delivered to 2 workers → process 2 lần → org.plan bị update 2 lần (race)

**Fix:**
1. New file `backend/rate_limit.py` (~80 LOC) wrapping Redis:
   ```python
   def allow(key: str, max_requests: int, window_sec: int) -> bool:
       count = redis.incr(f"rl:{key}")
       if count == 1:
           redis.expire(f"rl:{key}", window_sec)
       return count <= max_requests
   ```
2. Replace [backend/main.py:531–541](../ptsc-chat-data/backend/main.py#L531) rate limit logic với Redis-backed.
3. New table `stripe_idempotency_keys(event_id PK, processed_at)` — replace `_processed_event_ids` set in [billing_webhooks.py](../ptsc-chat-data/backend/billing_webhooks.py).
4. Webhook handler: `INSERT INTO stripe_idempotency_keys ON CONFLICT DO NOTHING RETURNING event_id` — if no row returned, skip processing.

**Test:**
```bash
# Replay same webhook 5 times — should process exactly once
for i in {1..5}; do stripe events resend evt_XXX; done
# Check audit_log: only 1 billing event entry
```

### 🔴 P3 — PII masking BEFORE LLM prompts (NĐ13 compliance)
**Effort:** 3h · **Severity:** High · **Standards:** NĐ13 Art.16, GDPR Art.5(1)(c) data minimization

**Vấn đề:** [backend/fusion.py:189](../ptsc-chat-data/backend/fusion.py#L189) gọi OpenAI với raw user question. PII module exists ([backend/pii.py](../ptsc-chat-data/backend/pii.py)) nhưng chỉ dùng trong [privacy_ops.py](../ptsc-chat-data/backend/privacy_ops.py) cho data EXPORT.

**Verified via grep:**
```
backend/privacy_ops.py:8: from pii import detect, mask
# ↑ Only file importing pii.mask. fusion.py / planner.py / sql_engine.py KHÔNG có
```

Câu user hỏi `"Khách hàng có CCCD 001234567890 thanh toán bao nhiêu?"` → OpenAI API (US-hosted) nhận full CCCD → vi phạm NĐ13 (data nhạy cảm leaving VN/Singapore zone without consent).

**Fix:**
1. Trước mỗi LLM call trong `fusion.py`, `planner.py`, `sql_engine.py`:
   ```python
   from pii import mask
   masked_question = mask(question)  # CCCD → [ID], phone → [PHONE]
   # Use masked_question in LLM prompt
   ```
2. Update [backend/cache.py](../ptsc-chat-data/backend/cache.py) `CACHE_KEY_VERSION` → `sql-v17-pii-masked` (invalidate cache vì semantics changed).
3. Thêm test `tests/backend/test_pii_pipeline.py`: assert raw question → mask → LLM input không chứa raw PII.
4. Doc trong [Privacy Policy](../privacy-policy): "Câu hỏi của bạn được làm sạch dữ liệu cá nhân (CCCD, SĐT, email khách hàng) trước khi gửi đến model AI."

**Edge cases:**
- Aggressive masking có thể làm LLM kém hiểu (e.g. mask company name làm context loss). Solution: only mask **PII patterns** (CCCD, phone, email, credit card), không mask names/companies.
- Trade-off: 100% data residency cần local LLM (Qwen, Llama) — Deep Track future work.

### 🔴 P4 — MFA + soft-delete grace period cho data export/deletion
**Effort:** 8h · **Severity:** High · **Standards:** NĐ13 Art.16, GDPR Art.17/20, SOC2 CC6.7

**Vấn đề:**
- [backend/main.py:2340–2351](../ptsc-chat-data/backend/main.py#L2340) `/api/orgs/current/export` accessible cho mọi authenticated user (kể cả role `analyst` hoặc `viewer`). Một analyst có thể export full payroll/contracts/PII.
- [backend/privacy_ops.py:227–291](../ptsc-chat-data/backend/privacy_ops.py#L227) `delete_org_bundle()` hard-delete ngay lập tức. Không có 30-day grace period — admin nhầm click = mất data vĩnh viễn.

**Fix:**
1. Role gate cho export endpoint: chỉ `admin` được call.
   ```python
   if principal.role not in ("admin", "owner"):
       raise HTTPException(403, "Only admins can export org data")
   ```
2. Email confirmation cho deletion: endpoint gọi → gửi email với token → user click → execute. Token expires 1h.
3. Soft-delete pattern:
   - Add column `orgs.deleted_at TIMESTAMPTZ` (NULL = active)
   - Migration `008_soft_delete.sql`
   - All read queries: `WHERE deleted_at IS NULL`
   - Cron job (Inngest weekly): hard-delete orgs where `deleted_at < NOW() - INTERVAL '30 days'`
   - User-facing UI: "Bạn có 30 ngày để hoàn tác. Email khôi phục đã gửi tới admin."

### 🔴 P5 — Secret hygiene audit + rotation runbook
**Effort:** 4h · **Severity:** Critical (preventive) · **Standards:** SOC2 CC6.1, ISO27001 A.9.4

**Vấn đề:** `.env` (61 dòng, 15 secret patterns) tồn tại local. **Hiện tại KHÔNG tracked trong git** (verified `git ls-files` không có `.env`). Nhưng:
- File `.env` có thể leak qua: Docker build context (nếu copy bất cẩn), zip share để onboard dev mới, accidental commit qua `git add -A`
- Không có rotation runbook → nếu key leak, không biết phải làm gì
- Không có CI check ngăn commit secret

**Fix:**
1. **Audit current secrets:** chạy `git log --all -p -- '*' | grep -iE "(SECRET|KEY|TOKEN|PASSWORD)=" | head -50` → nếu có hit, secret đã leak (rotate ngay).
2. **CI guard:** add `gitleaks` action trên pre-commit + GitHub Actions:
   ```yaml
   - uses: gitleaks/gitleaks-action@v2
   ```
3. **Rotation runbook** `docs/runbook/secret-rotation.md`:
   - Mỗi secret: vendor URL để rotate, deploy steps, smoke test
   - Quarterly rotation cho: SUPABASE_JWT_SECRET, OPENAI_API_KEY, STRIPE_WEBHOOK_SECRET
   - Immediate rotation triggers: ex-dev offboarding, suspected leak, vendor breach
4. **Production deploy:** verify Railway env vars + Vercel env vars qua dashboard — confirm không có `.env` trong Docker image (check `docker history <image>` không có ADD `.env`).

**Verify:**
```bash
# Should return nothing (no .env in image)
docker inspect <orca-backend-image> | jq '.[]|.Config.Env' | grep -i SECRET=
```

---

## Detailed findings by category

## §1 — Authentication & session

### SEC-1.1 — Production AUTH_MODE lock (P1 above)
Covered in [Top 5 P1](#-p1--lock-production-auth_mode-to-jwt-only-eliminate-header-fallback).

### SEC-1.2 — Enforce JWT issuer + audience in production
**Severity:** Medium · **Effort:** 30 min

[backend/auth.py:132–152](../ptsc-chat-data/backend/auth.py#L132) chỉ validate `iss`/`aud` nếu config có set. Production nên enforce.

```python
# In config.py validator
@validator("AUTH_JWT_ISSUER")
def must_be_set_in_prod(cls, v, values):
    if values.get("PRODUCTION_MODE") and not v:
        raise ValueError("AUTH_JWT_ISSUER required in production")
    return v
```

For Supabase: `AUTH_JWT_ISSUER=https://<project>.supabase.co/auth/v1`, `AUTH_JWT_AUDIENCE=authenticated`.

### SEC-1.3 — Remove HS256 fallback path
**Severity:** High · **Effort:** 1h

[backend/auth.py:213–222](../ptsc-chat-data/backend/auth.py#L213) HS256 fallback active nếu `SUPABASE_URL` blank. Production nên không bao giờ reach path này. Add config validator: `if PRODUCTION_MODE and not SUPABASE_URL: raise ValueError`.

### SEC-1.4 — Password policy + MFA (deferred to D6 SOC2)
**Severity:** Medium · **Effort:** N/A (Supabase handles)

Supabase Auth default đáp ứng NIST-800-63B (no max length cap below 64, allow paste). MFA enrollment optional cho admin role. Defer enforce MFA to Deep Track (D6) hoặc khi onboard enterprise customer đầu tiên.

## §2 — Multi-tenant isolation (CRITICAL — foundation)

### SEC-2.1 — BOLA mitigation via `/api/orgs/current` (verified safe)
**Severity:** Info (verified)

Verified all `/api/orgs/...` endpoints use `current` (not URL param). org_id resolved from `request_context.principal.org_id` which comes from JWT. **No BOLA via URL manipulation possible.**

✅ Acceptable as-is, ✅ nhưng cần SEC-1.1 fix để chặn header spoof làm thay đổi `current`.

### SEC-2.2 — Adversarial test cho `_safe_org_id()`
**Severity:** Low · **Effort:** 30 min

[backend/postgres_pool.py:34–40](../ptsc-chat-data/backend/postgres_pool.py#L34) regex `[a-zA-Z0-9_-]{1,63}` đúng. Nhưng chưa test với payload độc:

```python
# Add to tests/backend/test_tenant_isolation.py
import pytest
from postgres_pool import _safe_org_id

@pytest.mark.parametrize("bad", [
    "org'; DROP TABLE orgs; --",
    "org\x00null",
    "../etc/passwd",
    "org\"injected\"",
    "a" * 64,  # too long
    "",
])
def test_safe_org_id_rejects(bad):
    with pytest.raises(ValueError):
        _safe_org_id(bad)
```

### SEC-2.3 — RAG vector cross-tenant test
**Severity:** Medium · **Effort:** 1h

Existing `test_tenant_isolation.py:209–251` cover `search_documents()`. Mở rộng để cover RAG vector similarity search:

```python
def test_rag_vector_search_no_cross_tenant_leak(two_tenants):
    org_a, org_b = two_tenants
    # Insert identical doc text in both
    insert_document(org_a, "Quy chế tạm ứng PVN")
    insert_document(org_b, "Quy chế tạm ứng PVN")
    # Search org_a — should never return org_b's row
    with org_context(org_a):
        results = search_documents("tạm ứng", top_k=10)
    assert all(r.tenant_id == org_a for r in results)
```

## §3 — SQL generation safety

### SEC-3.1 — SQL validator: strip comments before validation
**Severity:** Medium · **Effort:** 1h

[backend/sql_engine.py:673–690](../ptsc-chat-data/backend/sql_engine.py#L673) regex-based table extraction. Bypass possible với:
```sql
SELECT * FROM /* fact_project_finance */ (SELECT * FROM disallowed_table)
```

Fix: pre-process SQL before validation — strip `--` line comments, `/* */` block comments. Có thể dùng `sqlparse` lib (lightweight, đã có trong nhiều Python projects).

### SEC-3.2 — Parameterize LLM-generated numeric/string values
**Severity:** Medium · **Effort:** 3h

LLM generate SQL với inline values. Time-based blind SQLi via `WHERE revenue > 1 OR pg_sleep(5)--` chưa được test.

Fix: post-process LLM SQL → extract literal values từ WHERE/HAVING/JOIN ON → replace bằng `$1, $2...` → pass as params.

**Realistic risk:** Low. SQL allowlist + read-only DB user (xem SEC-3.3) chặn most damage. Nhưng audit-pleasing để fix.

### SEC-3.3 — Read-only DB user cho query execution
**Severity:** Medium · **Effort:** 2h

App backend hiện tại có thể dùng full-privilege Postgres user. Fix: tạo `orca_readonly` Postgres role với GRANT SELECT ONLY trên schema, dùng role này cho query path (semantic SQL execution). Admin operations (provision_tenant, migration) dùng full role.

```sql
CREATE ROLE orca_readonly NOINHERIT LOGIN PASSWORD '<rotate-quarterly>';
GRANT USAGE ON SCHEMA org_template TO orca_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA org_template TO orca_readonly;
```

Update [postgres_pool.py](../ptsc-chat-data/backend/postgres_pool.py) `acquire(org_id, mode="readonly"|"admin")`.

## §4 — Stripe webhook + billing

### SEC-4.1 — Persistent idempotency (P2 above)
Covered in [Top 5 P2](#-p2--move-rate-limit--stripe-webhook-idempotency-to-redis).

### SEC-4.2 — Optimistic locking cho org billing updates
**Severity:** Medium · **Effort:** 2h

[backend/billing_webhooks.py:124–147](../ptsc-chat-data/backend/billing_webhooks.py#L124) update `orgs.plan, orgs.billing_status` không có locking. 2 webhook concurrent → last-write-wins.

Fix: add `orgs.version INT DEFAULT 0`. Update via `UPDATE orgs SET ... WHERE org_id=$1 AND version=$2 RETURNING version+1`. If 0 rows returned, retry với version mới.

### SEC-4.3 — Stripe timestamp tolerance giảm xuống 60s
**Severity:** Low · **Effort:** 5 min

[billing_webhooks.py:24,39](../ptsc-chat-data/backend/billing_webhooks.py#L24) tolerance 300s. Giảm về 60s nếu Railway+Vercel clock skew dưới 30s (verified via NTP).

## §5 — Secret management

### SEC-5.1 — Secret rotation runbook (P5 above)
Covered in [Top 5 P5](#-p5--secret-hygiene-audit--rotation-runbook).

### SEC-5.2 — Gitleaks pre-commit + CI guard
**Severity:** Medium · **Effort:** 30 min

Setup `gitleaks` để chặn commit secret:
1. `pre-commit-config.yaml`:
   ```yaml
   - repo: https://github.com/gitleaks/gitleaks
     rev: v8.18.0
     hooks: [{id: gitleaks}]
   ```
2. GitHub Actions: add gitleaks job to PR checks.
3. Configure `.gitleaks.toml` allowlist cho test fixtures/dummy keys.

### SEC-5.3 — Frontend env vars audit
**Severity:** Info (verified)

[frontend/Dockerfile:8–19](../ptsc-chat-data/frontend/Dockerfile#L8) pass `VITE_*` build args. Verified KHÔNG có `VITE_STRIPE_SECRET_KEY` hoặc `VITE_AUTH_JWT_SECRET`. ✅ Safe.

CI check (recommended):
```bash
# Add to GitHub Actions
- name: Verify no backend secrets in VITE_*
  run: |
    grep -E "^VITE_(STRIPE_SECRET|AUTH_JWT_SECRET|OPENAI_API_KEY|DATABASE_URL)" .env.production.example && exit 1 || exit 0
```

## §6 — CORS

### SEC-6.1 — CORS production lockdown (verified)
**Severity:** Info

[backend/config.py:231–240](../ptsc-chat-data/backend/config.py#L231) validator chặn localhost trong PRODUCTION_MODE. ✅ Verified safe.

Production env: `CORS_ORIGINS=https://orca.thegeng.com` (single origin, no wildcards).

## §7 — Rate limiting

### SEC-7.1 — Redis rate limit (P2 above)
Covered.

### SEC-7.2 — Rate limit key dựa trên JWT user_id, không session_id
**Severity:** Medium · **Effort:** 1h

[backend/main.py:522–528](../ptsc-chat-data/backend/main.py#L522) key build từ `req.session_id` (user-supplied). Attacker thay đổi session_id mỗi request bypass limit.

Fix: priority order `principal.user_id` > `client_host` > `session_id`. Update key derivation.

### SEC-7.3 — Auto-suggest LLM endpoint rate limit
**Severity:** Low · **Effort:** 30 min

[backend/main.py:2206](../ptsc-chat-data/backend/main.py#L2206) auto-suggest endpoint chưa enforce 50/org/day limit (spec yêu cầu trong F4.3).

Fix: add counter table `usage_counters` (đã có cho query/seats — extend cho auto_suggest_today). Check before LLM call.

## §8 — Input validation

### SEC-8.1 — File upload size limit
**Severity:** Medium · **Effort:** 30 min

[backend/main.py:2087](../ptsc-chat-data/backend/main.py#L2087) `await file.read()` không có size limit → OOM possible với file 5GB.

Fix:
```python
MAX_UPLOAD_SIZE_MB = 50  # per Sprint S13 (S13.upload-limit)
if file.size and file.size > MAX_UPLOAD_SIZE_MB * 1024 * 1024:
    raise HTTPException(413, f"File quá lớn (max {MAX_UPLOAD_SIZE_MB}MB)")
```

Also: enforce plan-tier-specific limits client-side BEFORE upload starts (per Sprint S13 in file 04).

### SEC-8.2 — Filename sanitize
**Severity:** Low · **Effort:** 15 min

[backend/main.py:2088](../ptsc-chat-data/backend/main.py#L2088) filename used in temp path. Currently mitigated bởi `TemporaryDirectory()`. Defense in depth:

```python
import re
filename = re.sub(r'[^a-zA-Z0-9._-]', '_', filename)[:255]
```

### SEC-8.3 — openpyxl XXE (verified safe)
**Severity:** Info

[backend/data_uploader.py:101](../ptsc-chat-data/backend/data_uploader.py#L101) uses `read_only=True, data_only=True` → no XML external entity parsing. ✅ Safe.

## §9 — CSP & security headers

### SEC-9.1 — Add Content-Security-Policy header
**Severity:** Medium · **Effort:** 1h · **Standards:** OWASP-T10 #5

Verified live response: backend có `x-content-type-options: nosniff`, `x-frame-options: DENY`, `referrer-policy: strict-origin-when-cross-origin`. **Thiếu CSP.**

Nginx config update ([frontend/nginx.conf:13–16](../ptsc-chat-data/frontend/nginx.conf#L13)):
```nginx
add_header Content-Security-Policy "default-src 'self'; script-src 'self' 'unsafe-inline' https://*.sentry.io https://js.stripe.com; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data: https:; connect-src 'self' https://api.orca.thegeng.com https://*.supabase.co wss://*.supabase.co https://*.sentry.io https://api.stripe.com; frame-src https://js.stripe.com https://hooks.stripe.com" always;
```

**Caveat:** `'unsafe-inline'` cho script là tạm thời (Vite generates inline scripts). Lý tưởng dùng nonce/hash; effort thêm 2h. Start với `'unsafe-inline'` rồi tighten.

Backend FastAPI middleware ([backend/main.py:165–168](../ptsc-chat-data/backend/main.py#L165)) cũng add CSP cho API responses (cho phòng trường hợp client render HTML từ JSON).

### SEC-9.2 — Verify HSTS preload list submission
**Severity:** Low · **Effort:** 10 min

HSTS `max-age=63072000; includeSubDomains; preload` đã set ở nginx. Submit `orca.thegeng.com` tới [hstspreload.org](https://hstspreload.org/) để vào browser preload list.

### SEC-9.3 — Mozilla Observatory ≥A grade verify
**Severity:** Low · **Effort:** 5 min

Sau khi add CSP, chạy `https://observatory.mozilla.org/analyze/orca.thegeng.com` — target ≥A.

## §10 — Audit logging

### SEC-10.1 — Audit log đã hoàn chỉnh (verified)
**Severity:** Info

[operational_store.py:41–130](../ptsc-chat-data/backend/operational_store.py#L41) audit_log table có `tenant_id`, append-only inserts, no update/delete logic. ✅ NĐ13 compliant.

### SEC-10.2 — Long-term audit log archival
**Severity:** Low · **Effort:** 2h

Hiện tại retention 90 ngày (per [C7.6](04-execution-todos.md#c76--audit-log-retention-policy)). Mở rộng để archive tới GCS Coldline trước khi delete:

```python
# Inngest weekly cron
def archive_old_audit_logs():
    cutoff = now() - timedelta(days=90)
    old_logs = query("SELECT * FROM audit_log WHERE created_at < $1", cutoff)
    upload_to_gcs(f"audit-archive/{date}.json.gz", compress(old_logs))
    execute("DELETE FROM audit_log WHERE created_at < $1", cutoff)
```

## §11 — PII handling

### SEC-11.1 — PII mask trước LLM (P3 above)
Covered in [Top 5 P3](#-p3--pii-masking-before-llm-prompts-nđ13-compliance).

### SEC-11.2 — PII module patterns verified
**Severity:** Info

[backend/pii.py](../ptsc-chat-data/backend/pii.py) covers CCCD (12-digit), VN phone (+84 / 0... format), tax code (10-13), email, credit card, IBAN, IP. ✅ Comprehensive.

**Gap:** No mask for VN passport (P + 7 digits). Add nếu customer pilot có upload data passport.

## §12 — Data export + deletion

### SEC-12.1 — MFA + soft-delete (P4 above)
Covered in [Top 5 P4](#-p4--mfa--soft-delete-grace-period-cho-data-exportdeletion).

## §13 — Docker / infra hardening

### SEC-13.1 — Non-root user (verified)
**Severity:** Info

[Dockerfile:7,17](../ptsc-chat-data/Dockerfile#L7) creates `appuser` + `USER appuser`. ✅ Safe.

### SEC-13.2 — Image vuln scanning + signing
**Severity:** Low · **Effort:** 2h (one-time setup)

Add Trivy scan to CI:
```yaml
- uses: aquasecurity/trivy-action@master
  with:
    image-ref: 'ghcr.io/<org>/orca-backend:latest'
    severity: 'CRITICAL,HIGH'
    exit-code: '1'
```

Image signing (Cosign) defer to Deep Track (D7 DR/BCP).

### SEC-13.3 — Railway healthcheck timeout tune
**Severity:** Low · **Effort:** 5 min

[railway.toml:8](../ptsc-chat-data/railway.toml#L8) `healthcheckTimeout = 30` — phù hợp cho cold start (Postgres connect + warm-up). Verify trong Railway dashboard.

## §14 — Dependency hygiene

### SEC-14.1 — Renovate/Dependabot setup
**Severity:** Medium · **Effort:** 1h · **Standards:** SOC2 CC7.1

Add `.github/dependabot.yml`:
```yaml
version: 2
updates:
  - package-ecosystem: "pip"
    directory: "/ptsc-chat-data"
    schedule: { interval: "weekly" }
    open-pull-requests-limit: 5
    labels: ["deps", "security"]
  - package-ecosystem: "npm"
    directory: "/ptsc-chat-data/frontend"
    schedule: { interval: "weekly" }
```

### SEC-14.2 — pip-audit monthly cron
**Severity:** Low · **Effort:** 30 min

GitHub Actions workflow chạy `pip-audit` hàng tháng → tự create issue nếu có CVE.

## §15 — Error handling

### SEC-15.1 — Production error handler (verified)
**Severity:** Info

[main.py HTTPException usage](../ptsc-chat-data/backend/main.py) chỉ return `detail` field; no Python traceback exposed. ✅ Safe.

**Recommended add:** generic 500 handler để catch unhandled exceptions:
```python
@app.exception_handler(Exception)
async def generic_handler(req, exc):
    sentry_sdk.capture_exception(exc)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})
```

## §16 — Backup + recovery

### SEC-16.1 — Manual backup runbook
**Severity:** Medium · **Effort:** 2h

Supabase có automated daily backup 7-day retention. Insufficient cho disaster recovery (RPO/RTO chưa định nghĩa).

Add:
1. Weekly cron: `pg_dump <supabase> | gzip > backup-$(date +%F).sql.gz` → upload to GCS bucket `orca-backups` (encrypted, IAM-restricted).
2. Retention: 90 ngày daily + 1 năm monthly.
3. Quarterly test restore: load latest backup vào staging Postgres → run `verify_demo_9q_local.py` → must pass 9/9.
4. Document RTO=4h, RPO=1d (daily backup cadence).

### SEC-16.2 — Database read replica setup (deferred)
**Severity:** Low (scale concern)

Supabase free tier không có read replica. Khi >50 customers, upgrade plan để enable replica trong VN region (data sovereignty + read scale).

---

## Compliance mapping

| Standard | Coverage | Gaps |
|---|---|---|
| **NĐ13/2023/NĐ-CP** | ✅ PII module · ✅ Audit log · ✅ Export/delete endpoints (P4 cần MFA) · ⚠ PII trước LLM (P3) | Fix P3 + P4 |
| **GDPR Art.5, 17, 20** | ✅ Encryption · ✅ Audit · ⚠ Soft-delete grace (P4) · ⚠ Data residency (LLM US) | Fix P4 + disclose data flow in Privacy Policy |
| **OWASP Top 10 2021** | ✅ #1 Access Control (BOLA mitigated) · ✅ #3 Injection (SQL allowlist) · ⚠ #5 Misconfig (CSP missing - SEC-9.1) · ✅ #7 Auth (P1 fix) · ✅ #8 Integrity (Stripe sig verify - P2 fix) | Fix P1, P2, SEC-9.1 |
| **OWASP API Top 10 2023** | ✅ #1 BOLA · ✅ #2 Broken Auth · ⚠ #4 Resource Exhaustion (P2) · ⚠ #9 Improper Inventory (deps - SEC-14.1) | Fix P2 + SEC-14.1 |
| **PCI-DSS SAQ-A** | ✅ No card data on server (Stripe iframe only) | ✅ Compliant |
| **SOC2 TSC 2017** | 🟡 Audit log ✅ · 🟡 MFA ⚠ · 🟡 Vendor risk ⚠ · ❌ Not certified | Deferred to D6 (Q4 2026) |
| **ISO 27001:2022** | 🟡 Foundation OK · ❌ Not certified | Deferred — recommended for enterprise customers |

---

## Execution plan: 2-sprint rollout

### Sprint Sec-1 (Tuần 1, ~3 ngày engineering)

| Task | Priority | Effort | Owner |
|---|---|---|---|
| SEC-5.1 / P5 Secret hygiene + rotation runbook | 🔴 Critical | 4h | DevOps |
| SEC-1.1 / P1 Lock AUTH_MODE=jwt in production | 🔴 Critical | 2h | Backend |
| SEC-9.1 Add CSP header | 🟠 Medium | 1h | Frontend |
| SEC-1.2 + 1.3 JWT issuer/audience strict + remove HS256 fallback | 🟠 High | 1h | Backend |
| SEC-5.2 Gitleaks pre-commit + CI | 🟠 Medium | 30m | DevOps |
| SEC-8.1 File upload size limit | 🟠 Medium | 30m | Backend |
| SEC-13.2 Trivy scan in CI | 🟢 Low | 2h | DevOps |
| SEC-14.1 Dependabot setup | 🟠 Medium | 1h | DevOps |

### Sprint Sec-2 (Tuần 2, ~5 ngày engineering)

| Task | Priority | Effort | Owner |
|---|---|---|---|
| SEC-4.1 / P2 Redis idempotency + rate limit | 🟠 High | 6h | Backend |
| SEC-11.1 / P3 PII mask before LLM | 🟠 High | 3h | Backend |
| SEC-12.1 / P4 MFA + soft-delete grace period | 🟠 High | 8h | Backend |
| SEC-2.3 RAG cross-tenant test | 🟡 Medium | 1h | Backend |
| SEC-3.1 SQL validator strip comments | 🟡 Medium | 1h | Backend |
| SEC-3.3 Read-only DB user | 🟡 Medium | 2h | Backend + DevOps |
| SEC-4.2 Optimistic locking org billing | 🟡 Medium | 2h | Backend |
| SEC-7.2 Rate limit key fix | 🟡 Medium | 1h | Backend |
| SEC-16.1 Manual backup runbook | 🟡 Medium | 2h | DevOps |

**Sprint Sec-3 (post-launch, Tuần 3–4):**
- SEC-2.2 adversarial test for _safe_org_id
- SEC-3.2 parameterize LLM-generated values
- SEC-7.3 auto-suggest rate limit
- SEC-8.2 filename sanitize
- SEC-9.2 HSTS preload submit
- SEC-9.3 Mozilla Observatory verify ≥A
- SEC-10.2 GCS audit log archival
- SEC-14.2 pip-audit monthly cron
- SEC-15.1 generic 500 handler

---

## Pre-launch security checklist

Before opening signup beyond hand-recruited pilots:

- [ ] **Top 5 priorities all done** (P1–P5)
- [ ] `PRODUCTION_MODE=true` verified in Railway env
- [ ] `AUTH_MODE=jwt` (no hybrid/headers)
- [ ] CORS_ORIGINS chỉ chứa `https://orca.thegeng.com`
- [ ] Privacy Policy + ToS published at `/privacy`, `/terms` (per S6 trong file 04)
- [ ] Cookie consent banner active (C7.5 done)
- [ ] CSP header verified live: `curl -I https://orca.thegeng.com | grep -i csp`
- [ ] HSTS preload submitted
- [ ] Mozilla Observatory grade ≥A
- [ ] Sentry alerts active (Slack/Telegram channel)
- [ ] UptimeRobot monitoring confirmed (✅ already done per user note)
- [ ] Backup runbook tested via quarterly restore drill
- [ ] Stripe webhook signature verification tested with bad signature → 400
- [ ] Cross-tenant isolation test passing in CI
- [ ] `pytest tests/backend -q` green (no skipped security tests)
- [ ] `python scripts/verify_demo_9q_local.py` 9/9 PASS (no regression)
- [ ] Tenant provisioning + deletion runbook documented
- [ ] On-call rotation defined (escalation to Brian Nguyen: `brian.nguyen@thegeng.com` / `+84 347 670 303`)
- [ ] Postmortem template in `docs/runbook/postmortem-template.md`

---

## Monthly security operations

- **Weekly:** review Sentry errors for security signals (auth failures spike, 500 rate)
- **Weekly:** review UptimeRobot incidents → write postmortem if >5 min downtime
- **Monthly:** `pip-audit` + `npm audit` review; create issues for HIGH/CRITICAL CVEs
- **Monthly:** review audit_log for anomalies (mass deletes, unusual export volumes, failed auth from new IPs)
- **Quarterly:** rotate secrets per runbook (Supabase JWT, Stripe webhook, OpenAI key)
- **Quarterly:** restore drill from backup → verify integrity
- **Quarterly:** review user access list — revoke ex-team members, contractors
- **Annually:** penetration test (third-party — required for Financial Services customers + SOC2)
- **Annually:** review + renew SSL/TLS, DNSSEC, security headers config

---

## What's NOT covered (out of scope)

This guide focuses on **Phase 0 production launch security**. The following are intentionally deferred:

1. **SOC2 Type 1 audit** — Deep Track D6, target Q4 2026, ~$15–25K Year 1 cost (Drata + auditor)
2. **ISO 27001 certification** — typically required for EU customers, defer until first EU prospect
3. **HIPAA / Healthcare data** — not a customer segment per `Commercialization Strategy.md`
4. **Penetration test** — annual third-party, schedule after first Critical/High fixes
5. **Threat modeling workshop** — recommend Q3 2026 once team has 3+ engineers
6. **Bug bounty program** — defer until SOC2 done + 100+ customers
7. **Vendor risk assessments** — formal DPAs với Supabase, Stripe, OpenAI khi enterprise customer require
8. **On-prem / air-gapped deployment** — Deep Track D1 (separate scope)
9. **SSO/OIDC enterprise integration** — Deep Track D2 (separate scope)

---

## Quick verification commands

```bash
cd ptsc-chat-data

# 1. Verify .env not tracked
git ls-files | grep -E "\.env$" && echo "LEAK!" || echo "OK"

# 2. Verify no secrets in git history
git log --all -p | grep -iE "(_SECRET|_KEY|_TOKEN)=" | head -5

# 3. PII module usage in LLM pipeline (should be NON-EMPTY after P3 fix)
grep -rn "pii\.mask\|from pii import mask" backend/fusion.py backend/planner.py backend/sql_engine.py

# 4. Verify tenant isolation tests pass
pytest tests/backend/test_tenant_isolation.py -v

# 5. Verify production env vars on Railway
railway variables | grep -E "PRODUCTION_MODE|AUTH_MODE|CORS_ORIGINS|SUPABASE_URL"

# 6. CSP header on production
curl -I https://orca.thegeng.com | grep -i content-security-policy

# 7. Stripe webhook signature test
stripe events resend evt_XXX  # Should process once even on replay (after P2)

# 8. Demo gold standard still passes
python scripts/verify_demo_9q_local.py

# 9. Backup drill (quarterly)
gsutil ls gs://orca-backups/ | tail -5  # Verify backups exist

# 10. Mozilla Observatory
open "https://observatory.mozilla.org/analyze/orca.thegeng.com"
```

---

## Note

Audit này là **snapshot tại 2026-05-16**. Re-audit:
- Trước mỗi major release (Phase 1 → Phase 2 transition)
- Sau bất kỳ incident nào
- Mỗi 6 tháng minimum
- Khi onboard customer thứ 21, 51, 101 (scale milestones)

Owner duy trì doc: Tech Lead. Update khi:
- Fix một finding → đánh dấu ✅ Done + commit ref
- Discover finding mới → add với severity + effort estimate
- Standards thay đổi (NĐ13 amendment, OWASP refresh, v.v.)
