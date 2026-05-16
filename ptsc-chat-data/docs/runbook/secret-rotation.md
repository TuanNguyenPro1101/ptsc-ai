# Secret Rotation Runbook — ORCA AI / PTSC

**Scope**: All secrets in `ptsc-chat-data/.env` and Railway environment.
**Review cadence**: Every 90 days, or immediately after any suspected leak.

---

## Secrets Inventory

| Variable | Vendor / Location | Rotation URL |
|---|---|---|
| `OPENAI_API_KEY` | OpenAI | https://platform.openai.com/api-keys |
| `SUPABASE_JWT_SECRET` | Supabase → Project Settings → API | https://supabase.com/dashboard |
| `DATABASE_URL` | Supabase → Project Settings → Database | https://supabase.com/dashboard |
| `SUPABASE_SERVICE_ROLE_KEY` | Supabase → Project Settings → API | https://supabase.com/dashboard |
| `STRIPE_SECRET_KEY` | Stripe → Developers → API Keys | https://dashboard.stripe.com/apikeys |
| `STRIPE_WEBHOOK_SECRET` | Stripe → Developers → Webhooks | https://dashboard.stripe.com/webhooks |
| `REDIS_URL` | Railway → Service Variables | https://railway.app |
| `JWT_SECRET` | Generated internally — see step below | n/a |
| `SECRET_KEY` | Generated internally | n/a |

---

## Rotation Procedure

### Step 1 — Generate new credential at vendor

For vendor credentials (OpenAI, Supabase, Stripe): create the new key **before** revoking the old one to avoid downtime.

For internally generated secrets (JWT_SECRET, SECRET_KEY):

```bash
python -c "import secrets; print(secrets.token_hex(48))"
```

### Step 2 — Update Railway environment variable

1. Open Railway → ORCA AI project → backend service → Variables.
2. Edit the variable → paste new value → **Save**.
3. Railway will redeploy automatically.

### Step 3 — Update local `.env` (dev only)

```bash
# Edit ptsc-chat-data/.env
# Replace old value with new value
# Never commit .env — it is in .gitignore
```

### Step 4 — Revoke old credential at vendor

Only after the new deploy is live and smoke tests pass.

### Step 5 — Smoke test

```bash
curl -s https://<your-railway-url>/api/health | python -m json.tool
# Expected: {"status": "ok", ...}
```

Run the demo script to confirm end-to-end:

```bash
cd ptsc-chat-data
python scripts/verify_demo_9q_local.py
# Expected: 9/9 PASS
```

### Step 6 — Record rotation

Add a row to the table below:

| Date | Secret | Rotated By | Notes |
|---|---|---|---|
| YYYY-MM-DD | OPENAI_API_KEY | @name | Quarterly |

---

## Emergency Rotation (Suspected Leak)

1. **Immediately revoke** the suspected credential at the vendor.
2. Redeploy (Railway auto-deploys on env var change).
3. Check `ptsc-chat-data/query_log.jsonl` and `llm_interactions.jsonl` for anomalous activity in the past 72h.
4. Rotate all secrets in the same family (e.g., if Supabase leaked, rotate all Supabase keys).
5. Check git history for accidental commits:

```bash
cd ptsc-chat-data
git log --all -p -- '*' | grep -iE "(_SECRET|_KEY|_TOKEN|PASSWORD)=" | grep -v "^Binary" | head -40
```

6. If a secret is in git history, use BFG Repo Cleaner or `git filter-repo` to purge:

```bash
# Install: brew install git-filter-repo
git filter-repo --path-glob '*.env' --invert-paths --force
# Then force-push (requires team lead approval)
```

---

## Gitleaks Local Check

Pre-commit hook is configured via `.pre-commit-config.yaml` at repo root.

To run manually:

```bash
# Install pre-commit: pip install pre-commit
pre-commit run gitleaks --all-files
```

To install the hook:

```bash
cd "/Users/zik/Library/Mobile Documents/com~apple~CloudDocs/[local] ORCA AI"
pre-commit install
```

---

## References

- [OWASP Secrets Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html)
- [Gitleaks docs](https://github.com/gitleaks/gitleaks)
- [Railway env var docs](https://docs.railway.app/develop/variables)
