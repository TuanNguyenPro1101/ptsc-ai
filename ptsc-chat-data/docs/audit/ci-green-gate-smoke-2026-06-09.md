# CI Green Gate Smoke — 2026-06-09

Branch: `sprint/ci-green-gate`
Base: `origin/v7-fast-track` at `872e638`

## Repro Confirmed

- `ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402 --statistics` was red before fixes: 184 E/F/W findings, 148 auto-fixable.
- `ruff check backend/ tests/ scripts/ --select F821,F601` exposed 2 real latent bugs:
  - `backend/sql_engine.py`: `logger` used in decomposition fallback but not defined.
  - `backend/semantic.py`: duplicate `downtime_hours` key in `FIELD_LABEL_OVERRIDES`.

## Changes

- Cleared lint debt with Ruff auto-fixes plus manual residual cleanup.
- Preserved the Stripe/billing no-touch constraint by adding scoped Ruff ignores for `backend/billing.py`; no billing logic was changed.
- Fixed the decomposition fallback logger crash path and duplicate semantic key.
- Converted `test_api_query_returns_non_empty_rows_with_db_seed` to `monkeypatch` teardown; repeat verification passed 20/20.
- Added decomposition fallback regression: forced decomposition failure falls back to single-hop SQL generation.
- Added Postgres import safety coverage:
  - Missing template column in an old tenant schema is converged before import copy.
  - Unresolved schema drift still returns structured `409 tenant_schema_mismatch`.
- Fixed a latent Postgres provisioning order bug: tables are created first, missing template columns converge next, then indexes are created.
- Fixed DDL column parser so table constraints such as `UNIQUE(sku, component_sku)` are not treated as columns.
- Restored `routers.internal.HTTPException` module export that tests depend on after lint cleanup.

## Verification

- `ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402` -> passed.
- `pytest tests/backend/test_api_query_flow.py::test_api_query_returns_non_empty_rows_with_db_seed tests/backend/test_sql_engine_decomposition.py -q` -> 2 passed.
- Repeat flaky check: `test_api_query_returns_non_empty_rows_with_db_seed` -> 20/20 passed.
- `pytest tests/backend/test_email_briefing_scheduler.py -q` -> 7 passed.
- `DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai pytest tests/backend/test_postgres_import_safety.py -m postgres -q` -> 3 passed.
- `DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai pytest tests/backend -m postgres -q` -> 62 passed.
- `pytest tests/backend -q` -> 1455 passed, 33 skipped, 62 deselected (2 consecutive runs after fixes).

## Notes

- No `CACHE_KEY_VERSION` bump; Workstream A is behavior-preserving except for fixing latent crashes/import convergence.
- No Stripe source files or Stripe logic were edited.
- Existing untracked local fixture `scripts/test_data/ban_hang_t3_messy.xlsx` was left untouched.
