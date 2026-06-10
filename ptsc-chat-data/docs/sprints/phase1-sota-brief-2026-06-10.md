# Phase 1 — SOTA Foundations Dev Brief (T1 · C1 · M1)

**Date:** 2026-06-10 · **Author:** CTO · **Phase:** 1 of 3 (the "measurable + visible foundation" phase of the 3-area SOTA roadmap: Trust/Accuracy · Chart · Memory).

## Context

ORCA is moving from "chat-to-data" toward a **Trusted AI Analyst Workbench**. The roadmap has 3 tracks (Trust/Accuracy, Chart, Memory) × 3 phases. Phase 1 is deliberately **low-risk**: it makes accuracy *measurable*, makes charts *sleek* (no behavior change), and stands up the *4th memory layer* in capture-only mode — all of which de-risk and set up Phase 2's moat amplifiers (AST enforce + self-verify, pipeline-backed drill, memory injection).

Locked decisions driving this brief: phased-all-3 · charts **pipeline-backed + Recharts upgraded** (P2) · user-memory **learned-implicit but private-to-user + transparent (Memory panel) + never touches numbers** · trust guards **gradual enforce + self-verify** (P2). Phase 1 lays the groundwork for each.

The 3 workstreams are **independent → 3 parallel branches**. T1 is the priority (it is the safety net that measures P2).

## For the dev (handoff)

**Target branches (off `v7-fast-track` HEAD; name it in your first commit):** `sprint/p1-trust-confidence` (T1) · `sprint/p1-chart-sleek` (C1) · `sprint/p1-user-memory` (M1). **You do NOT merge to `v7-fast-track`** — push your branch; CTO re-runs full gates + the new benchmark and decides the merge.

**Workflow:** confirm the current baseline (the Repro step) **before** building; implement; **self-test + save results** to `docs/audit/<workstream>-smoke-2026-06-10.md` (commit it). Honest NOT-READY self-reports are expected and fine — every report is independently re-verified.

**Hard constraints (non-negotiable):**
- Do **not** touch Stripe files (`backend/billing.py`, `billing_webhooks.py`, `stripe_state_machine.py`). The `pyproject.toml` per-file-ignore for `backend/billing.py` stays.
- Generic **ORCA** branding only — never PTSC/PVN/customer names in new content.
- Never `--no-verify`, never amend, never force-push. Gitleaks + mojibake hooks must pass. `.env` secrets never in commits.
- Co-author every commit: `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`.
- **Cache bump ONLY in T1** (`sql-v63` → `sql-v64-calibrated-confidence`, its own commit). C1 (FE-only) and M1 (capture-only) **must not** bump.
- **Memory capture is fail-open** — a store error must never block or slow the query hot path.
- Logical commits (one concern each).

---

## T1 — Benchmark expansion + calibrated confidence  (`sprint/p1-trust-confidence`)

