# Database Troubleshooting

Schema, seeding, and SQL-validation issues. See [../DATABASE.md](../DATABASE.md) for the canonical reference.

## Mock data changes don't show up

`mock_data.init_db` is a no-op when `ptsc_demo.db` already exists. To pick up changes:

```bash
rm ptsc-chat-data/ptsc_demo.db
cd ptsc-chat-data/backend && python -c "import asyncio; from mock_data import init_db; asyncio.run(init_db('../ptsc_demo.db'))"
```

Then restart the backend. Cache also keys on SQL — bump `CACHE_KEY_VERSION` in [backend/cache.py](../../backend/cache.py) (or delete `ptsc-chat-data/.cache/`) to avoid stale answers.

## `Disallowed table access: <name>`

Raised by `validate_sql_or_raise` in [backend/sql_engine.py](../../backend/sql_engine.py). Either:

- The table is genuinely not in `ALLOWED_TABLES` ([backend/semantic.py](../../backend/semantic.py)) — add it deliberately, or
- It's a CTE name. CTE names are auto-extracted from `WITH x AS (...)`. If the validator misses one, check the regex in `validate_sql_or_raise`.

## `Disallowed column access`

The validator checks every column against the schema introspected from `SCHEMA_DDL`. If you added a column to `mock_data.py` but not the DDL in `semantic.py`, fix the DDL first.

## Inflated SUMs after JOIN

Joining `dim_contract → fact_contract_billing` directly multiplies `SUM(contract_value)` by the number of billing installments. Pre-aggregate billing per contract/project in a subquery (or CTE) before joining. This pattern is documented in the planner handlers — see `_build_business_unit_comparison_sql` in [backend/planner.py](../../backend/planner.py) for the canonical fix.

## SQL timeout

Default is `SQL_TIMEOUT_SECONDS=30`. Long-running queries are killed. If the query is correct but slow, raise the timeout or add an index. For LLM-generated SQL that times out, check the correction-loop count in the response — repeated timeouts may indicate a malformed `LIMIT` or unbounded scan.

## Pipeline timeout

`SQL_PIPELINE_TIMEOUT_SECONDS=60` and `STREAM_POSTPROCESS_TIMEOUT_SECONDS=45` cap the whole pipeline (planner → SQL → insight). Tune these if a slow LLM call kills the request.

## Production DB requirements

`PRODUCTION_MODE=true` rejects in-memory SQLite (`:memory:`, `file::memory:`). See [../DEPLOYMENT.md](../DEPLOYMENT.md).

## Debug DBs

Files like `ptsc_demo_debug.db` / `ptsc_demo_debug2.db` in `ptsc-chat-data/` are left over from past debugging sessions. They are not loaded automatically — only `DB_PATH` is. Safe to delete if you don't need them.
