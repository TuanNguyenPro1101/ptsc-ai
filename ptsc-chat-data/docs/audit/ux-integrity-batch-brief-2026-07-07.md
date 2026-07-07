# Dev brief — UX-integrity batch (fable + gpt UX audits, 2026-07-07)

**Target branch:** continue on **`fix/post-audit-hardening-2026-07`** (the 4 verified hardening commits stay as the base) and add the commits below **on top**. Everything ships as **ONE PR** to `v7-fast-track`. **Do NOT push to v7** — CTO gates + **CTO decides the merge**.
**Source:** two independent code-grounded UX audits ("beyond docs 6–10"), CTO-verified. Both correctly dedup against docs 6–10 + the shipped F1–F5 / smoke / post-audit-hardening batches. Where the two audits found the **same** bug it's marked `[both]` — those are the highest-confidence findings (CTO independently confirmed each `[both]` item against code).
**Type:** UX/integration-layer batch. This is a **new class** vs F1–F5 (which were backend number-integrity): here the failures are **FE↔BE contract mismatches, FE state races, and UI-honesty**. Same reason the hit rate is high — this layer was never audited before.

## Execution rules (read first)
- **Confirm-then-fix.** CTO verified every T0/T1 root cause against code; for T2–T6 the auditor anchors are precise but **re-confirm the anchor before you change it** (line numbers drift).
- **Every number-emitting change** obeys the AGENTS §2.4 number-integrity rule — if you touch a surface that shows a number, it must **abstain on degenerate input**, and you add/extend a section in `tests/backend/test_number_integrity_contract.py`. **UX-03 below exists because our own contract test had a gap** — do not repeat it.
- **No Stripe files.** No `billing_webhooks.py` / `stripe_state_machine.py` / `billing.py` Stripe sections.
- **Cache bump:** only if a fix changes **chat query-answer semantics** (flagged per-commit below). Most of this batch is FE/contract/UI → no bump.
- **Surgical.** Every line traces to a finding ID. Don't refactor adjacent code.

---

## T0 — Batch-close (fold FIRST: these extend the dataset-version work already on this branch + close our own net's gap)

