CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS few_shot_examples (
    id BIGSERIAL PRIMARY KEY,
    query_id TEXT NOT NULL,
    question TEXT NOT NULL,
    sql TEXT NOT NULL,
    tables_used TEXT NOT NULL DEFAULT '[]',
    question_embedding vector(256) NOT NULL,
    embedding_model TEXT NOT NULL DEFAULT 'local-hash-v1',
    user_id TEXT NOT NULL DEFAULT 'anonymous',
    source TEXT NOT NULL DEFAULT 'feedback',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_fewshot_created_at ON few_shot_examples(created_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_fewshot_query_id_unique ON few_shot_examples(query_id);
CREATE INDEX IF NOT EXISTS idx_fewshot_embedding
    ON few_shot_examples USING ivfflat (question_embedding vector_cosine_ops)
    WITH (lists = 32);

CREATE TABLE IF NOT EXISTS semantic_sql_cache (
    id BIGSERIAL PRIMARY KEY,
    question TEXT NOT NULL,
    sql TEXT NOT NULL,
    tables_used TEXT NOT NULL DEFAULT '[]',
    question_embedding vector(256) NOT NULL,
    embedding_model TEXT NOT NULL DEFAULT 'local-hash-v1',
    schema_version TEXT NOT NULL DEFAULT '',
    hit_count INTEGER NOT NULL DEFAULT 0,
    last_used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_semantic_cache_schema ON semantic_sql_cache(schema_version);
CREATE INDEX IF NOT EXISTS idx_semantic_cache_created_at ON semantic_sql_cache(created_at);
CREATE INDEX IF NOT EXISTS idx_semantic_cache_embedding
    ON semantic_sql_cache USING ivfflat (question_embedding vector_cosine_ops)
    WITH (lists = 32);

CREATE TABLE IF NOT EXISTS documents (
    doc_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    source_path TEXT NOT NULL,
    doc_type TEXT NOT NULL,
    doc_date DATE,
    allowed_departments JSONB NOT NULL DEFAULT '[]'::jsonb,
    project_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_documents_doc_type ON documents(doc_type);
CREATE INDEX IF NOT EXISTS idx_documents_allowed_departments ON documents USING gin (allowed_departments);
CREATE INDEX IF NOT EXISTS idx_documents_project_ids ON documents USING gin (project_ids);

CREATE TABLE IF NOT EXISTS document_chunks (
    chunk_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    content_tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED,
    page INTEGER,
    section TEXT,
    embedding vector(256) NOT NULL,
    embedding_model TEXT NOT NULL DEFAULT 'local-hash-v1',
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_document_chunks_doc_id ON document_chunks(doc_id);
CREATE INDEX IF NOT EXISTS idx_document_chunks_tsv ON document_chunks USING gin (content_tsv);
CREATE INDEX IF NOT EXISTS idx_document_chunks_embedding
    ON document_chunks USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 64);