**Goal:** replace the hardcoded confidence values with a real feature-derived score, and expand the accuracy benchmark beyond the 55 curated golden questions so "SOTA accuracy" becomes *measurable* (and P2's guard changes have a regression net).

**Repro (confirm first):** `grep -rn "confidence=0\.\|\"confidence\"" backend/insight.py backend/routers/_query_pipeline.py` shows hardcoded `0.55 / 0.6 / 0.78 / 0.8` per path. `python scripts/eval_sql_accuracy.py --strict` runs only the ~55 golden (`templates/*/eval_golden_set.jsonl`); there is **no held-out set and no calibration metric** today.

**Steps:**
1. New `backend/confidence.py` — `compute_confidence(features) -> (score: float, band: "high|medium|low", reasons: list[str])`. Features available at scoring time: `strategy` (deterministic vs LLM), validator pass, AST-parse-clean (`sql_ast_validator`), row-count sanity (0 / normal / suspiciously-large vs LIMIT), schema-coverage (did the question's entities map to real columns?), fusion `source_kind` (sql vs document), and the existing `decision.confidence` from the decision layer. Deterministic-path > LLM-path > fusion-document-only, monotonic.
2. Wire it into the pipeline, **replacing** the hardcoded constants in [insight.py](../../backend/insight.py) + [_query_pipeline.py](../../backend/routers/_query_pipeline.py). Confidence is **metadata only** — it must not change any number, SQL, or row.
3. Expand evals: add a **held-out** question file per template (`templates/*/eval_holdout_set.jsonl`, ~15–25 each, distinct from the gate's golden set so we don't overfit the gate) **including "abstain" cases** (questions where the correct behavior is low-confidence / "I don't have that data").
4. Add a calibration readout to [scripts/eval_sql_accuracy.py](../../scripts/eval_sql_accuracy.py): per-template accuracy on held-out + a confidence-vs-correctness calibration summary (are high-confidence answers actually more correct?).
5. **Bump `CACHE_KEY_VERSION`** → `sql-v64-calibrated-confidence` (cached answers carry confidence; must recompute).

**Loci:** new `backend/confidence.py`; [insight.py](../../backend/insight.py); [routers/_query_pipeline.py](../../backend/routers/_query_pipeline.py); [scripts/eval_sql_accuracy.py](../../scripts/eval_sql_accuracy.py); new `templates/*/eval_holdout_set.jsonl`; [backend/cache.py](../../backend/cache.py).

**DoD + AC:**
- Confidence is a pure function of features — unit test asserts ordering: deterministic > LLM > fusion-document-only; AST-fail or row-count-0 lowers it; reasons list is populated.
- **No number/SQL/row changes** — a regression test asserts the answer rows are byte-identical before/after (only the `confidence` field differs).
- Held-out benchmark runs + prints per-template accuracy + calibration summary; abstain cases score low confidence.
- `eval_sql_accuracy.py --strict` (existing gate) still green; backend suite green; cache bumped.

**Tests:** `tests/backend/test_confidence.py` (feature ordering + reason codes + abstain); regression test for answer-invariance; held-out eval runs in CI-equivalent.

---

## C1 — Recharts sleek upgrade (visual-only)  (`sprint/p1-chart-sleek`)

**Goal:** make charts noticeably sleeker/more polished **without changing the data model or interactivity model** (pipeline-backed drill is P2). Pure presentation.

**Repro (confirm first):** [frontend/src/components/ChartView.tsx](../../frontend/src/components/ChartView.tsx) (314 LOC) renders bar/line/area/combo/pie with default Recharts `Tooltip`/`Legend` — functional but flat (no animation, generic tooltips, inconsistent number formatting).

**Steps (presentation only):** entrance/transition animations; redesigned tooltip card (title + colored series rows + **VND/% formatting via `units`**); refined axes/grid/legend with design tokens; rounded/gradient bars; empty / loading / error states; dark-mode tokens; consistent number/locale formatting shared with `ResultPanel`. **Do not change `ChartConfig` schema or `generate_chart_configs`.**

**Loci:** [ChartView.tsx](../../frontend/src/components/ChartView.tsx); FE design tokens; the FE number-format helper (mirror `backend/units.py` families: `currency_vnd`, ratio/%); [ResultPanel.tsx](../../frontend/src/components/ResultPanel.tsx) only if shared formatting moves.

**DoD + AC:**
- All 5 chart types repaint with the new look; tooltips format VND/% correctly; empty/loading/error states render.
- `ChartConfig` schema **unchanged** (grep diff shows no `schemas.py`/`generate_chart_configs` change).
- `npm run build` + `npm run test:run` green (add/adjust `ChartView` snapshot/format tests); demo data renders visibly sleeker.
- **No backend change · no cache bump.**

**Tests:** vitest for ChartView number-formatting + each chart-type render + empty-state.

---

## M1 — User-memory store + capture + Memory panel (capture-only)  (`sprint/p1-user-memory`)

**Goal:** stand up the 4th memory layer — **private-to-user, learned-implicit** — in **capture-only** mode (record signals + let the user see/delete them). **No injection into answers yet** (that's P2). This is "Trust Layer for memory": the user can always see what ORCA remembers about them.

**Repro (confirm first):** `grep -rn "user_memory\|user_profile" backend/` → empty (no user-level memory exists). [backend/org_memory_store.py](../../backend/org_memory_store.py) is the infra pattern to mirror (tenant-scoped, auto-`CREATE TABLE IF NOT EXISTS`, fail-open injection).

**Steps:**
1. New `backend/user_memory_store.py` — **(org_id, user_id)**-scoped table `user_memory(org_id, user_id, kind, key, payload, hits, last_seen_at, created_at)`. `kind` ∈ `question_pattern | kpi_affinity | dimension_affinity | persona_lens | followup_style`. Auto-`CREATE TABLE IF NOT EXISTS` on the Postgres path (mirror document/org-memory stores); sqlite **migration 027** + Postgres **init 016**.
2. Capture hook in [routers/_query_pipeline.py](../../backend/routers/_query_pipeline.py) after a query resolves: upsert the user's signal (intent, KPIs, dimensions, active persona, follow-up-ness), **fail-open** (wrap in try/except → log + continue). User identity from the authenticated principal (`request_context`); in the rbac-off pilot path use the stable pilot user header — **confirm the exact user-id source with the existing principal helper, do not invent one**.
3. FE **"Bộ nhớ của tôi"** tab in [WorkspaceHub.tsx](../../frontend/src/components/WorkspaceHub.tsx): list learned items (human-readable VN) + **delete each** + **delete all**. Admin-CRUD endpoint family `/api/users/me/memory` (list/delete), gated by `_require_authenticated_access`.
4. Flag `USER_MEMORY_ENABLED` (default ON for capture; **`USER_MEMORY_INJECT` stays OFF/absent** — injection is P2).

**Loci:** new `backend/user_memory_store.py`; [routers/_query_pipeline.py](../../backend/routers/_query_pipeline.py); new router or extend an existing one for `/api/users/me/memory`; [backend/sqlite_migrations.py](../../backend/sqlite_migrations.py) (027); `infra/postgres/init/` (016); [WorkspaceHub.tsx](../../frontend/src/components/WorkspaceHub.tsx); FE types/api.

**DoD + AC (privacy is part of the spec):**
- Each query writes a signal scoped to **(org_id, user_id)**; capture is **fail-open** (test: store raising does not fail the query).
- **Answers are byte-identical with and without memory** (capture-only) — regression test asserts the query response is unchanged.
- **Isolation:** user A cannot read/delete user B's memory (test across two principals); cross-tenant isolation holds (mirror `test_org_memory_store`).
- Memory panel lists items + delete-one + delete-all work end-to-end; items render in readable Vietnamese.
- Existing-tenant safety: store auto-creates its table at runtime (no manual migration needed on prod), like the other control-plane stores.
- **No cache bump** (answers unchanged).

**Tests:** `tests/backend/test_user_memory_store.py` (scoping/isolation + fail-open + upsert/hits); answer-invariance regression; FE vitest for the Memory panel (list + delete).

---

## Sequencing & verification

- **Independent → 3 parallel branches.** Priority **T1** (it is the regression net for Phase 2). C1 and M1 can proceed in any order.
- **Per-branch gates the dev runs + saves to smoke:** T1 → backend suite + `eval_sql_accuracy --strict` + new held-out report + cache bump; C1 → `npm run build` + vitest; M1 → backend suite + isolation/fail-open tests + FE vitest.
- **CTO merge gate (per branch, off this dev's delivery):** `ruff … E,F,W` 0 · `pytest tests/backend -q` · `pytest -m postgres` (M1 store on PG; T1 if it touches SQL paths) · FE build + vitest (C1/M1) · `verify_demo_9q_local.py` 9/9 · `check_schema_sync.py --all` · mojibake. Merge order within Phase 1: **T1 → C1 → M1** (T1 carries the cache bump + benchmark).
