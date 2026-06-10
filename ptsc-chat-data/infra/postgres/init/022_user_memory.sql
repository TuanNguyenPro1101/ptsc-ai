-- 022_user_memory.sql — per-user private memory store (Phase 1 M1, capture-only)

CREATE TABLE IF NOT EXISTS user_memory (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('question_pattern','kpi_affinity','dimension_affinity','persona_lens','followup_style')),
    key TEXT NOT NULL,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    hits INTEGER NOT NULL DEFAULT 1,
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_user_memory_uq
    ON user_memory(org_id, user_id, kind, key);

CREATE INDEX IF NOT EXISTS idx_user_memory_user
    ON user_memory(org_id, user_id);
