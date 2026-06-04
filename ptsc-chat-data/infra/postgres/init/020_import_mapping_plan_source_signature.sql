-- 020_import_mapping_plan_source_signature.sql — reuse preview mapping plans by header signature

ALTER TABLE IF EXISTS import_mapping_plans
    ADD COLUMN IF NOT EXISTS source_signature TEXT NOT NULL DEFAULT '';

CREATE INDEX IF NOT EXISTS idx_import_mapping_plans_org_template_signature
    ON import_mapping_plans(org_id, template_slug, source_signature);
