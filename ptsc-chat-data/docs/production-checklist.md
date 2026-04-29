# Production Checklist

## Required Environment Settings

Set these values in `.env` before running production:

- `PRODUCTION_MODE=true`
- `CONVERSATION_STORE=redis`
- `REDIS_URL=redis://<host>:6379/0`
- `TRACE_STORE=jsonl`
- `TRACE_LOG_FILE=/var/log/ptsc/query_traces.jsonl`
- `LOG_FILE=/var/log/ptsc/query_log.jsonl`
- `DB_PATH=/var/lib/ptsc/ptsc_demo.db`
- `CORS_ORIGINS=https://<your-frontend-domain>`

Runtime validation now fails startup when `PRODUCTION_MODE=true` but one of these conditions is still unsafe:

- CORS contains `localhost` or `127.0.0.1`
- `CONVERSATION_STORE` is not `redis`
- `TRACE_STORE` is not `jsonl`
- `DB_PATH` points to in-memory SQLite

## Security and Deployment Notes

- Put backend behind a reverse proxy or load balancer with HTTPS termination.
- Do not expose the backend directly to the public Internet over plain HTTP.
- Mount persistent volumes for DB and JSONL logs.
- Configure external log shipping for alerting and retention.

## Smoke Suite

Automated checks:

```bash
cd ptsc-chat-data
python scripts/production_smoke.py --base-url http://localhost:8000
```

The smoke script validates:

- 4 core API query scenarios return SQL + non-empty rows
- Stream event order is `table -> insight -> charts -> done`
- Follow-up scope retention in the same session

Manual checks after script:

- Restart Redis and repeat follow-up query with same session ID
- Run malformed-data scenario (null/missing values) and confirm safe fallback
- Verify mobile rendering (<=390px width) for result tabs and chart area
