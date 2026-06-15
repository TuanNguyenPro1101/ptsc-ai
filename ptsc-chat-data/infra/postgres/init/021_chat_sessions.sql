-- Chat history (durable). The backend also CREATE TABLE IF NOT EXISTS at runtime
-- (routers/sessions.py::_ensure_postgres_tables) so existing prod DBs get this table
-- without a manual migration; this init script covers fresh installs.
--
-- created_at/updated_at/messages are TEXT (not TIMESTAMPTZ/JSONB) so the Python
-- read/write path is byte-identical to the SQLite path; ISO-8601 strings sort
-- correctly for ORDER BY updated_at DESC.
CREATE TABLE IF NOT EXISTS public.chat_sessions (
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    id TEXT NOT NULL,
    title TEXT NOT NULL,
    first_question TEXT,
    messages TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    message_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (org_id, user_id, id)
);

CREATE INDEX IF NOT EXISTS idx_chat_sessions_owner_updated
    ON public.chat_sessions (org_id, user_id, updated_at DESC);
