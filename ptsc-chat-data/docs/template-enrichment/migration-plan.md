# Migration Plan — Template Enrichment v2 (v7 production)

**Revised 2026-05-16.** Removes V4 demo guard rails (v6 branch holds the locked demo). Target branch: `v7-fast-track` (production).

**Non-negotiable invariants:**
1. `pytest tests/backend -q` must pass at every commit.
2. v6 branch is the locked demo — DO NOT merge any of these phases into v6.
3. v7 production DB (`ptsc_demo.db` on this branch) can be reseeded if needed, but reseed is a deliberate decision per phase, not casual.
4. No `--no-verify`, no amends to pushed commits, no force-push to shared branches.

---

## Phase overview

| Phase | Title | Risk | Days | Verify gate |
|---|---|---|---|---|
| **P-1** | **Schema reconciliation** (new) | Low | 1 | Template `schema.sql` matches prod for heavy_industry |
| P0 | Folder scaffolding + `_shared/` setup | Low | 0.5 | Existing tests pass |
| P1 | File split: starter / few-shot / eval / personas | Low | 1 | Starter UI still functional; new JSONL files load |
| P2 | VAS overlay (light) — orgs columns + dim_account + dim_date + views | Medium | 2 | View-balance invariant test passes |
| P3 | KPI catalog enrichment — Phase A only (61 KPIs) | Medium | 3 | Each new metric has ≥1 eval case + passes |
| P4 | Few-shot corpus authoring + load into existing `few_shot_examples` table | Low | 2 | Pass-rate lift ≥5pp on eval set |
| P5 | Personas runtime support | Low | 1 | UI dropdown live; persona switches narrative tone |
| P6 | Documentation refresh + CLAUDE.md update | Low | 0.5 | New docs cross-linked; CLAUDE.md current-state block updated |

**Total realistic timeline:** 11 working days (~2 calendar weeks single dev). Buffer 30% → plan 14 days.

---

## P-1 — Schema reconciliation (NEW — must run first)

### Why this phase exists

Audit on 2026-05-16 revealed that `templates/heavy_industry/schema.sql` is significantly out of date with production `ptsc_demo.db`. 6 tables exist in prod but not in template; many existing tables have additional columns in prod. See `schema-sync.md` for full diff.

Before any enrichment lands, the source-of-truth question must be answered: **is `mock_data.py` or `templates/heavy_industry/schema.sql` authoritative?**

### Tasks

1. **Decide source of truth.** Recommendation: `schema.sql` per template becomes authoritative, `mock_data.py` only seeds data.

2. **Rewrite `templates/heavy_industry/schema.sql`** to match what `mock_data.py` actually produces:
   - Add 6 missing tables (`dim_employee`, `dim_vendor`, `dim_service_type`, `dim_work_package`, `fact_manpower`, `fact_purchase_order`).
   - Add missing columns to existing tables (see `schema-sync.md` §3 column-level drift table).
   - Drop or seed `fact_ar_aging` — choose.

3. **Audit `commerce_logistics` and `real_estate_services` schemas.** Compare what `backend/tenant_provisioner.py` actually creates against the declared `schema.sql`. Document drift.

4. **Update `backend/semantic.py` `SCHEMA_DDL`** to reflect synced schemas. Run validator regex check.

### Verify

```bash
cd ptsc-chat-data
pytest tests/backend -q
python scripts/check_schema_sync.py        # NEW — diff template/*/schema.sql vs running DB
```

`check_schema_sync.py` walks every template, opens a fresh sqlite DB, runs `schema.sql`, then compares column lists to what `mock_data.py` (or `tenant_provisioner.py`) would produce. Reports drift.

### Commits

```
chore(schema): sync templates/heavy_industry/schema.sql with production DB
chore(schema): document commerce_logistics/real_estate_services template drift
feat(scripts): add check_schema_sync.py
```

---

## P0 — Folder scaffolding

### Tasks

1. Create `templates/_shared/` folder.
2. Add placeholder files:
   - `templates/_shared/README.md` (1-page explainer)
   - `templates/_shared/.gitkeep` if needed
3. Create `templates/_shared/seed/` subfolder.

### Verify

```bash
pytest tests/backend -q
```

### Commit

```
chore(templates): scaffold _shared folder for cross-template assets
```

---

