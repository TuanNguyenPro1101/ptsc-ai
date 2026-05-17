# ADR-005: Single-tenant-per-database SQLite model

- **Status:** Accepted
- **Date:** 2026-05-17 (codified retroactively; in force since multi-tenant feature shipped)
- **Deciders:** Brian Nguyen

## Context

When ORCA pivoted from single-customer demo to multi-tenant SaaS, we had to decide the data isolation model:

**Option A — Shared schema with `tenant_id` column on every row.** One database, one set of tables, every query rewritten to add `WHERE tenant_id = ?`. Standard SaaS pattern.

**Option B — Database-per-tenant.** Each tenant gets their own SQLite file (`./tenants/<org_id>.db`) or Postgres database/schema. Physical isolation.

**Option C — Hybrid (shared meta, dedicated data).** Org metadata in shared DB; tenant data in per-tenant DB.

Constraints in play:
- Customers in regulated industries (finance, oil & gas) explicitly asked for physical isolation
- Each industry template has a different domain schema (`heavy_industry` has `fact_project_finance`, `commerce_logistics` has `fact_inventory`, etc.) — sharing a table named `fact_*` across templates makes no sense
- Single-developer team; ORM-managed `tenant_id` injection on every query (Option A) is a perpetual leak vector
- The default deployment is a small VM; SQLite is the right operational point until production scale forces Postgres

## Decision

Adopt **Option C, with SQLite per-tenant as the default**:

1. **Shared application DB** (`ptsc_demo.db` in dev, the configured `DB_PATH` in prod) holds *application-tier* tables: `orgs`, `org_members`, `audit_log`, `feedback`, `chat_sessions`, `documents`, `document_chunks`, `few_shot_examples`, `semantic_sql_cache`, `tenant_semantic_overrides`. These tables have a `tenant_id` column for filter-on-read.
2. **Per-tenant data DB** holds the industry-specific domain tables (`fact_project_finance`, `dim_contract`, etc.). Path is stored on the org: `orgs.active_sqlite_db_path`.
3. **`orgs.industry`** determines which template's `schema.sql` is applied when provisioning a new tenant DB.
4. **One tenant = one company = one DB.** No multi-company per DB. This is the load-bearing assumption that lets ADR-004's per-tenant VAS view work.

The `data_connector` abstraction (`backend/data_connector.py`) hides whether the per-tenant DB is SQLite or Postgres. Migration to Postgres-per-tenant is a deploy-config change, not a code refactor.

## Consequences

**Positive:**
- Physical isolation is provable to compliance reviewers ("here's the .db file, only this tenant's data is in it")
- Drop-a-customer is `rm <tenant>.db` — clean and complete
- Per-tenant view layer (ADR-004 migration 011) only needs to look at the tenant's own tables — no UNION ALL gymnastics
- Industry templates can have radically different schemas without polluting each other
- Backup / restore per-tenant is trivial
- Local development with one demo DB stays simple

**Negative / cost:**
- Cross-tenant analytics (admin reporting, billing aggregates) require iterating over tenant DBs. Mitigated by keeping audit/usage in the shared app DB.
- Connection pool per-tenant scales by tenant count; at 1000+ active tenants on one VM we'd need pooled connections or a Postgres switch. Acceptable for current scale.
- Migrations must run per-tenant (not once globally). `sqlite_migrations.run_migrations(db_path)` handles this; called on app startup and on tenant provisioning.
- Schema versioning across tenants can skew if a tenant DB doesn't get reopened during a deploy. Mitigation: `_schema_migrations` table tracks applied set per-DB.

**Neutral / future work:**
- Postgres-per-schema (instead of -per-database) when tenant count justifies it — `data_connector` already abstracts this.
- Per-tenant encryption at rest using OS-level filesystem encryption + per-DB keys. Defer until a customer requires it.
- Shared "warehouse" DB that ETLs from all tenant DBs for cross-tenant insight. Out of scope until product-led decision.

## Alternatives considered

1. **Option A (shared schema + tenant_id column)** — rejected. Per-row tenant_id leak is the single most common SaaS data breach pattern; we don't want to play that game with a 1-person team. Also blocks ADR-004 per-tenant VAS view.
2. **Option B (no shared app DB, everything per-tenant)** — rejected. Cross-tenant admin reporting (revenue, usage, billing) becomes a fan-out query; auth / billing tables get duplicated.
3. **PostgreSQL with row-level security policies** — viable, but adds infra dependency on day one. Defer to when Postgres becomes mandatory.
4. **DuckDB per-tenant** — considered for analytics performance; rejected for ecosystem maturity at the time. Revisitable.

## References

- `backend/data_connector.py` — SQLite/Postgres abstraction
- `backend/tenant_provisioner.py` — per-tenant DB creation
- `backend/org_store.py` — `orgs.active_sqlite_db_path` accessor
- `backend/sqlite_migrations.py` — per-DB migration runner
- `templates/<industry>/schema.sql` — per-tenant data schema
- Related: ADR-003 (templates as source of truth), ADR-004 (VAS overlay depends on this isolation)
