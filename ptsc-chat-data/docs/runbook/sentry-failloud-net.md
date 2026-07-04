# Sentry "fail-loud" net — runbook

> Purpose: when something goes wrong on prod, **you find out before the customer
> reports it.** This documents what the app captures into Sentry, how a captured
> event becomes a human alert, the one structural gap that made the net *silent*,
> and how to verify the whole loop with `sentry-cli`.
>
> Verified live 2026-06-17 (CTO). Everything below was checked against the real
> prod Sentry project, not assumed.

## Real Sentry coordinates (verified)

| | Value |
|---|---|
| Org | `the-geng` |
| **Project (backend)** | **`python-fastapi`** (id `4511411389792256`) — *not* `orca-backend`; that name in older docs was aspirational |
| Ingest host | `o4511411374325760.ingest.us.sentry.io` |
| DSN | set on Railway service `orca-ai` as `SENTRY_DSN` (95 chars). **Confirmed present** → `sentry_sdk.init` runs in prod. Empty in local/CI → Sentry inert there (by design). |
| SDK wiring | [backend/main.py](../../backend/main.py) (init gated on `settings.SENTRY_DSN`; FastAPI/Starlette integrations; tags every event with `org_id` + sets user) |

There is currently **one** Sentry project (no separate `orca-frontend`). The FE
`VITE_SENTRY_DSN` path exists in code but no FE project is provisioned yet.

## What fires into the net

