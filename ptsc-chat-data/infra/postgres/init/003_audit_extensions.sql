CREATE TABLE IF NOT EXISTS feedback (
    id BIGSERIAL PRIMARY KEY,
    query_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    question TEXT NOT NULL DEFAULT '',
    sql TEXT NOT NULL DEFAULT '',
    rating TEXT NOT NULL CHECK (rating IN ('up', 'down')),
    reason TEXT,
    user_id TEXT NOT NULL DEFAULT 'anonymous',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_feedback_query_id ON feedback(query_id);
CREATE INDEX IF NOT EXISTS idx_feedback_created_at ON feedback(created_at);

CREATE TABLE IF NOT EXISTS pilot_user_policy (
    user_id TEXT NOT NULL,
    role TEXT NOT NULL,
    scope_type TEXT NOT NULL CHECK (scope_type IN ('business_unit', 'customer', 'project')),
    scope_value TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, scope_type, scope_value)
);

CREATE INDEX IF NOT EXISTS idx_policy_user ON pilot_user_policy(user_id);

CREATE TABLE IF NOT EXISTS audit_log (
    id BIGSERIAL PRIMARY KEY,
    query_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    user_role TEXT NOT NULL,
    session_id TEXT NOT NULL,
    question TEXT NOT NULL DEFAULT '',
    sql TEXT NOT NULL DEFAULT '',
    tables_used TEXT NOT NULL DEFAULT '[]',
    row_count INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    connector TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    error TEXT,
    decision_mode TEXT NOT NULL DEFAULT '',
    llm_tier TEXT NOT NULL DEFAULT '',
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd NUMERIC NOT NULL DEFAULT 0.0,
    cache_layer TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_audit_query_id ON audit_log(query_id);
CREATE INDEX IF NOT EXISTS idx_audit_user_created ON audit_log(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_audit_created_at ON audit_log(created_at);
