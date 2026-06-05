-- 017_org_feature_settings.sql — workspace-level feature toggles (control-plane)

CREATE TABLE IF NOT EXISTS public.org_feature_settings (
    org_id TEXT NOT NULL REFERENCES public.orgs(org_id) ON DELETE CASCADE,
    feature_key TEXT NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, feature_key)
);

CREATE INDEX IF NOT EXISTS idx_org_feature_settings_org ON public.org_feature_settings(org_id);
