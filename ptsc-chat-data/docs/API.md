# API Reference

FastAPI backend mounted at `/api`. All request/response shapes are defined in [backend/schemas.py](../backend/schemas.py); endpoint handlers live in [backend/main.py](../backend/main.py).

Base URL (local dev): `http://127.0.0.1:8010`

## Endpoints

| Method | Path | Request body | Response model |
|---|---|---|---|
| GET | `/api/health` | — | Health summary + cache/schema checks |
| GET | `/api/health/schema-check` | — | Cache/schema validation snapshot (`503` on hard schema mismatch) |
| GET | `/api/suggestions` | — | List of suggested follow-up questions |
| GET | `/api/logs` | query params: `limit`, `since` | `LogsResponse` (items + summary + latest_eval) |
| POST | `/api/query` | `QueryRequest` | `QueryResponse` |
| POST | `/api/query/stream` | `QueryRequest` | `text/event-stream` of `StreamEnvelope` events |
| POST | `/api/evals/run` | — | `EvalRunResult` |
| POST | `/api/tasks` | `TaskRequest` | Created task |
| GET | `/api/sessions` | — | `ChatSessionListResponse` |
| GET | `/api/sessions/{session_id}` | — | `ChatSessionDetail` |
| POST | `/api/sessions` | `ChatSessionUpsertRequest` | `ChatSessionDetail` |
| DELETE | `/api/sessions/{session_id}` | — | 204 |

## Query Request / Response

```jsonc
// POST /api/query
{
  "question": "Top 5 dự án có lợi nhuận cao nhất...",
  "session_id": "demo-001"
}
```

Response (`QueryResponse`):

- `sql` — generated SQL string
- `columns`, `column_labels`, `rows` — tabular result
- `charts`, `chart_config` — chart configs (line / bar / pie / combo / area)
- `insight` — narrative `summary`, `trends`, `anomalies`, `causes`, `actions`
- `entity_resolutions` — canonicalized entity mentions (alias / fuzzy / exact)
- `planner` — `QueryPlan` with intent, query_mode, strategy, kpis, time_grain
- `observability` — `ObservabilitySummary` with stage latencies, tokens, cost
- `debug_metadata` — scope, lineage, filter, ambiguity debug

## Health Endpoints

`GET /api/health` now returns an overall status plus startup trust checks.

Example:

```json
{
  "status": "warning",
  "message": "PTSC Data Engine running",
  "checks": {
    "cache": {
      "status": "warning",
      "code_version": "sql-v9-fc-heuristic-labels",
      "locked_version": "sql-v8-demo9-locked",
      "message": "Cache version lock differs from code. Clear .cache/ or update the lock after verifying demo answers."
    },
    "schema": {
      "status": "ok",
      "message": "Schema matches semantic allowlist.",
      "missing_tables": [],
      "missing_columns": {}
    }
  }
}
```

`GET /api/health/schema-check` reruns both checks on demand. It returns `503` when required tables or columns are missing.

## Streaming Events

`POST /api/query/stream` emits `StreamEnvelope` events in this order:

1. `table` — columns + rows arrive
2. `insight` — narrative + actions
3. `charts` — chart configs
4. `done` — final marker (or `error`)

The order is asserted in `scripts/production_smoke.py`.

## Schemas

Defined in [backend/schemas.py](../backend/schemas.py):

- `QueryRequest` — `question` (1–500 chars), `session_id` (1–100 chars, `^[A-Za-z0-9_-]+$`)
- `QueryResponse` — see above
- `QueryPlan` — intent + query_mode + strategy + complexity + dimensions + kpis + time_grain
- `InsightResponse` — summary + trends + anomalies + causes + actions + confidence + data_sources
- `ChartConfig` — type + x_key + y_keys + title + description + colors
- `ObservabilitySummary` — per-stage tokens, latency, cost
- `LogsResponse` — log items + summary + latest eval

`QueryLogEntry` now also carries demo-debug fields such as `sql_attempted`, `error_message`, `error_type`, `correction_steps`, `cache_key_version`, `cache_check_status`, and `schema_check_status`.

## Error Conventions

- `400` — invalid request body (Pydantic validation)
- `409` — ambiguity requires clarification (see `AmbiguityDebug`)
- `429` — rate limit hit (only when `RATE_LIMIT_ENABLED=true`)
- `500` — internal pipeline failure (surfaced via `StreamEnvelope.error` for streaming)

## Related

- [DATABASE.md](DATABASE.md) — what the SQL targets
- [TESTING.md](TESTING.md) — how endpoints are exercised in tests
- [troubleshooting/common-errors.md](troubleshooting/common-errors.md) — common API errors
