-- Optional RAG vector-index rollout.
--
-- Run manually with psql after checking pgvector supports HNSW and after
-- calibrating recall/latency on the target corpus. Do not wrap this file in an
-- explicit transaction; CREATE INDEX CONCURRENTLY requires autocommit.
--
--   psql "$DATABASE_URL" -f scripts/rag_hnsw_index.sql

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_document_chunks_embedding_hnsw
    ON document_chunks USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- After production bake-in, compare plans and drop IVFFlat manually if desired:
-- DROP INDEX CONCURRENTLY IF EXISTS idx_document_chunks_embedding;
