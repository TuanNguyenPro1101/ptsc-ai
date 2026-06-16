-- Migration 005: Multi-tenancy columns
-- Adds tenant_id to all tables that need per-tenant isolation.
-- Run once against an existing Postgres database; safe to re-run (uses IF NOT EXISTS / DO blocks).

-- ─── audit_log ────────────────────────────────────────────────────────────────
DO $$ BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='audit_log' AND column_name='tenant_id'
  ) THEN
    ALTER TABLE audit_log ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'default';
  END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_audit_log_tenant_created
  ON audit_log (tenant_id, created_at);

-- ─── feedback ─────────────────────────────────────────────────────────────────
DO $$ BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='feedback' AND column_name='tenant_id'
  ) THEN
    ALTER TABLE feedback ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'default';
  END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_feedback_tenant_created
  ON feedback (tenant_id, created_at);

-- ─── document_chunks ──────────────────────────────────────────────────────────
-- Guarded on TABLE existence: 004_rag_embedding_dim.sql drops document_chunks on a
-- fresh init (the backend's ensure_document_tables recreates it with the active
-- embedding dim + tenant_id), so the table can be absent here. Skip rather than
-- fail the strict entrypoint init — the old "psql … || true" apply silently
-- swallowed this; docker-compose first-init does not.
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name='document_chunks') THEN
    IF NOT EXISTS (
      SELECT 1 FROM information_schema.columns
      WHERE table_name='document_chunks' AND column_name='tenant_id'
    ) THEN
      ALTER TABLE document_chunks ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'default';
    END IF;
    EXECUTE 'CREATE INDEX IF NOT EXISTS idx_document_chunks_tenant ON document_chunks (tenant_id)';
  END IF;
END $$;

-- ─── documents ────────────────────────────────────────────────────────────────
-- Same guard as document_chunks above (004 drops documents on a fresh init).
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name='documents') THEN
    IF NOT EXISTS (
      SELECT 1 FROM information_schema.columns
      WHERE table_name='documents' AND column_name='tenant_id'
    ) THEN
      ALTER TABLE documents ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'default';
    END IF;
    EXECUTE 'CREATE INDEX IF NOT EXISTS idx_documents_tenant ON documents (tenant_id)';
  END IF;
END $$;

-- ─── few_shot_examples ────────────────────────────────────────────────────────
DO $$ BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='few_shot_examples' AND column_name='tenant_id'
  ) THEN
    ALTER TABLE few_shot_examples ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'default';
  END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_fewshot_tenant
  ON few_shot_examples (tenant_id);

-- ─── semantic_sql_cache ───────────────────────────────────────────────────────
DO $$ BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_name='semantic_sql_cache' AND column_name='tenant_id'
  ) THEN
    ALTER TABLE semantic_sql_cache ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'default';
  END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_semantic_cache_tenant
  ON semantic_sql_cache (tenant_id);

-- ─── orgs (new table for SaaS multi-tenancy) ─────────────────────────────────
CREATE TABLE IF NOT EXISTS orgs (
  org_id          TEXT PRIMARY KEY,
  org_name        TEXT NOT NULL,
  industry        TEXT NOT NULL DEFAULT 'heavy_industry',
  plan            TEXT NOT NULL DEFAULT 'trial',       -- trial / starter / growth / business
  trial_ends_at   TIMESTAMPTZ,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
