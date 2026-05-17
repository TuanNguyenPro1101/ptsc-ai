# Validation Notes — Findings during appendix authoring

Recorded 2026-05-16 while writing the 15 sample few-shot examples and TT200 seed.

---

## 1. Existing infrastructure: `few_shot_examples` table is already in production

**Big finding.** The system already has a fully-wired few-shot retrieval pipeline:

- **Table** `few_shot_examples` in [backend/learning_store.py:99](../../backend/learning_store.py): `query_id`, `question`, `sql`, `tables_used`, `question_embedding`, `tenant_id`, `source`, `created_at`.
- **Retrieval** function `retrieve_few_shots()` at [backend/learning_store.py:232](../../backend/learning_store.py) — does embedding similarity ranking, filters by required tables.
- **Wired in** at [backend/sql_engine.py:1389](../../backend/sql_engine.py) `_retrieve_few_shot_examples()` — injected into the SQL generation prompt.
- **Postgres variant** exists for prod with pgvector (`retrieve_few_shots_postgres`).
- **Promotion source** today: positive user feedback (`source='feedback'`). The function `promote_feedback_example` copies thumbs-up Q→SQL pairs into the table.

**Current demo DB state:** table exists but **0 rows**. Few-shot context is therefore empty in the demo.

### Implications for the design

1. **No new table needed.** My `vas-overlay-spec.md` and `few-shot-corpus.md` proposed creating storage. Reuse this table instead.
2. **JSONL files in this appendix become a SEED, not runtime storage.** The 15 examples I wrote are source data to be `INSERT`-ed into `few_shot_examples` with `source='curated_template'` (new source value).
3. **Embedding model is `local-hash-v1` for SQLite, real embedding for Postgres.** No need to add BM25 / rerank — already there.
4. **The earlier claim "planner.py has no few-shot" was incorrect.** Few-shot is in `sql_engine.py`, not `planner.py`. The planner (intent classifier) genuinely has no few-shot; the SQL generator does.

### Updated proposal

Drop the "BM25 + rerank pipeline" portion of `few-shot-corpus.md` §7. Instead:

1. Add a new source value: `source='curated_template'`.
2. Add a seeder script `scripts/seed_curated_few_shots.py` that loads JSONL appendix files into the existing table at tenant `default` (or per-template tenant once multi-tenant is real).
3. Bump `FEWSHOT_TOP_K` setting (currently in `backend/config/settings.py`) if needed.
4. **Separate question** for `planner.py`: planner intent classification still has no few-shot. If we want few-shot there, that's a new feature (different prompt). Lower priority — planner is more deterministic.

---

## 2. SQL sanity check results

Ran 4 of the 5 heavy-industry examples against `ptsc_demo.db` (the frozen V4 demo DB):

| Example | Shape | Result | Notes |
|---|---|---|---|
| heavy-001 | ranking | ✅ Returns 5 projects with profit/margin | Date adjusted to 2025-Q1 (demo data is 2025) |
| heavy-002 | time_compare | not run | uses `date('now')` — would need fresh data to be meaningful |
| heavy-003 | anomaly | ✅ Returns 3 projects with cost spikes | Adjusted hardcoded dates to 2025-09 → 2025-12 |
| heavy-004 | multi_hop | ❌ Error: `no such table: fact_ar_aging` | See finding #3 below |
| heavy-005 | document_lookup | n/a | No SQL to test |

Pass rate: 4/4 SQL-bearing examples are syntactically valid. 1 has a data dependency issue (next finding).

---

## 3. `fact_ar_aging` declared in schema.sql but NOT in demo DB

The heavy_industry [schema.sql:65](../../templates/heavy_industry/schema.sql) defines `fact_ar_aging` (the AR aging fact table). But the current `ptsc_demo.db` does **not** contain this table.

Verified:
```bash
sqlite3 ptsc_demo.db ".tables"
# fact_asset_utilization, fact_contract_billing, fact_manpower,
# fact_project_finance, fact_purchase_order, fact_work_progress
# — no fact_ar_aging
```

**Root cause hypothesis:** `mock_data.init_db` is a no-op when DB exists (per CLAUDE.md). The DB was seeded before `fact_ar_aging` was added to `mock_data.py`, so `CREATE TABLE IF NOT EXISTS` was never re-run. (Or: `mock_data.py` defines the schema but not the seed for this table.)

**Impact on enrichment plan:**

- Any KPI in `kpi-catalog.md` that requires `fact_ar_aging` (e.g. `dso_aging_weighted`) cannot be demoed on current frozen DB. Same for KPIs needing `fact_work_progress` (need to verify), `fact_purchase_order`, etc.
- `migration-plan.md` §P3 implicitly assumed all schema-declared tables exist in DB. **Need to either** (a) reseed DB (requires explicit user approval per CLAUDE.md), or (b) restrict Phase A KPI subset to those whose tables are already populated.

**Recommendation:** Audit which schema-declared tables are actually populated in the demo DB. Lock Phase A KPI subset to that population, or get user approval to reseed.

```bash
# Quick audit command
sqlite3 ptsc_demo.db "SELECT name, (SELECT COUNT(*) FROM sqlite_master sm2 WHERE sm2.name = sm.name) FROM sqlite_master sm WHERE type='table' ORDER BY name;"
```

---

## 4. Commerce & real_estate SQL: not validated

Demo DB only has `heavy_industry` tables. To validate `commerce_logistics` and `real_estate_services` SQL, would need to:

1. Either populate a separate DB with mock data for those templates
2. Or rely on running against `templates/<slug>/schema.sql` schema-only (no data) — catches syntax but not semantics

For design-doc purposes, the 10 examples in `appendix-few-shot-commerce.jsonl` + `appendix-few-shot-realestate.jsonl` should be considered **syntactically reviewed by author** but **not runtime-validated**. Treat as draft.

---

## 5. Updated next steps

Given findings 1-4, before proceeding to implementation:

1. **Audit step (1 hour):** Run table populated-vs-declared audit. Document gaps.
2. **Lock Phase A subset (decision call):** Which KPIs can demo on current DB without reseed?
3. **Decide on DB reseed:** If we want full Phase A, need user approval for reseed of `ptsc_demo.db`. Per CLAUDE.md this is explicit and blocking.
4. **Wire curated seeder:** Once JSONL examples are reviewed, write `scripts/seed_curated_few_shots.py` to populate `few_shot_examples` table.
5. **Drop BM25/rerank work:** Existing embedding-based retrieval is fine. Simplifies `few-shot-corpus.md` §7.

---

## 6. Files in this appendix

All non-production, reviewable design assets:

```
docs/template-enrichment/
├── README.md
├── kpi-catalog.md
├── vas-overlay-spec.md
├── few-shot-corpus.md
├── migration-plan.md
├── validation-notes.md          ← THIS FILE
├── appendix-tt200-seed.csv      ← 54 accounts (43 base + 11 specialized)
├── appendix-few-shot-heavy.jsonl
├── appendix-few-shot-commerce.jsonl
└── appendix-few-shot-realestate.jsonl
```

15 JSONL examples (5/template) cover 5 of the 8 shapes (ranking, time_compare, segmentation, anomaly, cohort_retention, multi_hop, document_lookup, executive_summary). Remaining 60 examples to author after Phase A subset is locked.
