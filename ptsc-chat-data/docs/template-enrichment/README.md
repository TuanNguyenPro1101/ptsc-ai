# Template Enrichment v2 — Design Docs (v7 production)

**Status:** Design complete with appendices. Ready for implementation phases P-1 through P6.
**Created:** 2026-05-16. Last updated: 2026-05-16 (rev 2 with v7 production focus).
**Target branch:** `v7-fast-track` (production). v6 holds the locked demo — do NOT merge any of this into v6.
**Sponsor / reviewer:** brian.nguyen@thegeng.com.

---

## Why these docs exist

The 3 production templates (`heavy_industry`, `commerce_logistics`, `real_estate_services`) need enrichment along four axes:

1. **VAS TT200 alignment** — to position credibly against MISA/Bravo/Fast in VN market.
2. **KPI breadth** — current 13 KPIs/template don't cover EVM, procurement, manpower, retention, IFRS 15, hospitality STR/HotStats full set.
3. **Schema reconciliation** — discovered during audit: production schema has drifted from `templates/*/schema.sql`. Must be fixed before enrichment.
4. **Few-shot accuracy** — `few_shot_examples` table exists & retrieval is wired but **0 rows** populated. Closing this gap is highest-leverage change.

---

## All design artifacts

| File | Purpose | Status | Lines |
|---|---|---|---|
| [README.md](README.md) | This index | ✓ | ~150 |
| [schema-sync.md](schema-sync.md) | Production DB ↔ template/*/schema.sql drift catalog. NEW — discovered during audit. | ✓ | 152 |
| [phase-a-kpi-lock.md](phase-a-kpi-lock.md) | Locked KPI list for Phase A (61 KPIs total across 3 templates). | ✓ | 185 |
| [kpi-catalog.md](kpi-catalog.md) | Full ~25-KPI/template catalog (Phase A + Phase B). | ✓ | 727 |
| [vas-overlay-spec.md](vas-overlay-spec.md) | Rev 2 — extends `orgs` table (no new `dim_organization`). VAS views over domain. | ✓ | 360 |
| [few-shot-corpus.md](few-shot-corpus.md) | Updated to reuse existing `learning_store` infra; 75-example taxonomy, personas. | ✓ | 580 |
| [migration-plan.md](migration-plan.md) | Rev 2 — drops V4 demo guards, adds Phase -1 schema sync. | ✓ | 285 |
| [validation-notes.md](validation-notes.md) | SQL sanity-check findings + few_shot_examples discovery. | ✓ | 122 |
| [appendix-tt200-seed.csv](appendix-tt200-seed.csv) | 54-account TT200 chart of accounts seed. | ✓ | 55 |
| [appendix-few-shot-heavy.jsonl](appendix-few-shot-heavy.jsonl) | 20 authored examples (production schema). | ✓ | 20 |
| [appendix-few-shot-commerce.jsonl](appendix-few-shot-commerce.jsonl) | 20 authored examples. | ✓ | 20 |
| [appendix-few-shot-realestate.jsonl](appendix-few-shot-realestate.jsonl) | 20 authored examples. | ✓ | 20 |
| [appendix-seeder-script.py](appendix-seeder-script.py) | Draft `scripts/seed_curated_few_shots.py`. | ✓ | 180 |

**Total:** 13 files, ~3000 lines of design + 60 ready-to-load few-shot examples + 54 TT200 accounts.

---

## Executive summary

### Locked decisions

| Decision | Choice | Why |
|---|---|---|
| Anchor standard | VAS TT200 + NĐ 123 e-invoice | Universal across VN ERPs; MISA/Bravo/Fast/SAP B1 VN all map to TT200 |
| Branch | v7-fast-track only | v6 has locked demo; v7 is production |
| VAS overlay depth | Light (`dim_account` + view-based `fact_journal_entry`) | Quick win; e-invoice/tax to Phase B |
| Org dimension | EXTEND `orgs` (already has `vn_tax_code`, etc.) | Avoid duplication; orgs is production-ready |
| Few-shot infra | REUSE `learning_store.few_shot_examples` table | Already wired into sql_engine.py; no rebuild |
| Phase A KPIs | 61 KPIs (22 heavy + 18 commerce + 16 real_estate + 5 VAS shared) | Locked against confirmed populated tables |
| Personas | 4 per template (CFO/COO/PMO/Sales-equiv) | Better narrative tailoring |

### Phase plan (8 phases, ~14 working days)

| Phase | Title | Days |
|---|---|---|
| P-1 | Schema reconciliation — sync templates with prod | 1 |
| P0 | `_shared/` folder scaffolding | 0.5 |
| P1 | File split (starter / few-shot / eval / personas) | 1 |
| P2 | VAS overlay (orgs alter + dim_account + dim_date + views) | 2 |
| P3 | KPI enrichment (Phase A only — 61 metrics) | 3 |
| P4 | Few-shot loading (curated_template source) | 2 |
| P5 | Personas runtime | 1 |
| P6 | Documentation refresh | 0.5 |

### Critical findings during design

1. **Schema drift:** `templates/heavy_industry/schema.sql` is missing 6 tables (`dim_employee`, `dim_vendor`, `dim_service_type`, `dim_work_package`, `fact_manpower`, `fact_purchase_order`) and several columns vs production DB. P-1 added to fix.

2. **`few_shot_examples` table already exists:** `learning_store.py:99` defines it with embedding-based retrieval at line 232, wired into `sql_engine.py:1389`. Current state: 0 rows. Design simplifies — reuse, do not rebuild BM25.

3. **`orgs` table already has VN tax fields:** `vn_tax_code` (MST), `vn_company_legal_name`, `vn_vat_rate`, `vn_invoice_email`. Original proposed `dim_organization` was redundant.

4. **`real_estate_services.pipeline_coverage` bug:** uses `NULLIF(0, 0)` → always returns NULL. Fix included in Phase A.

5. **`fact_work_progress.project_id` column does not exist** in production — it lives on `dim_work_package`. EVM SQL must JOIN through `dim_work_package`. Existing template `schema.sql` declares the wrong shape.

6. **fact_work_progress data only through 2025-05** in current DB — needs refresh for "last month" type queries to be meaningful. Operational concern, not a design issue.

---

## Locked decisions (2026-05-16)

| # | Question | Decision | Implication |
|---|---|---|---|
| 1 | `schema.sql` vs `mock_data.py` source-of-truth | **`schema.sql`** is authoritative | `mock_data.py` only seeds data going forward. Tables declared in `mock_data.py` but not `schema.sql` must be promoted to `schema.sql` (P-1). |
| 2 | `vn_vat_rate` format | **Fraction (0.10)** | Existing prod column is `INTEGER DEFAULT 10`. Needs migration: convert type to REAL, update existing rows (`10 → 0.10`, etc.). VAS view arithmetic simplifies: `(1 + vn_vat_rate)` instead of `(1 + vn_vat_rate / 100)`. |
| 3 | Single-tenant DB model | **OK**: 1 tenant = 1 customer/company = 1 `active_sqlite_db_path` | VAS views can safely assume single org per DB. Multi-tenant-per-DB deferred indefinitely. |
| 4 | Reseed prod DB v7 | **No** — accept current data freshness | Some Phase A KPIs ("last month") may return empty against `fact_work_progress` (data ends 2025-05). Documented as `data_freshness_required` in metric YAML. |
| 5 | 60 vs 75 few-shot examples | **60 is enough** | Delivered in appendix. Last 15 may emerge organically from positive user feedback (already wired via `promote_recent_positive_feedback`). |

All five answers are locked into the relevant docs. Implementation can proceed without further user input on these.

---

## How to review

Recommended order:
1. This README (~5 min)
2. `schema-sync.md` (~10 min) — critical finding; affects everything downstream
3. `phase-a-kpi-lock.md` (~10 min) — concrete shipping target
4. `vas-overlay-spec.md` (~15 min)
5. `few-shot-corpus.md` (~15 min)
6. `migration-plan.md` (~10 min)
7. Skim `appendix-*` for SQL quality (~10 min)

Total: ~75 min for full review.

---

## Next actions after sign-off

1. Confirm 5 open questions above (15 min meeting or async).
2. Begin **Phase -1** (schema reconciliation) on v7-fast-track — zero risk to v6 demo.
3. Promote `appendix-*` files into `templates/_shared/seed/` and `templates/<slug>/few_shot_examples.jsonl` during Phase 0/1.
4. Begin **Phase 4** few-shot loading in parallel with Phase 2/3 — independent work streams.

---

## Boundary with v6 (demo branch)

**NOTHING** in this initiative touches v6:
- v6 has the locked 9-question demo path (`verify_demo_9q_local.py` passes 9/9).
- v6's `CACHE_KEY_VERSION` stays at `sql-v8-demo9-locked`.
- v6's `ptsc_demo.db` is frozen as gold.
- v7 will get its own cache version `sql-v9-enriched-phase-a` and may have a different (possibly reseeded) DB.

If a customer demo is needed during v7 enrichment work, deploy v6.
