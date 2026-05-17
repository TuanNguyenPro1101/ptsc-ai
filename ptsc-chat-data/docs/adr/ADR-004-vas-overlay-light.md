# ADR-004: VAS TT200 overlay is "light" (extend `orgs` + view-based journal)

- **Status:** Accepted
- **Date:** 2026-05-17 (decided during template enrichment v2, Phase 2)
- **Deciders:** Brian Nguyen

## Context

To compete credibly in the Vietnamese market against MISA / Bravo / Fast (incumbent VAS accounting systems), ORCA needed to answer questions in TT200 chart-of-accounts terms:

- "Doanh thu TK 511 quý 2 là bao nhiêu?" (revenue per VAS account 511)
- "Công nợ phải thu TK 131 cuối kỳ?" (AR per account 131)
- "Thuế GTGT phải nộp tháng này?" (VAT payable per account 33311)

Three options were on the table:

**Heavy:** Build a real `fact_journal_entry` table per tenant, double-entry bookkeeping with debit/credit columns, account-code references, period-close batches. This is what MISA/Bravo do natively. Cost: weeks of development, complex import / reconciliation, schema bloat for tenants who don't care about accounting view (commerce, hospitality, services).

**Light:** Add VAS-specific columns to `orgs` (VSIC code, accounting standard, fiscal year start, base currency, business type), seed a `dim_account` (TT200 chart of accounts) and `dim_date` (calendar with VN statutory holidays), then synthesize a TT200-conformant `fact_journal_entry` *as a SQL view* over the existing domain tables. Tenants opt in via `ENABLE_VAS_OVERLAY=true`.

**None:** Don't compete on accounting view; stay analytics-only. Risk: VAS-fluent prospects bounce on the first demo question.

## Decision

Ship the **Light** option. Specifically:

1. **Migration 008** — adds 5 VAS columns to `orgs`: `vsic_code`, `ke_toan_chuan`, `fiscal_year_start`, `base_currency`, `loai_hinh_dn`
2. **Migration 009** — migrates `vn_vat_rate` from INTEGER (10) to REAL fraction (0.10), preserving old column as `vn_vat_rate_int_legacy`
3. **Migration 010** — applies `templates/_shared/vas_overlay.sql` (creates `dim_account`, `dim_date`) and seeds them from `templates/_shared/seed/tt200_accounts.csv` (54 TT200 accounts) + `templates/_shared/seed/dim_date_2020_2030.csv` (4018 rows)
4. **Migration 011** — inspects `orgs.industry` and creates **only** the matching per-tenant view: `v_journal_entry_<industry>`, plus a thin alias `v_journal_entry_active`
5. **Shared metrics layer** — `templates/_shared/vas_metrics.yml` defines 5 VAS KPIs (`doanh_thu_tk511_total`, `gia_von_tk632_total`, `cong_no_phai_thu_tk131`, `thue_gtgt_phai_nop_ky`, `doanh_thu_vas_vs_dieu_hanh`). `metric_registry.py` merges these into every template's catalog (ADR-002).

A real `fact_journal_entry` table is **deferred to Phase B** if and when a tenant needs period-close, audit trail, or write-back to an ERP.

## Consequences

**Positive:**
- Demo can answer "TK 511" / "TK 632" / "TK 131" questions on day 1, against the same domain data
- No schema bloat for tenants who don't need VAS view (the view is created per-tenant)
- One light feature flag (`ENABLE_VAS_OVERLAY=true`) gates the whole overlay
- VAT extraction uses the canonical `orgs.vn_vat_rate` field, so per-tenant VAT rates work naturally

**Negative / cost:**
- Views aren't free: each VAS metric query joins through 2-3 tables. Acceptable at our row counts; revisit at 10M+ rows.
- Conceptual gap: a "view-as-journal" doesn't support write-back; you can't post a manual adjustment in TT200 terms.
- Per-tenant view creation in migration 011 needs `orgs.industry` to be set at migration time; we accept that empty / unknown industry tenants don't get a VAS view (graceful degradation).
- The 5 shared metrics overlap with industry-specific metrics conceptually (e.g., heavy_industry's `revenue_recognized` ~ VAS `doanh_thu_tk511_total`). Both are correct, just framed differently.

**Neutral / future work:**
- Add `v_journal_entry_all_orgs` for cross-tenant analytics in admin reporting. Not yet needed.
- Materialize the view if performance degrades. Easy to do later.

## Alternatives considered

1. **Heavy real `fact_journal_entry` table** — rejected for scope; reconsider when a tenant requests period-close.
2. **UNION ALL view across all 3 industry templates' fact tables** — *tried*, failed. SQLite evaluates all branches of a view even if the query only touches one tenant's tables; missing fact tables in the other templates cause "no such table" errors. Forced the per-tenant view design.
3. **No overlay, rely on LLM to translate domain → TT200 terms in prose** — rejected: too unreliable for accounting questions, no auditable SQL trail.
4. **Pre-compute journal entries into a table on every domain write** — overhead and synchronization complexity; the view defers the cost to query time, when it matters.

## References

- `backend/sqlite_migrations.py` — migrations 008–011
- `templates/_shared/vas_overlay.sql` — DDL
- `templates/_shared/vas_views.sql` — per-template synthesis logic
- `templates/_shared/vas_metrics.yml` — 5 shared KPIs
- `templates/_shared/seed/tt200_accounts.csv` — 54 accounts
- `templates/_shared/seed/dim_date_2020_2030.csv` — calendar
- `backend/config.py` — `ENABLE_VAS_OVERLAY` flag
- `backend/org_store.py` — VAS column accessors + `vn_vat_rate` float migration
- docs/template-enrichment/vas-overlay-spec.md — full spec
- Related: ADR-003 (templates as source of truth), ADR-005 (single-tenant-per-DB enables per-tenant view)
