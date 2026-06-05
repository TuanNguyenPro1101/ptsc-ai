-- 021_org_memory_seed_state.sql — remember which template seeds were already applied

CREATE TABLE IF NOT EXISTS org_memory_seed_state (
    tenant_id TEXT NOT NULL,
    template_slug TEXT NOT NULL,
    seed_version TEXT NOT NULL,
    seeded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, template_slug, seed_version)
);

CREATE INDEX IF NOT EXISTS idx_org_memory_seed_state_tenant
    ON org_memory_seed_state(tenant_id, template_slug);
