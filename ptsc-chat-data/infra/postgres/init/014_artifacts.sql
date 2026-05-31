-- 014_artifacts.sql — Artifact system (control-plane, public schema)
-- Stores AI-generated output artifacts with evidence + lineage for governance.

CREATE TABLE IF NOT EXISTS artifacts (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('investigation', 'data_health', 'import_plan', 'web_fusion')),
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'saved' CHECK (status IN ('pending', 'saved', 'failed', 'archived')),
    summary TEXT,
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_artifacts_tenant ON artifacts(tenant_id);
CREATE INDEX IF NOT EXISTS idx_artifacts_tenant_type ON artifacts(tenant_id, type);
CREATE INDEX IF NOT EXISTS idx_artifacts_tenant_status ON artifacts(tenant_id, status);

CREATE TABLE IF NOT EXISTS artifact_content (
    artifact_id TEXT PRIMARY KEY REFERENCES artifacts(id) ON DELETE CASCADE,
    content_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    generated_by_capability TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS artifact_evidence (
    id SERIAL PRIMARY KEY,
    artifact_id TEXT NOT NULL REFERENCES artifacts(id) ON DELETE CASCADE,
    source_type TEXT NOT NULL CHECK (source_type IN ('sql', 'rag', 'metric', 'web')),
    source_ref TEXT NOT NULL DEFAULT '',
    citation TEXT NOT NULL DEFAULT '',
    confidence REAL
);

CREATE INDEX IF NOT EXISTS idx_artifact_evidence_artifact ON artifact_evidence(artifact_id);

CREATE TABLE IF NOT EXISTS artifact_lineage (
    artifact_id TEXT PRIMARY KEY REFERENCES artifacts(id) ON DELETE CASCADE,
    query_id TEXT NOT NULL DEFAULT '',
    semantic_version TEXT NOT NULL DEFAULT '',
    dataset_version TEXT NOT NULL DEFAULT '',
    cache_key TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT ''
);
