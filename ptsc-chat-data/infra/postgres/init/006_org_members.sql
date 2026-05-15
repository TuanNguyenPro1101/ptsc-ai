-- Migration 006: org membership table for self-serve signup and invites

CREATE TABLE IF NOT EXISTS public.org_members (
  org_id TEXT NOT NULL REFERENCES public.orgs(org_id) ON DELETE CASCADE,
  user_id TEXT NOT NULL,
  user_email TEXT,
  role TEXT NOT NULL,
  invited_by TEXT,
  joined_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (org_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_org_members_org_role
  ON public.org_members (org_id, role);
