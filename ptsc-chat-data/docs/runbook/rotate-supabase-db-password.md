# Runbook — Rotate the Supabase Postgres password (prod)

**Why:** the prod Postgres password was exposed in chat history (MEMORY §7). Rotate it before scaling pilots. This rotates the **database password** only — it does NOT touch the Supabase `anon` / `service_role` API keys (those are separate; rotate them separately only if they were also exposed).

**Who:** founder/owner (handles the secret directly). The CTO does **not** enter or print the password.

**Impact:** ~30–90s of backend DB errors during the window between resetting the password and Railway finishing the redeploy with the new value. Do it in a low-traffic window. The frontend stays up (static); only `/api/query` and other DB calls error briefly.

**Prereqs:** access to the Supabase dashboard (project `ucxtibcyfzxmehjkqive`) and the Railway dashboard (service `orca-ai`), or the `railway` CLI already authed on this Mac.

---

## Steps

### 1. Capture the current connection shape (don't change anything yet)
In **Railway → orca-ai → Variables**, open `DATABASE_URL` and note its **structure** (host, port, db name, username) — you'll rebuild the same string with the new password. Common Supabase shapes:
- Pooler (most common for serverless): `postgresql://postgres.<ref>:<PASSWORD>@aws-0-<region>.pooler.supabase.com:6543/postgres`
- Direct: `postgresql://postgres:<PASSWORD>@db.<ref>.supabase.co:5432/postgres`

> Only the `<PASSWORD>` segment changes. Keep host/port/user/db identical.

### 2. Reset the password in Supabase
**Supabase → Project Settings → Database → Database password → "Reset database password" → Generate a strong password → Copy it.**
- Use the "Generate a password" option (avoid characters that need URL-encoding; if the generated one has `@ : / ?` etc., URL-encode them in the connection string, or regenerate).
- The reset takes effect immediately → existing connections with the old password start failing. Move to step 3 right away.

### 3. Update Railway `DATABASE_URL` with the new password
Rebuild the same connection string with the new password and set it. Two ways:

**Dashboard:** Railway → orca-ai → Variables → edit `DATABASE_URL` → paste the rebuilt string → Save (Railway auto-redeploys).

**CLI (from `ptsc-chat-data/`):**
```bash
railway variables --set 'DATABASE_URL=postgresql://<user>:<NEW_PASSWORD>@<host>:<port>/<db>'
```
> ⚠️ The password may contain shell-special characters — wrap the whole value in **single quotes**. Do NOT paste the password into chat or a committed file. If it has `@`/`:`/`/`/`?`/`#`/`%`, URL-encode those in the URL (e.g. `@`→`%40`).

If there is a **separate** direct-connection var (some setups also have `DIRECT_URL` / a migrations URL), update it too.

### 4. Force a clean redeploy (so the pool reconnects with the new value)
A Variables change usually auto-redeploys. Confirm a new deployment starts; if not:
```bash
railway redeploy -y
```
The pool resilience fix (`postgres_pool` check/recycle) means stale connections are dropped, but a redeploy guarantees a clean slate.

### 5. Verify
```bash
# health (should be 200 within ~30–60s of the new deploy promoting)
curl -s https://api.orca.thegeng.com/api/health        # → {"status":"ok"}
```
Then in the app (Chrome admin session), run any normal SQL question (e.g. "Top 5 khách hàng theo doanh thu") — it must return rows (proves the backend reconnected to Postgres with the new password). Also confirm the **serving Railway deployment ID changed** (`railway status`) — not just "SUCCESS".

### 6. Confirm the old password is dead
The reset in step 2 already invalidated it. No extra action — but do **not** leave the old value in any local `.env`, note, or scrollback. Update any local `ptsc-chat-data/.env` you use for prod-connected scripts.

---

## Rollback / if something breaks
- If `/api/health` stays down or queries 500 after ~3 min: the most likely cause is a **malformed `DATABASE_URL`** (un-encoded special char in the password). Re-check the string, fix encoding, re-save → redeploy.
- You cannot "un-rotate" — if the new string is wrong, just correct it and redeploy. The DB itself is unchanged.

## Notes
- This does **not** affect the Supabase `anon`/`service_role` keys, the `SUPABASE_ANON_KEY`, or `APP_API_KEY`. If any of those were also exposed, rotate them in Supabase → API settings and update the matching Railway vars (separate runbook).
- The RLS hook + pool-check stay in effect; no code change needed for the rotation.
- After rotation, note the date in MEMORY (the password-exposure debt item can then be marked closed).
