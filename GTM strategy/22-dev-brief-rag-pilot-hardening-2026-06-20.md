# 22 · Dev Brief — RAG Pilot Hardening (B0 → B4)

**Date:** 2026-06-20 · **Author:** CTO (from PM brief, claims CTO-verified against code) · **For:** the coding agent
**Model:** ONE large scope → ordered commits (one bucket = one or more commits) → **CTO nghiệm thu ONCE** at the end. IMPLEMENT, do not redesign. STOP + report if blocked or if a fix requires changing an existing contract.

> Goal: make ORCA's RAG **safe, measurable, and trustworthy** before a 1–2 design-partner pilot. The two P0 security/tenant bugs below are **verified real in the code** (file:line cited) and are absolute pilot blockers.

## Branch / base
Base = current `v7-fast-track` HEAD (RAG code lives there; this work does NOT depend on the operating-loop branch). Work branch **`feature/rag-pilot-hardening-2026-06-19`**. **NEVER push `v7-fast-track`.** CTO decides the merge.

## Standing rules (Brief 1–5 lessons — non-negotiable)
- **Tests: `bash scripts/test-backend.sh -q` — NEVER raw `pytest`** (raw pytest + prod `.env` → import-time `PoolTimeout` masking real failures).
- **PG lane MANDATORY on a FRESH volume** for every bucket that touches SQL/ingest/search: `docker compose down -v && docker compose up -d postgres --wait` then `DATA_CONNECTOR=postgres DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai bash scripts/test-backend.sh -q -m postgres`. RAG runs on **Postgres+pgvector** in prod — a SQLite-only green proves nothing. The B0 tenant tests are **Postgres integration tests, real store, not mocked**.
- **Do NOT mutate existing contracts** (the `QueryResponse`/`EvidencePackage` shape, the chat `/api/query` policy resolution, the documents/document_chunks table columns other code reads). Add/extend; don't break. STOP + flag CTO if a fix seems to need a contract change.
- **Migration needs owner approval BEFORE running.** If a bucket needs a schema/pgvector migration, STOP and request sign-off with the exact DDL.
- No Stripe / `MCP_GATEWAY_ENABLED`. Tenant-scope everything by `org_id`. Co-author trailer; no `--no-verify` / amend / force-push.
- **Scope discipline:** right-size to the pilot. Hard-gate the formats/paths the design partner actually uses; do not gold-plate. **Out of scope (do NOT do):** new file formats, Google Drive/SharePoint connectors, ZIP ingestion, replacing pgvector, changing the embedding model without a benchmark, planner rewrite, any refactor outside the RAG path.

---

## B0 — Security & tenant isolation  ⛔ ABSOLUTE BLOCKER (do FIRST)

**Two verified P0s. Both are surgical — the read path is already tenant-scoped; do NOT rewrite the store.**

### P0 #1 — cross-tenant document destruction (fires in normal trial onboarding)
- **Root cause (verified):** `_doc_id_for_path` = `sha256(str(path.resolve()))[:16]` — **no tenant** ([backend/document_store.py:160-161](ptsc-chat-data/backend/document_store.py:160)). And `ingest_document` runs `DELETE FROM documents WHERE doc_id = %s` with **no tenant condition** ([:554](ptsc-chat-data/backend/document_store.py:554)). Two tenants ingesting the same path (every trial seeds the **same sample corpus**) → identical `doc_id` → tenant B's ingest **deletes tenant A's document**.
- **Note:** the READ is already safe — `search_documents` filters `c.tenant_id = %s AND d.tenant_id = %s` ([:~22-23]), and `list_documents` filters `WHERE tenant_id` ([:627]). So this is a **write-path** bug, not a read leak. Keep the fix narrow.
- **Fix:**
  1. Tenant-scope identity: `doc_id = sha256(f"{resolved_tenant_id}:{path.resolve()}")[:16]` (and `chunk_id` already derives from `doc_id` → inherits scope). Verify no other code reconstructs a doc_id from path alone.
  2. **Every** `DELETE`/`UPDATE`/re-ingest on `documents` and `document_chunks` MUST carry `AND tenant_id = %s`. Grep all such sites; the ingest delete at `:554` is the known one — find the rest (delete endpoint, re-ingest, cascade).
  3. Confirm the document delete endpoint (`/api/orgs/current/documents/...`) is tenant-scoped too.

