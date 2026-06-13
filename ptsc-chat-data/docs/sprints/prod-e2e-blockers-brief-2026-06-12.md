# Dev Brief — Prod E2E blockers (2026-06-12)

**Target branch (≠ v7):** `sprint/prod-e2e-blockers-2026-06-12` off `v7-fast-track` HEAD. **You do NOT merge to v7** — push your branch; CTO re-runs full gates (incl Postgres lane) and decides the merge.
**Source:** QA prod E2E pass [docs/qa/prod-e2e-results-2026-06-12.md](../qa/prod-e2e-results-2026-06-12.md) on the **mechanical_manufacturing** Growth tenant. CTO has independently reproduced the root causes below.
**Prod base:** v7 `687a224`, cache `sql-v68`, C2 drill/brush + M2 memory ON.

**Hard constraints (non-negotiable):** don't touch Stripe files; generic ORCA branding; never `--no-verify`/amend/force-push; gitleaks + mojibake hooks must pass; `.env` secrets never in commits/docs; co-author every commit `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`. **Cache bump** (`backend/cache.py`) in its own commit when planner/SQL/chart-metric/answer-routing semantics change (WS2/WS3/WS4 do; WS1 adapter + WS5 copy are behavior-preserving for cache keys — confirm with CTO). One concern per commit. **When you touch prod-executed SQL (the dialect adapter, builders), run the Postgres lane** (`docker compose up -d postgres && DATABASE_URL=…:5432/ptsc_ai pytest tests/backend -m postgres`).

