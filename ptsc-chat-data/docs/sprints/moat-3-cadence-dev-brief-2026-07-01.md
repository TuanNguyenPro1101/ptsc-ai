# Dev brief — Moat #3 (recurring artifact cadence), commits 2–6

**Target branch:** `feature/moat-stack-2026-06` (continue from commit `8afeec3`). **NOT `v7-fast-track`.**
v7 auto-deploys to prod; this branch does not. CTO re-runs full gates on this branch and decides the merge
into v7 (AGENTS.md §5b.0). Do not push to v7.

**Base state:** commit 1 (data-model foundation) is **shipped** at `8afeec3`. This brief covers the rest.

**Spec (read first):** [moat-stack-2-3-spec-2026-06-30.md](moat-stack-2-3-spec-2026-06-30.md) §"MOAT #3". This brief
grounds that spec against real v7 with exact file anchors, and re-sequences the commit plan into three
workstreams by dependency (A cadence spine, B investigation harvest, C docs). The spec's commit numbers are
cross-referenced so the mapping is traceable.

---

## ⚠️ PREREQUISITE for Brian (before handoff)

Both branches the dev needs are **local-only on the CTO Mac** — push them to origin first:

```bash
# from /Users/zik/ORCA
git push -u origin feature/moat-stack-2026-06          # this work (has commit 1 = 8afeec3)
git push -u origin feature/brief5-investigation-2026-06 # PR#2 source for workstream B (@263a934)
```

Without this the dev cannot check out either branch. The dev should work in a **fresh clone** (not the iCloud
copy) — see "Environment" below.

---

## What's already built (commit 1 = `8afeec3`)

The dev builds on this; do **not** redo it.

- **Tables** (`backend/artifact_store.py`, both dialects; `infra/postgres/init/025_artifact_series.sql`;
  `sqlite_migrations._m035_artifact_series`):
  - `artifact_series(id, tenant_id, kind, title, frequency, enabled, owner_user_id, config_json, created_at, updated_at)`
    — a recurring, durable deliverable. `kind ∈ {board_pack, monthly_close, data_health}`, `frequency ∈ {monthly, quarterly}`.
  - `artifact_series_run(id, series_id, tenant_id, period_key, artifact_id, status, data_as_of, batch_id, error, created_at)`
    — the **per-period idempotency ledger**, `UNIQUE(series_id, period_key)`, `status ∈ {pending, saved, failed, degraded}`.
- **Enums extended:** `ARTIFACT_TYPES += board_pack, monthly_close`; `ARTIFACT_STATUSES += degraded`. The
  Postgres `artifacts` CHECK auto-migrates on process boot via the `_ensure_pg_tables` DO-block.
- **Store API** (import from `artifact_store`):
  - `create_series(*, kind, title, frequency="monthly", enabled=False, owner_user_id="", config=None, tenant_id=None) -> dict`
  - `get_series(series_id, *, tenant_id=None) -> dict | None`
  - `find_series_run_for_period(*, series_id, period_key) -> dict | None`  ← the idempotency primitive
  - `create_series_run(*, series_id, period_key, tenant_id=None, batch_id="") -> dict`  (raises on the UNIQUE)
  - `finalize_series_run(*, run_id, status, artifact_id=None, data_as_of=None, error=None) -> None`
- **Registered** in `backend/control_plane_tables.py` (`CONTROL_PLANE_TABLES`) per ADR-019.
- **Missing on purpose (add when its consumer lands):** `list_series(enabled_only=...)` — the cron in A2 is its
  first caller; add it in `artifact_store.py` alongside `get_series` when you write A2.

---

## Non-negotiable invariants (violating any of these fails nghiệm-thu)

1. **Fail-loud finalize gate.** A run that cannot be trusted (missing rows / stale data / no `data_as_of`)
   MUST finalize as `degraded` with a held artifact (`status='degraded'` + a reason in `error`) and must
   **NEVER** be marked `saved` or sent. Clean → `saved`. This is the core of the moat — degrade loudly, never
   ship a wrong number. Model it on `briefing_engine.detect_anomalies` (`backend/briefing_engine.py:312`),
   which today only *annotates* — for series you elevate it to *block*.
2. **No LLM numbers, ever.** Every figure in an artifact comes from deterministic SQL:
   `briefing_defaults.METRIC_SPECS` (`backend/briefing_defaults.py:73`) for KPI snapshots, or
   `agents/investigation.py`'s variance/contributor SQL. The digit-gate is inherited — do not let a prompt emit
   a number. (This is the same discipline as the AI dashboard summary; see MEMORY.md.)
3. **Dual-dialect + control-plane (ADR-019).** Any new table → add to `CONTROL_PLANE_TABLES`, create in BOTH
   `artifact_store._ensure_artifact_tables_sqlite` + `_PG_TABLES_SQL`, add a numbered `sqlite_migrations`
   entry + `infra/postgres/init/*.sql`, and access via `acquire_public` with `public.`-qualified SQL. (Commits
   2–6 likely add **no** new tables — the ledger already exists — but if you do, this applies.)
