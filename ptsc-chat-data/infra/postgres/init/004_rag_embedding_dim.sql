-- Phase 2 RAG embedding migration.
--
-- Default embedding model: text-embedding-3-small (OpenAI, dim=1536).
-- The RAG vector dimension is driven by the active backend
-- (`settings.RAG_EMBEDDING_MODEL`):
--   local-hash-v1          → 256  (offline dev/test only)
--   text-embedding-3-small → 1536 (default, production)
--   multilingual-e5-base   → 768  (offline fallback)
--
-- When switching backends, this migration drops the existing chunk store so
-- the FastAPI startup recreates it with the correct `vector(N)` column.
-- Run this before changing RAG_EMBEDDING_MODEL in production, then re-ingest:
--   python scripts/ingest_rag_documents.py --source docs/sample-rag ...

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'document_chunks') THEN
        RAISE NOTICE 'Dropping document_chunks (will be recreated by ensure_document_tables on backend startup with the active embedding dim).';
        DROP TABLE document_chunks;
    END IF;

    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'documents') THEN
        RAISE NOTICE 'Dropping documents (RAG corpus must be re-ingested after embedding dim change).';
        DROP TABLE documents;
    END IF;
END
$$;
