-- Migration 011: Soft-delete for orgs table
-- SEC-12.1 / P4 — 30-day grace period before permanent data removal
--
-- Usage: run manually via Supabase SQL editor (production) or psql (staging).
-- After applying: restart backend so new queries pick up the column.
--
-- Cron hard-delete (run after 30 days):
--   DELETE FROM public.orgs WHERE deleted_at < NOW() - INTERVAL '30 days';

ALTER TABLE public.orgs
    ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ DEFAULT NULL;

-- Index for efficient cron cleanup query
CREATE INDEX IF NOT EXISTS idx_orgs_deleted_at
    ON public.orgs (deleted_at)
    WHERE deleted_at IS NOT NULL;

COMMENT ON COLUMN public.orgs.deleted_at IS
    'NULL = active org. Non-NULL = soft-deleted; hard-delete runs after 30 days via cron_cleanup.';
