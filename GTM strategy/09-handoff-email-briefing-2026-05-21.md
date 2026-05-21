# Sprint Handoff — Email Scheduled Executive Briefing (MVP)
## Paid-only feature, tier-gated · 2026-05-21

> **Cho bạn dev (cold-start):** Mỗi task tự đứng được — không cần đọc conversation trước. Đọc từ trên xuống, làm tuần tự. Sau mỗi task chạy verify trước khi commit. Hỏi PM (Brian) nếu AC không rõ; **không tự nới lỏng AC để pass nhanh**.
>
> **Working directory:** `ptsc-chat-data/` — mọi lệnh chạy từ đây trừ khi nói khác. Python venv: `.venv/bin/python`, `.venv/bin/pytest`. Frontend: `frontend/` + `npm run test:run`.
>
> **Branch:** `v7-fast-track`.
>
> **Coding principles (CLAUDE.md):** Think before coding · Simplicity first · Surgical changes · Goal-driven verification. Không refactor adjacent code. Không thêm error handling cho scenario impossible.

---

## 🚦 Launch-safety guardrails (ĐỌC TRƯỚC)

Feature này **không được ảnh hưởng launch**. Tuân thủ tuyệt đối:

1. **Feature flag `EMAIL_BRIEFINGS_ENABLED` default = `False`.** Khi tắt: không có cron nào fire, **không có user-facing route nào active**, UI ẩn hoàn toàn. Internal cron route được phép tồn tại và trả `disabled` để smoke-test wiring. Launch đi ra với flag OFF → zero impact.
2. **Additive-only.** Không sửa luồng query/auth/billing/trial hiện có. Chỉ thêm bảng mới, module mới, route mới, 1 email template mới.
3. **KHÔNG động vào Stripe** (`billing_webhooks.py`, `stripe_state_machine.py`, `pilot_expiration.py`) và **KHÔNG động vào trial flow**. Trial **không** có feature này.
4. **Reuse, đừng build mới.** Hạ tầng email + audit + unsubscribe + KPI registry đã có (xem "Reuse map"). Không dựng reporting system riêng.
5. **Tắt được = không nợ kỹ thuật khi launch.** Nếu chạy hết deadline mà chưa xong, để flag OFF và ship phần đã xong — không block launch.

---

## ✅ Quyết định đã chốt (từ anh Brian)

| Quyết định | Chốt |
|---|---|
| Scheduler | **Railway Cron → internal endpoint** (KHÔNG dùng Inngest cho MVP) |
| Tier model | **3 level theo `orgs.tier`** (starter/growth/business). Trial **bị loại hoàn toàn** |
| Email provider | Resend (đã có wrapper `notifications.py`) |
| **Ownership model** | **Per-user subscription** — mỗi user (kể cả member) tự bật/tắt + sửa nội dung briefing của riêng mình. KHÔNG phải org-level admin config |
| Frequency | Daily only cho MVP. **User-chọn-frequency = P1** (schema chuẩn bị sẵn cột `frequency`, UI MVP chỉ hiển thị daily) |
| Send time | **07:30 Asia/Ho_Chi_Minh = 00:30 UTC** cố định cho MVP (per-recipient timezone = P1) |
| Recipient | Internal users (`org_members`) only. **External email = không nhận data thật ở MVP**. Member: recipient = **chỉ chính mình**. Admin: được add thêm người nhận (self hoặc members) — tier-gated |
| User control | Briefing là email **user-controlled**, KHÔNG phải ops-mandatory và KHÔNG dùng chung `marketing_opt_in`. Mỗi user tự bật/tắt + sửa KPI/sections của briefing mình |
| Data scope | Per-recipient RBAC (BU A không thấy KPI BU B) |
| KPI source | Approved metrics registry only — **không cho LLM tự sinh SQL**. Default best-practice theo industry, **user sửa được** |
| Stale data | **Vẫn gửi kèm cảnh báo data-quality rõ ràng** (không im lặng skip) — best practice, không để user tưởng số mới nhất |
| LLM role | Narrative-only (giống persona: chỉnh tone, **không tạo số mới**) |
| PDF / custom-threshold UI | Không trong MVP (P1) |