## P1 — File split: starter / few-shot / eval / personas

### Tasks per template

For each `heavy_industry`, `commerce_logistics`, `real_estate_services`:

1. Read existing `starter_questions.json` (10 Qs).
2. Keep 6-8 polished Qs for UI showcase in `starter_questions.json`.
3. Copy all 10 → `eval_golden_set.jsonl`, converting JSON array → JSONL one-per-line, attaching expected_columns / expected_min_rows fields.
4. Create empty `few_shot_examples.jsonl` (filled in P4).
5. Create empty `personas.yml` (filled in P5).

### Backend changes

- `backend/template_catalog.py`: confirm UI loader reads `starter_questions.json` only.
- `tests/eval/heavy_industry_eval.py`: extend to also iterate `eval_golden_set.jsonl` if present.

### Verify

```bash
pytest tests/backend -q
pytest tests/eval -q
```

Manual: UI shows 6-8 starter questions only (not 10).

### Commits

```
refactor(heavy_industry): split starter/few-shot/eval into separate files
refactor(commerce_logistics): split starter/few-shot/eval into separate files
refactor(real_estate_services): split starter/few-shot/eval into separate files
```

---

## P2 — VAS overlay (light)

### Tasks per `vas-overlay-spec.md` rev 2

1. **Migration 005:** ALTER TABLE orgs — add `vsic_code`, `ke_toan_chuan`, `fiscal_year_start`, `base_currency`, `loai_hinh_dn`.
2. **Migration 006:** CREATE TABLE `dim_account`, `dim_date`.
3. **Seed:** load `templates/_shared/seed/tt200_accounts.csv` (54 rows) + generate + load `dim_date_2020_2030.csv` (4017 rows) via `scripts/generate_dim_date.py`.
4. **Migration 007:** CREATE VIEW `v_journal_entry_heavy`, `v_journal_entry_commerce`, `v_journal_entry_real_estate`.
5. **Backend:**
   - `backend/semantic.py` — add new tables/views to `ALLOWED_TABLES`, schema DDL.
   - `backend/metric_registry.py` — load `_shared/vas_metrics.yml` and append per active tenant.
   - `backend/cache.py` — bump `CACHE_KEY_VERSION`.
   - `backend/config/settings.py` — add `ENABLE_VAS_OVERLAY: bool = True`.

### Verify

```bash
pytest tests/backend/test_vas_overlay.py -q   # NEW
python scripts/verify_vas_view_balance.py     # NEW — per-batch debit=credit invariant
pytest tests/backend -q                        # existing tests still pass
```

`test_vas_overlay.py` covers:
- `dim_account` has ≥43 rows (TT200 base subset).
- `dim_date` covers 2020-2030 (4017 rows).
- `v_journal_entry_heavy` returns non-zero rows.
- View-balance invariant: per `je_batch_id`, debit total = credit total.
- Sample VAS query returns sensible value: revenue TK 511 per month should be within 10% of `revenue_billed` operational metric.

### Commit

```
feat(vas-overlay): orgs columns + dim_account + dim_date + per-template journal views
```

---

## P3 — KPI catalog enrichment (Phase A only)

Per `phase-a-kpi-lock.md` — 61 KPIs total across 3 templates + shared VAS.

### Tasks per template

For `heavy_industry`, `commerce_logistics`, `real_estate_services`:

1. Edit `templates/<slug>/metrics.yml`:
   - Add `category` + `standard_ref` fields to all existing metrics.
   - Append new Phase A metrics (heavy: +9, commerce: +5, real_estate: +3).
2. Add new tables if any (none for commerce/real_estate Phase A; heavy already covered by P-1).
3. Update `backend/semantic.py` `ALLOWED_TABLES` if new tables (P-1 should have already covered this).
4. Bump `CACHE_KEY_VERSION` from `sql-v8-demo9-locked` (V6 demo) → `sql-v9-enriched-phase-a` (v7 prod).
5. Write ≥1 eval case for each new metric in `templates/<slug>/eval_golden_set.jsonl`.
6. Fix the `real_estate_services.pipeline_coverage` NULLIF(0,0) bug.

### Verify

```bash
pytest tests/backend -q
pytest tests/eval -q
python tests/eval/hybrid_eval.py
```

### Commits

