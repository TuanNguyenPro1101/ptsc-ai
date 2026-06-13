# Dev Brief — Prod E2E A-L follow-ups, Batch 2/3/4 (2026-06-13)

Source findings: [docs/qa/prod-e2e-a-l-results-2026-06-13.md](../qa/prod-e2e-a-l-results-2026-06-13.md).
Batch 1 (mechanical production day-grain + metric routing) is **already done by CTO** (v7 `3f4341c`, cache `sql-v75-production-day-grain`). This brief covers the remaining 3 batches.

## Read first (mandatory — AGENTS.md §0)

`README.md` → `AGENTS.md` → `CLAUDE.md` → `MEMORY.md`, then **`docs/ORCA_E2E_PIPELINE.md`** before touching the query/insight/chart/fusion path.

## Hard constraints (non-negotiable)

- **Do NOT touch Stripe files** (`billing_webhooks.py`, `stripe_state_machine.py`, `billing.py` Stripe sections).
- Generic **ORCA** branding only — never PTSC/PVN/real customer names in new content.
- Never `--no-verify`, never amend, never force-push. Gitleaks + mojibake hooks must pass.
- `.env` secrets never in commits/docs.
- Co-author every commit: `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`.
- **You do NOT merge to `v7-fast-track`.** Each batch → its own branch off `v7-fast-track` HEAD; push it; CTO re-runs full gates (incl the Postgres lane) and decides the merge.
- **Cache bump** (`backend/cache.py` `CACHE_KEY_VERSION`) in any batch that changes answer text/labels/routing — its own clearly-labeled commit line. Batch 2 + 3 need a bump; Batch 4 only if the filename/label changes the cached answer payload.
- **Verify the REAL path.** Component-level repro (`heuristic_plan` / `build_deterministic_sql` / a formatter in isolation) can PASS while the live `/api/query` pipeline FAILS — and the prod mechanical tenant runs on **imported** data, which can diverge from the canonical local fixture. Drive the actual questions; for drill, exercise `/api/query/drill`. **Never monkeypatch the function under test to a constant** (that masked the v73 chart bugs — CI green, prod red).

## Gate before you report (each branch)

```
ruff check backend/ tests/ --select E,F,W --ignore E501,E402     # → 0
pytest tests/backend -q                                          # green, no new failures
docker compose up -d postgres && DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai \
  pytest tests/backend -m postgres -q                            # green (if you touched prod-executed SQL)
cd frontend && npm run build && npm run test:run                 # green (Batch 2 FE)
cd .. && python scripts/verify_demo_9q_local.py                  # 9/9
python scripts/check_schema_sync.py --all                        # clean
```
Save a short smoke note to `docs/audit/<batch>-smoke-2026-06-13.md` and commit it. A NOT-READY self-report is fine and expected — "green" reports are independently re-verified.

---

## Batch 2 — Drill modal polish  (branch: `sprint/drill-polish-2026-06-13`)

**Goal:** the chart drill modal (point-click + brush-range) must label the right metric, use template-correct Vietnamese labels, and format values — on desktop and mobile.

**Findings (MEDIUM ×3):**
- **C2** — brushing an OEE day-grain range opens a drill whose metric label says **`doanh thu`** even though the values are OEE ratios (~0.51–0.58). Misleading metadata; the range filtering + lineage themselves are correct.
- **C3** — clicking a customer on the mechanical "top khách hàng theo doanh thu" chart drills correctly, but the table uses **heavy-industry labels** `số lượng dự án`, `số lượng hợp đồng`, `giá trị dự án`. Mechanical should read customer/order/SKU/revenue.
- **C3-minor / L** — drill table values are **raw/unformatted** (`337453400`, `0.3279`) while parent charts show friendly VND/percentage. Especially cramped on mobile (L1-4 inherits C3).