---

## 🧩 Reuse map (tiết kiệm rất nhiều effort — đọc kỹ trước khi code)

| Cần gì | Đã có sẵn ở đâu | Ghi chú |
|---|---|---|
| Gửi email qua Resend | `backend/notifications.py` → `_send_email()` | Đã có dry-run khi thiếu `RESEND_API_KEY` |
| Markdown → HTML email | `notifications.py` → `_markdown_to_html()` | Render table/header/bold/link |
| Email template dạng file | `templates/emails/*.md` (frontmatter `subject:` + body) | Thêm `briefing_daily.md` theo pattern |
| Audit log mỗi lần gửi | `notifications.py` → `_audit_send()` + `OperationalStore.append_audit_log()` | action = `briefing.sent` |
| Unsubscribe token (HMAC) | `notifications.py` → `_make_unsubscribe_url()` / `verify_unsubscribe_token()` | Reuse nguyên |
| marketing_opt_in check | `org_members.marketing_opt_in` | Briefing là **ops email** không phải marketing — xem AC Task 6 |
| Job pattern (query orgs → gửi) | `backend/jobs/email_lifecycle.py` → `run_daily()` | Copy pattern, KHÔNG copy Inngest block |
| KPI / approved metrics | `backend/metric_registry.py`, `backend/planner*.py`, `backend/sql_engine.py` (`run_pipeline`) | Chạy guarded SQL, **không** free LLM SQL |
| Per-recipient RBAC | `access_context` + `backend/routers/_deps.py` (`_build_access_context`) | Render theo quyền từng người |
| Tier features | `backend/activation.py` → `TIER_FEATURES` dict | Thêm token briefing vào đây |
| Migration runner | `backend/sqlite_migrations.py` → `_MIGRATIONS` (mới nhất `020`) | Migration tiếp theo = `021+` |
| Postgres table ensure | `backend/operational_store.py` → `_ensure_postgres_tables()` | Bảng mới phải tồn tại trên cả SQLite (demo) lẫn Postgres (prod) |
| Config flags | `backend/config.py` (pattern `*_ENABLED`, `*_SECRET`) | Thêm flag + secret ở đây |

**Quan trọng — narrative-only đã có tiền lệ:** Persona modulate narrative tone qua `personas.persona_scope()` ContextVar, **không bao giờ chạm SQL/số**. Briefing narrative phải đi đúng pattern đó: số liệu = snapshot deterministic, LLM chỉ viết câu chữ.

---

## 🎚️ Tier ladder (gắn vào `TIER_FEATURES`)

Trial: **không có tier → không briefing.** Gate ở backend, không chỉ ẩn UI.

**Base capability — mọi user (admin + member) trong org paid, mọi tier:**
- Tự bật/tắt briefing của riêng mình.
- Sửa nội dung: chọn/bỏ KPI từ preset (default best-practice theo industry), bật/tắt sections.
- Recipient = **chính mình**.
- Frequency = daily (cố định MVP).

**Tier mở thêm quyền (ngoài base):**

| Tier | Token mới | Quyền THÊM ngoài base |
|---|---|---|
| `starter` | `briefing_daily` | Chỉ self-briefing. Admin **chưa** add được người nhận khác. |
| `growth` | + `briefing_recipients` | **Admin** add được người nhận khác (self hoặc members) · **anomaly highlights** trong email. |
| `business` | + `briefing_multi` | + **nhiều briefing/user** (vd nhiều KPI set / nhóm nhận khác nhau). |

**Luật bất biến (mọi tier):** Member **luôn** chỉ recipient = self, không bao giờ chọn người khác. Chỉ admin mới add người nhận khác, và chỉ từ tier `growth` trở lên.

---

## Sequencing (làm tuần tự)

T1 (scheduler) → T2 (data model) → T3 (KPI snapshot) → T4 (anomaly) → T5 (narrative+render) → T6 (RBAC recipient) → T7 (tier gating) → T8 (admin UX) → T9 (tests+rollout).