### P0 #2 — RBAC bypass via client-supplied scope on `/api/rag/search`
- **Root cause (verified):** `/api/rag/search` resolves `department = req.department or access_context.department` and `scoped_projects = req.project_ids or policy.project` ([backend/routers/query.py:466-468](ptsc-chat-data/backend/routers/query.py:466)). The `or` means a **client-supplied** `department`/`project_ids` **overrides** the server scope (no intersection) → a user reads documents outside their permission. The **chat path is already safe** — `_query_pipeline` resolves scope **only** from `access_context.policy` ([backend/routers/_query_pipeline.py:910-931](ptsc-chat-data/backend/routers/_query_pipeline.py:910)).
- **Fix:** `/api/rag/search` must resolve `department` + `project_ids` **server-side from `access_context` ONLY** (mirror the chat path), never from `req`. Drop `department`/`project_ids` from scope determination. If you keep them in `RagSearchRequest` for compat, they may **only narrow via intersection** with the server scope — never widen. `doc_types` is a content filter (not a permission scope) and may stay client-controlled.
- **Make the policy shared:** factor the server-side scope resolution into one helper used by BOTH `/api/rag/search` and `/api/query` so they cannot drift again.

### B0 Acceptance (Postgres integration tests, real store)
- Two tenants ingest the **same file path** → each keeps its own document + chunks; **cross-tenant delete = 0**.
- A user forging `department`/`project_ids` on `/api/rag/search` gets **no out-of-scope hits**.
- `/api/rag/search` and `/api/query` apply **identical** server-resolved scope (assert via a shared helper).
- Cross-tenant and cross-scope leakage = **0**, proven on the PG lane (not mocks).

---

## B1 — Retrieval correctness & calibration

**Verified context:** search uses RRF (k=60, rank-based) — good ([backend/document_store.py](ptsc-chat-data/backend/document_store.py) `search_documents`). The reranker has a real cross-encoder + LLM path but the **default falls back to "trim top-N"** (slice, not rerank) when sentence-transformers isn't installed + LLM reranker off ([backend/rag_reranker.py:85-86](ptsc-chat-data/backend/rag_reranker.py:85)).

### Scope
- **Audit the threshold scale.** `min_score` (`RAG_SIMILARITY_THRESHOLD`, a **cosine** value) must NOT be applied to the **RRF** score (different scale), and must NOT pre-filter the **lexical** leg. Read the full RRF query: if `min_score` gates the vector subquery in a way that drops a strong lexical-only match before lexical ranking, fix it (run vector + lexical candidate pools **independently**, then RRF).
- **Surface the scores separately** in telemetry/response: `vector_score`, `text_score`, `fusion_score`, and `reranker_score` (if reranked). Never display/gate one on another's scale.
- **Reranker honesty:** either ensure the cross-encoder is actually installed + enabled in prod (so it truly reranks) **or** make config + telemetry state "slice-mode" explicitly. No silent "looks like reranking but isn't."
- **Abstain on weak evidence:** when the top fused evidence is below the calibrated gate, return "không tìm thấy đủ thông tin" instead of synthesizing top hits.

### Acceptance
- An exact keyword/code/contract match is **rescued by the lexical leg** even when its vector score is low.
- The score gate has boundary tests and operates on the **correct scale**.
- Unanswerable questions do **not** produce a confident-looking answer.
- A **measured** comparison exists: RRF-current vs RRF-fixed vs reranker on/off (numbers, not vibes). **Do NOT change the embedding model** unless eval proves a gain.

---

## B2 — File ingestion quality (the 7 current formats)

Formats: TXT · MD · CSV · PDF · DOCX · PPTX · XLSX. **No new formats.** Right-size: hard-gate the formats the partner actually uploads; smoke the rest.

