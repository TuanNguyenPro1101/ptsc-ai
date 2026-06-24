# ADR-019 — Control-plane tables live ONLY in `public` (no tenant-schema shadows)

**Status:** Accepted
**Date:** 2026-06-24
**Deciders:** Engineering (CTO), Owner
**Sprint:** v7-fast-track

---

## Context

ORCA runs multi-tenant on a single Postgres. Tenant **business** data (`dim_*`,
`fact_*`, …) lives in a per-tenant `org_<tenant>` schema; the runtime sets
`search_path = org_<tenant>, public` per request for tenant isolation.

**Control-plane** data — RAG documents, artifacts, organization/user memory,
audit log, feedback, briefings, import-mapping plans, feature settings, chat
sessions, the dashboard AI summary — is cross-cutting and tenant-scoped by a
`tenant_id`/`org_id` **column**, stored in `public`.

A bug class (the #5 / PR #11–16 incidents) came from control-plane stores running
**unqualified** `CREATE TABLE` / reads on a pooled connection that carried the
tenant `search_path`. The unqualified DDL created a same-named **shadow** table
inside the tenant schema; subsequent unqualified reads hit the shadow under a
tenant request but `public` otherwise — silently **splitting** control-plane data
between `public` and `org_<tenant>` (e.g. the doc count read 2 from a tenant
shadow while `public.documents` held 7). 14 such shadows existed on the pilot DB.

## Decision

**Control-plane tables exist ONLY in `public`, tenant-scoped by `tenant_id`/`org_id`.
They must never be created or read inside an `org_<tenant>` schema.** Enforced in
depth, all driven by one registry:

1. **Single source of truth** — `backend/control_plane_tables.py`
   (`CONTROL_PLANE_TABLES`). Every layer below reads from it; adding a
   control-plane table is a one-line edit here.
2. **Code (L2)** — control-plane stores acquire connections via
   `postgres_pool.acquire_public` (pins `search_path = public`) and qualify
   `public.<table>` in all Postgres SQL.
3. **Static CI guard (L1)** — `test_no_unqualified_control_plane_reads.py`: each
   store uses `acquire_public` (no bare `acquire(`) and has no unqualified
   Postgres SQL for a control-plane table; the per-store table map is a subset of
   the registry.
4. **Runtime fail-loud detector (L3)** — `control_plane_guard.warn_control_plane_shadows`
   runs at startup: logs + Sentry (`alert_class=control_plane_shadow`) if any
   control-plane table is found in a tenant schema. Never silent, never blocks.
5. **Structural lock (L4)** — `control_plane_guard.install_control_plane_shadow_guard`
   installs a Postgres **DDL event trigger** that raises on
   `CREATE TABLE <control-plane name>` inside an `org_*` schema. Makes a shadow
   *structurally impossible* for any code path. `public.*` and tenant business
   tables (`dim_*`/`fact_*`) are unaffected. Kill-switch:
   `ENABLE_CONTROL_PLANE_SHADOW_GUARD` (default on). Idempotent, fail-open.
6. **Cleanup (L5)** — `scripts/sweep_control_plane_shadows.py [--drop]`. Pilot/QA
   tenant data is disposable, so existing shadows are **dropped** (not migrated);
   `public` is canonical and the trigger prevents new ones.

## Consequences

- A new control-plane store MUST: use `acquire_public` + `public.`-qualified SQL,
  and add its table(s) to `CONTROL_PLANE_TABLES`. The CI guard fails otherwise.
- Tenant business tables are unaffected (only the registered names in `org_*` are
  blocked).
- The event trigger fires on every `CREATE TABLE`; the check is a cheap
  name+schema match. Disable via `ENABLE_CONTROL_PLANE_SHADOW_GUARD=false` if ever
  needed.
- **Process rules added** (AGENTS.md): (a) any change touching a multi-tenant
  Postgres read/schema path runs the shadow detector/sweep dry-run on prod-like
  data **before merge**; (b) a fix that changes *where* data is read must handle
  *where the data currently lives* in the same change (don't strand it).

## Notes

This ADR is the structural follow-up to the store-level fix in PR #18 and the
audit `docs/audit/bug-class-sweep-pr11-16-2026-06-24.md` (CLASS 1).