**Lý do thứ tự:** T1 là xương sống (chưa có cron trong prod). T2 là schema mọi thứ phụ thuộc. T3→T5 là pipeline sinh nội dung. T6→T7 là governance gate (bắt buộc trước khi bật cho ai). T8 là UX. T9 đóng gói.

---

## Task 1 — Scheduler foundation: Railway Cron → internal endpoint

**Effort:** 0.5–1 ngày · **P0** · **Owner:** Backend

### Goal
Có cơ chế chạy job hàng ngày trong prod. **Phát hiện:** prod hiện **chưa có cron thật** — Inngest function ở `email_lifecycle.py`/`pilot_expiration.py` được tạo nhưng **không được serve trong `main.py`**, và `railway.toml` không khai báo cron. Lifecycle email vì thế cũng không tự fire. Ta dựng đường Railway-Cron-gọi-endpoint, dùng chung được cho cả briefing.

### Context
- `backend/config.py`: thêm `EMAIL_BRIEFINGS_ENABLED: bool = False` và `INTERNAL_CRON_SECRET: str = ""`.
- Route mới: `POST /api/internal/cron/run-briefings` — guard bằng header `X-Cron-Secret` so khớp `INTERNAL_CRON_SECRET` (constant-time compare). Không có secret hoặc sai → 403.
- Railway: cấu hình **Cron Schedule** (qua dashboard hoặc `railway.toml` cron service) gọi endpoint lúc `30 0 * * *` UTC (= 07:30 ICT).
- Endpoint nhận `?dry_run=true` để test không gửi thật.

### Acceptance criteria
- [ ] `EMAIL_BRIEFINGS_ENABLED=False` → endpoint trả `{"status":"disabled"}`, không chạy gì.
- [ ] Thiếu/sai `X-Cron-Secret` → HTTP 403 (kể cả khi flag ON).
- [ ] Secret đúng + flag ON → chạy job, trả summary `{sent, skipped, failed, total}`.
- [ ] `?dry_run=true` → không gọi Resend thật, vẫn trả summary.
- [ ] Endpoint **không** nằm sau JWT auth user thường (đây là machine-to-machine; chỉ dựa vào shared secret).
- [ ] Unit test: 403 khi sai secret; disabled khi flag off; dry-run path.

### Steps
1. Thêm 2 config keys (flag default False, secret default "").
2. Tạo `backend/jobs/email_briefing.py` với skeleton `run_daily_briefings(dry_run: bool) -> list[dict]` (logic thật điền dần ở T3–T7; T1 chỉ cần trả `[]`).
3. Thêm route trong router phù hợp (xem `backend/routers/ops.py` cho pattern internal/ops). Nếu chưa có chỗ hợp lý → tạo `routers/_internal.py` nhỏ, mount trong `main.py`.
4. Constant-time secret compare (`hmac.compare_digest`).
5. Document Railway cron setup vào `docs/DEPLOYMENT.md` (section ngắn "Scheduled jobs").
6. Verify + commit.

### Commit
```
feat(briefing): scheduler foundation — Railway-cron internal endpoint + flag

- POST /api/internal/cron/run-briefings (X-Cron-Secret guard, dry-run)
- config: EMAIL_BRIEFINGS_ENABLED (default off), INTERNAL_CRON_SECRET
- docs/DEPLOYMENT.md: scheduled-jobs setup
```

---

## Task 2 — Briefing data model (migration 021)

**Effort:** 0.5–1 ngày · **P0** · **Owner:** Backend

### Goal
Schema cho briefing config + run log + per-recipient delivery, idempotent, chạy được trên **cả SQLite (demo) lẫn Postgres (prod)**.

