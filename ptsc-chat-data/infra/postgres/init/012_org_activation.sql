-- Activation key model — ORCA VN Year 1 direct-sales flow.
-- Mirrors SQLite migrations 018 + 019 + 020.

CREATE TABLE IF NOT EXISTS public.activation_keys (
    key TEXT PRIMARY KEY,
    tier TEXT NOT NULL,
    seat_limit INTEGER NOT NULL,
    issued_to_email TEXT,
    issued_by TEXT NOT NULL,
    issued_at TIMESTAMPTZ NOT NULL,
    redeemed_by_org_id TEXT,
    redeemed_by_user_id TEXT,
    redeemed_at TIMESTAMPTZ,
    notes TEXT,
    CHECK (tier IN ('starter', 'growth', 'business'))
);

CREATE INDEX IF NOT EXISTS idx_activation_keys_email
    ON public.activation_keys (issued_to_email);
CREATE INDEX IF NOT EXISTS idx_activation_keys_redeemed
    ON public.activation_keys (redeemed_by_org_id);

ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS activation_key TEXT;
ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS tier TEXT;
ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS seat_limit INTEGER;
ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS activated_at TIMESTAMPTZ;

-- Backfill: existing orgs with an admin member are grandfathered as starter tier
UPDATE public.orgs
SET tier = 'starter',
    seat_limit = 3,
    activated_at = now()
WHERE activated_at IS NULL
  AND org_id IN (
      SELECT DISTINCT org_id FROM public.org_members WHERE role = 'admin'
  );

-- 'trial' role is schema-documented but not enforced via CHECK because the
-- original CHECK constraint on org_members.role allows any value; new signups
-- get role='trial' from the auth provisioning layer.
