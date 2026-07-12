# Dev Fix Report — QA prod findings (2026-07-11)

**Branch:** `sprint/qa-2026-07` (off v7-fast-track `8d4c0b4`) → CTO review + merge.
**Cache:** `sql-v95-chat-trust-guards` → **`sql-v96-qa-2026-07-routing-guards`**.
**Brief:** [DEV_BRIEF_qa_findings_2026-07-11.md](DEV_BRIEF_qa_findings_2026-07-11.md) — read that first; this is the fix report against it.

## §0 — confirmed not bugs (untouched)

C2 (OEE ranking) and C8 (WIP 43tr vs 235tr) were CTO-verified as correct ORCA behavior — the QA `ANSWER_KEY.md` used against them was wrong (OEE proxy formula ignored the Performance term; WIP summed 5 snapshot dates for a point-in-time stock metric). Per the brief, `test_data/ANSWER_KEY.md` (external, QA-owned, not in this repo) was already corrected by the CTO before this brief was written. No code touched for these two.

## F1 — dimensionless revenue mis-route (D3, P0) — FIXED

**Root cause:** `planner._is_mechanical_total_revenue_question` required the literal word "tổng" — "Doanh thu tháng này" (no "tổng") fell through to the product-breakdown builder's `dims=("product_name", "")` catch-all, producing byte-identical SQL to "Top 5 SKU theo doanh thu" (looked like a stale cache; was deterministic mis-routing).

**Fix:**
1. `_is_mechanical_total_revenue_question` no longer requires "tổng" — a revenue keyword with no entity mentioned is the total signal.
2. `_extract_explicit_month` now resolves "tháng này"/"tháng nay" to the current calendar month (same mechanism as an explicit "tháng 5/2026"), feeding the existing `_explicit_month_filter` plumbing so the total-aggregate builder actually filters by period.
3. `sql_engine._is_empty_result` broadens the #7 current-period-empty→latest-period fallback's emptiness check — a no-GROUP-BY aggregate over zero matching rows returns ONE row of NULL/0 (SQL SUM/COUNT semantics), which the old `not rows` check couldn't see.

Tests: `test_f1_mechanical_dimensionless_revenue.py` (unit + real-runtime `run_pipeline` proving the fallback notice fires), `test_postgres_sql_path.py::test_mechanical_dimensionless_revenue_builds_total_and_runs_on_postgres` (PG execution).

## F2 — AR "who owes most" routes to sales revenue (C9, P0) — FIXED

**Root cause (two bugs, per brief):**
1. Intent gap: the AR regex required "công nợ"/"phải thu" — bare "nợ nhiều nhất" fell through to the default `sales_revenue` KPI.
2. Metric gap: even when AR intent fires, the plan-validation ORDER BY check compared the literal metric name `ar_days_outstanding` against the builder's (correct) `ORDER BY outstanding_amount` — never a match — so a correct, amount-ordered answer was flagged as a violation and sent through an LLM "correction" that could re-order it by days.

**Fix:**
1. `planner_intent.TEMPLATE_KPI_KEYWORDS["mechanical_manufacturing"]`: broadened to match "nợ" as a standalone word (covers "nợ nhiều nhất", "còn nợ", "dư nợ").
2. `sql_engine._validate_sql_result_against_plan`: the ORDER BY check now accepts any of the metric's registered alias columns (`_metric_alias_candidates`), not just the literal metric name — strictly loosens the check.

Tests: `test_f2_ar_owes_most_amount.py` (phrasing routing, SQL ordering, validation no-longer-flags, end-to-end run_pipeline proving a customer with a BIG amount but FEW days ranks first with zero corrections).

## F3 — OTD wrong in chat (C5, P0) — DEFENSE-IN-DEPTH FIX

The CTO's own repro note that the exact chat-vs-dashboard divergence trigger is uncertain ("LLM re-plan / period / phrasing"). Every reasonable phrasing tested (fresh question, follow-up in a realistic session sequence) already routes deterministically through `_mechanical_otd` with high confidence and zero plan violations — the exact QA repro wasn't reproducible without their literal question text and real dataset. Closed the class defensively instead:

1. `_mechanical_otd` never applied a date filter at all (unlike its sibling `_mechanical_downtime`, which already does) — genuine gap, closed with `_explicit_month_filter(plan, "so.promised_date")` across all four dimension branches.
2. `sql_engine._validate_percentage_metric_range` (new): `otd_pct` is a strict 0–100 metric — a sub-1 value fails loud with an honest message instead of ever rendering (e.g. "0.50%" when truth is 44.4%). Scoped narrowly to `otd_pct` (never legitimately <1% for a real business), so it can't false-positive on a metric that can legitimately be tiny (e.g. `defect_rate_pct`).

Tests: `test_f3_f4_otd_downtime_routing.py`, `test_postgres_sql_path.py::test_mechanical_otd_explicit_month_filter_runs_on_postgres`.

## F4 — downtime-by-reason not grouped in chat (C4, P1) — DEFENSE-IN-DEPTH FIX

Same investigation outcome as F3: `_mechanical_downtime` already groups by `reason_code` correctly for every phrasing tested, and already applies its date filter. Added a fail-loud guard: `downtime_hours_by_reason` is, by name, a by-reason breakdown — a result missing the `reason_code` column (QA saw a single scalar "74,27") is now a plan violation that self-heals via the existing LLM-correction loop instead of silently rendering a scalar total. Exempted for `query_mode=="trend"` since the dashboard's own 6-month downtime trend card legitimately groups this same metric by month.

Tests: `test_f3_f4_otd_downtime_routing.py` (scalar-result-fails, correct-breakdown-passes, trend-shape-exempt).

## F5 — leaked internals + heavy-first follow-up (D6, P0) — FIXED