### Context
- Thêm migration `021_email_briefing` vào `_MIGRATIONS` ở `backend/sqlite_migrations.py` (theo pattern `_m020_*`).
- Mirror schema vào `operational_store.py` `_ensure_postgres_tables()` (prod là Postgres — bảng phải tồn tại ở đó).
- 3 bảng:
  - `briefing_schedule`: `id`, `org_id`, **`owner_user_id`** (chủ sở hữu briefing — đây là per-user subscription), `name`, `frequency` ('daily'), `send_time` ('07:30'), `timezone` ('Asia/Ho_Chi_Minh'), `enabled` (bool), `kpi_set` (json), `sections` (json: bật/tắt section), `recipients` (json: default `[owner_user_id]`; chỉ admin+growth mới mở rộng), `created_by`, `created_at`, `updated_at`. **Mỗi row = 1 briefing thuộc về 1 user.**
  - `briefing_run`: `id`, `briefing_id`, `org_id`, `scheduled_at`, `generated_at`, `status` ('pending'/'sent'/'partial'/'failed'), `error`, `delivery_count`.
  - `briefing_delivery`: `id`, `briefing_run_id`, `recipient_email`, `recipient_user_id`, `status` ('sent'/'bounced'/'failed'), `provider_message_id`, `retry_count`, `created_at`. **UNIQUE(`briefing_run_id`, `recipient_email`)**.

### Acceptance criteria
- [ ] Migration apply sạch trên DB trắng và idempotent (chạy 2 lần không lỗi).
- [ ] `python scripts/check_schema_sync.py` vẫn OK (3 bảng này là control-plane, không phải tenant data — nếu script bắt drift thì allowlist đúng chỗ).
- [ ] UNIQUE constraint chặn duplicate `(briefing_run_id, recipient_email)` → **retry không tạo email trùng**.
- [ ] `pytest tests/backend/test_sqlite_migrations.py -q` xanh.

### Commit
```
feat(briefing): data model — schedule / run / delivery tables (migration 021)

- briefing_schedule, briefing_run, briefing_delivery (sqlite + postgres)
- UNIQUE(briefing_run_id, recipient_email) for retry idempotency
```

---

## Task 3 — KPI snapshot engine (deterministic, approved metrics only)

**Effort:** 1–1.5 ngày · **P0** · **Owner:** Backend

### Goal
Từ `org_id` + `kpi_set`, sinh snapshot deterministic: mỗi KPI có current value, prior-period value, delta %, `data_as_of`, source tables. **Đi qua guarded SQL pipeline hiện có — KHÔNG free LLM SQL.**

### Context
- Dùng `metric_registry.py` để resolve KPI → metric đã approved. Dùng `sql_engine.run_pipeline` / planner để compute (giống đường query thật, nên số khớp app).
- **Default KPI set theo industry = chốt ở Appendix A** (4–5 KPI/template, dùng đúng `name` trong `metrics.yml`). Đây là default khi user chưa cấu hình; user sửa được.
- Output structured dict (không phải prose) để T5 render + T4 chấm anomaly.

### Acceptance criteria
- [ ] Cùng input data → snapshot **deterministic** về số (chạy 2 lần ra y hệt).
- [ ] Mỗi KPI có: `value`, `prior_value`, `delta_pct`, `data_as_of`, `source_tables`.
- [ ] Không có code path nào để LLM sinh SQL trong snapshot.
- [ ] Unit test với fixture data: assert đúng value + delta.

### Commit
```
feat(briefing): KPI snapshot engine — approved metrics, deterministic
```

---

## Task 4 — Anomaly rules v1

**Effort:** 0.5 ngày · **P0** · **Owner:** Backend

### Goal
Chấm anomaly từ snapshot bằng rule đơn giản, gắn severity.

### Context
- Rules: (a) |delta vs prior| vượt threshold; (b) KPI dưới target; (c) data stale (`data_as_of` quá cũ — **ngưỡng theo template ở Appendix A**); (d) missing rows.
- Default threshold theo KPI (hardcode hợp lý cho MVP; threshold editor = P1).
- Severity: `info` / `warn` / `critical`.
- **Stale data = vẫn gửi briefing** nhưng gắn anomaly `critical`/`warn` "data-quality" để T5 hiển thị cảnh báo rõ. **Không** skip gửi.

### Acceptance criteria
- [ ] Mỗi anomaly có `severity` đúng.
- [ ] Pure function, unit-tested cho cả 4 rule.
- [ ] Không anomaly nào khi data bình thường (no false positive trên fixture baseline).
- [ ] Data stale → sinh anomaly data-quality (không nuốt lỗi, không skip gửi).

