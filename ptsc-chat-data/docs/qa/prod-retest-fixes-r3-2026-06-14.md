# CTO Fix Report — Prod QA Re-test Round 3 (2026-06-14)

**Branch:** `sprint/qa-retest-r3-2026-06-14` (off v7 `37db205`) → CTO merge to `v7-fast-track`.
**Cache:** `sql-v79-…` → **`sql-v80-intent-refinement-drillctx`**.
**Source QA:** [prod-retest-results-2026-06-14.md](prod-retest-results-2026-06-14.md) — round 2 left 3 open (after #8/#11 confirmed PASS).

Round 2 confirmed **#8 (P0 fusion margin) and #11 (P2 OEE suffix) FIXED**. This round closes the 3 open items. **Every root cause was reproduced locally first** (round 2 taught us not to trust the symptom or the hypothesis): two of QA's three diagnoses were wrong, and one of my round-2 calls (#1 = "stale cache") was wrong.

---

## #1 (P1) — Short-form `Sản lượng theo ngày` → `greeting_or_help`

**My round-2 call ("stale cache") was wrong.** Reproduced locally: the classifier is `request_intent.classify_request_intent`, which runs **before** the planner — my round-2 planner-level repro never reached it. `ANALYTICS_PATTERN` has **no mechanical vocab**, so short operational questions (`Sản lượng theo ngày`, `OEE theo ngày`, `Downtime theo máy`) match no analytics keyword → `_is_low_signal_question` flags any ≤4-token query → `greeting_or_help`.

**Fix (template-aware, not a global broadening):** new `_has_template_analytics_signal(question, template_slug)` recognizes the **workspace template's own** KPI vocabulary (`TEMPLATE_KPI_KEYWORDS`, the same patterns `planner_intent.detect_kpis` uses) and guards the two greeting short-circuits. **Why not just add the words to `ANALYTICS_PATTERN`:** that global pattern also drives the document-lookup *hybrid* decision, so adding `downtime` flipped a pure-SOP question (`Theo SOP bảo trì CNC, khi downtime…`) to SQL+RAG hybrid — a real regression in `test_mechanical_sop_pure_document_question_routes_to_rag`. The template-aware path fixes #1 while keeping that pure-document routing intact.
File: `backend/request_intent.py`.

---

## NEW (P1) — M2 cross-question contamination (OEE after a customer query)

**QA attributed this to `user_memory_inject.py` (M2) — also wrong.** Reproduced locally: the misroute comes from the **within-session refinement-followup** logic in `planner.py`/`planner_intent.py`, not user-memory. The temporal phrase "trong tháng gần nhất" trips `is_temporal_refinement_candidate`; the topic-switch guard `is_refinement_compatible_with_previous` *exists* but computes `mentioned_kpis` only from the heavy-only global `KPI_KEYWORDS`, which lacks `oee` — so the OEE→customer switch goes undetected and the question inherits the prior customer plan (`intent=customer, kpis=[sales_revenue]`, OEE dropped).

**Fix (same root family as #1):** union the current template's `TEMPLATE_KPI_KEYWORDS` matches into `mentioned_kpis`, so a mechanical KPI (`oee`) is seen as a topic switch → not a refinement → the OEE question is planned fresh. Genuine same-topic temporal refinements still pass (regression-guarded).
File: `backend/planner_intent.py`.

---

## #6/#7 (P1) — Drill heavy-column contamination — **evidence-first, NOT yet confirmed fixed**

Round-2 `apply_where_clause` fix made the drill SQL *execute*; the labels are still heavy (`giá trị dự án`/`project_value`). QA's "B8 builder uses heavy aliases" is **wrong** — B8 emits `customer_name/channel/sales_revenue/order_count`. The heavy columns come from the **heavy customer-detail builder** (`planner_sql.py:1285`), which only runs when `get_current_org_template()` resolves to `heavy_industry`. **Locally the drill resolves to mechanical correctly — I cannot reproduce the heavy resolution.** So on prod the ambient request-context org is evidently stale/empty by the time the drill's pipeline runs, and `get_current_org_template()` falls back to `heavy_industry`.

**Fix (two parts, honest):**
1. **Robustness (likely fix):** `chart_drill.execute_drill` now wraps `run_pipeline` in an explicit `request_context_scope` built from the drill's own `access_context` org — so the template can't fall back to heavy mid-drill (idempotent; nullcontext when no org resolved). A regression test proves it: with the ambient context set to heavy/`default`, the drill still resolves to `mechanical_manufacturing` from `access_context`.
2. **Confirmation (required):** two PII-safe `chart_drill:` log lines emit the resolved org_id, template, dimension, and result **column names**. **This is NOT declared fixed until QA re-runs the drill on prod and the captured columns are mechanical (no `giá trị dự án`)** — and the logs will pinpoint the cause if part 1 didn't fully close it.
File: `backend/chart_drill.py`.

---

## Verification (integrated A+B+C, all green)

| Gate | Result |
|---|---|
| ruff `E,F,W` | **0** |
| backend `pytest tests/backend -q` | **1627 passed**, 33 skipped, 0 failed (+ new tests) |
| Postgres lane `-m postgres` | **68 passed**, 0 failed |
| demo 9q (heavy regression for the shared planner/intent changes) | **9/9** |
| schema sync | clean |
| frontend | unchanged (no FE files touched this round) |

**New regression tests (real calls, no stubbing the function under test):**
- `test_request_intent_short_form.py` — short operational questions → `analytics_query` across templates; greetings still greet; SOP stays pure-document.
- `test_refinement_topic_switch.py` — customer→OEE keeps OEE intent; genuine same-topic refinement preserved.
- `test_chart_drill.py::test_drill_resolves_template_from_access_context_not_ambient` — drill resolves template from `access_context` even when the ambient context is heavy/default (captures `heavy_industry` with the fix neutralized — proven non-tautological).

## QA re-test targets (prod)
- **#1:** `Sản lượng theo ngày`, `OEE theo ngày`, `Downtime theo máy` (fresh session) → real data + chart, not "greeting/help".
- **M2:** ask `Top 5 khách hàng theo doanh thu`, then `OEE theo ngày trong tháng gần nhất` **in the same session** → OEE trend chart, not a customer ranking.
- **#6/#7 (the one to scrutinize):** `Top 5 khách hàng theo doanh thu` → click a customer → drill table must be **customer/channel/revenue/order**, never `số lượng dự án`/`giá trị dự án`. **Capture the `chart_drill:` log lines** (org_id, template, columns) — if it still shows heavy, the logs tell us exactly why and I follow up.
