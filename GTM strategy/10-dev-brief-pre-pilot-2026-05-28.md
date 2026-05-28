# Dev Brief — Pre-Pilot Sprint (Đợt 0 + Đợt 1)

**Date:** 2026-05-28 · **Branch:** `v7-fast-track` (trunk, auto-deploys to prod on push)
**Priority order:** Accuracy > UX/Speed > Cost
**Scope:** This brief covers **Đợt 0 (quick wins)** + **Đợt 1 (accuracy foundation)** only. Đợt 2/3 (decomposition, semantic cache, Redis cache, fusion cache) are **explicitly out of scope** — see §"Do NOT touch yet".

This is a CTO-reviewed re-sequencing of the original roadmap. Several roadmap items were **already built** or **mis-scoped** — read §"Corrections" before starting so you don't rebuild existing code or break a cross-template metric.

---

## Ground rules (read once, applies to every task)

1. **Work on a sprint branch, NOT `v7-fast-track` (it auto-deploys to prod).** `git fetch && git checkout v7-fast-track && git pull && git checkout -b sprint/pre-pilot-2026-05-28`. Push to that branch only. CTO reviews on the branch, then decides the merge to v7. (Process added 2026-05-28 — see AGENTS.md §5b.0. The original run of this sprint pushed to v7 directly; do not repeat.)
2. **One concern per commit.** End commit messages with the `Co-Authored-By` trailer per repo convention. Never `--no-verify`, never amend/force-push without asking.
3. **Generic ORCA branding** in all new copy/strings — not "PTSC".
4. **Do not touch Stripe files** (`billing_webhooks.py`, `stripe_state_machine.py`, Stripe sections of `billing.py`).
5. **Gates before you call anything done:**
   ```bash
   cd ptsc-chat-data
   pytest tests/backend -q                       # ~1272 pass / 33 skip baseline (SQLite-only)
   cd frontend && npm run test:run && npm run build
   python scripts/verify_demo_9q_local.py        # 9/9
   python scripts/check_schema_sync.py --all      # 4-template drift guard
   ```
6. **If you touch SQL that runs on prod** (any builder, `briefing_defaults.py`, `sql_dialect.py`, `data_connector._adapt_sql`): also run the **Postgres lane** (prod is Postgres, default suite is SQLite-only):
   ```bash
   docker compose up -d postgres
   DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai pytest tests/backend -m postgres -q
   ```
   Write `ROUND(expr, n)` plainly — `_adapt_sql` casts `::numeric` for Postgres automatically. Do **not** hand-roll `::numeric`.