### Commit
```
feat(briefing): anomaly rules v1 — delta/target/stale/missing + severity
```

---

## Task 5 — Narrative generator + email renderer

**Effort:** 1 ngày · **P0** · **Owner:** Backend

### Goal
LLM viết executive summary **từ snapshot structured** (narrative-only). Render email HTML + plain-text fallback. Có fallback bullet-digest khi LLM fail.

### Context
- Narrative pattern theo persona: feed snapshot vào prompt, cấm tạo số mới. Bump version prompt nếu cần (xem `backend/prompts/`).
- Email template `templates/emails/briefing_daily.md` (frontmatter `subject: ORCA Daily Brief — {{date}}`). Sections: headline · KPI table · anomalies · **data quality (cảnh báo stale rõ ràng)** · evidence link · CTA "Open in ORCA" · link tới Settings→Briefings để chỉnh/tắt.
- Reuse `_markdown_to_html` + `_send_email`.
- Fallback: nếu LLM lỗi → gửi digest bullet không narrative (vẫn đủ số + anomaly).

### Acceptance criteria
- [ ] **Mọi số trong email == snapshot** (test assert không có số nào ngoài snapshot).
- [ ] LLM fail → vẫn gửi được digest (test mock LLM raise).
- [ ] Stale data → email hiển thị banner/section cảnh báo data-quality rõ ràng (không im lặng).
- [ ] Email đọc tốt trên Gmail/Outlook/mobile (responsive, có plain-text alt). Verify thủ công + screenshot đính kèm PR.
- [ ] Subject render đúng ngày.

### Commit
```
feat(briefing): narrative (LLM tone-only) + email render w/ digest fallback
```

---

## Task 6 — Per-user subscription + RBAC recipient scope

**Effort:** 0.5–1 ngày · **P0** · **Owner:** Backend

### Goal
Briefing là **per-user subscription**. Render theo **quyền của từng recipient**. Member BU A không nhận KPI BU B. External email **không** nhận data thật ở MVP.

### Context
- **Per-user, không phải org-level.** Mỗi user (admin + member) có (các) row `briefing_schedule` của riêng mình, tự bật/tắt + sửa. Job gửi duyệt qua các schedule `enabled`.
- **Recipient rule (bất biến):**
  - **Member**: recipient = **chỉ chính mình** (`owner_user_id`). Không được thêm người khác — enforce ở backend, không chỉ ẩn UI.
  - **Admin**: được add người nhận khác (self hoặc members) — nhưng chỉ khi tier ≥ `growth` (xem T7).
- Reuse `access_context` / `_build_access_context`. Snapshot tạo **per-recipient** theo RBAC scope của người nhận (không phải scope của owner).
- Recipient ngoài `org_members` (external email) → MVP: **chặn**, không gửi data.
- **Không** dùng `marketing_opt_in`. Briefing có on/off riêng của từng user (cột `enabled` trên schedule của họ). Không ops-mandatory — user tắt được hoàn toàn.

### Acceptance criteria
- [ ] Test: member chỉ có thể đặt recipient = chính mình; cố thêm người khác → bị backend reject.
- [ ] Test: recipient render theo scope của **người nhận** — member BU A không nhận KPI BU B (kể cả khi admin add họ).
- [ ] Test: external email (không có trong `org_members`) bị reject ở MVP.
- [ ] Test: user tắt `enabled` → không nhận email (không bị ép gửi).

### Commit
```
feat(briefing): per-user subscription + RBAC recipient scope — no cross-BU leak
```

---

## Task 7 — Tier gating + feature flag enforcement

**Effort:** 0.5 ngày · **P0** · **Owner:** Backend

### Goal
Gate briefing theo `orgs.tier` + flag. Trial **không bao giờ** nhận. Mỗi tier mở đúng quyền theo ladder.

