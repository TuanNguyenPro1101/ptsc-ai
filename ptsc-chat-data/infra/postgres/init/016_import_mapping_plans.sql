-- 016_import_mapping_plans.sql — checksum-bound schema-import plans (control-plane)

CREATE TABLE IF NOT EXISTS import_mapping_plans (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    template_slug TEXT NOT NULL,
    file_hashes_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    plan_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'draft',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    applied_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_import_mapping_plans_org ON import_mapping_plans(org_id);
CREATE INDEX IF NOT EXISTS idx_import_mapping_plans_org_status ON import_mapping_plans(org_id, status);
CREATE INDEX IF NOT EXISTS idx_import_mapping_plans_org_template ON import_mapping_plans(org_id, template_slug);
