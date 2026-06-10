# Phase 2 — Activate the Moat Dev Brief (T2 · C2 · M2)

**Date:** 2026-06-10 · **Author:** CTO · **Phase:** 2 of 3 (the moat-amplifier phase). Builds directly on Phase 1.

## Context

Phase 1 laid measurable, low-risk foundations (calibrated confidence + held-out benchmark; sleek ChartView; capture-only user-memory). **Phase 2 activates the three moat amplifiers** — the parts that make ORCA defensibly different from "another chat-BI":

- **T2 — Trust guards go live:** AST validator `shadow → enforce` (LLM path only) + a **self-verify loop** + **abstain detection**. This is where the P1 finding *"a few abstain holdout questions are over-confident"* gets fixed: the planner currently produces specific SQL for unanswerable questions; self-verify must catch that and abstain.
- **C2 — Charts become pipeline-backed interactive:** click-to-drill emits a **new guarded query with lineage** (not a client-side slice) + brush/zoom re-query. *Every interaction stays traceable* — the thing Hex/Evidence can't do.
- **M2 — User-memory injection:** the captured signals now personalize **suggestions, lens, and "your KPIs"** — **never the numbers**. Fail-open, transparent (the M1 Memory panel already lets users see/edit what's learned).

**Locked decisions (from the roadmap):** charts **pipeline-backed + Recharts** · user-memory **learned-implicit, injection never touches numbers** · trust **gradual enforce (LLM path) + self-verify**. All risky parts ship **flag-off**, shadow-diff first, with the P1 benchmark as the regression net.

**Dependency:** P2 builds on P1 code (`confidence.py`, `user_memory_store.py`, the sleek `ChartView`). **Start P2 branches off `v7-fast-track` only after P1 has merged** (or off the post-P1 integration). Until then this brief is the plan of record.

## For the dev (handoff)

**Target branches (off post-P1 `v7-fast-track` HEAD):** `sprint/p2-trust-enforce` (T2) · `sprint/p2-chart-drill` (C2) · `sprint/p2-memory-inject` (M2). **You do NOT merge to `v7-fast-track`.** Push; CTO re-runs full gates + benchmark + a Postgres-lane pass (T2/C2 touch SQL) and decides the merge. **Use a per-task git worktree** (P1 leaked an uncommitted draft because agents shared one tree — don't repeat that).

**Workflow:** confirm the Repro baseline first; ship risky behavior **flag-off**; self-test + save smoke to `docs/audit/<ws>-smoke-*.md`. Honest NOT-READY is expected.

**Hard constraints:** Stripe files untouched (`backend/billing.py` per-file-ignore stays) · ORCA branding only · never `--no-verify`/amend/force-push · secrets never in commits · co-author line · **cache bump in its own commit where noted** · **fail-open on every memory/RAG hot-path** · logical commits.

---

## T2 — AST enforce (LLM path) + self-verify + abstain  (`sprint/p2-trust-enforce`)

**Goal:** make the guards *bite* on the LLM path without breaking valid queries; add a self-verify retry; and stop the "confidently answers an unanswerable question" failure mode (the P1 over-confident-abstain finding).

**Repro (confirm first):** `SQL_AST_MODE=shadow` (default, [sql_ast_validator.py:32](../../backend/sql_ast_validator.py)) — logs, never rejects. `python scripts/eval_sql_accuracy.py --strict` prints `abstain: N potentially over-confident` per template (heavy 3, others 1) — the planner still emits specific SQL for abstain questions (eval rule at [eval_sql_accuracy.py:252](../../scripts/eval_sql_accuracy.py)).

**Steps:**
1. **Gated AST enforce:** `SQL_AST_MODE=enforce` applies **only when `strategy == "llm"`** (deterministic builders are pre-validated → exempt). Before flipping, run a **shadow-diff**: confirm enforce would reject **0** currently-passing valid SQL across the golden + holdout sets.
2. **Self-verify loop** (`SELF_VERIFY_ENABLED` flag): after execute, run cheap sanity checks (empty result on a should-have-data intent, NULL/զero headline, KPI out of plausible range). On anomaly → **re-ask the LLM once** with the anomaly hint; if still anomalous → mark low-confidence / abstain. Cap at one retry (latency budget).
3. **Abstain path:** when schema-coverage is low or a valid query returns degenerate data, return an explicit *"không đủ dữ liệu để trả lời chắc chắn"* response with **low** confidence instead of a confident wrong answer.
4. **Feed confidence:** add features `self_verify_passed`, `abstained`, `ast_enforced` to [confidence.py](../../backend/confidence.py); abstain ⇒ low band.
5. **Bump `CACHE_KEY_VERSION`** → `sql-v65-trust-enforce`.

**Loci:** [sql_ast_validator.py](../../backend/sql_ast_validator.py) (per-strategy mode), [sql_engine.py](../../backend/sql_engine.py) (self-verify + re-ask), [confidence.py](../../backend/confidence.py), planner abstain path, [config.py](../../backend/config.py) (flags).

**DoD + AC:**
- Shadow-diff artifact shows enforce rejects **0** valid golden/holdout SQL before the flag flips on.
- Holdout calibration: **over-confident-abstain count drops** (target: heavy 3→≤1); held-out accuracy does not regress.
- Self-verify re-ask is capped at 1, flag-gated, and never blocks (fail-open to the original answer on retry error).
- Backend suite + **PG lane** green; cache bumped.

**Tests:** `test_self_verify.py` (anomaly → re-ask → improved/abstain), `test_ast_enforce_llm_only.py` (deterministic exempt, llm enforced), abstain calibration assertion in the eval.

---

## C2 — Pipeline-backed drill-down + brush/zoom  (`sprint/p2-chart-drill`)

**Goal:** turn the sleek-but-static C1 charts into **traceable interactivity** — every drill/zoom is a new guarded query with lineage, not a client-side slice.

**Repro (confirm first):** post-C1 [ChartView.tsx](../../frontend/src/components/ChartView.tsx) renders nicely but `onClick`/brush do nothing; there is no finer-grain query path from a chart.

**Steps:**
1. **Drill intent:** ChartView `onClick` on a bar/segment emits `{dimension, value, target_grain}` (e.g. BU → its projects; month → its weeks).
2. **Guarded drill query:** reuse the deterministic builders / planner at the finer grain through the **normal query pipeline** (same allowlist, column validator, AST guard, LIMIT clamp). Return a new result + SQL + lineage — **never** slice the already-returned rows client-side.
3. **Lineage:** record each drill as a child of the parent result (reuse `artifact_store` lineage); ExplainPanel shows the drill's SQL + confidence.
4. **Brush/zoom** on time-series → re-query the selected range through the pipeline.
5. Flag `CHART_DRILL_ENABLED`; `ChartConfig` gains `drillable` + `drill_dim` (additive, optional — backward-compatible).

**Loci:** [ChartView.tsx](../../frontend/src/components/ChartView.tsx), the chat/result flow (`useChat`), a drill entrypoint into `_query_pipeline` (reuse, don't fork), [schemas.py](../../backend/schemas.py) `ChartConfig`, lineage in [artifact_store.py](../../backend/artifact_store.py).

**DoD + AC:**
- Clicking a BU/month yields a **new traced result** with its SQL + lineage visible in ExplainPanel; the number matches a direct query at that grain (drill is a real query, verified equal to SQL).
- Brush re-queries the range (not a client zoom).
- `drillable=false`/legacy charts behave exactly as today (backward-compat test).
- FE build + vitest; PG lane (drill queries run on Postgres); cache bump if planner intent changes.

**Tests:** FE drill-intent emission + backward-compat; backend drill-query equals direct-grain query; PG-lane drill case.

---

## M2 — User-memory injection (never numbers)  (`sprint/p2-memory-inject`)

**Goal:** activate the M1 capture into **personalization** — suggested questions, default lens, "your KPIs" — with a hard rule: **memory never changes a number or SQL.**

**Repro (confirm first):** M1 captures signals (post-merge) but `USER_MEMORY_INJECT` is absent/off; nothing personalizes. `user_memory_store.list_entries` returns the per-user signals.

**Steps:**
1. Flag `USER_MEMORY_INJECT` (default off; on after verify).
2. **Suggestion ranking** in [planner_intent.py](../../backend/planner_intent.py): rank starter/follow-up suggestions by `kpi_affinity` / `dimension_affinity` — **suggestions only, not SQL selection**.
3. **Default lens:** seed the persona/lens from the `persona_lens` signal (narrative tone only, via the existing persona ContextVar — same discipline as personas: never SQL/numbers).
4. **"KPI của bạn"** surfacing in FE starters; the M1 Memory panel edits already flow back (delete a signal → it stops influencing).
5. **Fail-open** everywhere; injection wrapped so any error degrades to the non-personalized path.

**Loci:** [planner_intent.py](../../backend/planner_intent.py) (suggestion ranking), insight tone (persona ContextVar), FE starters, [user_memory_store.py](../../backend/user_memory_store.py) (read path).

**DoD + AC:**
- **Number-invariance (critical):** same question returns **identical numbers/SQL** with and without memory — only suggestions/lens/ordering change. A regression test asserts this.
- A user who repeatedly asks KPI X gets X surfaced/ranked up next session; deleting that signal in the panel removes the effect.
- Fail-open (injection error → plain path); backend + FE green.
- Cache bump **only if** insight tone changes the cached narrative; suggestion-ranking alone needs none — state which in the PR.

**Tests:** `test_user_memory_inject.py` (number-invariance + ranking effect + fail-open + delete-removes-effect).

---

## Sequencing & verification

- **Order: T2 → C2 → M2.** T2 first — it hardens the path C2's drill queries and M2's suggestions ride on, and it consumes the P1 confidence/eval net. M2 is the most independent.
- **Flags:** `SQL_AST_MODE`, `SELF_VERIFY_ENABLED`, `CHART_DRILL_ENABLED`, `USER_MEMORY_INJECT` — all ship off; flip on only after shadow-diff/verify.
- **CTO merge gate (per branch):** `ruff E,F,W` 0 · backend suite · **PG lane** (T2 self-verify + C2 drill run real SQL) · FE build+vitest (C2/M2) · `verify_demo_9q_local` 9/9 · `eval_sql_accuracy --strict` incl. the abstain-calibration assertion · schema sync · mojibake. Cache bump in T2 (and C2/M2 if noted).
- **North-star check:** P1's held-out benchmark must not regress, and the over-confident-abstain count must **drop** — that's how we prove T2 raised trust, not just shipped guards.