4. **Flag-off pilot safety.** `ARTIFACT_SERIES_ENABLED = False` (default). No scheduler auto-runs, no auto-send.
   The only pilot-exposed surface is `POST …/preview` (dry-run — generates in memory, **never persists or
   sends**). Auto-send stays gated post-pilot.
5. **Cache: NO bump.** The artifact/series path does not route through the query-result cache. Do not touch
   `CACHE_KEY_VERSION`.
6. **Template-awareness (heavy-first class).** Do not hardcode heavy_industry metrics/tables. Series metrics
   come from `briefing_defaults` which is already industry-scoped
   (`default_metric_names_for_industry`, `:472`). If you touch metric selection, keep it template-scoped. See
   the "heavy-first default" known-bug class in CLAUDE.md.
7. **PG fresh-volume lane is mandatory** for any commit touching store code, DDL, or prod-executed SQL
   (A1, A2, B1). Run it the way CI does — `.env` aside + `docker compose down -v` (fresh volume) — a stale
   local Postgres volume hides bootstrap bugs. See "Gates" below.
8. **Commit discipline.** Logical commits, one concern each. Never `--no-verify`, never amend, never
   force-push. End every commit message with `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`. Do not
   touch Stripe files.

---

## Workstream A — Cadence spine (the moat core; do in order)

### A1 · Board-pack engine + fail-loud finalize gate  *(spec commit 3)*

**Goal:** given a `(series, period_key)`, deterministically assemble a `board_pack`/`monthly_close` artifact and
finalize the run through the fail-loud gate.

**New file:** `backend/briefing_artifact_engine.py`.