### Required
1. **PDF scan/OCR:** detect a no-text-layer PDF; OCR or report "cannot extract" clearly; **never silent-ingest an empty document**; store page citation + OCR confidence if available.
2. **PPTX/XLSX fallback:** currently depend on MarkItDown. If MarkItDown errors/is disabled → fallback parser **or** a clear `conversion_failure` status. No silent empty ingest.
3. **Table preservation:** PDF/DOCX keep tables (header + row/col relationship); XLSX keeps sheet name + header + data region. **Number-heavy files keep routing to the structured importer** for exact KPIs (don't turn a data table into prose).
4. **Extraction telemetry:** `conversion_status`, page/sheet/chunk counts, parser used, lost-table/low-OCR warnings, actionable errors, and a **checksum/idempotency** key to block duplicate ingest.

### Acceptance — per format, a compatibility gate
- Upload succeeds **or fails clearly** (no empty document ever).
- Headings/tables/pages/sheets preserved appropriately.
- A golden question retrieves the right content; the **citation points to the right file + page/section**.
- Re-ingest is **idempotent**; delete removes **all** doc/chunks of the **correct tenant** only.
- A parser failure does **not** crash the request or silently create a wrong corpus.

---

## B3 — Grounding & SQL+RAG fusion  (trust-critical — priority near B0)

### Scope
- **Post-synthesis citation verification:** every citation must reference a source **actually placed in the context**. No invented citation, no out-of-context citation.
- **No fabricated numbers:** the answer must not contain a figure absent from the SQL result or the document evidence (reuse the number-invariance discipline from the chat/insight path).
- **Fusion authority:** SQL is the authority for KPIs / internal numbers; documents supplement SOPs, terms, benchmarks, actions. If the two **conflict**, state the conflict — never blend into one number.
- **Structured output:** Kết luận → Bằng chứng → Tác động → Hành động đề xuất → Nguồn.
- **Implement `eval/hybrid/fusion_eval.py`** — it currently raises `NotImplementedError` ([eval/hybrid/fusion_eval.py:15-17](ptsc-chat-data/eval/hybrid/fusion_eval.py:15), a 21-line stub).

### Acceptance
- Citation precision + groundedness meet the locked thresholds (set in B4).
- **Number-invariance test green** (no fabricated figures).
- No fake / out-of-context citations.
- Insufficient evidence → **explicit abstain**.

---

## B4 — Eval & pilot gate  (the certification)

Build a **Vietnamese golden set** on the mechanical docs + the design partner's **permitted** representative data. Coverage (mandatory classes): semantic lookup · exact keyword/code/contract lookup · table lookup · PDF-scan · follow-up · unanswerable · department/project restriction · cross-tenant isolation · SQL+RAG fusion · stale/conflicting-version docs.

**Metrics (minimum):** Recall@5 & @10 · MRR or nDCG · citation precision · answer groundedness · unanswerable-abstention rate · **permission leakage = 0** · p50/p95 latency · token/cost per query · ingestion success **per format**.

**The benchmark must have pass/fail thresholds and become a PRE-MERGE GATE — not just a report.**

---

## Sequencing
1. **B0** security & tenant isolation (blocker — first).
2. **B1** retrieval correctness.
3. **B2** ingestion quality.
4. **B3** grounding / fusion.
5. **B4** golden eval & certification.

B0 and the **B4 dataset build** may start in parallel. B1/B2 may run in parallel **after** the tenant/document identity contract (B0) is locked.

## Gates (§11) + Definition of Done
- ruff 0 · `scripts/test-backend.sh` full suite · **PG lane fresh-volume** · schema-sync · demo 9/9 · `detect_heavy_leak` guard · frontend gate if any FE touched.
- **RAG golden eval meets thresholds** (B4) and is wired as a pre-merge gate.
- **Cross-tenant / cross-scope leakage = 0** (B0, proven on PG).
- Pilot dry-run succeeds on the partner's representative corpus.
- Each bucket: its own commit(s) + SHA in the handback; migrations (if any) owner-approved before running.

## Handback (one, at the end)
Branch + per-bucket commit SHAs + **exact wrapper & PG-lane output** (real pass counts) + the **golden-eval metrics table** (with thresholds) + confirmation that (a) both P0s are closed with real PG integration tests, (b) `/api/rag/search` and `/api/query` share one server-side policy, (c) no existing contract/artifact shape was mutated, (d) ingestion never creates an empty/duplicate doc and delete is tenant-correct.

## Go/no-go (CTO, absolute)
1. Both P0 security/tenant bugs fully closed (B0).
2. Golden eval proves retrieval + citation + ingestion work on a corpus close to the partner's real data (B4).
3. **B3 number-invariance + zero fake-citation green** (added by CTO — non-negotiable trust property).
