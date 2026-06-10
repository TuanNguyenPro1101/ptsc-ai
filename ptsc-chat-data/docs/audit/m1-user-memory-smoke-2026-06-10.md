# M1 Smoke — 2026-06-10

Branch: `sprint/p1-user-memory` (base `c8d19cd`). Target ≠ v7; CTO re-runs gates before any merge.

## Scope
User-memory store + capture + Memory panel (Phase 1 M1, **capture-only** — no answer injection).
4th memory layer: per-user, private, fail-open capture after each successful query.

## Backend tests
- `test_user_memory_store.py`: **12 passed** (upsert increment, user/org scoping, scoped delete, delete_all count, USER_MEMORY_ENABLED=false no-op, unknown-kind/blank-id no-ops, capture-helper recording, anonymous skip, fail-open wrapper, call-site wrap guard).
- `test_org_memory_store.py`: 10 passed (no regression).
- `test_sqlite_migrations.py`: 5 passed (033_user_memory registered in idempotency list).
- Full backend suite: **1471 passed, 33 skipped, 62 deselected** (Postgres lane), 1 known flake (`test_api_query_flow.py::test_api_query_returns_non_empty_rows_with_db_seed` — pre-existing order-dependent flake per CLAUDE.md; **passes in isolation and as a standalone file (20 passed)**; unrelated to M1 — the test has no reference to user_memory).

## Isolation checks
- User A cannot read User B (same org): PASS (`test_list_scoping_by_user`)
- Cross-tenant isolation (org A vs org B, same user_id): PASS (`test_list_scoping_by_org`)
- Wrong-user delete returns False, owner delete succeeds: PASS (`test_delete_entry_scoping`)

## Fail-open
- Store raise inside capture does not crash the query path: PASS — every call site (hybrid in `_query_pipeline.py`, non-stream + stream-done in `query.py`) wraps `_capture_user_memory_signal` in `try/except Exception: logger.debug(...)`. Guard test `test_pipeline_call_sites_wrap_capture_fail_open` asserts all 3 call sites are wrapped.

## Answer invariance
- **No cache bump** (`CACHE_KEY_VERSION` unchanged). Capture is a pure side effect emitted after the `QueryResponse` is built — answers are byte-identical.

## Migrations
- SQLite: `033_user_memory` added to `sqlite_migrations.py`; applies cleanly to a temp DB (table + unique index `idx_user_memory_uq` + `idx_user_memory_user`).
- Postgres: `infra/postgres/init/022_user_memory.sql` (JSONB payload, TIMESTAMPTZ); runtime `_ensure_pg_tables` mirrors org_memory so existing prod tenants get the table without a manual migration.

## Frontend build
- `npm run build`: **exit 0** (built in ~2.7s; new `MemoryPanel.tsx` + "Bộ nhớ của tôi" tab compile clean under tsc).
- Tab visible to both admin and member (`ADMIN_TABS` + `MEMBER_TABS`); icon `Brain` (lucide-react).

## Lint
- `ruff check ... --select E,F,W --ignore E501,E402` (CI-exact): clean on all touched backend files.

## Notes / not-ready flags
- Capture is intentionally capture-only this phase. No planner/insight injection — that is Phase 2.
- `USER_MEMORY_ENABLED` defaults `True`; flip to `false` to disable capture (list/delete still work).
- Postgres lane for the new store not exercised here (SQLite-only default suite). The DDL mirrors the proven org_memory dual-path; CTO Postgres lane recommended before merge since the store touches the PG path.
