# Production Governance Smoke — 2026-05-17

Script: `scripts/governance_smoke.py`

## When to run

- Before every production deploy
- After every schema migration (migrations 001–011+)
- Before onboarding an external pilot tenant
- After any auth or RBAC code change

## How to run

### Local (default — SQLite, no auth required)

```bash
cd ptsc-chat-data

# Start backend (if not already running)
.venv/bin/uvicorn backend.main:app --host 0.0.0.0 --port 8000 &
SERVER_PID=$!
sleep 3

# Run smoke (audit assertions enabled via SMOKE_DB_PATH)
SMOKE_DB_PATH=ptsc_demo.db .venv/bin/python scripts/governance_smoke.py

# Cleanup
kill $SERVER_PID
```

### Staging (Railway or equivalent)

```bash
export SMOKE_BASE_URL=https://api.orca.thegeng.com
export SMOKE_API_KEY=<APP_API_KEY from Railway env>
export SMOKE_STRIPE_WEBHOOK_SECRET=<STRIPE_WEBHOOK_SECRET from Railway env>
.venv/bin/python scripts/governance_smoke.py
```

### With Stripe idempotency test

```bash
export SMOKE_STRIPE_WEBHOOK_SECRET=whsec_<your_webhook_secret>
.venv/bin/python scripts/governance_smoke.py
```

If `SMOKE_STRIPE_WEBHOOK_SECRET` is not set, the Stripe section is skipped with a warning — all other governance steps still run.

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `SMOKE_BASE_URL` | `http://localhost:8000` | API base URL |
| `SMOKE_API_KEY` | _(empty)_ | `X-App-Key` header; set when `APP_API_KEY` is enforced on server |
| `SMOKE_DB_PATH` | _(empty)_ | Path to SQLite DB for direct audit_log assertions; skip if not set |
| `SMOKE_STRIPE_WEBHOOK_SECRET` | _(empty)_ | Stripe webhook signing secret for idempotency test |

## Current baseline (local SQLite, 2026-05-17)

```
RESULT: 11/13 PASS  2 FAIL
Known findings:
  - data_import: HTTP 400 "could not convert string to float: '(optional)'"
    → templates/heavy_industry/excel_template.xlsx is a documentation
      template with placeholder text; needs a real-data fixture for smoke.
      Tracked: backlog task "smoke fixture for data_import" (not P0).
  - audit_prune: HTTP 403
    → ORCA case-normalization bug. Header role "Admin" (capitalized)
      passes _get_pilot_user (FINANCE_ROLES set), but audit_prune endpoint
      checks {"admin", "owner"} lowercase. Real governance gap — fix in
      a separate PR: normalize role comparison across all admin endpoints.
```

**Baseline rule:** if a future smoke run drops BELOW 11/13, treat as regression. If it improves to 12/13 or 13/13, update this baseline.

### Target output after the 2 known bugs are fixed

```
RESULT: 13/13 PASS  0 FAIL
```

Exit code `0` = all pass. Non-zero = at least one failure (signal that something newly broke vs the documented baseline).

## On failure — diagnose by step

### Server unreachable
- Check `SMOKE_BASE_URL`
- Check backend is running: `curl $SMOKE_BASE_URL/api/health`

### Step 1 (signup) fails
- Check `APP_API_KEY` matches `SMOKE_API_KEY`
- Check `AUTH_ENABLED` and `AUTH_MODE` in backend env
- Check `create_org_with_admin` in `org_store.py` — Supabase configured?

### Step 2 (apply_template) fails
- Check `templates/heavy_industry/` directory exists
- Check org was created in step 1 (step 1 must pass first)

### Step 3 (data_import) fails
- Check `templates/heavy_industry/excel_template.xlsx` exists
- Check `DATA_CONNECTOR=sqlite` in backend env (import only works for SQLite)
- Check tmp dir is writable

### Step 4 (query) fails — HTTP 500
- Check `OPENAI_API_KEY` is valid in backend env
- Check the org has a dataset (step 3 must have succeeded)

### Step 5 (feedback) fails
- Check `feedback` table exists (`ensure_tables()` in operational_store.py)

### Step 6/7/8 (export/prune/delete) fail with 403
- Should not happen for Admin role — check `AUTH_MODE` is `header` or `hybrid` (not `jwt` in standalone mode)

### RBAC steps fail (expected 403, got 200)
- Check `AUTH_ENABLED=true` in backend env
- If `AUTH_ENABLED=false`, all auth checks are bypassed and RBAC 403s won't fire

### Stripe idempotency fails
- Check `SMOKE_STRIPE_WEBHOOK_SECRET` matches `STRIPE_WEBHOOK_SECRET` in backend env
- The second call should return `{"processed": false, "reason": "duplicate_event_id"}`; if not, check `billing_webhooks.py` dedup logic

### audit_log steps fail (no row found)
- Check `SMOKE_DB_PATH` points to the correct DB the backend is using
- Check `_append_audit_log` is called in the relevant router handler

## Notes

- The smoke script creates a tenant `smoke-<timestamp>` and deletes it at the end. Re-running creates a new tenant each time.
- `SMOKE_DB_PATH` audit assertions are **best-effort** — they only work when script and server share the same SQLite file (local only). On staging they are skipped.
- Do NOT run against production without PM approval.
