-- 015_org_memory.sql — Organization Memory (control-plane, public schema)
-- Stores tenant-specific glossary, entity aliases, and metric definitions.

CREATE TABLE IF NOT EXISTS org_memory (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('glossary', 'entity_alias', 'metric_definition')),
    key TEXT NOT NULL,
    value TEXT NOT NULL DEFAULT '',
    aliases_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed', 'approved', 'deprecated')),
    confidence REAL,
    source TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    approved_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_org_memory_tenant ON org_memory(tenant_id);
CREATE INDEX IF NOT EXISTS idx_org_memory_tenant_cat ON org_memory(tenant_id, category);
CREATE INDEX IF NOT EXISTS idx_org_memory_tenant_status ON org_memory(tenant_id, status);
CREATE INDEX IF NOT EXISTS idx_org_memory_tenant_approved ON org_memory(tenant_id, status) WHERE status = 'approved';
