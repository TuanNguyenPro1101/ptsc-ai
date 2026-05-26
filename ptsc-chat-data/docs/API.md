# API Reference

FastAPI backend mounted at `/api`. All request/response shapes are defined in [backend/schemas.py](../backend/schemas.py); endpoint handlers live in [backend/main.py](../backend/main.py).

Base URL (local dev): `http://127.0.0.1:8010`

## Endpoints

| Method | Path | Request body | Response model |
|---|---|---|---|
| GET | `/api/health` | — | `{ "status": "ok" }` |
| GET | `/api/suggestions` | — | List of suggested follow-up questions |
| POST | `/api/query` | `QueryRequest` | `QueryResponse` |
| POST | `/api/query/stream` | `QueryRequest` | `text/event-stream` of `StreamEnvelope` events |
| POST | `/api/tasks` | `TaskRequest` | Created task |
| GET | `/api/sessions` | authenticated actor required | `ChatSessionListResponse` |
| GET | `/api/sessions/{session_id}` | authenticated actor required | `ChatSessionDetail` |
| POST | `/api/sessions` | `ChatSessionUpsertRequest` + authenticated actor | `ChatSessionDetail` |
| DELETE | `/api/sessions/{session_id}` | authenticated actor required | 204 |
| GET | `/api/templates/{template_slug}/personas` | — | `PersonaListResponse` |
| GET | `/api/orgs/current` | — | `OrgSummaryResponse` |
| POST | `/api/orgs/current/activate` | `OrgActivationRequest` | `OrgActivationResponse` |
| POST | `/api/members/invite` | `InviteMemberRequest` | 201 (admin only) |
| GET | `/api/briefings` | — | `BriefingListResponse` (`items` + `history` + tier metadata) |
| POST | `/api/briefings` | briefing config fields | `BriefingSchedule` |
| PATCH | `/api/briefings/{schedule_id}` | partial briefing config fields | `BriefingSchedule` |
| POST | `/api/briefings/{schedule_id}/send-test` | — | `{ ok, status, delivery_count, sent, failed }` |
| GET | `/api/internal/logs` | query: `limit`, header `X-Cron-Secret` | `LogsResponse` |
| GET | `/api/internal/ops/summary` | header `X-Cron-Secret` | ops summary payload |
| POST | `/api/internal/evals/run` | header `X-Cron-Secret` | `EvalRunResult` |
| POST | `/api/internal/briefings/replay` | header `X-Cron-Secret` | dry-run replay summary |
| POST | `/api/internal/cron/run-briefings` | query: `dry_run` | internal cron summary (guarded by `X-Cron-Secret`) |

## Query Request / Response

```jsonc
// POST /api/query
{
  "question": "Top 5 dự án có lợi nhuận cao nhất...",
  "session_id": "demo-001",
  "persona_id": "ceo" // optional; changes insight tone only, never SQL/rows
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

- `QueryRequest` — `question` (1–500 chars), `session_id` (1–100 chars, `^[A-Za-z0-9_-]+$`), optional `persona_id` (`^[A-Za-z0-9_-]+$`)
- `QueryResponse` — see above
- `PersonaListResponse` — active template personas for narrative-only insight tailoring
- `QueryPlan` — intent + query_mode + strategy + complexity + dimensions + kpis + time_grain
- `InsightResponse` — summary + trends + anomalies + causes + actions + confidence + data_sources
- `ChartConfig` — type + x_key + y_keys + title + description + colors
- `ObservabilitySummary` — per-stage tokens, latency, cost
- `LogsResponse` — log items + summary + latest eval

## Internal-only observability

- `/api/internal/logs`, `/api/internal/ops/summary`, `/api/internal/evals/run`, and `/api/internal/briefings/replay` are not public app routes.
- They require the shared `X-Cron-Secret` header and should be called from internal tooling or ops scripts only.

## Error Conventions

- `400` — invalid request body (Pydantic validation)
- `402` — activation required (trial role attempting admin-only action, or trial expired with no key)
- `409` — ambiguity requires clarification (see `AmbiguityDebug`); or key already redeemed
- `429` — rate limit hit (only when `RATE_LIMIT_ENABLED=true`)
- `500` — internal pipeline failure (surfaced via `StreamEnvelope.error` for streaming)

## Briefings

`GET /api/briefings`

- Paid orgs only. Trial orgs receive `403`.
- Flag off returns `404` on user-facing routes.
- Members only see their own schedules and history.
- Admins can see org-wide delivery history; editing remains limited to schedules they own.

`POST /api/briefings`

- Creates a per-user daily briefing using industry defaults when fields are omitted.
- `kpi_set` must contain at least one approved KPI name.
- Members can only create self-recipient briefings.
- Starter users are limited to one schedule; business tier can create multiple.

`PATCH /api/briefings/{schedule_id}`

- Owner-only update route for enable/disable, KPI set, sections, and recipients.
- Recipient expansion is limited to admin users on growth/business tiers, and only to internal `org_members`.

`POST /api/briefings/{schedule_id}/send-test`

- Always sends to the current user only, even if the schedule has extra recipients.
- Records run + delivery history like a normal job execution.

`POST /api/internal/cron/run-briefings`

- Machine-to-machine cron endpoint, not JWT user auth.
- Requires `X-Cron-Secret`; supports `?dry_run=true`.
- With a valid secret and `EMAIL_BRIEFINGS_ENABLED=false`, returns `{"status":"disabled"}` without running the job.

## Activation Key Endpoint

`POST /api/orgs/current/activate` — available to `trial` role only.

```jsonc
// Request
{ "key": "ORCA-GROWTH-7K3M9P2A" }

// Response 200
{
  "org_id": "org_abc",
  "tier": "growth",
  "seat_limit": 10,
  "plan": "active",
  "activated_at": "2026-05-19T08:00:00Z",
  "features": ["fna", "templates", "kpi_editor", "members"]
}
```

Errors:
- `400` — key does not match format `ORCA-(STARTER|GROWTH|BUSINESS)-[A-HJ-NP-Z2-9]{8}`
- `403` — key was issued for a different email address
- `404` — key not found
- `409` — key already redeemed by another org

See [docs/runbook/activation-keys.md](runbook/activation-keys.md) and [ADR-017](adr/ADR-017-activation-key-model.md) for full details.

## Related

- [DATABASE.md](DATABASE.md) — what the SQL targets
- [TESTING.md](TESTING.md) — how endpoints are exercised in tests
- [troubleshooting/common-errors.md](troubleshooting/common-errors.md) — common API errors
