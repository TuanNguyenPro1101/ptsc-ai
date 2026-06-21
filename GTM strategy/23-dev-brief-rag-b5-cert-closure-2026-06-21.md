# 23 · Dev Brief — RAG-B5 Certification Closure

**Date:** 2026-06-21 · **Author:** CTO (from PM rebuttal on PR #3, every claim CTO-verified against code, file:line cited) · **For:** the coding agent
**Model:** ONE scope → ordered commits (one item = one or more commits) → **CTO nghiệm thu ONCE** at the end. IMPLEMENT, do not redesign. STOP + report if blocked or if a fix requires changing an existing contract.

> Goal: close the **3 measurement gaps** that block calling RAG "pilot-certified". The retrieval + security + ingestion + grounding-guard work (B0–B4, PR #3) is **done and verified** — do NOT redo it. B5 is **certification rigor**: prove the display gate actually fires, prove the **live final answer** is grounded (not just the guard logic on fixtures), and close real-format coverage. After B5 + the cold-start dry-run on the partner's real Excel, RAG is pilot-certified.

## Branch / base
Base = **`feature/rag-pilot-hardening-2026-06-19` HEAD `79802fd`** (PR #3 — RAG code lives here, **NOT yet on v7**; do NOT branch off v7, it lacks the RAG work). **Continue on this same branch** (append B5 commits → PR #3 grows to RAG+B5, CI re-runs). **NEVER push `v7-fast-track`.** CTO nghiệm thu the B5 delta (`79802fd..HEAD`) then decides the merge.

## Standing rules (Brief 1–5 + 22 lessons — non-negotiable)
- **Tests: `bash scripts/test-backend.sh -q` — NEVER raw `pytest`** (raw pytest + prod `.env` → import-time `PoolTimeout` masks real failures).
- **PG lane MANDATORY on a FRESH volume:** `docker compose down -v && docker compose up -d postgres --wait` then `DATA_CONNECTOR=postgres DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai bash scripts/test-backend.sh -q -m postgres`. A local PG lane on a **stale cached volume** is a false green (it hid 3 bootstrap bugs before) — `down -v` first, always.
- **The real RAG gate has a fail-loud volume guard:** `--mode real` requires `document_chunks.embedding = vector(1536)`. The `local-hash` lane creates `vector(256)`. **Run the real gate on a freshly-reset volume BEFORE any local-hash ingest**, or it aborts with a dim-mismatch (by design).
- **Do NOT mutate existing contracts** (`QueryResponse`/`RagSearchHit`/`OrgDocumentUploadResponse` shapes, the chat `/api/query` policy resolution, documents/document_chunks columns other code reads). Add/extend; don't break. STOP + flag CTO if a fix seems to need a contract change.
- No Stripe / `MCP_GATEWAY_ENABLED`. Tenant-scope everything by `org_id`. Co-author trailer; no `--no-verify` / amend / force-push.
- **Cache:** RAG retrieval + fusion synthesis run **live per request** (not cached) — so display-gate / narrative changes here likely need **NO `CACHE_KEY_VERSION` bump**. But re-confirm per the CLAUDE.md rule; if anything you touch feeds the cached SQL/planner/answer path, bump + state why.
- **Worktree discipline (PM caught this):** the gate runs overwrite tracked `docs/demo-9q-local-verify*.json` and write `eval/reports/`. **Restore/ignore incidental gate artifacts — never commit them into the cert PR.** `git checkout -- <file>` before each commit; keep the tree intentional.
- **Scope discipline:** this is closure, not expansion. **Out of scope:** new embedding model, new formats beyond MD/CSV, reranker rewrite, planner changes, any refactor outside the RAG display/eval path.

---

## What is ALREADY certified (do NOT redo — verified by CTO on PR #3)
- **Retrieval (real embeddings, VN mechanical corpus):** Recall@5/10 = 1.0, MRR = 1.0, **hybrid_payload_rag_hit_rate = 1.0**. Real, not proxy.
- **B0 security:** both P0s closed, server-authoritative shared scope, PG isolation tests.
- **The severe paid-tenant fix:** RAG `search_path` tenant-shadow (0→N hits) — fixed + regression-tested.
- **B3 grounding GUARD is live:** `verify_hybrid_answer` ([backend/fusion.py:230](ptsc-chat-data/backend/fusion.py:230)) + `verify_rag_answer` → `return None` on fail ([backend/rag_synthesis.py:100-141](ptsc-chat-data/backend/rag_synthesis.py:100)). Production already **suppresses** an ungrounded answer. B5-2 **measures** that guard on real output — it does not replace it.

---

## B5-1 — Display-score gate calibration  (Medium)

**Verified problem:** `RAG_DISPLAY_SCORE_GATE = 0.25` ([backend/config.py:134](ptsc-chat-data/backend/config.py:134)) is applied to `h["score"]` = the **RRF fusion_score** (k=60 → max ~0.03) in `_apply_display_score_gate` ([backend/routers/_query_pipeline.py:714-720](ptsc-chat-data/backend/routers/_query_pipeline.py:714)). 0.03 < 0.25 → it would drop **every** hit — **but** `_select_rag_hits_for_answer` falls back to ungated `confident_hits[:max_sources]` whenever `len(gated) < min_sources` ([:724-732](ptsc-chat-data/backend/routers/_query_pipeline.py:724)). Net: **the gate never fires in prod — it's a no-op masked by the fallback.** Calibration is never tested at prod config — the PG test monkeypatches it to **0.0** ([tests/backend/test_rag_pilot_hardening_postgres.py:67](ptsc-chat-data/tests/backend/test_rag_pilot_hardening_postgres.py:67)).

### Required
1. **Gate on the correct scale.** Hits now carry `vector_score` (cosine 0–1), `text_score`, `fusion_score` (RRF), `reranker_score` (added in B1; see [_public.py](ptsc-chat-data/backend/routers/_public.py) + [schemas.py](ptsc-chat-data/backend/schemas.py)). Pick the principled design: gate on **`reranker_score` when reranked, else `vector_score`** (both 0–1, where a ~0.25 threshold is meaningful) — OR define a separate `RAG_FUSION_SCORE_GATE` calibrated to the RRF range. Document the choice.
2. **Make the gate actually filter** genuinely-weak sources at prod config. Keep a safety floor (don't strand the user with zero sources when a reasonable top hit exists), but the fallback must be a **narrow edge case**, not an unconditional bypass that nullifies the gate.
3. **Boundary tests at PROD config** (real score values, **NOT 0.0**): a weak source is dropped; a strong source is retained; the gate is provably **not** a no-op.

### Acceptance
- The display gate drops a low-confidence source at the production default and is boundary-tested on the correct scale.
- ⚠️ **The B4 real gate still passes** (Recall@5/10, MRR, fusion-hit = 1.0) — calibration must NOT nuke legitimate hits. Re-run `--mode real` and show the numbers.

---

## B5-2 — E2E final-answer grounding certification  (High — the centerpiece, do with most care)

**Verified problem:** `eval/hybrid/fusion_eval.py` `_CASES` carry **hard-coded `narrative=` strings** ([eval/hybrid/fusion_eval.py:37+](ptsc-chat-data/eval/hybrid/fusion_eval.py:37)) → the offline eval certifies the grounding **guard logic on fixtures**, not the **live fused narrative**. The real-gate hybrid smoke only asserts route=hybrid + SQL rows present + `rag_hits` present — it never captures or asserts the **actual final answer**. So "groundedness = 1.0" is the guard's fixture pass-rate, and citation-precision is currently the **same number**.

### Required
In the real gate (`scripts/eval_rag_pilot_gate.py --mode real`), for **≥2 hybrid scenarios** — e.g. the README's Q3 ("kết hợp downtime với SOP 06 → máy nào nên ưu tiên bảo trì và vì sao?") + one more pairing a structured KPI with a document term — run the **real hybrid path** (the same `fuse_responses` / `_handle_hybrid_query` prod uses), **capture the final narrative + citations**, and assert on the LIVE output:
1. **Number invariance:** every figure in the narrative traces to a SQL row value or a document-evidence number — **zero fabricated figures**.
2. **Citation validity:** every `[n]` maps to an actually-surfaced hit — no out-of-range / fake.
3. **Document-fact inclusion:** the narrative reflects **≥1 fact from the document** (SOP threshold / quote term), not SQL-only.
4. **State correctness:** the answer is genuinely **fused** (SQL + RAG both present) **or** correctly **degraded with the degraded state labeled** — never a silent deterministic fallback masquerading as fused.

### Acceptance
- The gate **persists the real final narratives** to the report (evidence for the pilot file).
- `groundedness` and `citation_precision` are **computed on the LIVE narrative** and reported as **two separate metrics** (not one shared number).
- All 4 assertions green on the ≥2 real scenarios, real embeddings.

---

## B5-3 — Real-format coverage: MD + CSV  (Low)

**Verified problem:** `_evaluate_partner_format_gate` real format_map = `{txt, docx, xlsx, pptx, pdf}` ([scripts/eval_rag_pilot_gate.py:~590](ptsc-chat-data/scripts/eval_rag_pilot_gate.py:590)); the structural gate returns all 7 (`txt, md, csv, docx, xlsx, pptx, pdf`). **MD + CSV are structural-certified only** on the real path.

### Required
Add **1 representative MD + 1 CSV** (Vietnamese mechanical content) to the real corpus + the gate's real `format_map` → real format coverage **7/7**. If for any reason not added, the gate output + handback must **explicitly state MD/CSV are structural-certified only** (no silent gap). Prefer adding — it's cheap.

### Acceptance
- Real-gate format coverage = **7/7**, OR an explicit documented structural-only exception in the report + handback.

---

## Sequencing
1. **B5-1** calibrate the display gate (this changes which sources feed the narrative) → re-run B4 real gate, confirm retrieval cert unchanged.
2. **B5-2** certify the **live** final answer on the calibrated behavior (centerpiece).
3. **B5-3** close MD/CSV real-format coverage.

## Gates (§11) + Definition of Done
- ruff CI-parity (`--select E,F,W --ignore E501,E402` on `backend/ tests/ scripts/`) = 0 · mojibake clean · `scripts/test-backend.sh` full suite green (≥1690 baseline) · **PG lane fresh-volume** `-m postgres` green · schema-sync `--all` clean · demo 9/9 · `detect_heavy_leak` guard green.
- **RAG real gate `--mode real --docs-dir <corpus>` still passes** AND now includes: B5-1 boundary-at-prod-config, B5-2 live-narrative assertions (≥2 scenarios, persisted), B5-3 7/7 formats (or documented exception).
- No contract mutation. No FE expected. Cache decision stated (expected: no bump).
- Each item: its own commit(s) + SHA. Restore incidental gate artifacts before committing.

## Handback (one, at the end)
Branch + per-item commit SHAs (range `79802fd..HEAD`) + **exact wrapper & PG-lane output** (real pass counts) + the **updated golden-eval metrics table** showing: (a) display gate now **fires at prod config** with a boundary test; (b) **E2E grounding + citation computed on LIVE narratives** (≥2 scenarios, persisted, all 4 assertions green) as **two separate metrics**; (c) real format coverage **7/7** (or explicit structural-only note); (d) **B4 retrieval cert unchanged** (Recall/MRR/fusion still 1.0); (e) no contract/artifact shape mutated; (f) cache decision + rationale; (g) tree clean (no incidental gate JSON committed).

## Go/no-go (CTO, absolute)
1. **Display gate provably fires** at prod config (not a no-op), boundary-tested on the correct scale, **and B4 retrieval still 1.0**.
2. **Live fused narrative** passes number-invariance + citation-validity + document-fact + state-correctness on **≥2 real scenarios**, narratives **persisted as evidence**; groundedness ≠ citation as separate measured numbers.
3. Real format coverage **7/7** or explicit documented exception.
4. With (1)–(3) closed + the cold-start dry-run on the partner's real Excel → **RAG is pilot-certified.** Until then it is "retrieval + security hardened & shipped", not "certified".
