-- 024_org_memory_dictionary.sql — Moat #2: unified company-metric-dictionary columns.
-- Additive columns on org_memory (control-plane, public schema). Idempotent.
-- Mirrors the runtime ensure in backend/org_memory_store.py (_PG_TABLES_SQL).
--   formula_expression: SQL-expression override for a metric_definition entry
--                       (replaces the ephemeral file-YAML tenant_overrides formula).
--   value_type:         discriminator on `value` — 'kpi_key' (canonical KPI column,
--                       steers planner_intent.detect_kpis) or 'definition' (human text).

ALTER TABLE org_memory ADD COLUMN IF NOT EXISTS formula_expression TEXT NOT NULL DEFAULT '';
ALTER TABLE org_memory ADD COLUMN IF NOT EXISTS value_type TEXT NOT NULL DEFAULT 'kpi_key';
