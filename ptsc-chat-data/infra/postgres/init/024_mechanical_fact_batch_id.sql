-- 024_mechanical_fact_batch_id.sql
-- Mechanical-first provenance marker for operating-loop append/idempotency.
-- Safe on fresh DBs and on already-initialized schemas present at init time.

DO $$
DECLARE
    r RECORD;
    target_table_name TEXT;
BEGIN
    FOREACH target_table_name IN ARRAY ARRAY[
        'fact_production_run',
        'fact_downtime',
        'fact_inventory_on_hand',
        'fact_sales_order',
        'fact_invoice',
        'fact_ar_aging'
    ]
    LOOP
        FOR r IN
            SELECT schema_name
            FROM information_schema.schemata
            WHERE schema_name = 'public' OR schema_name LIKE 'org_%'
            ORDER BY schema_name
        LOOP
            IF EXISTS (
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = r.schema_name
                  AND table_name = target_table_name
            ) THEN
                EXECUTE format(
                    'ALTER TABLE %I.%I ADD COLUMN IF NOT EXISTS batch_id TEXT',
                    r.schema_name,
                    target_table_name
                );
            END IF;
        END LOOP;
    END LOOP;
END;
$$;