**Build it from these existing parts (reuse, don't reinvent):**
- Numbers/snapshots: `briefing_defaults.METRIC_SPECS` + `render_sql` (`:501`) + window helpers
  (`window_for_data_as_of` `:492`, `shift_window` `:480`).
- Formatting + anomaly logic: `briefing_engine._format_value` (`:170`), `_coerce_numeric` (`:208`),
  `_delta_pct` (`:228`), `detect_anomalies` (`:312`), `_kpi_table_markdown` (`:392`).
- Persistence: `artifact_store.create_artifact(type=series["kind"], …)` then
  `finalize_series_run(run_id, status, artifact_id, data_as_of, error)`.

**Flow:**
1. `run = find_series_run_for_period(series_id, period_key) or create_series_run(...)` — idempotent; if an
   existing run is already `saved`/`degraded`, return it (no regeneration).
2. Pull the KPI snapshot for the period via `METRIC_SPECS` SQL (deterministic).
3. **Fail-loud gate:** compute degrade conditions — no `data_as_of`, stale beyond
   `stale_threshold_days_for_industry` (`:476`), or missing required rows. If degraded →
   `create_artifact(status="degraded", …reason…)` + `finalize_series_run(status="degraded", error=<reason>)`.
   **Return without sending.**
4. Clean → assemble artifact content (KPI table + anomalies markdown), `create_artifact(status="saved")`,
   `finalize_series_run(status="saved", artifact_id=…, data_as_of=…)`.
5. **Lineage:** `data_as_of` = min across sources; `batch_id` from `fna_import_batches` **guarded on table
   existence** (missing table → soft gap in lineage, NOT a degrade).

**DoD / tests** (`tests/backend/test_briefing_artifact_engine.py`):
- Clean period → `status='saved'`, artifact created, numbers match `METRIC_SPECS` (no LLM).
- Stale / missing-rows / no-as-of period → `status='degraded'`, held artifact with reason, **never saved**.
- Re-run same `(series, period)` → same run, no duplicate artifact (idempotent).
- **PG fresh-vol lane green.**

### A2 · API (series CRUD + preview) + cron (flag off)  *(spec commit 4)*

**Files:** `backend/routers/artifacts.py` (prefix `/api/artifacts`, existing member/admin gates at `:23`),
`backend/routers/internal.py` (cron home), `backend/config.py` (flag).

- **`config.py`:** add `ARTIFACT_SERIES_ENABLED: bool = False` in the `ENABLE_*` block (~L42–110).
- **Series CRUD** (admin-only — mirror `routers/org_memory.py`'s `_require_admin`): create/list/get/patch(enable-
  disable)/delete series. Add `list_series` to `artifact_store` here (see "Missing on purpose" above).
- **`POST /api/artifacts/series/{id}/preview`** — dry-run: call the A1 engine in a mode that assembles the
  artifact **in memory and returns it without `create_artifact`/`finalize_series_run`**. Assert in tests that
  the artifact count and the ledger are unchanged after a preview.
- **Cron** in `internal.py`: iterate `list_series(enabled_only=True)` across tenants, run due periods via the
  A1 engine — the whole body **gated by `settings.ARTIFACT_SERIES_ENABLED`** (default False → no-op). No
  auto-send in this commit.

**DoD / tests:** member→403 on series CRUD; preview leaves artifact count + ledger unchanged; cron is a no-op
when the flag is off; **PG fresh-vol lane green** (endpoints hit the store on PG).

### A3 · Frontend (recurring series UI + degraded badge + preview)  *(spec commit 5)*

**Files:** `frontend/src/components/ArtifactsPanel.tsx` + `WorkspaceHub.tsx` (add a "Định kỳ" / recurring
section), `api.ts`, `types.ts`. **Mirror `BriefingsPanel.tsx`** — the existing cadence UI (schedule list,
enable toggle, history) is the pattern to copy. Show a **degraded badge** on held runs; wire the **preview**
button to the A2 endpoint. Admin/role-gated (reuse the panel's existing gating).

**DoD:** `npm run test:run` green (add `ArtifactsPanel` series cases), `npm run build` clean. VN copy.

---

## Workstream B — Investigation harvest (independent; parallelizable)  *(spec commit 2)*

**Goal:** upgrade the Investigation agent with single-hop driver-decomposition + evidence, **without** breaking
its current deterministic, degrade-safe behavior.

**Source (port, don't rewrite):** branch `feature/brief5-investigation-2026-06` @ `263a934`
("driver-decomposition + evidence modules — pure, PG-safe via injected runner"). Port the two **pure** modules
(`investigation_decomposition` + `investigation_evidence`) — they take an injected SQL runner, so they're
dialect-agnostic.

**Rewire target:** `backend/agents/investigation.py` (already dual-dialect: `_connect_postgres` `:36`,
`run_investigation` `:370`, `run_and_create_artifact` `:458`, `content_json={…}` `:504`).
- **Single-hop only** — no multi-hop chains.
- Reuse the agent's existing `_connect_postgres`/query helpers as the injected runner.
- **Degrade-safe:** wrap the new enrichment in `try/except` → set `degraded=True`, keep the variance baseline
  intact, and **do not** set a hard `error`. A failed enrichment must never break the base investigation.
- **Preserve existing artifact content keys** (`content_json` at `:504`) — `test_agents.py` and the
  investigation tests assert them. Add new keys; don't rename old ones.

**DoD / tests:** existing investigation/agent tests still green; new decomposition + evidence unit tests;
enrichment-failure test proves the base investigation still returns (degraded, no error); no LLM numbers;
**PG fresh-vol lane green.**

---

## Workstream C — Docs + ADR  *(spec commit 6)*

- Tick the spec commit-plan checkboxes as each lands.
- Add **ADR-020** (recurring-artifact cadence: the series/run model, period-key idempotency, why it's separate
  from `briefing_*` — cite commit 1's reconciliation note).
- Update CLAUDE.md "Current State" (one line) + MEMORY.md if a reusable lesson emerges.
- No code in this commit.

---

## Gates (run per commit; all must be green before the CTO nghiệm-thu)

```bash
cd ptsc-chat-data
.venv/bin/ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402   # 0
.venv/bin/python -m pytest tests/backend -q                                        # backend, no new fails
# PG fresh-volume lane — MANDATORY for A1/A2/B1 (store/DDL/PG SQL):
mv .env .env.bak && docker compose down -v && docker compose up -d postgres --wait
DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai .venv/bin/python -m pytest tests/backend -m postgres -q
mv .env.bak .env                                                                   # restore
.venv/bin/python scripts/verify_demo_9q_local.py --connector sqlite                # 9/9
.venv/bin/python scripts/check_schema_sync.py --all                                # clean
cd frontend && npm run test:run && npm run build                                   # A3 only
```

- **No `CACHE_KEY_VERSION` bump** anywhere in #3.
- The PG lane baseline after commit 1 is **100 passed** — keep it ≥100 (add PG-marked tests for new store/SQL
  paths, as commit 1 did).

## Environment (for the dev)

- Fresh clone of the repo; `cd ptsc-chat-data`; create `.venv` from `requirements.txt` (needs
  `sqlglot==25.34.1`). Do NOT use the CTO's iCloud working copy.
- Local Postgres = dockerized `ptsc-postgres` (`pgvector/pgvector:pg16`), `postgresql://ptsc:ptsc@localhost:5432/ptsc_ai`.
- Local backend runbook + gotchas: [docs/runbook/local-dev-mac.md](../runbook/local-dev-mac.md).

## Definition of Done (whole #3)

All of A + B + C committed on `feature/moat-stack-2026-06`, every per-commit gate green (incl. PG fresh-vol),
**flag OFF verified** (cron no-op, preview never persists), **fail-loud gate proven** (degraded holds a marked
artifact, never sends), **no-LLM-numbers proven**, demo 9/9. Then hand back to the CTO for nghiệm-thu + the
v7 merge decision — the dev does **not** merge to v7.
