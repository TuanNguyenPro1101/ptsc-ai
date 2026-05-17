# ADR-003: Template `schema.sql` is the source of truth, runtime mirrors via drift guard

- **Status:** Accepted
- **Date:** 2026-05-17 (established during Phase -1 of template enrichment v2)
- **Deciders:** Brian Nguyen

## Context

ORCA's SQL validator (`backend/sql_engine.py`, `validate_sql_or_raise`) enforces an allowlist of table and column names defined in `backend/semantic.py`:

- `ALLOWED_TABLES` — the set of queryable tables
- `SCHEMA_DDL` — a DDL string used to seed in-memory schema parsers and to feed planner / LLM prompts

Separately, three template directories each have a `schema.sql` that defines the actual on-disk DDL for that industry's tables. And `backend/mock_data.py` plus `backend/fna_excel_importer.py` historically held *yet another* copy of column lists to seed and import data.

Drift between these three places caused the most painful class of bug we've shipped:

- "Disallowed column access" errors when a column was added to mock_data but not `SCHEMA_DDL`
- LLM SQL hallucinated columns that didn't exist because the prompt context lagged the actual DB
- Importers wrote rows that the validator then rejected on read

We needed **one source of truth** and a mechanical way to detect drift.

## Decision

`templates/<industry>/schema.sql` is the **authoritative** definition for that template's tables. Specifically:

1. `templates/heavy_industry/schema.sql` is the canonical heavy_industry schema. New tables / columns land there first.
2. `backend/semantic.py` (`SCHEMA_DDL`, `APP_SCHEMA_DDL`, `ALLOWED_TABLES`) **mirrors** the template — it is not a parallel definition. Updates here follow updates to `schema.sql`.
3. `backend/mock_data.py` and `backend/fna_excel_importer.py` **seed data into** the tables defined by `SCHEMA_DDL` + `APP_SCHEMA_DDL`. They no longer declare their own `CREATE TABLE` statements for domain tables.

The drift guard is `scripts/check_schema_sync.py`. It parses `templates/heavy_industry/schema.sql` and compares table/column sets to those declared in `semantic.SCHEMA_DDL`. CI runs it; a divergence fails the build.

Migrations against existing tenant DBs (adding columns, view-based overlays, etc.) live in `backend/sqlite_migrations.py` and use idempotent `CREATE TABLE IF NOT EXISTS` / `ALTER TABLE ADD COLUMN` patterns. They reference the template files (e.g., migration 010 reads `templates/_shared/vas_overlay.sql`).

## Consequences

**Positive:**
- Adding a column is a single edit (in `schema.sql`) plus a mechanical mirror to `SCHEMA_DDL`, caught by the drift check
- No more "I updated `mock_data.py` but forgot `SCHEMA_DDL`" regressions
- LLM SQL prompts (which embed `SCHEMA_DDL`) stay in sync with the actual queryable surface
- New tenants get the latest schema via the template file, not via importer side-effects

**Negative / cost:**
- Two places to update on a schema change (`schema.sql` + `semantic.py`). The drift guard catches the omission but doesn't auto-fix.
- The legacy `mock_data.py` retained a few historical seed paths during the transition; over time these should be unified.
- Excel importers must declare which schema version they assume; importing a workbook generated against an older schema can fail late.

**Neutral / future work:**
- Auto-generate `SCHEMA_DDL` from `schema.sql` at import time so the mirror is impossible to skew. Deferred — current overhead is acceptable.
- Versioned schemas per template (`schema.v1.sql`, `schema.v2.sql`) with a migration registry. Premature; we have one shipping schema per template.

## Alternatives considered

1. **`semantic.py` as source of truth, templates derive** — rejected: templates need to be self-contained units (you can ship a template to a partner without bundling backend code).
2. **`mock_data.py` as source of truth (status quo before this ADR)** — rejected: mock data is for the demo; production tenants don't use it.
3. **Declare schema in YAML + generate SQL** — too much abstraction; SQL DDL is already the natural lingua franca.
4. **No drift guard, rely on tests** — tests are slow to surface schema drift; CI gate is faster + more explicit.

## References

- `templates/heavy_industry/schema.sql` — authoritative DDL
- `backend/semantic.py` — `SCHEMA_DDL`, `APP_SCHEMA_DDL`, `ALLOWED_TABLES`
- `backend/sqlite_migrations.py` — incremental schema changes for existing tenants
- `scripts/check_schema_sync.py` — drift guard
- CLAUDE.md "Critical Rules"
- docs/template-enrichment/schema-sync.md — original audit that motivated this ADR
- Related: ADR-004 (VAS overlay uses a per-tenant view layered on top of these tables)