| Signal | Source | Level | → Sentry priority | Pages today? |
|---|---|---|---|---|
| Unhandled exceptions | `main.py` global handler (`capture_exception`) | `error` | **high** | ✅ yes |
| **heavy_leak** (non-heavy tenant SQL touches a heavy-only table) | [`_warn_if_heavy_leak`](../../backend/sql_engine.py) | **`error`** (tag `alert_class=heavy_leak`) | **high** | ✅ yes *(after 2026-06-17 fix)* |
| **deterministic_builder_failed** (a deterministic builder's SQL raised a schema/dialect error → silent LLM fallback) | [`_warn_if_deterministic_builder_failed`](../../backend/sql_engine.py) | **`error`** (tag `alert_class=deterministic_builder_failed`) | **high** | ✅ yes |
| Workspace import failure | [`_capture_import_warning`](../../backend/routers/orgs.py) (tag `surface=workspace_import`) | `warning` | medium | ❌ **no** — see gap below |

`heavy_leak` is the observability half of the "heavy-first" bug class (see
[../audit/heavy-first-default-class-2026-06-14.md](../audit/heavy-first-default-class-2026-06-14.md)).
It is **detection only — it never raises into the query path.**

`deterministic_builder_failed` is the **runtime** half of the "SQLite-valid /
Postgres-invalid builder SQL" class (the #4 DIO ORDER-BY-alias bug). A deterministic
builder is meant to emit dialect-safe SQL for both engines; when its SQL raises a
schema/dialect error at execution the pipeline silently falls back to the LLM path
(only a buried `schema_mismatch` in `correction_reasons`). This signal makes that
degradation loud the first time a real user hits it. Its **CI complement** is
`tests/backend/test_postgres_sql_path.py::test_nonheavy_deterministic_builders_run_on_postgres`,
which executes every deterministic builder on real Postgres pre-merge — the two
together mirror the heavy_leak net (CI guard + runtime Sentry). Detection only —
never raises; the LLM fallback is unchanged. Note it can also fire on tenant-schema
drift (a builder assuming a column the tenant's import lacks) — still worth a look.

## The structural gap (and why it mattered)

The only alert rule on the project is the Sentry default:

> **"Send a notification for high priority issues"** → email to *IssueOwners*
> (fallthrough *ActiveMembers*). Fires on `New/ExistingHighPriorityIssue` only.

Sentry assigns priority from level: **`error` → high, `warning` → medium/low.**
So an event captured at `level="warning"` lands as **`medium`** and the
high-priority-only rule **never emails anyone.**

**Proof (2026-06-17):** a tagged self-test event sent at `level="warning"`
(`alert_class=heavy_leak`, `selftest=true`) indexed as **`priority=medium`** —
event title `orca-failloud-selftest: simulated heavy_leak …`. It would not have
paged. (Safe to resolve/delete that issue in the Sentry UI.)

This meant the two purpose-built fail-loud signals (heavy_leak, import failure)
were captured but **silent at the human layer** — the opposite of "fail loud".

## Triage snapshot (2026-06-17)

Pulled all 27 issues with `lastSeen`. **Nothing was live** — newest error was
`2026-06-14 12:48–12:52`, a single ~4-minute boot incident (DB pool unreachable at
startup → crash-loop → self-recovered; the high-priority rule *did* email then,
`lastTriggered 2026-06-14T12:51`). Everything else was 3–4 weeks stale, and several
were **already fixed in current code** (`record_rag_turn` method exists; psycopg
`prepare_threshold=None` + pool `check`/`max_idle` wired; activation/user_memory
migrations shipped). The alarming-looking `Unknown industry template 'heavy_industry'
×33` last fired **2026-05-20** → stale, not a live provisioning break. **All 27 were
bulk-resolved** → clean baseline (a recurrence auto-reopens as a regression).

## What was done (2026-06-17)

- **heavy_leak escalated `warning` → `error`** + `alert_class=heavy_leak` tag
  ([`_warn_if_heavy_leak`](../../backend/sql_engine.py)). Now lands `high` → fires
  the existing rule → emails on-call. No cache bump (pure observability). Logger
  stays `warning` (local grep severity unchanged). *(No dedicated heavy_leak alert
  rule needed — error→high is already covered by the default rule.)*
- **`before_send` noise filter** ([main.py](../../backend/main.py)) — was a
  pass-through `lambda`; now drops expected benign noise (expired-JWT auth errors)
  so they never page or burn quota. Defensive: any unexpected event shape is KEPT.
- **Bulk-resolved all 27 stale issues** → 0 unresolved.
- **Created issue alert "Workspace import failure (repeated)"** (`alerts:write`):
  tag `surface=workspace_import`, `>3 events / 1h`, `environment=production`, email.
  Page-without-spam for the #1 pilot risk (onboarding import; 5 prior incidents).

## What still needs YOU (Sentry UI)

1. **Wire the spike alert's action.** The metric alert *"Number of errors above 3
   over past 10 minutes"* exists but has **no action** (dead config — also the source
   of the old "Critical: events >3" noise). Add an email/Telegram action (Alerts →
   that rule → Add Action), **or delete it** — it's largely redundant with the
   per-issue rule. (API PUT 404s on the action target; the UI member-picker resolves
   it correctly.)
2. **Confirm the email reaches you.** The default rule notifies *IssueOwners →
   ActiveMembers*; it emailed during the 06-14 incident, so the path works — but
   consider a direct target / Telegram/Slack integration for true "loud".
3. **Delete the `orca-failloud-selftest` issue** (already resolved; safe to delete).

## Verify the loop (sentry-cli)

`sentry-cli` 3.5.1 is installed and authed (org `the-geng`, token in
`~/.sentryclirc`). The token has `alerts:read`/`event:read`/`project:write` but
**not** `alerts:write` (cannot create alert rules from CLI — UI only).

```bash
sentry-cli info                          # confirm org/project/auth
sentry-cli projects list                 # confirm python-fastapi exists

# List the alert rules (token-guarded — never echo the token)
ST=$(python3 -c "import configparser,os;c=configparser.ConfigParser();c.read(os.path.expanduser('~/.sentryclirc'));print(c.get('auth','token'))")
curl -s -H "Authorization: Bearer $ST" \
  https://sentry.io/api/0/projects/the-geng/python-fastapi/rules/ | python3 -m json.tool

# Recent issues (statsPeriod max = 14d). Look for level/priority.
curl -s -H "Authorization: Bearer $ST" \
  "https://sentry.io/api/0/projects/the-geng/python-fastapi/issues/?statsPeriod=14d&query=" | python3 -m json.tool

# Send a self-test event end-to-end (DSN from Railway, never printed):
export SENTRY_DSN=$(railway variables --service orca-ai --json | python3 -c "import sys,json;print(json.load(sys.stdin)['SENTRY_DSN'])")
sentry-cli send-event -m "orca-failloud-selftest" -l error -t alert_class:heavy_leak -t selftest:true
unset SENTRY_DSN
# then confirm it pages (email) and shows priority=high in the UI.
```

> ⚠️ A `level=error` self-test **will fire the real alert email.** Use `-l warning`
> if you only want to verify ingest without paging.

## Related code

- `backend/main.py` — Sentry init + `capture_exception` + `org_id`/user tagging
- `backend/sql_engine.py` `_warn_if_heavy_leak` / `detect_heavy_leak` — the heavy-leak net
- `backend/sql_engine.py` `_warn_if_deterministic_builder_failed` — the builder-failure net
- `backend/routers/orgs.py` `_capture_import_warning` — import-failure net
- `backend/config.py` — `SENTRY_DSN` / `SENTRY_ENVIRONMENT` / `SENTRY_TRACES_SAMPLE_RATE`
- Tests: `tests/backend/test_heavy_leak_detector.py`,
  `test_heavy_leak_observability_paths.py`, `test_no_heavy_leak_nonheavy.py`,
  `test_deterministic_builder_failure_observability.py`
