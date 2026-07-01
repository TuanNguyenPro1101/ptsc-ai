-- 025_artifact_series.sql — Recurring artifact series (control-plane, public schema)
-- A series is a durable, period-keyed deliverable (board_pack / monthly_close /
-- data_health) produced on a cadence; artifact_series_run is the per-period
-- idempotency ledger linking each period to the artifact it produced. Distinct
-- from briefing_* (email digests keyed on a wall-clock slot). See ADR-019.

CREATE TABLE IF NOT EXISTS artifact_series (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('board_pack', 'monthly_close', 'data_health')),
    title TEXT NOT NULL,
    frequency TEXT NOT NULL DEFAULT 'monthly' CHECK (frequency IN ('monthly', 'quarterly')),
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    owner_user_id TEXT NOT NULL DEFAULT '',
    config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_artifact_series_tenant ON artifact_series(tenant_id);
CREATE INDEX IF NOT EXISTS idx_artifact_series_tenant_enabled ON artifact_series(tenant_id, enabled);

CREATE TABLE IF NOT EXISTS artifact_series_run (
    id TEXT PRIMARY KEY,
    series_id TEXT NOT NULL REFERENCES artifact_series(id) ON DELETE CASCADE,
    tenant_id TEXT NOT NULL,
    period_key TEXT NOT NULL,
    artifact_id TEXT REFERENCES artifacts(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'saved', 'failed', 'degraded')),
    data_as_of TIMESTAMPTZ,
    batch_id TEXT NOT NULL DEFAULT '',
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (series_id, period_key)
);

CREATE INDEX IF NOT EXISTS idx_artifact_series_run_series ON artifact_series_run(series_id);
CREATE INDEX IF NOT EXISTS idx_artifact_series_run_tenant ON artifact_series_run(tenant_id);
