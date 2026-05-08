# Demo Day Runbook

Use this flow for local demos to PTSC leads.

## 60 Minutes Before Demo

1. Confirm `.env` has a real `OPENAI_API_KEY` starting with `sk-`.
2. Start the stack with `cd ptsc-chat-data && bash start.sh`.
3. Open `http://localhost:5173` and confirm the chat header shows `Online`.
4. If prompted, warm cache by running `python scripts/verify_demo_9q_local.py` once.
5. Prefer the one-shot readiness gate: `python scripts/run_demo_readiness_gate.py --base-url http://127.0.0.1:8010`.
6. If you only changed backend stream flow, at minimum run `python scripts/production_smoke.py --base-url http://127.0.0.1:8010`.

## 10 Minutes Before Demo

1. Ask one known-good question from the hero cards to confirm end-to-end flow.
2. Check that the frontend does not show the amber backend warning banner.
3. Confirm the latest answer is fresh if planner or SQL logic changed recently; if not, bump `CACHE_KEY_VERSION` or delete `.cache/`.
4. Confirm the latest readiness artifact exists at `docs/demo-results/demo-readiness-gate.json`.

## During Demo

1. If the chat header is `Online`, proceed with live questions.
2. If the UI shows `Checking`, wait for the automatic retry before asking the next question.
3. If the UI shows `Offline`, do not keep submitting questions. Recover backend connectivity first.

## Fast Recovery

### Backend unreachable from frontend

1. Check `curl http://127.0.0.1:8010/api/health`.
2. Verify `frontend/.env` points `VITE_API_BASE_URL` to `http://127.0.0.1:8010/api`.
3. Restart `bash start.sh` if either process is gone.

### Stale answer after code changes

1. Bump `CACHE_KEY_VERSION` in `backend/cache.py`.
2. Or delete `ptsc-chat-data/.cache/`.
3. Re-run `python scripts/verify_demo_9q_local.py` once to warm cache again.

### Mock data changes not visible

1. Delete `ptsc_demo.db`.
2. Restart the backend.
3. Re-run the demo verification script.

## Abort Criteria

Pause the live demo and switch to fallback artifacts if any of the following happens:

1. `/api/health` does not recover after one restart.
2. `production_smoke.py` fails on stream order.
3. Verified demo questions start returning drifted tables or unexpected columns.
4. `run_demo_readiness_gate.py` reports any failed step that you cannot clear before the meeting.