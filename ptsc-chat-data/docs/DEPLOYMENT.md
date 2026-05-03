# Deployment

> Replaces the previous `production-checklist.md`. Same content, with the smoke-suite expectations and deployment hardening notes pulled in.

## Required Environment Settings

Set these in `.env` before running production:

- `PRODUCTION_MODE=true`
- `CONVERSATION_STORE=redis`
- `REDIS_URL=redis://<host>:6379/0`
- `TRACE_STORE=jsonl`
- `TRACE_LOG_FILE=/var/log/ptsc/query_traces.jsonl`
- `LOG_FILE=/var/log/ptsc/query_log.jsonl`
- `DB_PATH=/var/lib/ptsc/ptsc_demo.db`
- `CORS_ORIGINS=https://<your-frontend-domain>`

Startup validation (in [backend/config.py](../backend/config.py) `validate_runtime_settings`) rejects launch when `PRODUCTION_MODE=true` and any of the following are still unsafe:

- `CORS_ORIGINS` contains `localhost` or `127.0.0.1`
- `CONVERSATION_STORE` is not `redis`
- `TRACE_STORE` is not `jsonl`
- `DB_PATH` points to in-memory SQLite (`:memory:`)
- Required positive timeouts / TTLs are zero or negative

## Security & Deployment Notes

- Put backend behind a reverse proxy or load balancer with HTTPS termination
- Do not expose the backend directly to the public Internet over plain HTTP
- Mount persistent volumes for the DB and JSONL logs
- Configure external log shipping for alerting and retention
- Keep `OPENAI_API_KEY` in a secret store, not in the repo or images

## Rate Limiting

Per-session/IP throttling for `/api/query` and `/api/query/stream`:

- `RATE_LIMIT_ENABLED=true`
- `RATE_LIMIT_WINDOW_SECONDS` (default 60)
- `RATE_LIMIT_MAX_REQUESTS` (default 30)

## Smoke Suite

```bash
cd ptsc-chat-data
python scripts/production_smoke.py --base-url http://localhost:8000
```

Validates:

- 4 core API query scenarios return SQL + non-empty rows
- Stream event order is `table → insight → charts → done`
- Follow-up scope retention in the same session

Manual checks after script:

- Restart Redis and repeat a follow-up query with the same `session_id`
- Run a malformed-data scenario (null/missing values) and confirm safe fallback
- Verify mobile rendering (≤390 px width) for result tabs and chart area

## Database Setup (Production)

SQLite is demo-only; pilots and production should use a managed DB or a controlled read-only replica. The `mock_data.init_db` seed path is a no-op when the DB file already exists, so promoting a real DB simply means pointing `DB_PATH` at it.

## Rollout Roadmap

Phase 0 → Phase 3 plan, KPIs, owner gating decisions: [ptsc-rollout-roadmap.md](ptsc-rollout-roadmap.md).

## Related

- [API.md](API.md) — endpoint surface to gate at the proxy
- [DATABASE.md](DATABASE.md) — DB requirements
- [troubleshooting/common-errors.md](troubleshooting/common-errors.md) — startup validation failures
