"""Enforce Row-Level Security on every ``public`` table (Postgres only).

ORCA does access control at the application layer and connects to Postgres as the
table **owner**, which bypasses RLS. But Supabase auto-exposes every ``public``
table through PostgREST to the public ``anon`` key (shipped in the frontend
bundle) — so an RLS-*disabled* table is world-readable/writable/deletable
(Supabase linter: ``rls_disabled_in_public`` / ``sensitive_columns_exposed``).

This enables RLS (deny-all to ``anon`` / ``authenticated``; the owner backend is
unaffected) on every ``public`` table at startup, self-healing existing tables
**and** any created later at runtime (``CREATE TABLE IF NOT EXISTS`` paths). It
also revokes direct PostgREST grants as defense-in-depth.

Idempotent · fail-open (never blocks startup) · no-op on SQLite. The frontend
uses Supabase for **auth only** (no ``supabase.from(...)``), and the backend
never uses PostgREST, so locking the table API has zero functional impact.
"""

from __future__ import annotations

import logging

from config import settings

logger = logging.getLogger(__name__)

# Enable RLS on every public table. ENABLE ROW LEVEL SECURITY is idempotent
# (re-running on an already-RLS table is a no-op), so this is safe every startup.
_ENABLE_RLS_SQL = """
DO $$
DECLARE r RECORD;
BEGIN
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY;', r.tablename);
  END LOOP;
END $$;
"""

# Defense-in-depth: drop the PostgREST grants on the Supabase anon/authenticated
# roles. Guarded so it is a no-op on a plain Postgres (local docker) where those
# roles do not exist.
_REVOKE_POSTGREST_SQL = """
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
    EXECUTE 'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM anon, authenticated';
    EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon, authenticated';
  END IF;
END $$;
"""


def _postgres_enabled() -> bool:
    return (
        str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres"
        or str(settings.OPERATIONS_STORE or "").strip().lower() == "postgres"
    )


def enforce_public_rls() -> None:
    """Enable RLS on all public tables + revoke PostgREST grants. Fail-open."""
    if not getattr(settings, "ENFORCE_PUBLIC_RLS", True):
        return
    if not _postgres_enabled():
        return
    database_url = str(settings.DATABASE_URL or "").strip()
    if not database_url:
        return
    try:
        from postgres_pool import acquire

        # org_id="default" → public search_path (no tenant-schema switch).
        with acquire(database_url, org_id="default") as conn:
            conn.execute(_ENABLE_RLS_SQL)
            conn.execute(_REVOKE_POSTGREST_SQL)
        logger.info("rls_guard: RLS enforced on all public tables")
    except Exception:
        # Never block startup. The authoritative one-time remediation is the
        # manual SQL in docs/runbook/supabase-rls-remediation.md; this is the
        # self-healing layer for existing + runtime-created tables.
        logger.warning("rls_guard: enforce_public_rls failed (fail-open)", exc_info=True)