### Context
- Thêm token vào `activation.py` `TIER_FEATURES`: starter=`briefing_daily`; growth=+`briefing_recipients`; business=+`briefing_multi`.
- Job ở T1 chỉ xử lý org có `tier in {starter,growth,business}` AND `EMAIL_BRIEFINGS_ENABLED` AND có schedule `enabled`.
- **Base (mọi tier):** mọi user self-briefing (1 schedule, recipient=self, sửa KPI/sections được).
- **Enforce theo tier:**
  - starter: admin **không** add được người nhận khác (chỉ self); mỗi user tối đa 1 schedule.
  - growth: admin add người nhận khác được; anomaly highlights bật trong email.
  - business: 1 user có **nhiều** schedule.

### Acceptance criteria
- [ ] Trial org (`tier` null / `plan='trial'`) → **không** có trong danh sách gửi (test).
- [ ] Mọi tier: member + admin đều tạo được self-briefing (test).
- [ ] Starter: admin cố add recipient khác → bị chặn (test).
- [ ] Starter: user cố tạo schedule thứ 2 → bị chặn (test).
- [ ] Growth: admin add member làm recipient → OK; anomaly highlights xuất hiện (test).
- [ ] Business: 1 user tạo nhiều schedule → OK (test).

### Commit
```
feat(briefing): tier gating via TIER_FEATURES — trial excluded, 3-level ladder
```

---

## Task 8 — User + Admin UX (minimal)

**Effort:** 1–1.5 ngày · **P0 (tối thiểu) / một phần P1** · **Owner:** Frontend

### Goal
**Mọi user** (admin + member) tự bật/tắt + cấu hình briefing của mình + gửi test, **không cần dev**.

### Context
- Settings → mục **"Briefings"**, hiển thị cho **cả member lẫn admin** trong org paid. UI ẩn hoàn toàn khi flag off, tier không hỗ trợ, hoặc org là trial.
- **Member view:** toggle enable/disable briefing của mình · sửa KPI/sections (chọn từ preset) · hiển thị send time (read-only 07:30 ICT) · **Send test** (gửi cho chính mình) · history của riêng mình. **Không** có ô chọn người nhận.
- **Admin view:** tất cả của member + (nếu tier ≥ growth) quản lý người nhận (add self/members) · (nếu business) tạo nhiều briefing.
- KPI default = best-practice theo industry (đã set ở T3), user sửa được.
- Preview email trước khi bật nên có; nếu hụt thời gian → P1 nhưng giữ "Send test".
- Reuse component/style hiện có (xem `WorkspaceStatusCard`, settings panels).

### Acceptance criteria
- [ ] Member trong org paid thấy mục Briefings, tự bật/tắt + sửa KPI của mình, **không** thấy ô chọn người nhận khác.
- [ ] Admin (growth+) thấy thêm phần quản lý người nhận.
- [ ] Trial org / org flag off: không thấy mục Briefings.
- [ ] "Send test" gửi tới chính user và hiện kết quả.
- [ ] Delivery history hiển thị status (member thấy của mình; admin thấy của org).
- [ ] `npm run test:run` xanh + `tsc --noEmit` 0 lỗi. Frontend test cho member-self-config + admin-recipient + send-test.

### Commit
```
feat(briefing): user+admin UX — self-config/KPI/send-test/history (tier-gated)
```

---

## Task 9 — Audit, evidence, tests, rollout

**Effort:** 0.5–1 ngày · **P0** · **Owner:** Backend + Frontend

### Goal
Đóng gói: audit đầy đủ, evidence link, full test, flag rollout an toàn.

### Context
- Audit: log `briefing.created` / `.updated` / `.paused` (kèm `created_by`); mỗi email kèm `briefing_id` + `run_id`. Reuse `_audit_send`.
- Evidence: link "Open in ORCA" mở bản briefing có evidence package (replayable).
- Rollout: flag default OFF. **Pilot org = TBD** — anh Brian đang test trial trước; khi sang giai đoạn test paid, anh sẽ báo để bật flag cho **org của anh** test đầu tiên. KHÔNG tự bật cho org khác. Monitor: send success rate, failures (open/click-through = P1 nếu cần tracking pixel).

