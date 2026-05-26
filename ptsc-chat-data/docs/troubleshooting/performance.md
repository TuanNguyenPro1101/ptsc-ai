# Performance Troubleshooting

Latency comes from three places: the LLM (planner + SQL + insight), the SQL execution, and the frontend bundle. Observability for the first two is in `ObservabilitySummary.stage_metrics` returned with every query.

## Slow queries

Inspect the response:

- `observability.total_latency_ms` — overall
- `observability.stage_metrics[*].latency_ms` — per stage (planner, sql_generate, sql_execute, insight, charts)
- `observability.stage_metrics[*].llm_calls` — count of LLM calls per stage

Common causes:

- Cold cache (first call after server start or after bumping `CACHE_KEY_VERSION`) — re-issue to get a cached path
- Multiple correction attempts (look at `correction_attempts` in `query_log.jsonl`) — usually means SQL drift; tighten the prompt or planner
- Slow OpenAI response — outside our control; consider switching `MODEL` / `SAVING_MODEL` for the cheaper-and-faster path

## Pre-warm the cache before a demo

Run the demo script once with a fresh process — it seeds the disk cache (`.cache/` keyed by `CACHE_KEY_VERSION`).

```bash
python scripts/verify_demo_9q_local.py    # V4 demo (9 questions)
python scripts/run_demo_15q.py            # legacy 15-question script
```

Subsequent runs of the same questions hit the cache and respond in <1s instead of 5–15s.

## Cache hit rate is low

Cache key is `CACHE_KEY_VERSION + question + cache_meta`. Two reasons for low hit rate:

1. `CACHE_KEY_VERSION` was bumped in [backend/cache.py](../../backend/cache.py) (current: `sql-v8-demo9-locked`)
2. Question text varies between calls — cache key uses `query.strip().lower()` only, not semantic equivalence

`/api/internal/logs` `LogsSummary.cache_hit_ratio` gives the rolling number. Call it with `X-Cron-Secret` from internal tooling only.

## Frontend bundle size warning

Vite warns about `vendor-recharts` (~570 KB minified). This is intentional — Recharts is isolated via `manualChunks` in [frontend/vite.config.ts](../../frontend/vite.config.ts) so the rest of the app loads first. Not a blocker; tracked in the rollout roadmap as a Phase 2 item.

## Streaming feels janky

Stream order is `table → insight → charts → done`. The `insight` stage is the slowest because it's an LLM call after SQL execution. If the table arrives but `insight` stalls, check `STREAM_POSTPROCESS_TIMEOUT_SECONDS` (default 45s) and OpenAI status.

## Production hardening

- Enable Redis (`CONVERSATION_STORE=redis`) so per-session state isn't reloaded from disk
- Enable JSONL trace store (`TRACE_STORE=jsonl`) for proper log shipping
- Tune `MAX_RESULT_ROWS` (default 100) to cap big payloads

See [../DEPLOYMENT.md](../DEPLOYMENT.md).