**Workflow:** reproduce each before fixing (don't fix blind), then implement, then self-test + save results to `docs/audit/prod-e2e-blockers-smoke-2026-06-12.md` (commit it). Honest NOT-READY self-reports are expected and fine — CTO re-verifies independently.

---

## WS1 — P0 **LIVE CRASH**: relative-date `date(...)` leaks SQLite syntax to Postgres

**Symptom (prod):** `OEE theo ngày trong tháng gần nhất` → `function date(unknown, unknown, unknown) does not exist`.
**Repro (deterministic, no DB):**
```python
from data_connector import PostgreSQLConnector as P
P._adapt_sql("… WHERE run_date >= date('now', 'start of month', '-1 month')")   # LEAKS (singular 'month')
P._adapt_sql("SELECT date('now','start of month') AS m")                         # LEAKS (2-arg, no offset)
```
**Root cause:** `data_connector._adapt_sql` ([backend/data_connector.py](../../backend/data_connector.py)) only converts `date(<x>, 'start of month', '-(\d+) months')` — **plural `months` + an offset only**. It misses (a) singular `'-1 month'`, (b) the 2-arg `date(x, 'start of month')` (no offset), and likely `'+N month(s)'`. The `strftime` day-grain hole was fixed last round; this is the sibling `date(...)`-modifier hole.

**Fix:**
1. Extend the start-of-month adapter rules: accept `month` **or** `months` (optional `s`), handle the **2-arg** form → `date_trunc('month', (x)::date)::date`, and `±N` offsets → `(date_trunc('month',(x)::date) ± interval 'N month')::date`. Keep the existing ROUND/strftime/GROUP_CONCAT rules untouched.
2. Map the `'now'` literal to `CURRENT_DATE` in these forms (today `'now'::date` happens to work but is fragile).
3. **Audit the source:** grep builders + LLM SQL prompt for any emission of `date('now', 'start of month', …)`. Prefer the existing `sql_dialect.month_offset()` / `date_cast()` helpers in deterministic builders so the adapter isn't the only line of defense. The LLM path stays adapter-protected.

**Tests:** unit on `_adapt_sql` (all 4 forms → no `date('now'`/`strftime` leak; correct `to_char`/`date_trunc`); **non-vacuous Postgres-lane** test mirroring `test_day_grain_strftime_runs_on_postgres` (raw form raises `UndefinedFunction`, adapted runs). 
**DoD:** no relative-date day-grain query leaks SQLite `date(...)`; PG lane green. ⚠️ **Live crash — CTO may hotfix this ahead of the sprint; coordinate to avoid a conflict.**

---

## WS2 — P0/Heavy: mechanical planner mis-classifies dimension/intent

The deterministic builders are correct; the **planner routes to the wrong one**. Two confirmed cases:

**2a. Total-aggregate answered as product ranking.** `Tổng doanh thu hiện tại là bao nhiêu?` → returns `Gear housing aluminum … 315,93 triệu` (a product breakdown) instead of one total number.
- Root: a "tổng/total + no explicit dimension" question still gets a product dimension → `GROUP BY product`.
- Fix: detect total/aggregate intent (tổng / tổng cộng / total + no entity dimension) → single `SUM(...)`, no GROUP BY.

**2b. Entity-ranking answered by time grain.** `Máy nào có downtime nhiều nhất trong tháng 5/2026?` → groups by `2026-05` (period), not by machine. Never reaches `_mechanical_downtime` (which correctly `GROUP BY m.machine_name`).
- Root: the time phrase `trong tháng 5/2026` set time_grain/period as the **grouping dimension**, overriding the explicit machine dimension from `máy nào`.
- Fix: when an explicit **entity** dimension is present (`máy nào` / `khách nào` / `sản phẩm nào` / `dự án nào`), a time phrase must be treated as a **WHERE filter**, not the GROUP BY dimension. Route to `_mechanical_downtime` with a month filter.

**Loci:** [backend/planner_intent.py](../../backend/planner_intent.py) (dimension/intent detection, `TEMPLATE_KPI_KEYWORDS`), [backend/planner_sql_nonheavy.py](../../backend/planner_sql_nonheavy.py) (`_mechanical_downtime` trigger + a total-revenue aggregate builder), [backend/planner.py](../../backend/planner.py).
**Tests:** extend `tests/backend/test_nonheavy_core_coverage.py` — 2a asserts single-row total (no GROUP BY); 2b asserts `GROUP BY … machine_name` + a `WHERE … run/incident date in 2026-05` filter, top entity is a **machine** not a period. Numbers correct vs seed.
**Cache bump:** yes (routing semantics change).

---

## WS3 — Heavy: chart metric correctness + mechanical day-grain line/brush

**3a. Chart plots the wrong measure.** `Top 5 khách hàng theo doanh thu` charts `số đơn hàng` (order_count) instead of `doanh thu`; inconsistent across persona/cache runs (headline number stays correct).
- Root: `_pick_primary_metric` ([backend/insight.py:948](../../backend/insight.py)) uses a **heavy-centric hardcoded preference list** (`profit/revenue/margin/project_progress/…`) and **ignores the plan's `ranking_metric`**. A `sales_revenue`-named column isn't in the list → falls to `numeric_cols[0]` which can be `order_count`. Persona/cache variance comes from the LLM-chart vs fallback-chart paths disagreeing.
- Fix: thread the plan's **`ranking_metric` / requested measure** into chart-config selection so the primary y-key is the metric the question ranked by — **deterministic regardless of persona/cache**. (Add template metric names like `sales_revenue` as a fallback, but ranking_metric should win.)

**3b. Mechanical day-grain trends don't render line+brush.** `OEE theo ngày trong tháng 5/2026` (exact month, no crash) returns daily rows but **no chart/brush**; `Sản lượng theo ngày theo máy` same.
- Root: verify `_x_is_time_axis` ([backend/insight.py](../../backend/insight.py), added last round) actually fires for the day column these mechanical builders/LLM emit (alias may not be `period`, values may not be dash-date-shaped if it's a single date). Confirm chart type resolves to `line` + `brushable` for a multi-row day series.
- Fix: make the day-grain mechanical result produce a brushable line when there are ≥2 day points.

**3c. Label duplication.** `OEE (hiệu suất thiết bị) (hiệu suất thiết bị)`.
- Root: `semantic.py:775` `"oee": "OEE (hiệu suất thiết bị)"` — the label already contains the parenthetical, and `field_label` is applied a second time over an already-labeled column. Find the double-apply site (axis/series label building in `insight.py`) and apply the label once.

**Loci:** [backend/insight.py](../../backend/insight.py) (`_pick_primary_metric`, chart config build, axis/series labels), [backend/semantic.py](../../backend/semantic.py).
**Tests:** a revenue-ranking question → chart primary y-key is the revenue column (never order_count) under **both** Neutral and CFO persona; label not duplicated; mechanical day-grain (≥2 days) → `type=="line"` + `brushable`.
**Cache bump:** yes (chart output changes).

---

## WS4 — Heavy: SQL+RAG fusion answer is internally inconsistent

**Symptom:** `Dựa trên doanh thu SKU và SOP bảo trì CNC…` → SQL section leads with `Makino V33 CNC Mill` (by `sales_revenue`) but the conclusion prioritizes `AIDA NC1 Press 110T` (by downtime); markdown artifacts (`---`, `>`) appear; chart uses `số lượng run`.
- Root: the fusion narrative has **no single explicit ranking criterion** — it mixes revenue and downtime and contradicts itself.
- Fix: enforce one stated ranking criterion in the fusion synthesis — **SQL numbers first, document evidence second**, a single lead entity consistent with the stated criterion, no contradictory recommendation. Strip markdown artifacts from the rendered answer. Chart should follow the same primary measure (ties to WS3a).

**Loci:** [backend/fusion.py](../../backend/fusion.py) (`fuse_responses` prompt + post-process), fusion gate in [backend/routers/query.py](../../backend/routers/query.py).
**Tests:** a fused answer names exactly **one** lead entity consistent with its stated criterion; output contains no raw `---`/`>` markdown artifacts. (Use a deterministic/mocked fusion input so the test is stable.)
**Cache bump:** yes (fusion answer semantics).

---

## WS5 — P2: UX / copy polish

- **5a. Debug rationale leaks to the chat bubble:** `Hệ thống hiểu câu hỏi theo metric 'revenue' và dimension 'generic'.` from `_decision_metadata` ([backend/sql_engine.py:271](../../backend/sql_engine.py), `auto_with_explain` band). Don't surface raw metric/dimension internals to users — rephrase to plain language or suppress. (`dimension 'generic'` is a symptom of WS2.)
- **5b. Drill modal raw label:** still shows `Drill: customer_name = Samsung…`. Last round's `_dim_label` fix covered the synthesised drill *question*; the modal's drill-metadata line (FE `DrillResultModal` / lineage `drill_dimension`) still renders raw. Map it via the VN label.
- **5c. Stale placeholder:** `Đang phân tích dữ liệu...` persists in the main result panel on completed unsupported / mechanical-mismatch cases. Clear it on completion for those branches.
- **5d. RAG doc count inconsistent:** Hub shows `Tài liệu RAG 0/50` while the wizard says `2/50` and RAG queries return sources. Single source of truth for the count.
- **5e. (lower) RAG follow-up suggestions** after a document answer are generic SQL suggestions, not document-aware.
- **5f. (investigate) Row-count question ~40s** to settle. Profile the readiness/row-count path; it should not block the answer for ~40s.

**Loci:** `backend/sql_engine.py` (_decision_metadata), `frontend/src/components/DrillResultModal.tsx` + lineage, `frontend/src/components/…` (placeholder state, Hub doc count), RAG count source.

---

## Sequencing & gates

1. **WS1 first** (live crash; surgical). 2. **WS2 + WS3** (correctness — these define "prod-green"). 3. **WS4** (fusion). 4. **WS5** (polish).
**Per-branch gates before CTO merge:** `ruff … E,F,W` = 0 · `pytest tests/backend -q` green ×2 · **PG lane green** (WS1/WS2) · `npm run build && npm run test:run` (WS3/WS5 FE) · demo 9/9 · `check_schema_sync.py --all` clean · `check_mojibake.py` clean.
**After merge:** CTO reruns the **targeted regression** = the exact QA questions in the results doc (total revenue, downtime-by-machine, OEE-theo-ngày relative + exact, top-customer chart metric under 2 personas, fusion) **before** QA completes the remaining A–L cases (mobile, tenant isolation, multi-file import, invite/briefing).

## Out of scope (note, don't fix here)
Mobile pass, tenant-isolation K1, multi-file import, invite/member/briefing side-effects, full memory-delete flow — these are QA-run cases, not code fixes; they resume after the blockers land.