| ID | Source | Location | Fix | Test |
|---|---|---|---|---|
| **UX-03** | gpt P5 | [investigation.py:280](../../backend/agents/investigation.py:280) | Prior window has contributing rows but `previous` **sum == 0** → `pct_change` returns `0.0` (fabricated "0.0%"). This is the residual our F2 missed (F2 guarded *no rows*, not *rows-summing-to-zero*). Represent zero-baseline % as **`None`** and narrate absolute change only (or abstain). | **Add a section to `test_number_integrity_contract.py`**: prior rows present, prior sum = 0, current ≠ 0 → `pct_change is None` (never `0.0`). This closes the contract-test gap. |
| **UX-10** | fable 5.1 | [conversation_context.py:846](../../backend/conversation_context.py:846) discard site | The F2 discard (re-import → drop stale follow-up context) is **mute**. When the discard fires, thread a one-line notice to the next response the way `data_period_notice` already travels: *"Ngữ cảnh hội thoại đã được đặt lại vì dữ liệu vừa được import lại."* Same for the clarification-chip path (`resolve_clarification_context` returning None). | Unit: a follow-up across a simulated re-import boundary attaches the reset notice; a same-dataset follow-up does not. |
| **UX-11** | gpt P5 | [AppShell.tsx:198](../../frontend/src/AppShell.tsx:198) → [query.py:1433](../../backend/routers/query.py:1433) → [chart_drill.py:189](../../backend/chart_drill.py:189) | A drill on a chart rendered **before** a re-import runs against current data with stale parent context. Stamp chart/drill responses with `dataset_version` (reuse `resolve_dataset_cache_state`); reject the drill with an honest abstain when parent version ≠ current (pairs with UX-09's modal error surface). | Test: parent `dataset_version` ≠ current → drill returns the version-mismatch abstain, not silent wrong data. |
| **UX-12** | gpt P5 | [briefing_engine.py:42](../../backend/briefing_engine.py:42) `_canonical_daily_briefing_slot` + [:730](../../backend/briefing_engine.py:730) dedup | **Direct interaction with our just-shipped F1.** F1's canonical UTC-day slot correctly kills duplicate-send, but now a same-day **re-import → rerun is deduped → no refreshed briefing** for corrected data. Include dataset/import version in the idempotency key: allow **one run per `(briefing_id, day, dataset_version)`**. | Test: same day, same dataset → deduped (F1 preserved); same day, **new** dataset_version → one refreshed run allowed. |

**Cache bump:** none (agent/briefing/context — not the query cache).

---

## T1 — Pilot-path P1 (the import → chat → dashboard → investigate flow the partner walks)

| ID | Source | Location | Fix | Test |
|---|---|---|---|---|
| **UX-01** | **[both]** fable 4.1 / gpt P3 | writer [data_quality.py:972](../../backend/agents/data_quality.py:972) `findings`/`detailed_findings`; reader [dashboard.py:453](../../backend/dashboard.py:453) `content["data_issues"]` (grep: **only reference; nothing writes the key**) | **Dead contract → dashboard shows a standing false "0 vấn đề / healthy"** even when the Data Health report found critical issues. Emit `data_issues` (id + severity + `affected_kpis` + title) from `detailed_findings` in the DQ artifact payload, **or** point `_current_issues` at `detailed_findings` via a small adapter. Re-enables the downstream dead UI (issue cards, `affected_kpis`→card-`partial`, "Chạy recheck", "Hỏi ORCA cách sửa"). | Test: a tenant with real DQ findings → dashboard `current_issues` non-empty + count matches the artifact; clean tenant → empty. |
| **UX-02** | fable 3.1 | [ResultPanel.tsx:657-659](../../frontend/src/components/ResultPanel.tsx:657) | The chat "Điều tra nguyên nhân" mount passes `metric=planner.kpis[0]`, `period=planner.time_grain` (a **grain** `"month"`/`"none"`, not a period) and has **no `investigation_supported` gate** (F1 gated only DashboardView). Result: unsupported metric → error; supported metric → grain matches no `_parse_period` pattern → now-relative 30-day window → `no_data` on historical data → **dead on nearly every chat result.** Fix: gate the trigger on the same `investigation_supported(template, metric)` source of truth; derive the period from the **latest data period in the result rows** (max period value), not `time_grain`. | Test: unsupported metric → trigger not shown; supported metric on historical rows → runs against the latest data period (not a 30-day now-window). |
| **UX-04** | fable 2.1 | [api.ts:41](../../frontend/src/api.ts:41) `IMPORT_COMMIT_TIMEOUT_MS=60_000`; [SetupWizard.tsx:587](../../frontend/src/components/SetupWizard.tsx:587) | **This is the exact cold-start-dry-run surface (5 prior prod incidents).** A real partner commit (staging→Postgres over the Supabase pooler + FK + DQ) can exceed 60 s → wizard shows the misleading connection error (see UX-24) → user retries → redundant or **concurrent replace-import**. Fix: raise the commit timeout well past worst-case, **and on client timeout poll `org.active_import_batch_id` before allowing a retry** (show "commit vẫn đang xử lý — kiểm tra trạng thái" instead of a terminal error). Server-side idempotency key on the commit if cheap. | Test (FE): a simulated slow commit shows the "still processing" state and does **not** offer an immediate destructive retry. |

**Cache bump:** none (UX-01/02/04 are contract/FE).

---

## T2 — Trust-surface: numbers & honesty (screenshot-to-the-boss moments)

| ID | Source | Location | Fix | Test |
|---|---|---|---|---|
| **UX-05** | fable 4.2 | [ResultPanel.tsx:257,280](../../frontend/src/components/ResultPanel.tsx:257) `FINANCIAL_MODES` incl. `ranking`; sums over `data.rows` (LIMIT-bounded) | A tile "**Tổng doanh thu: X tỷ**" on a Top-5 answer is the sum of the **5 displayed rows** — a wrong-scope number under a total label; contradicts the dashboard's real total ("chat numbers == dashboard numbers"). Fix: label the tile by scope ("Tổng của 5 dòng hiển thị") **or** suppress the sum tiles on limited `ranking` results. | FE test: ranking result → no unscoped "Tổng …" tile (or it carries the scoped label). |
| **UX-06** | fable 4.5 | [dashboard.py:478](../../backend/dashboard.py:478) `_trend_change` | Import mid-month → latest bucket is a **partial month** compared against a full prior month → "Doanh thu ↓ 63%" red crash on day one (arithmetically true, semantically wrong). Fix: when the latest bucket's end exceeds `data_as_of`/freshness, label the delta "kỳ chưa trọn" **or** compare the two most recent **complete** periods. | Test: partial-latest-bucket → delta flagged incomplete (not a raw −63%). |
| **UX-07** | **[both]** fable 3.8 / gpt P4 | [dashboard_summary.py:180,217](../../backend/dashboard_summary.py:180); [DashboardView.tsx:388](../../frontend/src/components/DashboardView.tsx:388) | A transient LLM failure caches the **deterministic fallback** under the import key, served for the life of that import under the "✨ Tóm tắt bởi AI" label — a mislabeled canned blurb for weeks. Fix: carry `summary_source: ai\|deterministic`; **drop the AI label** for deterministic text; **don't cache the fallback** (retry next load). | Test: fallback path → `summary_source="deterministic"` + FE renders without the AI sparkle label; fallback not persisted under the import key. |
| **UX-08** | fable 3.4 | [ResultPanel.tsx:510](../../frontend/src/components/ResultPanel.tsx:510); wiring [_query_pipeline.py:1310](../../backend/routers/_query_pipeline.py:1310) (hybrid only) | Every legit 0-row answer ("đơn trễ của khách X" when there are none — a *good* zero) shows "…Bạn có thể chưa tải lên dữ liệu… → Thiết lập để tải Excel", training distrust and risking an unnecessary destructive re-import. The backend already has the discriminator (`_maybe_empty_table_insight`) but it's wired **only into the hybrid path**. Fix: call it on the plain-analytics 0-row path; FE distinguishes "bộ lọc không khớp bản ghi nào" from "sheet chưa có dữ liệu". | Test: filter-empty result → "no rows matched filter" copy; genuinely-empty table → the upload hint. **Cache bump if this changes the analytics-path insight text.** |
| **UX-09** | **[both]** fable 3.5 / gpt P3 | [AppShell.tsx:208,233](../../frontend/src/AppShell.tsx:208) `catch { setDrillResponse(null) }`; [DrillResultModal.tsx:93](../../frontend/src/components/DrillResultModal.tsx:93) | Drill 400 → modal silently vanishes; drill 200-with-`error` → empty modal. After 2–3 dead clicks the marquee interaction reads as broken. Fix: track `drillError`; keep the modal open with the backend's VN error/abstain text on both failure shapes (pairs with UX-11). | FE test: drill 400 and 200-with-error both render an honest modal state with retry. |

---

## T3 — Chat / session state races (data-loss risk; narrower for a single-tenant pilot but real)

| ID | Source | Location | Fix | Test |
|---|---|---|---|---|
| **UX-13** | fable 3.2 | [useChat.ts:421,937](../../frontend/src/hooks/useChat.ts:421); [routers/sessions.py](../../backend/routers/sessions.py) upsert `SET messages = EXCLUDED.messages` | Restore-race / two-tab: `persistSession` sends the **full array** and the upsert **blind-replaces** → older turns permanently deleted (re-introduces the exact 2026-06-15 durability loss, client-side). Fix: block sending until mount-restore settles (or fork to a fresh session id on restore failure); **upsert rejects/merges when incoming `message_count` < stored** (the column already exists). | Test (BE): upsert with a lower `message_count` does not shrink the stored row. |
| **UX-14** | gpt P3 | [api.ts:557](../../frontend/src/api.ts:557) returns `[]` on list failure; [useChat.ts:925](../../frontend/src/hooks/useChat.ts:925) logs only | A transient `/sessions` failure renders history/sidebar **empty with no error** → "my work is gone". Fix: preserve prior local state + show a recoverable "lịch sử tạm thời không tải được" banner instead of replacing with empty. | FE test: list failure → banner + retained state, not an empty sidebar. |
| **UX-15** | gpt P3 | [useChat.ts:393](../../frontend/src/hooks/useChat.ts:393) browser-global `ptsc_session_id`; [conversation_context.py:823](../../backend/conversation_context.py:823) keys by `session_id` only | Switching orgs/accounts in one browser keeps the session id → prior org's focus values bleed into the new org's follow-up. **P2 for the single-tenant pilot, P1 for multi-tenant GA.** Fix: scope the session id + backend conversation memory by `org_id:user_id:session_id`. | Test: same browser session, different org → no cross-org focus-value inheritance. |
| **UX-16** | fable 3.3 | [ChatPanel.tsx:167](../../frontend/src/components/ChatPanel.tsx:167) chips; dashboard "Hỏi ORCA" CTAs; `VITE_ENABLE_REQUEST_DEDUP` off | Mid-stream, only InputBar is disabled — a chip/CTA click starts a **second concurrent stream** on the same session (interleaves `record_turn`, races two full-array persists → feeds UX-13). Fix: disable chips/CTAs while `messages[last].isLoading` (or default in-flight dedup on). | FE test: chips disabled during an in-flight stream. |
| **UX-35** | gpt P3 | [query.py:1209](../../backend/routers/query.py:1209) records turn before postprocess; [useChat.ts:684](../../frontend/src/hooks/useChat.ts:684) | A stream that drops after `table` (insight/chart error/timeout) is **persisted as a clean success** and recorded for follow-ups. Fix: mark partial responses explicitly; record follow-up context only after a successful terminal state (or with a `partial` flag). Pairs with UX-34. | Test: a post-`table` failure records a `partial` turn, not a clean completion. |

---

## T4 — Investigate feature made usable + backend correctness

| ID | Source | Location | Fix | Test |
|---|---|---|---|---|
| **UX-17** | fable 5.3 | [investigation.py:440](../../backend/agents/investigation.py:440) `metric.capitalize()`; [:317](../../backend/agents/investigation.py:317) first dim = ID column | Flagship "evidenced" report leads with "Sales_revenue giảm…" and "customer id · CUST-003" (raw snake_case + machine codes) — the raw-label class chat already fixed (smoke #8), on a PDF-exported surface. Fix: reuse the curated VN metric-label map for the narrative; prefer `*_name` columns (or join the dim) for contributors. | Test: narrative uses the VN label; contributors prefer `*_name` over `*_id`. |
| **UX-18** | fable 5.4 | [investigation.py:147](../../backend/agents/investigation.py:147) `_parse_period` | Manual form rejects natural VN "Quý 1 2024" → silent fall-through to now-relative 30-day default → `no_data`. Fix: add the `quý\s*(\d)\s*(\d{4})?` pattern; **abstain with "định dạng kỳ chưa nhận diện" instead of silently defaulting** to a now-relative window. | Test: "Quý 1 2024" parses; an unrecognized string abstains (not a silent 30-day default). |
| **UX-19** | gpt P5 | [investigation.py:205,215](../../backend/agents/investigation.py:205) | February hard-ends at day **28** (the 30/31 switch is correct; only Feb is wrong) → Feb 29 rows dropped in leap years. Fix: `calendar.monthrange` or a half-open `[start, next_month_start)` window. P3. | Test: `2024-02` window includes Feb 29. |

---

## T5 — Onboarding polish

| ID | Source | Location | Fix |
|---|---|---|---|
| **UX-20** | gpt P2 | [SetupWizard.tsx:360,1274](../../frontend/src/components/SetupWizard.tsx:1274) | Partial import is allowed (`committable_tables_count>0`) but the review copy says "chưa có bảng nào đủ điều kiện import" → user can't tell if data will be written. Branch the copy on `committable_tables_count`, not only `can_commit`. |
| **UX-21** | gpt P2 | [SetupWizard.tsx:1429](../../frontend/src/components/SetupWizard.tsx:1429) | "Hỏi được ngay" capability-card buttons call only `onExit` — the wizard closes but nothing is sent → breaks the first-success path. Pass the question to the chat send path (prefill or send) before closing. |
| **UX-22** | fable 2.2 | [SetupWizard.tsx:81,189](../../frontend/src/components/SetupWizard.tsx:81) | localStorage preview restored unconditionally with no timestamp → a stale preview renders as current (confusion, not corruption — commit is safe). Stamp created-at + file names; render "preview cũ từ file X — kiểm tra lại" or expire it. |
| **UX-23** | gpt P3 | [briefing_engine.py:680](../../backend/briefing_engine.py:680) link `/workspace?tab=briefings`; [AppShell.tsx:132](../../frontend/src/AppShell.tsx:132) `showHub=false` | Briefing-email "open" link lands in-app but WorkspaceHub stays closed → the referenced briefing is hidden. On `tab=briefings`, auto-open the Hub to the reports/briefings section. |

---

## T6 — Honesty / copy polish (real, batch together, not urgent)

| ID | Source | Location | Fix |
|---|---|---|---|
| **UX-24** | fable 1.2 | [api.ts:191](../../frontend/src/api.ts:191) | A slow/cold-start request (20 s client timeout) throws the **connection-failure** message ("Không thể kết nối…") — a new user thinks the product is down. Detect `TimeoutError`/`AbortError` in the candidate loop → "máy chủ phản hồi chậm, thử lại". (Feeds UX-04's wrong "commit failed".) |
| **UX-25** | fable 1.1 | [AppShell.tsx:166](../../frontend/src/AppShell.tsx:166) `>= 49` vs [TrialBanner.tsx:7](../../frontend/src/components/TrialBanner.tsx:7) `=50` | Trial locks at 49 while copy promises 50. Gate at `>= 50` (or one shared constant); let the backend 402 be authority. |
| **UX-26** | gpt P1 | [_query_pipeline.py:1204](../../backend/routers/_query_pipeline.py:1204); [TrialBanner.tsx:48](../../frontend/src/components/TrialBanner.tsx:48) | Trial always answers from the shared heavy demo DB (by design) but the UI never says "dữ liệu mẫu". Add an explicit sample-data label in the response/UI (don't silently mix a selected template with the heavy demo DB). |
| **UX-27** | fable 4.3 | [briefing_engine.py:589](../../backend/briefing_engine.py:589) | The executive briefing email (most-forwarded artifact) is half-English — table headers "KPI/Current/Prior/Delta/As of", anomaly lines, and the LLM-failure **headline** fallback. Localize the static strings (curated VN, not LLM translation). |
| **UX-28** | fable 4.4 | [briefing_engine.py:658](../../backend/briefing_engine.py:658) | "Sections" checkboxes are persisted but `render_briefing_email` never reads them → the config UI is a placebo. Thread `schedule["sections"]` into the template context (or hide the toggles until wired). |
| **UX-29** | gpt P4 | [briefing_engine.py:744](../../backend/briefing_engine.py:744); [BriefingsPanel.tsx:234](../../frontend/src/components/BriefingsPanel.tsx:234) | "Send test" with no `RESEND_API_KEY` stores `status="sent"` and the UI says "Đã gửi test" — but nothing was emailed. Return `dry_run`/`provider_not_configured` → "bản xem trước đã tạo, chưa gửi email". |
| **UX-30** | fable 4.6 | [BriefingsPanel.tsx:148](../../frontend/src/components/BriefingsPanel.tsx:148) | Admin "mine" filter compares `owner_user_id` against **email** (distinct fields) → matches nothing → falls back to **all** schedules → editing others' hits the owner-only rule with an opaque error. Filter on the actor's user id (expose it in the payload); render non-owned schedules read-only. |
| **UX-31** | fable 3.6 | [chart_drill.py:291](../../backend/chart_drill.py:291); [ArtifactsPanel.tsx:17](../../frontend/src/components/ArtifactsPanel.tsx:17) | Every chart drill persists an `investigation` artifact "Drill: X=Y" → after two weeks the "Báo cáo" governance tab is drowned in drill rows. Give drill lineage its own artifact type/status excluded from the default Reports listing. |
| **UX-32** | fable 3.11 | [ChatPanel.tsx:60](../../frontend/src/components/ChatPanel.tsx:60) | Auto-scroll to bottom on every stream event hijacks a user scrolled up to reread. Only auto-scroll when the viewport was already at/near the bottom. |
| **UX-33** | fable 3.10 | [query.py:1259](../../backend/routers/query.py:1259); [useChat.ts:538](../../frontend/src/hooks/useChat.ts:538) | Streamed deterministic summary is hard-**replaced** by the LLM insight mid-read (jarring swap). Label the streamed text "tóm tắt nhanh" and transition rather than hard-replace. |
| **UX-34** | fable 5.2 | [useChat.ts:505](../../frontend/src/hooks/useChat.ts:505) | Mid-stream failure shows unaccented "Da co bang du lieu…" (looks like an encoding bug) + a mojibake string-match to classify timeouts. Replace with properly-accented VN; classify the timeout by error type, not by matching mojibake text. Pairs with UX-35. |

---

## Commit plan (per AGENTS §5b.1 — commit often; one logical unit each)
Group into ~8 commits so the single PR stays reviewable:
1. **T0 batch-close** — UX-03 (+ contract-test section), UX-10, UX-11, UX-12
2. **T1a** — UX-01 (dashboard data_issues contract) + test
3. **T1b** — UX-02 (chat Investigate gate+period) + UX-04 (import-commit timeout/poll)
4. **T2** — UX-05, UX-06, UX-07, UX-08, UX-09
5. **T3** — UX-13, UX-14, UX-15, UX-16, UX-35
6. **T4** — UX-17, UX-18, UX-19 (+ contract-test where numbers change)
7. **T5** — UX-20, UX-21, UX-22, UX-23
8. **T6** — UX-24 … UX-34 (copy/polish)

Land T0→T1 first (they're pilot-path + close the net gap); T5/T6 can trail if time runs short — flag anything dropped, don't silently cut.

## DoD (gates — run ALL independently, report SHAs; §5b.4/5b.9)
- `ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402` → 0
- **`OPENAI_API_KEY=test-key` `pytest tests/backend -q`** with `.env` aside → green (hermetic; the investigate/insight edges route to the LLM — a real key masks a CI 401)
- **Postgres lane, fresh volume** (UX-01/06/11/12/17/19 touch backend SQL/PG): `docker compose down -v && docker compose up -d postgres --wait && DATABASE_URL=…:5432/ptsc_ai pytest tests/backend -m postgres -q`
- **`cd frontend && npm run test:run && npm run build`** — **mandatory this batch** (most findings are FE)
- `python scripts/check_schema_sync.py --all` clean · `python scripts/verify_demo_9q_local.py` 9/9
- **Cache bump** only if UX-08 (or any T-item) changes chat query-answer text — call it out; otherwise none.
- **`test_number_integrity_contract.py`** extended for every number-emitting change (UX-03 mandatory; UX-06/17 if they alter emitted numbers).

## Explicitly OUT of scope
- The Tier-2 heavy-first `profile_for` refactor (UX-15's backend context scoping is a targeted key change, **not** the refactor).
- Any Stripe file.
- Re-opening the 4 verified hardening commits already on this branch — build on top, don't rebase them.

## Cross-audit dedup (so nothing is double-implemented)
`[both]` items = one fix each: **UX-01** (dashboard data_issues), **UX-07** (AI-label provenance), **UX-09** (drill error surface). gpt's investigation zero-baseline = **UX-03** (distinct from fable's investigate findings UX-02/17/18). The dataset-version theme spans **UX-10/11/12** + our shipped P1 — one mechanism, three surfaces.
