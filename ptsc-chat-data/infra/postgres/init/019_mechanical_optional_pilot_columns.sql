-- 019_mechanical_optional_pilot_columns.sql
-- Mechanical pilot prep: optional columns for OTD + defect Pareto on fresh Postgres DBs.

DO $$
DECLARE
    r RECORD;
BEGIN
    FOR r IN
        SELECT schema_name
        FROM information_schema.schemata
        WHERE schema_name = 'public' OR schema_name LIKE 'org_%'
        ORDER BY schema_name
    LOOP
        IF EXISTS (
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = r.schema_name
              AND table_name = 'fact_sales_order'
        ) THEN
            EXECUTE format(
                'ALTER TABLE %I.fact_sales_order ADD COLUMN IF NOT EXISTS actual_ship_date DATE',
                r.schema_name
            );
        END IF;

        IF EXISTS (
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = r.schema_name
              AND table_name = 'fact_production_run'
        ) THEN
            EXECUTE format(
                'ALTER TABLE %I.fact_production_run ADD COLUMN IF NOT EXISTS defect_reason TEXT',
                r.schema_name
            );
        END IF;
    END LOOP;
END;
$$;
