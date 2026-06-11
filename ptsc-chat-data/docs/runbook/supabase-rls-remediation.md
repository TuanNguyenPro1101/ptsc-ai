# Supabase RLS remediation (critical: public tables exposed via anon key)

**Date:** 2026-06-11 · **Severity:** critical · **Project:** `ucxtibcyfzxmehjkqive`

## What the alert means
Supabase auto-generates a REST API (**PostgREST**) over the `public` schema, reachable at
`https://<ref>.supabase.co/rest/v1/<table>` using the **anon key** — which is *public*
(it ships in the frontend bundle / `VITE_SUPABASE_ANON_KEY`). When a `public` table has
**RLS disabled**, anyone with that anon key can **read / edit / delete every row**.

Exposed `public` tables include sensitive ones: `org_members`, `activation_keys`, `orgs`,
`documents` / `document_chunks`, `audit_log`, `feedback`, `artifact_*`, `pilot_user_policy`,
plus the demo/pilot `fact_*` / `dim_*` data. Hence both linter findings
(`rls_disabled_in_public` + `sensitive_columns_exposed`).

## Why enabling RLS is safe here (verified in code)
- **Frontend uses Supabase for AUTH ONLY** — `supabase.auth.signInWithOtp/OAuth/getSession`,
  JWT Bearer. No `supabase.from(...)` table reads anywhere (`frontend/src/lib/supabase.ts`,
  `hooks/useAuth.ts`). Locking the table API does not affect login.
- **Backend never uses PostgREST.** It connects via the direct `DATABASE_URL` pool
  (`postgres_pool.py`) as the table **owner**, which **bypasses RLS**. The only Supabase API
  call is the GoTrue auth-admin email-invite (`/auth/v1/admin`, `routers/orgs.py`) — also
  unaffected by RLS.

So: **enable RLS (deny-all to anon/authenticated) → exposure closed, zero functional impact.**

## Immediate fix — run NOW in Supabase SQL Editor
(Dashboard → SQL Editor → paste → Run. Same SQL as `infra/postgres/init/023_enable_rls_public.sql`.)

```sql
-- Enable RLS on every public table (idempotent).
DO $$
DECLARE r RECORD;
BEGIN
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY;', r.tablename);
  END LOOP;
END $$;

-- Defense-in-depth: revoke PostgREST grants from anon/authenticated.
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM anon, authenticated;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon, authenticated;
```

## Verify (after running)
1. **Exposure closed** — with the anon key, a table read must now return `[]` / permission error:
   ```bash
   curl -s "https://ucxtibcyfzxmehjkqive.supabase.co/rest/v1/orgs?select=*" \
     -H "apikey: <ANON_KEY>" -H "Authorization: Bearer <ANON_KEY>"
   # before: rows of org data · after: [] or {"code":"42501", ...}
   ```
2. **App still works** — log in at orca.thegeng.com, run a chat query, open Workspace Hub.
   (Backend reads as owner → unaffected.) Re-run the Supabase Advisor → findings cleared.
3. If a backend read *breaks* after this, the prod `DATABASE_URL` role is **not** the table
   owner. Fix: `ALTER ROLE <backend_role> BYPASSRLS;` (or add an owner-allow policy). Re-test.

## Durability (in this branch — `fix/prod-pool-rls-2026-06-11`)
- `infra/postgres/init/023_enable_rls_public.sql` — fresh DBs get RLS automatically.
- `backend/rls_guard.enforce_public_rls()` runs at **every startup** (Postgres path, idempotent,
  fail-open) → existing prod self-heals on next deploy, and any table created later at runtime
  (`CREATE TABLE IF NOT EXISTS`) is covered. Flag `ENFORCE_PUBLIC_RLS` (default on).
- The manual SQL above is still the authoritative *immediate* closure (don't wait for a deploy).
