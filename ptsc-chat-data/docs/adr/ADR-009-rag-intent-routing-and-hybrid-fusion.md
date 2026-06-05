# ADR-009: RAG intent routing in planner + parallel SQL+RAG hybrid fusion

- **Status:** Accepted
- **Date:** 2026-05-17 (codified retroactively; phases shipped C5.1 → C5.4)
- **Deciders:** Brian Nguyen

## Context

ORCA users ask three kinds of questions:

1. **Analytics** — "doanh thu tháng này", "top 5 dự án theo lợi nhuận" → SQL on domain tables
2. **Document lookup** — "điều khoản bảo lãnh thực hiện hợp đồng PVN là gì?", "chính sách thanh toán nhà thầu" → RAG on uploaded contracts/policies
3. **Hybrid** — "hợp đồng X đang lỗ bao nhiêu, và điều khoản phạt chậm tiến độ trong hợp đồng đó là gì?" → SQL answers the "bao nhiêu" + RAG answers the "điều khoản"

Hybrid is the moat: no single-modality competitor can answer it against custom DWH + contract corpus. But it forces architectural questions:

- **Where is the intent decided?** At the LLM intent classifier, the planner, or the orchestrator?
- **For hybrid, do we run SQL and RAG sequentially or in parallel?**
- **How does the streaming response envelope expose both?**
- **How is "follow-up to a RAG question" handled?** ("trong hợp đồng đó, điều 5 nói gì?" — the user is referencing a previous RAG hit.)

## Decision

**Amendment 2026-06-05 (mechanical Growth pilot hardening):**
- The legacy `mixed_sql_rag_unsupported` dead-end is retired from routing. Mixed SQL+document questions now route to `hybrid_mode=True` when RAG is enabled.
- The fused SQL+RAG answer path is a premium capability: `ENABLE_SQL_RAG_FUSION` controls the deployment gate, and `SQL_RAG_FUSION_TIERS` defaults to `growth,business`. Starter/Trial workspaces keep the primary one-sided route (SQL or RAG) instead of receiving a fused answer.
- SMB document vocabulary such as `SOP`, `bảo trì`, `bảo dưỡng`, `datasheet`, `catalog`, `thông số kỹ thuật`, and `biên bản` is part of RAG/hybrid intent routing.

1. **Intent classification lives in `backend/request_intent.py`** (`classify_request_intent`). It returns a `RequestIntentDecision` with fields `request_intent ∈ {analytics_query, document_lookup, ...}` and `hybrid_mode: bool`. Vietnamese-keyword heuristics + override patterns for strong analytics signals.

2. **The planner branches on intent before SQL planning.** In `/api/query/stream`:
   - `request_intent == "document_lookup"` → `_handle_document_lookup(req, ...)` (RAG-only)
   - `request_intent.hybrid_mode and request_intent in {"analytics_query", "document_lookup"}` → `_handle_hybrid_query(req, ...)` (parallel SQL + RAG)
   - `request_intent == "analytics_query"` → standard SQL pipeline
   - Other intents → direct response (`build_direct_response`)

3. **Hybrid runs in parallel** via `asyncio.gather`-style execution inside `_handle_hybrid_query`. SQL produces a `QueryResponse` with rows + chart; RAG produces `RagSearchHit[]`. The fusion layer (`backend/fusion.py`) combines them into a single `QueryResponse` with `insight.summary` integrating both sides.

4. **Streaming envelope for hybrid** uses a single `done` event with the merged response, not interleaved SQL/RAG envelopes. The frontend `RagAnswerCard` renders citations alongside the chart in the overview tab (C5.4).

5. **Follow-up RAG context** lives in `conversation_store.last_rag_doc_ids` (breadcrumb). When the user asks a follow-up like "trong hợp đồng đó", the planner sees prior `last_rag_doc_ids` and threads them as a filter into RAG retrieval.

## Consequences

**Positive:**
- Single endpoint surface for all three intent types → frontend doesn't need branching by intent
- Parallel hybrid execution halves end-to-end latency vs sequential
- Hybrid mode is a capability moat — visible in demos to prospects who already have MS Copilot but can't get cross-system answers
- Intent classifier is a swappable module — can be upgraded from keyword heuristics to LLM classification without touching downstream code
- The RAG breadcrumb keeps follow-ups scoped to the documents that produced the original answer (no scope leakage)

**Negative / cost:**
- Hybrid response merging in `fusion.py` is bespoke logic — not yet versioned with a `FUSION_VERSION` constant (should be added under ADR-001)
- The intent classifier is the load-bearing decision point; a misclassification routes the entire query to the wrong pipeline. Mitigated by Vietnamese keyword override patterns for strong analytics signals
- Hybrid eval suite (`tests/eval/hybrid_eval.py`) has 15 questions but isn't part of CI yet — manual runs only
- The "hybrid_mode" boolean is a coarse signal; a user query that needs *only* SQL but happens to mention "hợp đồng" gets misrouted to hybrid. Acceptable false positive (still returns correct SQL answer).

**Neutral / future work:**
- LLM-based intent classifier (currently keyword) — would improve recall on edge cases
- Streaming intermediate events for hybrid (`sql_done` → `rag_done` → `merged`) instead of a single `done` — would let the frontend render the SQL chart while RAG is still searching
- Per-template RAG corpora (each tenant's policy library is separate) — already supported by `document_store.search_documents(tenant_id=...)`
- Cross-encoder reranker (T3.19) — deferred for now; bi-encoder is enough at current corpus size

## Alternatives considered

1. **One LLM call decides intent + plans SQL/RAG in one shot** — rejected: bundling decisions makes failures harder to diagnose, and SQL planning needs deterministic templates that LLM-intent-coupling would obscure
2. **Always run RAG; ignore if irrelevant** — wasted retrieval cost on analytics-pure queries
3. **Sequential hybrid (SQL first, then RAG, then merge)** — doubles latency
4. **Frontend handles dispatch (separate endpoints per intent)** — pushes intent logic to the client; loses the option to refactor server-side routing later

## References

- `backend/request_intent.py` — `classify_request_intent`
- `backend/routers/_query_pipeline.py` `_handle_document_lookup`, `_handle_hybrid_query`
- `backend/feature_settings_store.py` — SQL+RAG fusion tier gate
- `backend/fusion.py` — hybrid merge logic
- `backend/conversation_context.py`, `backend/conversation_store.py` — `last_rag_doc_ids` breadcrumb
- `frontend/src/components/RagAnswerCard.tsx`
- `tests/eval/hybrid_eval.py`, `tests/eval/hybrid_fixture.json`
- Commits: 3d77479 (C5.1–C5.3 diff/hybrid/parallel/fusion), bfea369 (C5.4 hybrid UI)
- Related: ADR-008 (intent decision is a Pydantic model crossing modules)
