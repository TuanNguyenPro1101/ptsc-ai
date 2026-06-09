# ORCA RAG (Phase 2)

Phase 2 promotes the previously-T2.15 document retrieval pipeline from a
standalone API to a first-class chat surface: `document_lookup` is now an
intent recognized by the planner, follow-up questions thread through prior
RAG hits, and the frontend renders a dedicated `RagAnswerCard`.

**Scope:** retrieval with citation for contracts, regulations, internal
policies, official letters, and audit reports. **Out of Phase 2 scope:** LLM
answer synthesis, hybrid SQL+RAG fusion (T3.21), OCR (Phase 3 stretch),
cross-encoder reranking (T3.19), chunk-level RBAC (T3.20).

## Architecture

| Layer | Detail |
|---|---|
| Storage | Postgres + pgvector (`documents`, `document_chunks`) |
| Embedding backend | `RAG_EMBEDDING_MODEL` env, see below |
| Intent routing | `request_intent.classify_request_intent` returns `document_lookup` for Vietnamese document keywords (`hợp đồng`, `quy chế`, `quy định`, `công văn`, `kiểm toán`, ...) when ENABLE_RAG=true |
| Pipeline | `_handle_document_lookup` in `backend/main.py` — calls `document_store.search_documents` and packages a `QueryResponse` with `response_type="rag"` |
| Conversation memory | `SessionContextStore.record_rag_turn` / `get_last_rag_doc_ids` (chunk-id breadcrumb only — no raw content, CTO-compliant) |
| Frontend | `RagAnswerCard` renders citation list with score badge, snippet, and source path |

## Embedding backends

Configured via `RAG_EMBEDDING_MODEL`:

| Value | Dim | When to use |
|---|---|---|
| `text-embedding-3-small` **(default)** | 1536 | Production. Strong Vietnamese recall. Uses `OPENAI_API_KEY`. |
| `local-hash-v1` | 256 | Offline dev/test only. Vietnamese recall is very weak — do **not** use for pilot. |
| `multilingual-e5-base` | 768 | Offline fallback (sentence-transformers). Use if Compliance rejects OpenAI. Install: `pip install sentence-transformers`. |

**Important:** vector dimension is part of the pgvector column type. Switching
backends requires running `infra/postgres/init/004_rag_embedding_dim.sql`
(drops the chunk table so backend startup recreates it with the correct dim),
then re-ingesting all documents.

## Reranker

After vector search returns top-K chunks, a lightweight LLM reranker
(`RAG_RERANKER_MODEL`, default `gpt-5.4-nano-2026-03-17`) re-scores the hits
and returns only the top-N most relevant chunks to the user.

| Config | Default | Description |
|---|---|---|
| `RAG_RERANKER_ENABLED` | `true` | Toggle reranker on/off |
| `RAG_RERANKER_MODEL` | `gpt-5.4-nano-2026-03-17` | LLM used for scoring |
| `RAG_RERANKER_TOP_N` | `3` | How many chunks to keep after reranking |

**Flow:** vector search (`RAG_TOP_K=5`) → LLM rerank → top-N (`RAG_RERANKER_TOP_N=3`) returned in response.

The reranker prompt is Vietnamese-first: it asks the model to return a JSON
array of chunk indices sorted by relevance. On any failure (LLM unavailable,
parse error) it falls back gracefully to the original vector-scored order.
Implemented in `backend/rag_reranker.py`.

## Ingest

Supported formats: `.txt`, `.md`, `.pdf`, `.docx`.

```bash
cd ptsc-chat-data
.venv/bin/python scripts/ingest_rag_documents.py \
  --source docs/sample-rag \
  --database-url postgresql://orca:orca@localhost:5432/orca_ai
```

Optional access metadata (used at query time for document-level RBAC):

```bash
.venv/bin/python scripts/ingest_rag_documents.py \
  --source ./pilot-docs \
  --database-url postgresql://orca:orca@localhost:5432/orca_ai \
  --department "Finance,PMO" \
  --project-ids "PRJ-001,PRJ-005"
```

The ingest pipeline batch-embeds chunks (`RAG_EMBEDDING_BATCH_SIZE`, default 64)
to keep OpenAI cost low.

## Routing

When a user asks a Vietnamese document question, the chat flow is:

1. `classify_request_intent` returns `request_intent="document_lookup"`.
2. `_handle_document_lookup` calls `document_store.search_documents` with the
   user's department + scoped projects (from RBAC `pilot_user_policy`).
3. If the session has prior RAG hits (`last_rag_doc_ids`), the response biases
   toward those documents — supporting follow-ups like "trong hợp đồng đó,
   điều 5 nói gì?".
4. Response carries `response_type="rag"` and `rag_hits[]`. `RagAnswerCard`
   renders the snippets with `[1][2]` citation markers.

A question with strong analytics keywords ("tổng giá trị", "top", explicit
metric) still routes to SQL even when document keywords are present (override
pattern in `request_intent.py`).

## Mixed questions

Mixed SQL+RAG questions route to the hybrid pipeline when `ENABLE_RAG=true`.
For Growth/Business workspaces, `ENABLE_SQL_RAG_FUSION=true` (default) fuses
the SQL evidence and document evidence into one answer. Starter/Trial workspaces
fall back to the primary one-sided route so existing SQL or RAG behavior remains
available without exposing the premium fused answer.

## API

```http
POST /api/rag/search
{
  "question": "quy định tạm ứng trên 500 triệu là gì?",
  "top_k": 5,
  "doc_types": ["policy", "regulation"]
}
```

Returns `RagSearchResponse` with hits including `citation` (e.g.
`"Hợp đồng PVN Bình Minh, p.3"`).

## Enable

```env
ENABLE_RAG=true
RAG_DATABASE_URL=postgresql://orca:orca@localhost:5432/orca_ai
RAG_EMBEDDING_MODEL=text-embedding-3-small
RAG_EMBEDDING_BATCH_SIZE=64
RAG_TOP_K=5
RAG_SIMILARITY_THRESHOLD=0.15
RAG_RERANKER_ENABLED=true
RAG_RERANKER_MODEL=gpt-5.4-nano-2026-03-17
RAG_RERANKER_TOP_N=3
```

## Tests

- `tests/backend/test_rag_document_store.py` — unit (chunking, doc_type inference)
- `tests/backend/test_rag_integration_vi.py` — Vietnamese fixture: intent
  classifier, conversation threading, corpus chunking sanity, response shape
- `frontend/src/components/RagAnswerCard.test.tsx` — citation rendering
- `tests/backend/test_rag_document_store.py` Postgres-dependent path (gated;
  run when docker-compose Postgres is up)

## Phase 3 carve-outs (deliberately deferred)

- T3.21 Hybrid SQL+RAG fusion (response fusion module)
- T3.19 Cross-encoder reranker (`ms-marco-MiniLM` or equivalent)
- T3.20 Chunk-level RBAC (Phase 2 = document-level via `allowed_departments`/`project_ids`)
- T3.18 Migrate vector store to Qdrant (only when corpus > 100K chunks)
- OCR for scanned PDFs (Tesseract / Unstructured.io)
- LLM answer synthesis on top of retrieved chunks
