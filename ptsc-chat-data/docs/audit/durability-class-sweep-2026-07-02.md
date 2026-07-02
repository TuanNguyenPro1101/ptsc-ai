# Durability class sweep — prod (`v7-fast-track`) — 2026-07-02

**Class:** tenant/user/org-authored data persisted to **container-local storage**
(SQLite `DB_PATH` *or* the filesystem) with no Postgres path → **wiped on every Railway
deploy** (prod has `DATA_CONNECTOR=postgres` and **no persistent volume**). Precedent:
`chat_sessions` (fixed → `public.chat_sessions`).

**Method:** audited a git worktree pinned to `origin/v7-fast-track` @ `0207437` (NOT a
feature branch — a branch audit masked one of these because moat M1 "fixes"
`tenant_overrides` there). Sonnet finder + independent CTO verification of every
load-bearing claim (grep/read + live `railway variable list`: `DATA_CONNECTOR`,
`OPERATIONS_STORE`, `LEARNING_STORE` all `postgres`; `CONVERSATION_STORE=redis`).
This file is the **baseline for the next durability audit** — re-check deltas against it,
don't re-sweep the DURABLE/MOOT rows.

## Blast radius — authoritative data that does NOT survive a prod deploy

| # | Writer (`file:line`) | Data | Mechanism | Class | Reachability |
|---|---|---|---|---|---|
| 1 | `tenant_overrides.py:save_override_payload` via `definitions_store.py:142` (`PATCH /api/orgs/current/definitions`) | Per-org KPI formula + column label/description overrides | FS YAML (`TENANT_OVERRIDE_DIR`, gitignored, runtime-created) | **EPHEMERAL-BUG** | admin-only, **FE unwired** (no component calls `updateCurrentOrgDefinitions`) → direct-API-only, pre-pilot-idle |
| 2 | `routers/users.py:38` (`GET/POST /api/users/me/unsubscribe`) | `org_members.marketing_opt_in` (CAN-SPAM one-click opt-out) | SQLite (`sqlite3.connect(DB_PATH)`) — **and the column did not exist in Postgres `org_members` at all** | **EPHEMERAL-BUG (compounding)** | public (signed-token), but only fires on an unsubscribe click; **no marketing email is sent on prod yet** |
| 3 | `jobs/email_lifecycle.py:_orgs_due_today` | reads `org_members.marketing_opt_in` | SQLite, no Postgres branch, SQLite-specific date SQL | **LATENT** | **dormant** — no `INNGEST_SIGNING_KEY`, not mounted; only `send_welcome()` is live and it never reads this |

Everything else verified **DURABLE** (≈20 stores via `acquire()`/`acquire_public()` →
`public.*`: `org_store`, `document_store`, `artifact_store`, `org_memory_store`,
`operational_store`, `feature_settings_store`, `dashboard_summary_store`,
`user_memory_store`, `import_mapping_store`, `activation`, …), **MOOT** (SQLite/FS path
gated off on Postgres: `semantic_overrides._legacy_store_enabled`, `trial_workspace`,
few-shot/semantic-SQL caches, dead `connectors/excel.py`), or **EPHEMERAL-OK**
(transient/derived, re-derivable: import staging under `tempfile.TemporaryDirectory`,
LLM/trace/query-diagnostic JSONL logs, the shared read-only demo-seed bootstrap).

## Fix applied (this change — `fix/prod-durability-2026-07-02`)

**WS-B — marketing opt-out durability (bug #2 + latent #3):**
- `org_store.ensure_org_tables_postgres`: `ADD COLUMN IF NOT EXISTS marketing_opt_in
  INTEGER NOT NULL DEFAULT 1` on `public.org_members` (runtime-ensure is how all
  `org_*` Postgres columns are added — no new numbered migration needed; SQLite already
  had it via migration 372, now also mirrored in `ensure_org_tables_sqlite`).
- New dual-dialect `org_store.set_marketing_opt_in(org_id, user_id, opt_in) -> rows`;
  `routers/users.py` unsubscribe now calls it (was a bare SQLite write). Durable on
  Postgres; still 404s for a genuinely unknown member.
- `jobs/email_lifecycle.run_daily`: **fail-loud guard** — raises on the Postgres
  connector rather than reading an empty SQLite file and emailing opted-out users. The
  full Postgres port is **signal-gated** to when marketing email (Inngest) is enabled.

**WS-A — `tenant_overrides` (bug #1): observability + M1 gate, NOT a durable rewrite.**
- `save_override_payload` now logs a `tenant_override_ephemeral_write` warning + Sentry
  message when writing on the Postgres connector (a boot-time check is useless — the
  ephemeral dir is always empty at boot). The durable fix is **moat M1** (migrate
  `formula_expression` into `org_memory`/Postgres); **promotion trigger: a pilot admin
  edits a definition.**

**Acceptance:** `tests/backend/test_marketing_opt_in_durability.py` — SQLite store +
endpoint rewire (200 flips opt-in, 404 unknown), both fail-loud guards, and a
Postgres-lane test proving the opt-out **survives a pool reset** (the deploy proxy).

## Still open (tracked, gated — not built ahead of signal)
- **bug #1** durable fix = moat M1 (trigger: pilot admin edits a definition).
- **latent #3** email_lifecycle Postgres port (trigger: marketing email / Inngest enabled).
