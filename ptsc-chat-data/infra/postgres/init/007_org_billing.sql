-- Migration 007: billing fields on public.orgs for Stripe-backed self-serve SaaS

ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS billing_status TEXT NOT NULL DEFAULT 'trialing';
ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS billing_currency TEXT;
ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS stripe_customer_id TEXT;
ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS stripe_subscription_id TEXT;
ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS billing_email TEXT;
ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS plan_updated_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_orgs_stripe_customer_id
  ON public.orgs (stripe_customer_id);

CREATE INDEX IF NOT EXISTS idx_orgs_stripe_subscription_id
  ON public.orgs (stripe_subscription_id);
