-- 023: Enable Row-Level Security on every `public` table.
--
-- Supabase auto-exposes public tables through PostgREST to the public `anon` key.
-- With RLS disabled, anyone with the project URL + anon key can read/edit/delete
-- the data (Supabase linter: rls_disabled_in_public / sensitive_columns_exposed).
--
-- ORCA connects to Postgres as the table OWNER, which bypasses RLS, and the
-- frontend uses Supabase for auth only (never PostgREST) — so enabling RLS
-- (deny-all to anon/authenticated) has zero functional impact while closing the
-- exposure. Idempotent: also enforced at runtime by backend/rls_guard.py so
-- runtime-created tables are covered on existing deployments.

DO $$
DECLARE r RECORD;
BEGIN
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY;', r.tablename);
  END LOOP;
END $$;

-- Defense-in-depth: revoke PostgREST grants from the Supabase anon/authenticated
-- roles. Guarded so this is a no-op on a plain Postgres without those roles.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
    EXECUTE 'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM anon, authenticated';
    EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon, authenticated';
  END IF;
END $$;