```
fix(real_estate_services): replace NULLIF(0,0) in pipeline_coverage formula
feat(heavy_industry): add 9 Phase A KPIs (EVM, procurement, manpower, risk)
feat(commerce_logistics): add 5 Phase A KPIs (revenue_net, gross_profit, basket, channel_shift, driver_otd)
feat(real_estate_services): add 3 Phase A KPIs (velocity, agent_productivity, recognized_revenue)
chore(cache): bump CACHE_KEY_VERSION to sql-v9-enriched-phase-a
```

---

## P4 — Few-shot corpus authoring + loading into existing infrastructure

### Discovery: existing infra already in place

`few_shot_examples` table already exists in production schema (`learning_store.py:99`), with embedding-based retrieval (`learning_store.py:232`) wired into `sql_engine.py:1389`. Currently sourced from positive user feedback (`source='feedback'`). The table is empty in current demo DB (0 rows).

We do **not** need to build BM25 / new retrieval. Reuse the existing infrastructure with a new `source='curated_template'` value.

### Tasks

1. **Author 75 examples** (25/template) in `templates/<slug>/few_shot_examples.jsonl`. Already have 15 drafted in `appendix-few-shot-*.jsonl`; need 60 more.
2. **Schema check:** verify SQL in each example runs against current schema (or template schema for commerce/real_estate). Fix syntax issues.
3. **Update `learning_store.py`** to add a `promote_curated_examples()` function that bulk-inserts from JSONL into `few_shot_examples` table with `source='curated_template'` and `user_id='system'`.
4. **Add seeder script** `scripts/seed_curated_few_shots.py`:
   ```python
   # Usage: python scripts/seed_curated_few_shots.py [--tenant TENANT_ID]
   #
   # Reads templates/<slug>/few_shot_examples.jsonl for the tenant's active industry,
   # inserts rows into few_shot_examples with source='curated_template'.
   ```
5. **Wire to provisioning:** `tenant_provisioner.py` calls seeder when an org's `industry` is set.
6. **Settings:** `FEWSHOT_TOP_K` already exists (`settings.py`). Verify default is sensible (4-6).

### Verify A/B

```bash
# Disable curated few-shots → baseline
FEWSHOT_TOP_K=0 python tests/eval/hybrid_eval.py > /tmp/baseline.txt

# Enable → measure
FEWSHOT_TOP_K=4 python tests/eval/hybrid_eval.py > /tmp/with_fewshot.txt

diff /tmp/baseline.txt /tmp/with_fewshot.txt
```

Accept if pass-rate lift ≥ 5pp on eval set. If <2pp lift, investigate (likely embedding quality issue — `local-hash-v1` may be too weak; consider switching to `text-embedding-3-small` even for SQLite path).

### Commits

```
feat(few-shot): add 25 curated examples per template (75 total)
feat(learning-store): add promote_curated_examples() function
feat(scripts): seed_curated_few_shots.py for tenant provisioning
chore(eval): measure A/B lift from curated few-shots
```

---

## P5 — Personas runtime support

### Tasks

1. Fill `templates/<slug>/personas.yml` per `few-shot-corpus.md` §3 (4 personas × 3 templates).
2. Add `backend/personas.py`: `load_persona(template_slug, persona_id) -> Persona`.
3. Inject persona's `narrative_style` into planner prompt as system instruction.
4. Frontend: add persona dropdown in chat input header. State in localStorage per tenant.
5. Default persona per template (`heavy_industry`→CFO, `commerce_logistics`→COO, `real_estate_services`→Sales Director).

### Verify

- Manual UI: switch persona, ask same question, narrative tone differs.
- `pytest tests/backend/test_personas.py -q`.

### Commit

```
feat(personas): add 4 personas per template with runtime switching dropdown
```

---

## P6 — Documentation refresh

### Tasks

1. Update `CLAUDE.md`:
   - Branch: `v7-fast-track` (was V4-demo).
   - Current cache version: `sql-v9-enriched-phase-a`.
   - Add VAS overlay to critical rules.
   - Note `_shared/` for cross-template assets.
2. Update `docs/INDEX.md` — link to all design docs under `docs/template-enrichment/`.
3. Update `docs/QUICK_REF.md` — add common VAS commands.
4. Update `docs/rollout-roadmap.md` — mark Phase 0.5 enrichment delivered, adjust Phase 1.
5. Archive `docs/template-enrichment/` as "v2 delivered" with date stamp.

