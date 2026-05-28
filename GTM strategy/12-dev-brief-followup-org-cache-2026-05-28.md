# Dev Brief (follow-up) — Redo the get_org() cache correctly

**Date:** 2026-05-28 · **Target branch:** NEW `sprint/org-cache-2026-05-28` off `v7-fast-track` HEAD (`02e0217`). **Do NOT push to v7.**

## What happened
Your `fix/prod-issues-2026-05-28` had 2 commits. CTO review on real Postgres + full suite found:
- `5986025` (4 prod bug fixes) — **good, already merged to v7** (cherry-picked as `bff8e1b`), with two CTO follow-ups: dropped the `customer_name` label override (it contradicted `FIELD_METADATA` → broke `test_insight_labels`), and trimmed the over-broad `sales_revenue` validator alias. Nothing to redo here.
- `e4598d4` (get_org 30s cache) — **bounced.** It caused **8 test failures** and a real prod correctness bug. This brief is to redo it.

> Process reminder: the full SQLite suite is the gate. This branch shipped with 9 failing tests because the suite wasn't run. Run `pytest tests/backend -q` and report the real count.

## Why the cache was rejected (two defects)

1. **Caches a dynamic field → stale trial gating (prod bug).** `get_org()` appends `result["trial_query_count"] = get_trial_query_count(...)`, which changes on every query. Caching the whole record for 30s means trial limits are enforced against a stale count — a trial user can exceed the cap for up to 30s. This is an accuracy bug, not just a test failure.
2. **Incomplete invalidation.** Invalidation was added to `update_org_profile/billing_state/dataset_state/vn_tax` + `reset_org_dataset_state`, but NOT to every path that mutates org-visible state. 8 tests that mutate then re-read failed: `test_readiness_without_template…`, `test_trial_day_11…`, `test_pilot_discount…`, `test_paid_usage_resets_at_activation_time`, `test_current_org_setup_state_can_be_saved_and_read_back`, `test_workspace_import_commit…`, `test_invite_blocked_when_seat_limit_reached`, `test_org_export_and_delete_flow_in_sqlite`. (Confirmed: disabling the cache → all 12 pass.)

## How to do it right

1. **Never cache dynamic fields.** Cache the org row WITHOUT `trial_query_count`; always append a fresh `get_trial_query_count()` on every `get_org()` call (cache hit or miss). It's a cheap count.
2. **Audit ALL mutation paths.** Anything that changes a column on `public.orgs` (or the sqlite mirror) — activation, trial-state updates, dataset/import commit, seat/member changes that affect org-visible state, setup-state writes, export/delete — must call `org_cache_invalidate(org_id)`. Grep for every `UPDATE … orgs` / org-state writer and cover it. A missed path = silent stale data in prod (worst case: a template switch not invalidated → `get_current_org_template()` returns the old template for 30s → queries hit the wrong schema → wrong answers).
3. **Test-safety.** The cache is a module-global dict; tests in one process share it. Add an autouse fixture in `tests/backend/conftest.py` that clears `_ORG_CACHE` before each test, so the cache can't pollute across tests (mirror how it's a real risk — see the 108-failure incident from the AST test).
4. **Multi-instance note.** It's an in-process cache; on a multi-instance deploy each instance is independent (30s staleness per instance). Fine for the single-instance pilot — document the assumption.

## Acceptance (all must be green WITH the cache enabled)
- `pytest tests/backend -q` → full baseline (~1286 pass / 0 fail). Run it; paste the real number.
- `docker compose up -d postgres && DATABASE_URL=…:5432/ptsc_ai pytest tests/backend -m postgres -q` → 42 pass.
- A new test proving: (a) trial_query_count is fresh on a cached get_org; (b) after each mutation path, the next get_org returns the new value (no staleness).
- Bump `CACHE_KEY_VERSION` only if you change query/answer semantics (this cache doesn't, so likely no bump).
- Push to `sprint/org-cache-2026-05-28`; report branch SHA + gate output. CTO reviews + merges.
