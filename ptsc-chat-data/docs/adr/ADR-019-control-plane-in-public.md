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
3. **Static CI guard (L1)** — `test_no_unqualified_control_plane_reads.py`: scans
   **all** `backend/**/*.py` (not a curated store list) for unqualified
   control-plane Postgres SQL. A file is exempt from the qualification rule only if
   it *earns* it — declares the pin AND has **zero functions opening an unpinned
   bare `acquire()`** (per-function, not a per-file substring match). This admits
   the legitimate dual-dialect pattern (a `_connect`-style helper that pins
   `public` on Postgres / no-ops on SQLite) yet still catches a file that pins in
   one helper but leaks in another.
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

## Update — 2026-06-25 (PR #20): learning-plane closed, last branch locked

The **learning store** (`few_shot_examples`, `semantic_sql_cache`, Postgres path in
`learning_store.py`) was the last branch of this class still uncovered — outside
`CONTROL_PLANE_TABLES`, so the L1 guard / L3 detector / L4 trigger / L5 sweep never
saw it — while **`LEARNING_STORE=postgres` is already set on prod** (held dormant
only by `ENABLE_FEWSHOT_RETRIEVAL=false` + `ENABLE_SEMANTIC_SQL_CACHE=false`): one
flag flip from live, in a spot no guard watched.

- **Fix:** `_pg_connect`→`acquire_public`; `public.`-qualify all 5 Postgres
  functions; `few_shot_examples` + `semantic_sql_cache` added to the registry
  (auto-propagates to detector/trigger/sweep).
- **L3/L4 now iterate the deduped `{DATABASE_URL, LEARNING_DATABASE_URL}`** so the
  detector and event trigger cover the learning DB too. **Prod-confirmed
  `LEARNING_DATABASE_URL == DATABASE_URL`** (same Supabase instance → one trigger
  covers both).
- **L1 hardened (`5a669d6`):** the qualification exemption is now *earned
  per-function* (see item 3), replacing the per-file `"SET search_path TO public"`
  substring match that would have exempted a mixed file.
- **Dual-dialect caveat (new):** a store whose SQL string runs on **both** SQLite
  and Postgres (e.g. `document_store`) CANNOT be `public.`-qualified — `public.`
  breaks SQLite. Such a store routes every connection through a pin-on-every-
  connection helper (`document_store._connect`: `SET search_path TO public` on
  Postgres, no-op on SQLite); only single-dialect `*_postgres` functions get
  qualified.
- **Prod cleanup:** found + swept **2 empty learning shadows** in tenant The GenG
  (created when `ensure_postgres_learning_tables` ran under a tenant `search_path`
  at startup) → 0 remaining; trigger verified covering both learning tables.
