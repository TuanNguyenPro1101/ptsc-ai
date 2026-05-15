ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS active_import_batch_id TEXT;
ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS active_sqlite_db_path TEXT;
ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS active_import_source_path TEXT;
ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS active_imported_at TIMESTAMPTZ;
