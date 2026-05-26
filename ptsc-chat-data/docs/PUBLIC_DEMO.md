# Public Demo

Single-link public demo mode for MacBook hosting.

## What It Does

- Uses `PUBLIC_DEMO_MODE=true` to enforce a total quota per visitor IP.
- Keeps observability and eval surfaces internal-only (`/api/internal/logs`, `/api/internal/evals/run`, `/api/internal/ops/summary`) behind `X-Cron-Secret`.
- Blocks `/api/sessions/*` from the public demo and keeps chat history client-local only.
- Rate-limits `/api/feedback` separately so public users cannot spam training signals.
- Exposes one temporary `trycloudflare.com` link by tunneling a local static frontend server that proxies `/api` to the backend.

## Required Env

Base local `.env` stays in local mode. Public demo overrides come from `.env.public-demo`:

```env
OPENAI_API_KEY=
PUBLIC_DEMO_MODE=true
PUBLIC_DEMO_MAX_REQUESTS_PER_IP=30
PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS=true
AUTH_ENABLED=false
APP_API_KEY=
RATE_LIMIT_ENABLED=true
RATE_LIMIT_WINDOW_SECONDS=600
RATE_LIMIT_MAX_REQUESTS=5
FEEDBACK_RATE_LIMIT_ENABLED=true
FEEDBACK_RATE_LIMIT_WINDOW_SECONDS=600
FEEDBACK_RATE_LIMIT_MAX_REQUESTS=30
```

The public demo scripts load `.env` first, then `.env.public-demo`, so local dev can keep
`PUBLIC_DEMO_MODE=false` without breaking the public link workflow.

The public demo scripts will read `OPENAI_API_KEY` from the macOS Keychain item
`orca-demo-openai-api-key` when `.env` leaves it blank:

```bash
security add-generic-password -U -a "$USER" -s orca-demo-openai-api-key -w '<your-openai-key>'
```

Frontend `frontend/.env`:

```env
VITE_API_BASE_URL=
VITE_PUBLIC_DEMO_MODE=true
```

Leave `VITE_API_BASE_URL` empty so the tunneled frontend can call `/api` on the same origin through the Vite dev proxy.

The public demo scripts now keep the backend, static frontend server, and Cloudflare tunnel alive in detached `screen` sessions (`orca-backend`, `orca-frontend`, `orca-tunnel`).

## Run

```bash
cd ptsc-chat-data
bash scripts/start_public_demo.sh
```

Check status:

```bash
bash scripts/status_public_demo.sh
```

Turn the public link off:

```bash
bash scripts/stop_public_demo.sh
```

Turn off the link and local app processes:

```bash
bash scripts/stop_public_demo.sh --all
```

## Manage Quota

List recent IP usage:

```bash
cd ptsc-chat-data
python3 scripts/manage_demo_quota.py list
```

Check one IP:

```bash
python3 scripts/manage_demo_quota.py status --ip 203.0.113.7
```

Raise one IP to 30 requests:

```bash
python3 scripts/manage_demo_quota.py set --ip 203.0.113.7 --limit 30
```

Reset one IP:

```bash
python3 scripts/manage_demo_quota.py reset --ip 203.0.113.7
```

## Notes

- Quick tunnel URLs are temporary. If you stop the tunnel and start it again, the public URL will usually change.
- `cloudflared` must be installed on the MacBook before running the public demo scripts.
- This setup is for scheduled demos, not for always-on hosting.