### Commit

```
docs: refresh CLAUDE.md, INDEX, QUICK_REF, roadmap for v2 enrichment
```

---

## Rollback strategy per phase

| Phase | Rollback action |
|---|---|
| P-1 | Restore `templates/heavy_industry/schema.sql` from git history. |
| P0 | Delete `templates/_shared/`. |
| P1 | Restore `starter_questions.json` from git history; delete new JSONL/YAML files. |
| P2 | Drop new tables: `DROP TABLE dim_account; DROP TABLE dim_date; DROP VIEW v_journal_entry_*;`. Revert `orgs` ALTER (note: SQLite has no DROP COLUMN; this requires table rebuild — only do if disastrous). Set `ENABLE_VAS_OVERLAY=false`. |
| P3 | Revert specific metric additions; bump CACHE_KEY_VERSION back. |
| P4 | Set `FEWSHOT_TOP_K=0` in settings. `DELETE FROM few_shot_examples WHERE source='curated_template'`. |
| P5 | Frontend: hide persona dropdown. Backend ignores `persona_id` parameter. |
| P6 | Revert doc commits. |

---

## Deployment plan (production)

After all phases land on `v7-fast-track` and pass CI:

1. **Branch tag:** Tag `v2-enrichment-complete` on `v7-fast-track`.
2. **Staging:** Deploy with `ENABLE_VAS_OVERLAY=true`, `FEWSHOT_TOP_K=5`.
3. **Smoke test:** Run all 3 eval suites + manual UI walk-through.
4. **Customer preview:** Show 2-3 friendly customers; gather feedback.
5. **Merge to `main`:** Squash-merge PR. Reference all design docs in description.
6. **Production deploy:** Standard process; watch error rates 24h.
7. **Release notes:** Cite 61 Phase A KPIs, VAS reporting, persona switching.

---

## Risk register

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Schema reconciliation P-1 reveals more drift than expected | Medium | High | Add buffer day; treat P-1 as first decision point |
| VAS view definitions don't balance (debit ≠ credit) | Medium | High | Add CI invariant check; reject view changes if invariant violated |
| Few-shot retrieval picks wrong examples | High initially | Medium | Embedding quality audit; offline retrieval log analysis |
| New metric SQL has bugs | Medium | Medium | ≥2 eval cases per new metric (happy + edge) |
| Persona dropdown overwhelms casual user | Low | Low | Sensible default per template; tooltip-collapsed by default |
| 4017-row `dim_date` seed bloats prod DB | Low | Low | ~250KB; one-time seed |
| Marketing overpromises "MISA integration" | High | Medium | Marketing copy must use "VAS-aligned reporting", NOT "MISA integration" |
| `commerce_logistics` / `real_estate_services` template schemas have similar drift to heavy_industry | High | High | P-1 includes audit step for those two; correct before P3 |

---

## Approval gates — RESOLVED (2026-05-16)

All 5 prior open questions answered. No remaining blockers for Phase A.

- ~~Before P-1: Confirm schema.sql is authoritative.~~ → **`schema.sql` is authoritative.** `mock_data.py` becomes seed-only.
- ~~Before P2: Confirm vn_vat_rate format.~~ → **Fraction (0.10).** Migration in `vas-overlay-spec.md` §2.1.
- ~~Before P3: Confirm 61-KPI Phase A lock.~~ → **Locked.** See `phase-a-kpi-lock.md`.
- ~~Before P4: Confirm 75-example budget.~~ → **60 examples confirmed sufficient.** Remaining gap closed organically via existing feedback-promotion path.
- **Still open before P5:** UI design for persona dropdown. Non-blocking until P5.

---

## Final checklist before declaring "v2 enrichment shipped on v7"

- [ ] All 8 phases (P-1 through P6) committed.
- [ ] `pytest tests/backend -q` passes.
- [ ] `pytest tests/eval -q` passes ≥90% of new KPI cases.
- [ ] VAS view-balance invariant passes.
- [ ] Few-shot A/B lift ≥5pp documented.
- [ ] CLAUDE.md updated.
- [ ] 6 design docs archived as v2 delivered.
- [ ] Staging customer preview gathered.
- [ ] PR description references all 6 docs.
- [ ] User sign-off on PR.