**Root-cause leads (confirm, don't fix blind):**
- The v74 chart-label/format fix (ChartView `formatYAxis`, `metric_family_for_column` currency tokens, `field_label`) **did not reach the drill modal** — `DrillResultModal` renders its own table.
- C2: the brush→drill re-query in `backend/chart_drill.py` likely loses the parent metric (OEE) and defaults its label to a revenue/`doanh thu` term. The drill must carry the parent chart's metric key + label through `/api/query/drill` and back.
- C3: the drill table label source is heavy-template/hardcoded rather than `semantic.field_label` for the actual returned columns (which already maps `customer_name`/`sales_revenue`/etc.).

**Loci:**
- `backend/chart_drill.py` (the `/api/query/drill` handler + drill SQL/metric selection), `backend/routers/query.py` (drill route), `backend/schemas.py` (drill request/response — does it carry the metric key/label?).
- `frontend/src/components/DrillResultModal.tsx` (table labels + value formatting). Reuse `ChartView`'s `formatMetricValue` / `unitMetadata` + `columnLabels` instead of re-implementing.

**DoD:**
- OEE brush drill labels the metric "OEE (hiệu suất thiết bị)" (or the parent metric), never `doanh thu`.
- Mechanical customer drill table uses the actual column labels via `field_label` (customer/order/SKU/revenue) — no `dự án`/`hợp đồng` heavy terms on a mechanical tenant.
- Drill table values formatted: currency → VND (`triệu/tỷ đồng`), ratio/pct → `%`, counts → grouped integers; no raw floats. Verified on desktop **and** a mobile viewport.
- Cache bump (drill answer text/labels changed).
- Smoke: drive `/api/query/drill` (point + brush) for an OEE day-grain chart and a mechanical customer-revenue chart; capture the modal label + a couple of formatted values.

---

## Batch 3 — Fusion margin + insight quality  (branch: `sprint/fusion-insight-quality-2026-06-13`)

**Goal:** fusion uses internal SQL for margin (SQL-authoritative) when the question asks for it; deterministic insight stops emitting revenue boilerplate for non-revenue metrics.

**Findings:**
- **G3 (HEAVY)** — `Kết hợp SKU hiện có với báo giá gia công cơ khí, sản phẩm nào cần chú ý nhất về lead time, MOQ và biên lợi nhuận?` → answer was **RAG-dominated**: used quotation evidence for MOQ/lead-time but said "documents don't contain enough info to compute margin." Wrong for fusion — the workspace **has** internal SKU/revenue/`gross_margin_pct` from SQL. The router/synthesis must include the SQL margin side and make it authoritative for `biên lợi nhuận`.
- **P2 (moat-relevant)** — deterministic insight `Nguyên nhân`/`Xu hướng` use generic boilerplate `Khác biệt hiệu quả... từ quy mô doanh thu và biên lợi nhuận` even for OEE / downtime / production-volume questions (irrelevant). Observed across D2, E1, F3.

**Root-cause leads:**
- G3: the SQL+RAG fusion router (`backend/fusion.py` + `backend/routers/query.py` near `_apply_sql_rag_fusion_tier_gate`, lines ~175/465/733) likely didn't trigger the SQL side for the margin sub-question, or the synthesis prompt deferred margin to documents. The SQL-authority guard (`_sql_authority_headline`, the R2 `_guard_fusion_narrative`) should extend to margin: when intent ∈ margin/profit and SQL has `gross_margin_pct`, the figure comes from SQL, docs add MOQ/lead-time context only.
- Insight: `build_deterministic_insight_payload` in `backend/insight.py` — the `causes`/`trends` templates are revenue/margin-shaped regardless of `metric_column`. Make them metric-aware (downtime → "tập trung dừng máy ở …", oee → availability/quality framing, production_yield → volume vs plan). The metric is already chosen correctly by `_pick_primary_metric` (Batch-1/R3 work) — only the **narrative templates** need to branch on the metric family/key.

**Loci:** `backend/fusion.py`, `backend/routers/query.py` (`_apply_sql_rag_fusion_tier_gate`), `backend/insight.py` (`build_deterministic_insight_payload`). **Fusion is delicate** — keep number-invariance (persona/memory must never change SQL numbers) and the SQL-authority headline intact; add tests mirroring `test_fusion.py`.

**DoD:**
- G3: margin headline/number sourced from SQL `gross_margin_pct`; documents supply MOQ/lead-time as supporting evidence with provenance; no "documents lack margin" when SQL has it.
- Insight `Nguyên nhân`/`Xu hướng` reference the actual metric for OEE/downtime/production (no revenue boilerplate on non-revenue metrics).
- Cache bump. Tests in `test_fusion.py` + an insight-narrative test. Number-invariance gate stays green.

---

## Batch 4 — UX / perf (lower priority)  (branch: `sprint/ux-perf-2026-06-13`)

**Findings:**
- **MEDIUM** — after Excel commit the workspace summary shows **`canonical_commit`** instead of the original workbook filename (F1 + carried into J). The review step already shows the real name (`10_excel_chuan_full_…xlsx`) — it's lost only in the final summary. Locus: the import/onboarding commit metadata + the Workspace Hub "Excel data" summary (grep `canonical_commit`). Persist + display the original filename.
- **LOW** — C1 OEE metric label duplicated: `OEE (hiệu suất thiết bị) (hiệu suất thiết bị)`. A label-expansion path applies the gloss twice. Locus: `insight._replace_technical_field_names` / `field_label` glossing (a dedup exists for some paths — find the one still double-applying). 1-line guard + test.
- **LOW** — B2: a single-row aggregate ("Tổng doanh thu") shows confidence `Cần kiểm tra`; consider a higher-confidence/aggregate-KPI treatment.
- **LOW** — D1: after an honest abstain, follow-up suggestions stay project/revenue-themed (low relevance).
- **MEDIUM (perf, separate)** — fusion final narrative ~15.4s and the row-count catalog query ~15s, above pilot target (<5s). Likely multiple sequential LLM calls; investigate parallelizing/caching. **Do this as its own commit/PR** — it's measurement-driven and shouldn't block the label fixes.

**DoD:** original filename shown post-commit; no OEE label duplication (+ test); perf either improved or a documented finding with a proposed plan. Cache bump only if answer text changes (filename/label fixes likely do not change cached `/api/query` answers, but the label dedup does → bump if so).

---

## Sequencing

Batch 2 (drill) and Batch 4 (UX) are independent and can run in parallel. Batch 3 (fusion/insight) should be done carefully and gated hardest (fusion correctness + number-invariance). Each on its own branch; CTO re-gates incl the Postgres lane and decides the merge.
