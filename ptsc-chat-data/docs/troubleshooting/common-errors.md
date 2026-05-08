# Common Errors

Troubleshooting for the most-hit failures. Database-specific issues live in [database.md](database.md); slowness lives in [performance.md](performance.md).

## Startup

### `OPENAI_API_KEY is required`

Raised by `Settings.validate_required_settings` ([backend/config.py](../../backend/config.py)). Set the key in `ptsc-chat-data/.env`.

### `OPENAI_API_KEY is still set to placeholder`

The literal `YOUR_OPENAI_API_KEY` from `.env.example` is rejected. Replace with a real key.

### `OPENAI_API_KEY format appears invalid. It should start with 'sk-'`

The validator only accepts keys with the `sk-` prefix. If you are using a proxy/gateway with a different prefix, adjust `validate_required_settings` consciously rather than disabling the check.

### `PRODUCTION_MODE requires CONVERSATION_STORE=redis` (and similar)

When `PRODUCTION_MODE=true`, the runtime validator rejects unsafe combinations. See the gating list in [DEPLOYMENT.md](../DEPLOYMENT.md). Either fix the env or unset `PRODUCTION_MODE` for local dev.

## Query API

### `409 Conflict` on `POST /api/query`

The planner returned an ambiguity that requires clarification. Inspect `debug_metadata.ambiguity` in the response — it includes candidates and confidence gap. Tune `AMBIGUITY_CLARIFY_CONFIDENCE_THRESHOLD` / `AMBIGUITY_CONFIDENCE_GAP_THRESHOLD` if the gating is too aggressive.

### `429 Too Many Requests`

Only fires when `RATE_LIMIT_ENABLED=true`. Either widen the window/limit (`RATE_LIMIT_WINDOW_SECONDS`, `RATE_LIMIT_MAX_REQUESTS`) or disable for local dev.

### Stream stops mid-flight

`/api/query/stream` events should arrive in order `table → insight → charts → done`. If the order breaks, check `STREAM_POSTPROCESS_TIMEOUT_SECONDS` and the backend `query_log.jsonl` for the failing stage.

## Tests

### Pytest `tmp_path_factory` errors on Windows

Already mitigated: [pytest.ini](../../pytest.ini) sets `--basetemp=./.tmp/pytest_tmp`. If you still see the error, ensure the project-local `.tmp/` directory exists and is writable.

### Vitest `jsdom` errors

`jsdom` is a dev dependency. If missing, run `npm install` in `ptsc-chat-data/frontend/`.

### Frontend build fails on `tsc -b`

`npm run build` runs the type checker first. Run `npm run lint` (= `tsc --noEmit`) on the root or `tsc -b` in the frontend folder to see the offending file/line.

## Frontend

### Frontend can't reach backend

Check, in order:

1. Backend is up: `curl http://127.0.0.1:8010/api/health`
2. `VITE_API_BASE_URL` in `frontend/.env` matches the backend URL
3. `CORS_ORIGINS` in `.env` contains the frontend origin (e.g. `http://localhost:5173`)
4. If `PRODUCTION_MODE=true`, `CORS_ORIGINS` must not be `localhost`

If you launch through `bash start.sh`, `frontend/.env` is auto-created from `frontend/.env.example` on first run.

### Chat header shows `Checking` or `Offline`

The frontend now probes `GET /api/health` on startup and retries automatically in the background.

Check, in order:

1. Backend is up: `curl http://127.0.0.1:8010/api/health`
2. `frontend/.env` points `VITE_API_BASE_URL` to `http://127.0.0.1:8010/api`
3. Restart `bash start.sh` if either backend or frontend process exited
4. Only resume live questions after the header status returns to `Online`

### Recharts bundle warning

Vite warns about a ~570 KB `vendor-recharts` chunk. This is intentional — it's split out via `manualChunks` in [frontend/vite.config.ts](../../frontend/vite.config.ts). Not a blocker.

## Related

- [database.md](database.md)
- [performance.md](performance.md)
- [../DEPLOYMENT.md](../DEPLOYMENT.md)
