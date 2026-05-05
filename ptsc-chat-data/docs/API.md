# API Reference

FastAPI backend mounted at `/api`. All request/response shapes are defined in [backend/schemas.py](../backend/schemas.py); endpoint handlers live in [backend/main.py](../backend/main.py).

Base URL (local dev): `http://127.0.0.1:8010`

## Endpoints

| Method | Path | Request body | Response model |
|---|---|---|---|
| GET | `/api/health` | — | `{ "status": "ok" }` |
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

## Error Conventions

- `400` — invalid request body (Pydantic validation)
- `409` — ambiguity requires clarification (see `AmbiguityDebug`)
- `429` — rate limit hit (only when `RATE_LIMIT_ENABLED=true`)
- `500` — internal pipeline failure (surfaced via `StreamEnvelope.error` for streaming)

## Related

- [DATABASE.md](DATABASE.md) — what the SQL targets
- [TESTING.md](TESTING.md) — how endpoints are exercised in tests
- [troubleshooting/common-errors.md](troubleshooting/common-errors.md) — common API errors
