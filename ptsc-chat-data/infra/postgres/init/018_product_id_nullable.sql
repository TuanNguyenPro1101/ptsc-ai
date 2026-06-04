-- 018_product_id_nullable.sql
-- Make fact_production_run.product_id nullable across all tenant schemas.
-- Supports partial import of mechanical_manufacturing data without dim_product.
--
-- Idempotent: skips schemas where the column is already nullable.
-- Applies to: public schema (default org) + all org_* schemas.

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
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = r.schema_name
              AND table_name   = 'fact_production_run'
              AND column_name  = 'product_id'
              AND is_nullable  = 'NO'
        ) THEN
            EXECUTE format(
                'ALTER TABLE %I.fact_production_run ALTER COLUMN product_id DROP NOT NULL',
                r.schema_name
            );
        END IF;
    END LOOP;
END;
$$;