7. **Bump `CACHE_KEY_VERSION`** in `backend/cache.py` whenever planner/SQL/KPI semantics change, else cached answers hide your change.
8. **Report format:** push first, then report with the real test counts (run the gates yourself; don't estimate).

---

## Corrections to the original roadmap (important — avoid wasted work)

- **#7 "confidence badge" is already shipped.** `frontend/src/components/InsightView.tsx` has a `ConfidenceBadge` (Tin cậy cao / Đáng tin cậy / Cần kiểm tra) bound to `insight.confidence`; backend already computes it (`_planner_confidence` in `sql_engine.py`, `_heuristic_confidence` in `planner.py`). **Do not rebuild it.** (Out of this sprint; if revisited later, only the "expandable Cách ORCA trả lời" explainer is new.)
- **#10 "RAG citations" partly exists.** `frontend/src/components/EvidenceCard.tsx` already renders citation + confidence + low-confidence warning, and `RagAnswerCard` has empty-state copy. (Out of this sprint.)
- **#6 is NOT "scope VAS metric to heavy only".** The metric is **designed cross-template** (see task #6 below). Read carefully — the wrong fix would drop a legitimate commerce/real_estate metric.
- **#8 has a backend dependency** — it is not pure-FE. See task #8 for the pragmatic v1 scope.

---

# ĐỢT 0 — Quick wins (low risk, ship first)

## Task 1 — (#2) Real-estate "khách mới" (new-customer) deterministic builder
**Why:** 1 in 10 common real_estate questions ("Có bao nhiêu khách mới tháng này") currently falls through to the LLM path instead of a deterministic builder → inconsistent/slower. Closes the real_estate coverage gap (90% → 100%).

**Files:**
- `backend/planner_sql_nonheavy.py` — add the builder (mirror the existing real_estate builders `_real_estate_revenue` ~L322, `_real_estate_occupancy` ~L374, and the customer builder pattern ~L461). Wire it into the dispatcher.
- `backend/planner_intent.py` — ensure a `new_customers` (or reuse existing) metric/dimension is detected for phrasings: "khách mới", "khách hàng mới", "new customers", "bao nhiêu khách mới [tháng/quý này]".
- `tests/backend/test_nonheavy_core_coverage.py` — the case `"Có bao nhiêu khách mới tháng này"` (L81) is the gate; it currently routes to LLM. Make it route deterministic.

**Do:** "New customers in period" = customers whose **first transaction date** falls within the window. Pattern: aggregate `dim_customer` joined to the earliest `fact_sales.contract_date` (or the real_estate revenue fact's date) per customer; count those with first-purchase inside `[start, end)`. Use `sql_dialect` helpers for date bucketing (no raw `strftime`). Confirm the exact date column against `templates/real_estate_services/schema.sql`.

**Acceptance:**
- `test_nonheavy_core_coverage.py` shows the "khách mới" question routing `strategy="deterministic"` → real_estate coverage 100% of data-answerable.
- Postgres lane green (you touched a builder).
- Bump `CACHE_KEY_VERSION`.

**Effort:** Low (1 builder + detection).

---

## Task 2 — (#6) Fix VAS metric `doanh_thu_vas_vs_dieu_hanh` on non-heavy tenants
**Why:** Shared VAS metrics are appended to **every** template (`metric_registry.py` L142–143, L208–211). This metric compares VAS revenue (TK 511*) to an **operational revenue basis that is template-dependent** (`templates/_shared/vas_metrics.yml` ~L115). Its `:ops_revenue_sql` is bound per industry at planner time; the description lists heavy/commerce/real_estate bases but **NOT mechanical_manufacturing**, and if the binding is missing the metric "returns only the VAS leg" → a misleading half-answer.

**This is NOT "scope to heavy only"** — that would wrongly drop a legitimate commerce/real_estate metric.

**Do (in order):**
1. **Investigate first:** find where `:ops_revenue_sql` is bound (grep `ops_revenue_sql` across `backend/`). Determine for which industries the binding is actually implemented.
2. If binding exists for heavy/commerce/real_estate but **not mechanical** → either implement the mechanical operational basis (`SUM(fact_sales.revenue)` for the B2B sales side — confirm against `templates/mechanical_manufacturing/schema.sql`) **or** guard the metric so it is **not suggested/returned** for tenants whose industry has no ops basis (return a clear "not available for this template" rather than a half-answer).
3. If the binding is missing for ALL non-heavy → implement the per-industry binding (preferred) or guard.

**Acceptance:**
- For each of the 4 templates, the metric either returns a **complete** VAS-vs-operational comparison or is cleanly **excluded** from that template's catalog/suggestions — never a silent half-answer.
- Add a test in `tests/backend/` asserting the metric's behavior per template (complete vs excluded).
- Postgres lane green if you changed the SQL.

**Effort:** Low–Medium (depends on whether you implement bindings or guard).

---

## Task 3 — (#13) Delete orphaned `WorkspaceSetupPanel.tsx`
**Why:** Dead code (0 imports — verified). Confuses contributors + test signal.

**Do:** Delete `frontend/src/components/WorkspaceSetupPanel.tsx` and any orphaned test/imports. Run `npm run build` (with `noUnusedLocals`) to confirm nothing references it.

**Acceptance:** `npm run build` + `npm run test:run` green. **Effort:** Trivial.

---

## Task 4 — (#8) Data-freshness indicator (pragmatic v1)
**Why:** Pilots need to know they're looking at current data. **Backend dependency: there is no freshness field today.**

**Pragmatic v1 (do this, not a heavy BE change):**
- For time-series / dated results, the result rows usually already contain a date column. Show **"Dữ liệu đến: [max date in result]"** computed client-side from the result rows — zero new BE field for the common case.
- For results with **no** date column, fall back to the tenant's **last data-import timestamp** if readily available (check `org_store` / onboarding state for an import/updated timestamp; if none exists cheaply, omit the badge rather than inventing one).

**Files:** FE result rendering (the table/insight result component). Keep it a subtle caption, not a big banner.

**Acceptance:** Dated results show "Dữ liệu đến: …"; non-dated results degrade gracefully (no misleading "now" timestamp). FE tests for the new caption. **Effort:** Low.

> If you find a clean tenant-level "last import" timestamp, prefer that as the single source — note it in your report so we can standardize.

---

## Task 5 — (#11) Empty-state coaching (no-data answers)
**Why:** When a pilot asks about data they haven't uploaded, a generic error kills trust. Guide them to Setup instead.

**Do:** Find the no-rows / empty-result branch in the chat result rendering (mirror the existing empty-state pattern in `RagAnswerCard` / `ArtifactsPanel`). When a query returns zero rows or hits a "no data for X" condition, render: **"Bạn chưa có dữ liệu cho [chủ đề]. [Hướng dẫn tải lên]"** with a link/button that opens the Workspace Hub → Thiết lập (Setup) tab.

**Acceptance:** Empty result shows coaching + working link to Setup; FE test covers it. Do not change the SQL/planner — this is a rendering-layer change. **Effort:** Low.

---

## Task 6 — (#14) Per-query cost observability (surface existing data)
**Why:** Investors/operators ask "what does this cost per user?" The data already exists — `estimated_cost_usd` is computed per stage and aggregated (`backend/observability.py` L257–307, persisted in `operational_store.py`).

**Do:** Surface estimated cost in the **admin/ops** view only (not end-user chat). Find the existing ops summary endpoint/UI and add a per-query (or per-stage) `estimated_cost_usd` readout. Admin-gated (`_require_authenticated_access` + admin role). Do not compute anything new — just expose the existing field.

**Acceptance:** Admin can see estimated cost per query/period; endpoint stays admin-gated (unauth → 401). **Effort:** Low.

---

# ĐỢT 1 — Accuracy foundation (do after Đợt 0)

> These three are sequenced: build the eval harness **first**, then #5 and #3 ride on it. This is the real P0 the original roadmap buried inside #1/#4.

## Task 7 — (NEW, foundational) Numeric-accuracy eval harness on Postgres
**Why:** `scripts/eval_sql_accuracy.py` runs **SQLite-only** and checks SQL **structure** (tables/columns), **not numeric values** on the Postgres path. We have no automated proof that builders/metrics return the **correct number** on prod (Postgres). The Postgres lane (`test_postgres_sql_path.py`) only proves queries **don't error**, not that they're **right**. This harness is the prerequisite for #5, #3, and any future decision to enable decomposition/semantic-cache.

**Recommended approach — SQLite↔Postgres numeric parity (no hand-authored expected values):**
1. Provision a Postgres tenant per template (reuse `tenant_provisioner.provision_tenant`, as the lane does).
2. **Seed it with the same data the SQLite demo uses.** Build a fixture that loads the demo seed (`mock_data.py` / the seeded `ptsc_demo.db` fact rows) into the provisioned `org_*` schema via INSERTs. (Investigate whether `data_uploader` or a direct INSERT replay is cleanest — document your choice.)
3. For each golden question (start from `templates/*/few_shot_examples.jsonl` and the demo question banks), run the planner→SQL path on **SQLite (seeded demo)** and on the **Postgres tenant**, and **assert the numeric results are equal** (within float tolerance).
4. Mark these `@pytest.mark.postgres` so they're opt-in and auto-skip without Docker.

This catches dialect-driven numeric bugs (integer division, ROUND, type coercion, NULL handling) with **zero manual expected-value maintenance**.

**Fallback (if seeding parity proves too heavy):** a small hand-authored golden set of (question → expected number on the demo seed) run on Postgres. Less coverage, more maintenance — only if parity seeding is blocked; flag it in your report.

**Acceptance:**
- `pytest tests/backend -m postgres` includes the parity suite; it passes on the current builders/metrics (or surfaces real numeric bugs — report any it finds, do not silently "fix" by loosening tolerance).
- Documented in `docs/TESTING.md` (extend the Postgres-lane section).

**Effort:** Medium (the seeding fixture is the real work). **This is the highest-leverage item in the sprint — do it carefully.**

---

## Task 8 — (#5) Briefing numbers must equal chat numbers (source-of-truth alignment)
**Why:** `briefing_defaults.py` holds **parallel** KPI SQL, separate from the chat/metric path. `test_briefing_metric_reconcile.py` checks labels + source_tables match, but **not that the numbers match**. If a pilot's morning briefing shows a different number than the same KPI in chat, trust is gone. (We already found two latent briefing-SQL bugs this cycle — ROUND casts + a malformed `sss_growth` — so this risk is real.)

**Do (minimum viable, not a full refactor):**
- Using the Task 7 harness/seeded tenant, add a test that for each KPI in `DEFAULT_METRIC_NAMES`, the **briefing metric value** (`briefing_defaults.render_sql` → execute) equals the **chat path** value for the same KPI + period (within tolerance).
- Where they diverge, fix the briefing SQL to match the canonical metric definition (the chat/`metric_registry` path is source of truth). Do **not** "fix" by changing chat numbers.
- (Stretch, optional, flag before doing) If divergence is structural, propose deriving `briefing_defaults` SQL from `metric_registry` — but that's a larger refactor; get sign-off first.

**Acceptance:** A passing test proving briefing == chat per default KPI per template; any divergence fixed on the briefing side with a note on what was wrong. Bump `CACHE_KEY_VERSION` if you changed metric SQL. **Effort:** Medium.

---

## Task 9 — (#3) Promote sqlglot AST validator shadow → enforce (the RIGHT way)
**Why:** `SQL_AST_MODE=shadow` (`config.py` L163) logs AST issues but doesn't block. The roadmap said "flip to enforce + monitor 1 week" — **that's backwards**. Shadow mode exists precisely to **collect false-positive data first** (`sql_ast_validator.py` L13–14). We also already have `validate_sql_or_raise` (allowlist + injection patterns + LIMIT clamp), so the marginal safety gain is small and the risk of **blocking a valid query** is real.

**Do (in order):**
1. **Collect shadow data first.** Run the full eval/demo/golden suites (and ideally a sample of recent prod logs if available) with `SQL_AST_MODE=shadow` and gather every AST warning. Triage: real catch vs false positive.
2. **Only if false-positive rate is ~0** on our golden + demo + builder output: set `SQL_AST_MODE=enforce` (Railway env is Brian's action — propose it, don't assume).
3. If there are false positives, fix the validator's rules first; do not enforce until clean.

**Acceptance:** A short report (table of shadow warnings → real/FP) + recommendation. If enforce is safe, a test asserting enforce mode rejects a known-bad SQL and passes all golden/builder SQL. **Effort:** Low (code) but gated on the shadow-data review — don't shortcut it.

---

# Do NOT touch yet (out of scope this sprint)

- **#1 Query decomposition** (`ENABLE_QUERY_DECOMPOSITION`) — stays OFF until the Task 7 harness proves multi-hop accuracy + the confidence threshold is tuned. It's an accuracy **risk**, not a quick win.
- **#4 Semantic SQL cache** (`ENABLE_SEMANTIC_SQL_CACHE`) — stays OFF (false-match → wrong answer). It's speed/cost, not P0 accuracy. (Note: RAG already uses `text-embedding-3-small`; the "upgrade embedding" framing is stale.)
- **#16 Redis cache / #15 fusion cache / #17 token rate-limit / #18 warming** — scale items, only when proven needed (pilot likely runs a single instance).
- **#20 sqlglot upgrade** — keep pinned `25.34.1` unless a real CVE is identified.
- Next.js migration, MCP gateway, capability registry, multi-connector — locked out per CLAUDE.md.

---

# Suggested commit/PR breakdown

Đợt 0: one commit per task (Tasks 1–6) — they're independent. Đợt 1: Task 7 (harness) first as its own commit, then Task 8 and Task 9 on top. Run the full gates (incl. Postgres lane for anything touching SQL) before each push. Report per push with real counts.

**Definition of done for the sprint:** all gates green incl. `pytest tests/backend -m postgres`; real_estate coverage 100%; VAS metric correct-or-excluded per template; briefing==chat proven by test; AST shadow-review report delivered (enforce only if FP-clean); dead code gone; freshness + empty-state + cost surfaced.
