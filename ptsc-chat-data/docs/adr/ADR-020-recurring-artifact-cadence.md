# ADR-020 — Recurring artifact cadence is a sibling of `briefing_*`, not an extension of it

**Status:** Accepted  
**Date:** 2026-07-01  
**Deciders:** Engineering (CTO), Owner  
**Sprint:** `feature/moat-stack-2026-06`

---

## Context

ORCA already had two adjacent substrates:

- `artifact_store` for one-shot, durable, evidenced outputs such as investigations
  and data-health artifacts.
- `briefing_*` (`briefing_schedule`, `briefing_run`, `briefing_delivery`) for
  daily/weekly email digests keyed by a wall-clock `scheduled_at` slot and delivery
  metadata such as `provider_message_id`.

Moat #3 adds recurring board packs / monthly closes. They look similar to briefings
on the surface, but the operational contract is different in three ways:

1. **Output**: the unit is a durable artifact with evidence and lineage, not an
   email send.
2. **Idempotency**: the stable key is a business `period_key` (`2026-07`,
   `2026-Q3`), not a timestamp slot.
3. **Trust gate**: a run that is stale / missing rows / missing `data_as_of` must
   finalize as a held `degraded` artifact, never as a successful send.

Trying to graft period semantics onto `briefing_*` would entangle a working email
delivery system with artifact governance for little real reuse.

## Decision

Recurring cadence is implemented as a **sibling control-plane spine** next to
`artifacts`, not as an extension of `briefing_*`.

1. `artifact_series` defines the durable cadence object (`kind`, `frequency`,
   owner, config, enabled flag).
2. `artifact_series_run` is the per-period idempotency ledger with
   `UNIQUE(series_id, period_key)`.
3. Execution goes through a dedicated deterministic engine
   (`briefing_artifact_engine.py`) that reuses the approved KPI snapshot helpers
   from the briefing stack, but owns persistence / finalize semantics.
4. Preview and live run share the **same** assembly path; preview stops before
   `create_series_run` / `create_artifact` / `finalize_series_run`.
5. Scheduler remains flag-off (`ARTIFACT_SERIES_ENABLED=false`) until post-pilot.

## Consequences

- We keep the live email briefing subsystem stable; cadence work does not mutate its
  idempotency or delivery model.
- Preview is trustworthy because it exercises the same deterministic SQL and
  fail-loud gate as the live run, only without persistence.
- The ledger is business-period aware by construction, so re-running the same
  month/quarter reuses the existing run instead of duplicating artifacts.
- A future auto-send layer can consume `saved` runs later, but the storage and trust
  contract is already separated.

## Notes

- Control-plane rules from ADR-019 still apply: `artifact_series` and
  `artifact_series_run` live in `public`, tenant-scoped by `tenant_id`, accessed
  via `acquire_public` + `public.`-qualified SQL.
- This ADR covers cadence only. Email delivery remains in `briefing_*`.