**Root cause ("heavy-first instance H", flagged as still-open in the 2026-06-24 audit):** a generic-ranking follow-up could resolve `intent="asset"` + `ranking_metric="asset_downtime_hours"` for a mechanical tenant — a heavy-only profile requiring `fact_asset_utilization`/`dim_asset`. The resulting `ValueError` ("Disallowed table access: ...") was shown to the user verbatim, table names included, as both the chat error and (per QA) as suggestion chips.

**Three-part fix:**
1. `planner.heuristic_plan`: `RISK_METRIC_BY_ENTITY` is now remapped through `LEGACY_KPI_TEMPLATE_MAP` per template, mirroring the remap `detect_kpis` already applies.
2. `planner._sanitize_plan`: `plan.intent` is now validated against the CURRENT template's supported intents (`_supported_intents_for_template`) instead of the global heavy-industry set — closes the actual leak path (the follow-up inheritance helpers copy `previous_plan.intent` from conversation history without re-validating it).
3. `routers._public._sanitize_pipeline_error_detail` (new): a planner/SQL-validator `ValueError` is redacted to an honest abstain message before reaching chat, for any tenant (not just `PUBLIC_DEMO_MODE`). `sql_engine._warn_if_heavy_leak_at_plan_time` (new): extends the heavy-leak observability net to fire at PLAN time, before SQL is generated — closing the blind spot where a profile-resolution failure raised before the executed-SQL-only `_warn_if_heavy_leak` ever ran.

Tests: `test_f5_heavy_metric_followup_leak.py`.

## F6 — silent AR mapping data loss (B9/C9, P0) — FIXED

**Root cause:** `days_outstanding`/`outstanding_amount` had a `schema.sql` `DEFAULT 0`, so `_schema_required()` never flagged them as required for import — an unmapped or mis-mapped source column silently committed with every row at 0, while the UI showed "Đã xác nhận".

**Two-part fix:**
1. `required_override: true` on both columns in `templates/mechanical_manufacturing/import_meta.yml` — an unmapped column now blocks the table at preview/commit instead of defaulting silently.
2. New fail-loud guard in `_canonical_tables_from_plan`: a required numeric column that IS mapped but resolves to 0 on every row (≥3 rows, to avoid false positives on tiny fixtures) blocks the table with a new `required_numeric_column_all_zero` issue.

Tests: `test_ar_aging_mapping_failloud.py` (unmapped-blocks, mapped-but-all-zero-blocks, positive end-to-end commit path).

## F7 — polish batch (J1/J5/D1/D5) — PARTIALLY FIXED

**Fixed:** "production yield" showed untranslated as a chat column header (J1/C6). `production_yield` and its sibling mechanical production-line columns (`yield_pct`, `output_actual`, `output_planned`, `attainment_pct`, `variance_qty`) had no `FIELD_LABEL_OVERRIDES` entry and fell through to the raw token-by-token humanizer, which doesn't know those tokens. Added Vietnamese overrides for all six.

**Investigated, not fixed — open items (documented per the brief's "honest partial status" instruction rather than guessed):**
- **J1 "mã mã SKU" duplicated word.** Searched every plausible source: `field_label`/`FIELD_LABEL_OVERRIDES` (single, correct "mã SKU" entry, no duplication), `insight.py`'s narrative/chart-label construction, `fusion.py`'s SQL-authority sentence builder, the (flag-off) chart-drill dimension labels, and the frontend's table/entity-chip rendering (no hardcoded "Mã " prefix found anywhere in `frontend/src`). Could not locate the exact duplication mechanism with confidence.
- **J5 persona: tone not visibly changing + first dropdown click needs a second click.** `PersonaSelector.tsx`'s click handler (`onChange`) synchronously updates state, writes to `localStorage`, and closes the dropdown on the first click — no obvious staleness bug in the component itself. `useChat.ts` reads `readPersonaId(personaStorageKey)` fresh (not from a stale closure) at send time. Could not reproduce a first-click failure via static analysis; "tone not visibly changing" may be inherent LLM-prompt-following variance rather than a wiring bug — CLAUDE.md's contract is numbers-never-change-by-persona, which QA confirmed holds.
- **D1/D5 right panel stuck on "Đang phân tích dữ liệu…" despite a completed status.** Traced the SSE `'error'` event handling in `useChat.ts`'s `sendMessage`: `askQuestionStream` throws on an `'error'` event (used for the 409 clarification path), and the `catch` block's fallback branch (when `hasPartialResponse(currentData)` is false) sets `content`/`clarifyOptions` but never touches `data` — a plausible contributing factor to `effectiveLatestData` in `AppShell.tsx` picking up a stale/placeholder-carrying message, but reproducing the exact "completed status + stuck placeholder" combination needs a live browser session with real conversation history, which wasn't available in this pass.

These three remain as follow-up work; a live-browser QA pass (or a dev session with `npm run dev` + real backend) would resolve them faster than further static analysis.

## Gates (run independently, this sprint)

- `ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402` → 0
- `pytest tests/backend -q` (OPENAI_API_KEY=test-key, real `.env` aside) → see PR body for the exact final count
- Postgres lane (`docker compose down -v && up -d postgres --wait`, fresh volume): general lane green; `test_rag_pilot_hardening_postgres.py` has 6 pre-existing failures ("expected 1536 dimensions, not 256") verified present on `v7-fast-track` HEAD *before* this branch's changes — unrelated to this sprint, not touched.
- `python scripts/verify_demo_9q_local.py` → 9/9
- `python scripts/check_schema_sync.py --all` → clean
- `cd frontend && npm run test:run && npm run build` → see PR body

## Priority order followed

F6 → F5 → F1 → F2 → F3+F4 → F7, per the brief.
