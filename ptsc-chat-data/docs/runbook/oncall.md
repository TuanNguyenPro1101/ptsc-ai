# ORCA AI — On-Call Runbook
## SOC2 CC7.2 · Updated 2026-05-16

---

## On-call rotation

| Week | Primary | Escalation |
|---|---|---|
| Default | brian.nguyen@thegeng.com | +84 347 670 303 |

*Single-person rotation until team scales past 3 engineers. Revisit when 2nd engineer joins.*

---

## Monitoring setup

### Sentry (error tracking)
- **Backend project:** `python-fastapi` (org `the-geng`, id `4511411389792256`) — DSN set on Railway service `orca-ai` as `SENTRY_DSN` *(verified live 2026-06-17; the older `orca-backend` name was aspirational)*
- **Frontend project:** not yet provisioned — the `VITE_SENTRY_DSN` path exists in code but no FE project exists yet
- Events are tagged with `org_id` for tenant filtering
- **Alert rule (actual):** the Sentry default — *"high priority issues"* (`level=error` → priority high) → email *IssueOwners → ActiveMembers*. **Warning-level events land as `medium` and do NOT page.** No 5xx-rate or Telegram rule is configured yet.
- **Fail-loud net (heavy_leak + import failures), the level→priority→alert gap, and `sentry-cli` verification:** see [sentry-failloud-net.md](sentry-failloud-net.md).

> ⚠️ The **UptimeRobot / Cloud Run / `gcloud`** references elsewhere in this runbook predate the Railway migration and have **not** been reconciled — prod is Railway (`api.orca.thegeng.com`), not Cloud Run. Treat those steps as legacy pending a separate monitoring-runbook pass.

### UptimeRobot (availability)
- Monitor: `GET https://api.<domain>/api/health` every 60 seconds from 3 regions (US, EU, SG)
- Alert: 2 consecutive failures → SMS + email to primary on-call
- Status page: `status.<domain>` — components: API · Frontend · Database

---

## Alert response playbook

### P0 — API completely down (health check fails)
1. Check Cloud Run logs: `gcloud run logs read --service orca-backend --limit 50`
2. Check Postgres connectivity: `psql $DATABASE_URL -c "SELECT 1"`
3. If DB is down → failover to read replica, notify customers via status page
4. If backend OOM/crash → `gcloud run deploy` with previous image tag
5. Update status page within 5 minutes of detection

### P1 — 5xx spike (>5/min) on specific endpoint
1. Open Sentry → filter by `org_id` to determine if isolated tenant issue
2. Check backend logs for traceback
3. If SQL validator error → check `CACHE_KEY_VERSION` in `backend/cache.py` (stale cache)
4. If billing endpoint → check Stripe webhook logs in dashboard
5. Rollback if regression: `gcloud run services update-traffic orca-backend --to-revisions=PREV=100`

### P2 — Payment webhook failures
1. Stripe Dashboard → Webhooks → check delivery attempts
2. Re-deliver failed events manually from Stripe dashboard
3. Verify `STRIPE_WEBHOOK_SECRET` matches between Stripe and production env
4. See `docs/runbook/billing.md` for full billing incident runbook

### P3 — Auth failures spike
1. Check Supabase dashboard → Auth → Logs
2. Verify `SUPABASE_JWT_SECRET` matches between Supabase project and backend env
3. See `docs/runbook/auth.md` for full auth incident runbook

---

## Sentry env vars

```bash
# Backend (.env)
SENTRY_DSN=https://xxx@oXXXX.ingest.sentry.io/XXXX
SENTRY_ENVIRONMENT=production          # or "staging"
SENTRY_TRACES_SAMPLE_RATE=0.1         # 10% transaction sampling

# Frontend (.env)
VITE_SENTRY_DSN=https://xxx@oXXXX.ingest.sentry.io/XXXX
VITE_SENTRY_ENVIRONMENT=production
```

*Leave `SENTRY_DSN` empty in local dev — Sentry only activates when DSN is set.*

---

## Escalation contacts

| Severity | Response time | Contact |
|---|---|---|
| P0 (full outage) | 15 min | Call +84 347 670 303 |
| P1 (degraded) | 1 hour | Telegram @brian_nguyen |
| P2 (isolated issue) | 4 hours | Email brian.nguyen@thegeng.com |
| P3 (minor) | Next business day | Email |