### Acceptance criteria
- [ ] `pytest tests/backend -q` xanh (full suite, không regression so với baseline hiện tại).
- [ ] `npm run test:run` xanh.
- [ ] Integration test: chạy briefing end-to-end với **fake email provider** (dry-run), assert duplicate-prevention + per-recipient scope.
- [ ] `python scripts/verify_demo_9q_local.py` → 9/9 (không regression).
- [ ] Audit log có entry cho create/pause + mỗi delivery.
- [ ] Flag OFF → feature tàng hình với **user**: UI ẩn, `/api/briefings*` trả 404, cron job KHÔNG chạy (no-op). Route internal cron **được phép tồn tại** trả `{"status":"disabled"}` để smoke-test wiring (xem CTO decision ở Dev Notes).

### Commit
```
feat(briefing): audit + evidence link + e2e tests + rollout flag
```

---

## 📦 P1 (sau MVP — KHÔNG làm bây giờ)

- Weekly Business Review.
- Custom KPI selection UI + threshold editor.
- Per-recipient timezone.
- PDF export (attached/linked).
- External recipient với policy riêng (allowlist + redaction).
- Open/click-through tracking.
- "Ask follow-up" deep link vào chat với context briefing.
- Slack / Telegram / Zalo adapters (reuse briefing engine).
- White-label branding (Enterprise).

---

## ✅ Decisions resolved (PM Brian, 2026-05-21)

1. **Default KPI set:** dev quyết theo best-practice mỗi industry, **nhưng user sửa/modify được** (KPI customization là base capability, không gate theo tier). → đã vào T3 + tier ladder.
2. **Unsubscribe / control:** briefing **khác** các email hệ thống khác — user toàn quyền **bật/tắt/sửa nội dung/tần suất** briefing của mình. Không ops-mandatory, không dùng `marketing_opt_in`. → đã vào T6 + decisions table.
3. **Member:** **thấy** mục Briefings và **tự set rule riêng cho bản thân** (recipient = self). **Admin** có thêm quyền add người nhận (self hoặc members). Member không chọn được người nhận khác. → đã vào T6/T7/T8.
4. **Stale data:** **vẫn gửi kèm cảnh báo data-quality rõ ràng** (không skip). → đã vào T4/T5.
5. **Pilot org:** TBD — bật cho **org của anh Brian** khi sang giai đoạn test paid (anh sẽ báo). → đã vào T9.

6. **Default KPI set mỗi industry + ngưỡng stale:** đã chốt cụ thể → xem **Appendix A**. Đây là default lúc user chưa cấu hình; user sửa được sau.

---

## Verify gate tổng (chạy trước khi gọi sprint done)

```bash
cd ptsc-chat-data
.venv/bin/pytest tests/backend -q
.venv/bin/python scripts/verify_demo_9q_local.py
.venv/bin/python scripts/check_schema_sync.py
cd frontend && npm run test:run && npx tsc --noEmit
```

**Tổng effort P0 ước tính:** ~6–8 ngày engineering. Flag OFF nên có thể merge từng task an toàn mà không chạm launch.

---

## 📊 Appendix A — Default KPI set + ngưỡng stale (đã chốt)

Đây là **default lúc user chưa cấu hình**; user sửa/bỏ/thêm được (KPI customization là base capability). Dùng đúng `name` trong `templates/<industry>/metrics.yml` — không bịa metric mới. Mỗi KPI hiển thị: current · prior period · delta % · severity nếu có anomaly.

### KPI default theo industry (4–5 KPI/template)

| Industry | KPI default (`name` trong metrics.yml) | Góc nhìn exec |
|---|---|---|
| `heavy_industry` | `revenue_recognized` · `margin` · `billing_realization_rate` · `cpi` · `projects_high_risk` | Doanh thu · biên LN · sức khỏe dòng tiền thu · hiệu quả chi phí dự án · cờ rủi ro |
| `commerce_logistics` | `revenue_net` · `gross_margin_pct` · `stockout_rate` · `on_time_delivery_pct` · `aov` | Doanh thu thuần · biên gộp · rủi ro hết hàng · chất lượng giao hàng · giá trị đơn |
| `real_estate_services` | `units_sold` · `sell_through_rate` · `revpar` · `sss_growth` · `conversion_rate` | Bán hàng dev · hấp thụ · hiệu suất phòng (hospitality) · tăng trưởng SSS (F&B) · chuyển đổi |
| `mechanical_manufacturing` | `oee` · `defect_rate` · `production_yield` · `sales_revenue` · `ar_days_outstanding` | Hiệu suất thiết bị · chất lượng · sản lượng · doanh thu · ngày công nợ (DSO) |

