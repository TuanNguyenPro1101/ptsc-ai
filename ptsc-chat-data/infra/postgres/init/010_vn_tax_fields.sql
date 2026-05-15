-- Migration 010: Vietnamese tax / billing info fields on public.orgs
-- Stores company billing details required for VN e-invoice compliance (NĐ 123/2020/NĐ-CP).
-- No e-invoice generation yet — UI collects and persists this data only.

ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS vn_company_legal_name TEXT;
ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS vn_tax_code TEXT;          -- MST: 10 or 13 digits
ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS vn_tax_address TEXT;
ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS vn_vat_rate INTEGER DEFAULT 10;  -- 0, 8, or 10
ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS vn_invoice_email TEXT;
ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS audit_retention_days INTEGER NOT NULL DEFAULT 90;