> Lưu ý: `real_estate_services` phủ nhiều sub-vertical (dev/hospitality/F&B/services) — set trên cố ý broad. KPI không áp dụng cho org cụ thể (vd org thuần F&B không có `revpar`) → KPI engine bỏ qua KPI không có data và hiển thị phần còn lại; user tự tinh chỉnh.

### Comparison window (prior period cho delta %)
- Default = **so với cùng kỳ tuần trước (WoW, 7 ngày)** cho KPI có cadence ngày/tuần.
- KPI tài chính cadence tháng (vd `revenue_recognized`, `billing_realization_rate`, `margin`) → so **month-to-date vs cùng kỳ tháng trước (MoM)**.
- Engine tự chọn theo cadence metric; nếu mơ hồ → mặc định WoW.

### Ngưỡng "stale" theo template (cảnh báo data-quality, KHÔNG skip gửi)

| Industry | Ngưỡng stale (data_as_of cũ hơn) | Lý do cadence |
|---|---|---|
| `commerce_logistics` | **> 2 ngày** | Bán lẻ/fleet là data giao dịch hằng ngày |
| `mechanical_manufacturing` | **> 2 ngày** | OEE/defect/sản lượng cập nhật theo ca/ngày |
| `real_estate_services` | **> 3 ngày** | Hỗn hợp: hospitality daily, dev sales chậm hơn |
| `heavy_industry` | **> 7 ngày** | Dữ liệu dự án/billing thường cập nhật theo tuần/tháng |
| *(fallback mọi template)* | **> 7 ngày** | Khi không xác định được cadence |

- Stale `warn` khi vượt ngưỡng; `critical` khi vượt **2×** ngưỡng (vd commerce > 4 ngày).
- Threshold editor cho user override = **P1**.

---

## 📝 Dev Notes For CTO Review

### ✅ CTO decision (2026-05-21) — chọn Option 1, KHÔNG cần đổi code

- **Giữ nguyên implementation hiện tại.** Route internal `POST /api/internal/cron/run-briefings` tồn tại khi flag OFF và trả `{"status":"disabled"}`.
- **Lý do:** route trả trạng thái tĩnh, **không lộ data, không chạy job, không side-effect**. Surface hướng tới user vẫn tàng hình đúng tinh thần T9 (`/api/briefings*` → 404, UI ẩn, cron no-op). Việc giữ route giúp **smoke-test được đường Railway-Cron → endpoint + secret wiring TRƯỚC khi bật feature** — đây là điểm cộng cho launch-safety, không phải rủi ro. Mâu thuẫn câu chữ đã được sửa ở AC T9.
- **Hardening đã làm:** internal cron route hiện validate `X-Cron-Secret` trước, rồi mới trả `disabled` nếu flag OFF. Kết quả: vẫn smoke-test được khi có secret đúng, nhưng caller không có secret sẽ không probe được trạng thái feature.

### Follow-up (P1, không block — đã verify không phải lỗi)

- **Briefing KPI dùng SQL tự viết trong `briefing_defaults.py::METRIC_SPECS`, không qua planner/metric_registry.** Test `test_snapshot_respects_recipient_rbac_scope` đã chứng minh `revenue_recognized` ra **đúng số** (khớp query trực tiếp) + áp RBAC scope đúng, và mọi metric degrade an toàn về N/A nếu cột lệch. **Không phải lỗi.** Nhưng đây là **định nghĩa KPI song song** có thể drift khỏi `metrics.yml`. P1: thêm test reconcile mỗi KPI briefing vs định nghĩa canonical (hoặc wire vào metric_registry) để tránh lệch số về sau.
