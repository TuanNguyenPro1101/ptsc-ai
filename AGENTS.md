# AGENTS.md — Guide for AI Coding Agents

> For: Cursor, Copilot, Codex, Gemini, and any other AI coding agent working in this repo.
> Claude Code has its own CLAUDE.md with more context — read both if you use Claude.

---

## 0. Read before doing anything

Required order:

1. `README.md` — stack overview, quick start, endpoints
2. `AGENTS.md` (this file) — principles + per-role scope
3. `CLAUDE.md` — critical rules, cascade points, current state
4. `MEMORY.md` — collective engineering memory: gotchas, known failure patterns, locked decisions, recent learnings. **Read §2 (Constraints), §3 (Known Failure Patterns), §8 (Anti-patterns) before touching planner/SQL/RAG/tenant code** — these are the things agents repeatedly forget and that have caused recurring bugs.

If you have not read all four, **stop**. Do not start any task.

**Before changing the query/insight/chart path**, also read `ptsc-chat-data/docs/ORCA_E2E_PIPELINE.md` (the request→response map derived from source). A recurring lesson: a fix at the component layer (`heuristic_plan` / `build_deterministic_sql` / `_has_declared_metric_unit`) can PASS while the real pipeline `run_pipeline` (LLM planner + validate/correct loop + insight/fusion) still FAILs — **always verify through the real `/api/query`**, and never monkeypatch the very function you suspect is buggy in a test (it hides the bug, keeping CI green while prod is red).

> Important cascade note (see MEMORY.md §3): the pipeline was built heavy_industry-first. When fixing for a non-heavy template (`commerce_logistics`, `real_estate_services`, `mechanical_manufacturing`), audit ALL the SQL-generation layers (metric catalog → prompt → deterministic builders → QUERY_COMPILER → LLM), not just the prompt. To repro RAG/intent you must set `ENABLE_RAG=true` (local default is false).

> Local/prod setup note (Mac): local manual testing currently uses the frontend at `http://localhost:5173` pointing at the backend `http://localhost:8010/api`, header-mode auth (`VITE_AUTH_ENABLED=false`), user `codex@local`, org `default`, role `Admin`, default template **heavy_industry + mock/sample data**. Do not confuse this with prod: Railway/Vercel use Supabase JWT, `DATA_CONNECTOR=postgres`, real tenants keyed by `orgs.industry` (which may be mechanical/manufacturing), not heavy by default. To test RAG/Web Fusion locally you must enable the matching flags (`ENABLE_RAG=true`, `WEB_FUSION_ENABLED=true` + allowlist).

---

## 1. Declare your role

At the start of every task, state clearly:

```
Role: <BE | FE | QA | DevOps | PM | BA | Designer>
Task: <one-line description>
Files in scope: <list of files/dirs you expect to edit>
```

If a task requires touching a file outside your role's scope → **ask first**.

---

## 2. Working principles (mandatory for every role)

### 2.1 Think before coding
Before implementing anything non-trivial:
- State your assumptions explicitly
- If there are multiple interpretations, present them all — don't pick silently
- If you're unsure, **ask** — don't guess

### 2.2 Simplicity first — write only the code that solves the problem
- No features beyond what was asked
- No abstractions for single-use code
- If 50 lines suffice, don't write 200
- Ask yourself: "would a senior engineer call this over-engineered?" → If yes, simplify

### 2.3 Surgical changes — touch only what you must
- Don't improve adjacent code, don't reformat, don't refactor things that work
- Match the existing style even if you'd do it differently
- See unrelated dead code → note it for the owner, **do not delete it**
- Every changed line must trace directly back to the requirement

### 2.4 Definition of done — run the tests before reporting done
- "Fix the bug" = write a test that reproduces it, then make it pass
- The baseline test suite must be green before you submit:
  ```bash
  cd ptsc-chat-data
  ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402   # lint — MATCH CI SCOPE: backend/ alone misses an F-code in tests/ or scripts/ that CI will catch (PR #21 lesson)
  pytest tests/backend -q                 # ~1676 pass / 33 skip baseline (SQLite-only; needs sqlglot==25.34.1)
  cd frontend && npm run test:run         # ~181 pass baseline
  python scripts/verify_demo_9q_local.py  # 9/9 PASS (heavy regression)
  python scripts/check_schema_sync.py --all   # 4-template drift guard
  python scripts/eval_sql_accuracy.py --strict # SQL accuracy + non-heavy deterministic_rate
  ```
  (Baselines drift as the suite grows — treat them as a floor that must not decrease; CLAUDE.md "Current State" has the live numbers.)
- **If you touch SQL that runs on prod** (deterministic builders, `briefing_defaults.py`, `sql_dialect.py`/`_adapt_sql`): also run the **Postgres lane**, because the default suite is SQLite-only and hides Postgres-only bugs (e.g. `round(double precision, integer)`):
  ```bash
  docker compose down -v          # fresh volume — see §5b.9 lesson 2 (a cached volume hides init bugs)
  docker compose up -d postgres
  DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai pytest tests/backend -m postgres -q
  ```
  The lane auto-skips without Docker. Details: `docs/TESTING.md`.
- **If you touch a multi-tenant Postgres read/schema path** (a control-plane store, tenant provisioning, `search_path`, a new durable store): control-plane tables live ONLY in `public`, tenant-scoped by `tenant_id` — use `postgres_pool.acquire_public` + qualify `public.<table>`, and add the table to `backend/control_plane_tables.py` (ADR-019). **Before merge, run the shadow detector/sweep dry-run on prod-like data** (`python scripts/sweep_control_plane_shadows.py` — report mode) so you SEE which tenants/tables a change would touch. A fix that changes *where* data is read MUST handle *where the data currently lives* in the same change — never strand it in a now-unread schema (the PR #11–18 lesson). **Dual-dialect stores** (the same SQL string runs on SQLite *and* Postgres, e.g. `document_store`) CANNOT be `public.`-qualified — it breaks SQLite; instead route every connection through a helper that pins `public` on Postgres / no-ops on SQLite (`document_store._connect`), and only `public.`-qualify single-dialect `*_postgres` functions. The CI guard's qualification exemption is *earned per-function* (a file is exempt only if it declares the pin AND has zero functions opening an unpinned bare `acquire()`), so a mixed file still fails (PR #20). **If `LEARNING_STORE`/`OPERATIONS_STORE`/any store can be flipped to Postgres, its tables MUST be in `control_plane_tables.py` first** — a flag-off Postgres store is still one flip from a shadow no guard watches.
- **If you add or rename a KPI / deterministic-builder output alias:** grep `metric_family_for_column` ([backend/units.py](ptsc-chat-data/backend/units.py)) for the new name and confirm it lands in the right family (RATIO / CURRENCY / PERCENTAGE) — an alias that misses the family sets renders the *right number with the wrong unit* (bare count, or a missing `%`). This display class has recurred 3× (OEE `T0-1`, `otd_pct`, rate-cards), it is the most partner-visible failure, and **no structural guard catches the next one** — the grep is the guard.
- **If you add or change a surface that shows a NUMBER to the user** (chat, dashboard card, investigation, briefing, a `*_health`/artifact, or any new agent): add a section to [tests/backend/test_number_integrity_contract.py](ptsc-chat-data/tests/backend/test_number_integrity_contract.py) that drives the *real* surface and asserts it **ABSTAINS** — returns an honest no-data/unsupported state, never a fabricated number — on each applicable degenerate input (unknown/unsupported metric · empty window · no prior baseline · all-NULL value column · missing template column), AND emits a real number on valid input (guard against over-abstaining). This contract is the fail-CLOSED sibling of the `_warn_if_deterministic_builder_failed` fail-LOUD net; every pre-pilot audit round kept hand-finding the *same* fail-open on a new surface (chat → investigation/briefing/activation) because the fail-closed lesson lived only in one path. A new number-emitting surface without a contract section is an incomplete change. See `docs/audit/number-integrity-contract-brief-2026-07-06.md` and the memory note `project_control_plane_number_integrity`.
- **If you edit `TEMPLATE_KPI_KEYWORDS`** ([backend/planner_intent.py](ptsc-chat-data/backend/planner_intent.py)): run the sibling-routing probe — for each KPI in the touched template, drive `heuristic_plan → build_deterministic_sql` and assert the emitted `FROM <table>` is correct across the *sibling* bank (tồn kho / công nợ / WIP / defect / revenue). List-order keyword matching + `plan.kpis[0]` dispatch means a new broad pattern can silently hijack a sibling to the wrong (still-mechanical) table → wrong numbers, no error, and the `heavy_leak` detector is structurally blind to it (all-mechanical tables). This is the 2026-05-28 `sales_revenue`-pattern incident (MEMORY §10).

---

## 3. Ask first — mandatory gate

Before you start coding, you **must ask** if the task touches:

| Danger zone | Why you must ask |
|---|---|
| `ptsc_demo.db` | Demo DB is frozen — reseeding breaks the scripts |
| `backend/cache.py` → `CACHE_KEY_VERSION` | Stale cache hides bugs |
| `backend/semantic.py` → `ALLOWED_TABLES`, `SCHEMA_DDL` | The SQL validator will trip |
| Any file in `backend/prompts/` | A prompt change affects all output |
| `templates/*/schema.sql` or `metrics.yml` | Cascades into mock_data + semantic + migrations |
| `infra/postgres/init/*.sql` (prod) + `backend/sqlite_migrations.py` (local) | Migration order has dependencies; per-tenant `orgs.industry` model — no UNION ALL across templates |
| Planner SQL paths for non-heavy templates (`metric_registry`, `metadata_registry`/QUERY_COMPILER, `planner_sql.py`, `prompts/sql.py`) | Heavy_industry is hardcoded — a wrong fix breaks other templates (see MEMORY.md §3) |
| Adding a new dependency (pip/npm) | Bundle/prod impact must be reviewed |
| Deleting a file or renaming a module | The import chain can break |
| Enabling an LLM-surface flag (`WEB_SEARCH_AGENT_ENABLED`, `WEB_FUSION_ENABLED`, `ENABLE_QUERY_DECOMPOSITION`, `ENABLE_SEMANTIC_SQL_CACHE`, `RAG_LLM_RERANKER_ENABLED`, `ENABLE_FEWSHOT_RETRIEVAL`, auto-email briefings) | Deliberately off for pilot — check [docs/llm-surface-matrix.md](ptsc-chat-data/docs/llm-surface-matrix.md) claim ledger before flipping; "we have it" ≠ "turn it on" |

If the task touches any of the above without an explicit instruction → **stop and ask**.

---

## 4. Per-role playbook

### PM (Product Manager)
**Do:** scope requirements, write task briefs, review the roadmap, define acceptance criteria.
**May read:** all docs, issues, roadmap.
**May write:** `docs/`, `GTM strategy/` — no code.
**May not:** unilaterally change technical scope, or propose a large refactor without owner sign-off.
**Done when:** the requirement document has: goal, scope, out-of-scope, acceptance criteria, definition of done.

---

### BA (Business Analyst)
**Do:** analyze requirements, write user stories, read schema/metrics to understand the data model, draft specs for new features.
**May read:** `templates/*/schema.sql`, `templates/*/metrics.yml`, `docs/DATABASE.md`, `docs/API.md`.
**May write:** `docs/` — no code.
**May not:** change schema or metrics on your own.
**Done when:** the user story has the format "As [persona], I want [action] so that [outcome]" + clear data requirements.

---

### BE (Backend Engineer)
**Scope:** `ptsc-chat-data/backend/`, `ptsc-chat-data/tests/backend/`, `ptsc-chat-data/scripts/`, `ptsc-chat-data/templates/`.
**Avoid:** `ptsc-chat-data/frontend/`; do not recreate root `/src` or root `/package.json` (the legacy scaffold was removed).

**Danger points BE must remember:**
- After changing planner/SQL logic/prompt → **bump `CACHE_KEY_VERSION`** in `backend/cache.py`
- Adding a table/column to `templates/*/schema.sql` → **update `SCHEMA_DDL` in `semantic.py`** → run `python scripts/check_schema_sync.py`
- Don't join `fact_contract_billing` directly to `dim_contract` when using `SUM(contract_value)` — see the pattern in `planner.py`
- Personas affect narrative tone only, never SQL/numbers
- Migrations must be compatible with the per-tenant `orgs.industry` model — no UNION ALL across templates
- SQL that runs on prod is **Postgres**, but the default test is SQLite → write plain `ROUND(expr, n)` (don't hand-add `::numeric`; `_adapt_sql` casts for you), and run the Postgres lane when you touch a SQL builder/briefing/dialect

**Done when:** `pytest tests/backend -q` passes + `verify_demo_9q_local.py` 9/9 PASS + `check_schema_sync.py` reports no drift. **If you touched prod SQL:** also run `pytest tests/backend -m postgres` (the Postgres lane, after `docker compose down -v`).

---

### FE (Frontend Engineer)
**Scope:** `ptsc-chat-data/frontend/` (src, components, pages, styles, tests).
**Strictly avoid:** root `/src/`, root `/package.json`, root `/vite.config.ts` — the legacy AI Studio scaffold was removed; the real frontend is in `ptsc-chat-data/frontend/`.

**FE rules:**
- The API contract lives in `docs/API.md` — don't change endpoint shapes on your own
- State management is React local state + API calls — don't introduce a new state library (Redux, Zustand, etc.) without asking
- Tailwind — keep the existing class pattern, don't introduce new custom CSS unless necessary
- Recharts is the charting lib — don't add Chart.js or D3

**Done when:** `npm run test:run` passes + `npm run build` has no TypeScript errors + you manually tested the golden path in a browser.

---

### Designer
**Do:** UI specs, component mockups, UX flows, CSS/Tailwind class suggestions in frontend components.
**May write:** frontend component files for style only — no changes to logic, state, or API calls.
**May not:** change component props/types, delete/rename components, add dependencies.
**Done when:** the visual change matches the spec + doesn't break existing layout + FE/owner confirm.

---

### QA (Quality Assurance)
**Scope:** `ptsc-chat-data/tests/`, `ptsc-chat-data/scripts/verify_*.py`, `ptsc-chat-data/scripts/run_demo_*.py`.
**May read:** any file in order to write tests. **Only write** to test files.
**May not:** change source code to make a test pass — report it to BE/FE to fix.

**Baselines to maintain (floor — must not decrease; live numbers in CLAUDE.md):**
- Backend: ~1676 pass, 33 skip
- Frontend: ~181 pass
- Demo script: 9/9 PASS — this is a hard regression gate
- Postgres lane: ~73 pass (`pytest -m postgres`, after `docker compose down -v`)

**Done when:** the new test covers the requirement + doesn't lower the baseline pass count + all baseline tests are still green.

---

### DevOps
**Scope:** `ptsc-chat-data/start.sh`, `.env.example`, `Dockerfile*`, `.github/workflows/`, `requirements.txt`, `requirements-dev.txt`.
**May not:** change business logic, change API endpoints, change the DB schema.

**DevOps rules:**
- Never add a real secret to any file — only placeholders in `.env.example` (gitleaks runs in pre-commit AND the `secret-scan` CI workflow)
- Don't change port defaults (8000 backend, 5173 frontend) — they're hardcoded in many places
- Don't set `PRODUCTION_MODE=true` in local configs
- CI must stay a real gate — don't add `|| true` / `continue-on-error` to silence a failing job (see §5b.9 lesson 4)

**Done when:** `bash start.sh` starts successfully + the health check `GET /api/health` returns 200.

---

## 5. Git rules — do not skip

- **Don't amend a pushed commit** — make a new commit
- **No `--no-verify`** unless the owner explicitly asks
- **No force-push** unless the owner explicitly asks
- **No direct commit to `main`** — always use a branch + PR
- Commit message format: `type(scope): description` — e.g. `fix(be): handle null contract_value in billing join`
- End commit messages with: `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>` (when authored with Claude)

---

## 5b. Dev commit discipline — sprint sign-off protocol

> Added 2026-05-19 after the "A-F sprint reported done with 0 commits landed" incident. All the work sat uncommitted in the worktree, with no rollback path and at risk of loss from an iCloud sync conflict. The CTO had to stage + commit it after review.

Applies to **every sprint or batch task** (>1 commit's worth of code).

### 5b.0 Branch isolation — do NOT push directly to the prod branch (`v7-fast-track`)

> Added 2026-05-28. `v7-fast-track` **auto-deploys straight to prod** (Railway `orca-ai`). A pre-pilot sprint that pushed directly here shipped a test-pollution bug (108 false failures) + a cosmetic metric guard straight to the prod branch before the CTO could review.

- **Devs do NOT push to `v7-fast-track`.** All sprint/batch work goes to a **dedicated branch**: `sprint/<name>-<date>` or `feature/<scope>` (e.g. `sprint/pre-pilot-2026-05-28`), branched off `v7-fast-track` HEAD.
- **The CTO reviews on that branch** (re-runs the full gates incl. the Postgres lane), fixes small gaps, **then the CTO decides the merge** into `v7-fast-track`.
- Only the **CTO** (or owner) merges into `v7-fast-track`. Devs open a PR or report the branch SHA for the CTO to review.
- Consequence: if a sprint has a regression, it **does not touch prod** until the CTO clears it. This is mandatory, not optional.
- **Every brief the CTO writes for a dev MUST name the target branch** (not `v7-fast-track`) up front.

### 5b.1 Commit often, don't batch at the end of the sprint

- **Each logically-complete task subgroup = 1 commit.** Don't fold 6 tasks into one "end-of-sprint commit".
- If a task has 4 clusters (e.g. backend + frontend + tests + docs) → at least 4 commits, not 1.
- Why: rollback granularity, per-concern code review, a clear audit trail.

### 5b.2 Don't leave work uncommitted overnight

- This repo lives in **iCloud Drive** (`~/Library/Mobile Documents/com~apple~CloudDocs/`). iCloud sync can create duplicate files (`X 2.tsx`) or conflict mid-edit.
- Uncommitted work = no recovery if an iCloud conflict eats a file.
- Before you pause/leave a session: **commit or stash, don't leave a dirty worktree.**
- There's precedent: a pytest tmpdir flake was fixed by moving it out of iCloud (commit `52f455a`).

### 5b.3 Sprint reports MUST include commit SHAs

Don't accept a sprint report like:
```
"A-F done. Backend 852 pass, frontend 72 pass, build clean."
```

It MUST have the format:
```
Task A — Workspace readiness: commit <SHA1>
Task B — RBAC lockdown: commit <SHA2>
...
Verified: pytest tests/backend -q → <N> pass / <M> skip
         frontend npm run test:run → <N> pass
         demo 9q → 9/9
         schema sync → clean
```

The CTO verifies each commit SHA exists in the git log + re-runs the gates. **No SHA = the report is rejected and the work doesn't count as done.**

### 5b.4 Run FULL gates before reporting (not partial)

Devs often run `pytest tests/backend/test_member_invites.py` (targeted), see it pass, and report "done". The CTO runs `pytest tests/backend -q` (full) and sees a failure from test pollution / order-dependence.

**Before every sprint sign-off, you MUST run the FULL gate, not partial:**
```bash
cd ptsc-chat-data
.venv/bin/pytest tests/backend -q              # FULL, no filter
cd frontend && npm run test:run                # FULL
.venv/bin/python scripts/verify_demo_9q_local.py
.venv/bin/python scripts/check_schema_sync.py
```

If the task touches `tests/load/` → also run `.venv/bin/pytest tests/load -m load -q`.

### 5b.5 Reports must be honest about the test count

If a dev reports "852 pass" but the full suite actually returns "849 pass / 3 fail" → this is a **trust break**.

Before reporting:
- Run the full suite once
- Copy the exact numbers from the output (no estimating, no stale cache)
- If there's a flake → flag it explicitly ("852 pass + 1 flake in test_X, re-run passes") rather than hiding it

### 5b.6 Don't commit noise

Don't commit these files (already gitignored or should be):
- `pytest_output.txt`, `test_output.txt` (debug logs)
- `pytest-tmp/`, `.pytest_cache/`
- `tenant_overrides/` (runtime artifacts)
- `docs/demo-results/*_YYYYMMDD.json` (eval result snapshots — commit only when explicitly asked)
- iCloud duplicates: `X 2.tsx`, `X 3.tsx`, etc.

If unsure what a file is → `git status` + ask the owner.

### 5b.7 Standard sprint workflow (cheatsheet)

```bash
# 1. Start a task — CREATE A SPRINT BRANCH, don't work directly on v7 (auto-deploys prod)
git checkout v7-fast-track && git pull
git checkout -b sprint/<name>-<date>     # e.g. sprint/pre-pilot-2026-05-28
# Read CLAUDE.md + AGENTS.md + relevant ADRs

# 2. Implement Task A
# ... code ...

# 3. Verify gate FULL
cd ptsc-chat-data && .venv/bin/pytest tests/backend -q

# 4. Commit Task A AS SOON AS it's done + verified passing
git add <files in scope>
git commit -m "feat(scope): Task A — <description>"

# 5. Implement Task B
# ... code ...

# 6. Verify gate FULL again (catch regressions early)
# 7. Commit Task B

# Repeat for C, D, E, F

# 8. Final sprint report:
git log --oneline -<N>  # paste into the report
.venv/bin/pytest tests/backend -q  # paste the output
# etc.
```

### 5b.8 If you find a latent bug during review

When the CTO finds a latent bug during review (pre-existing, not caused by the dev):
- Dev/CTO fixes it inline during the sprint review if small (<1 day), as a separate commit prefixed `fix(infra):` or `fix(<area>):`
- If large → flag it as a follow-up task, do NOT silent-fix
- The commit message must be explicit: "Latent bug surfaced by <test/sprint>, fix is CTO-discovered while reviewing".

### 5b.9 Hard-won lessons (added 2026-06-17 — read before any sprint)

These came from real incidents this cycle. Each one cost a fire-drill; internalize them.

1. **Gate each half/bucket of a split batch IN ISOLATION.** When a batch is split (e.g. low-risk hardening vs live-surface changes), run the full gate on each half *separately*. A mis-filed test (a test for feature B accidentally committed with bucket A) stays green in a merge-all because B is present — only isolated gating makes it fail loud.

2. **"Green locally" ≠ "green in CI" when the environment differs — especially the Postgres lane.** The local PG lane reuses its Docker volume, so it SKIPS `infra/postgres/init/*.sql` (those run only on first-init). A cached volume hides init-script bugs that CI's fresh volume — and every brand-new prod tenant — WILL hit. **Run `docker compose down -v` before the local PG lane** to match CI's fresh init. (A cached volume once hid 3 real bootstrap bugs the old `psql … || true` had also been swallowing.)

3. **Never monkeypatch the function under test into a constant.** Stubbing the exact function whose correctness you're guarding (e.g. `_has_declared_metric_unit → True`) turns the regression test into a blindfold — CI stays green while prod breaks. Assert the real function.

4. **When CI fails on infrastructure (not logic), read the actual log and fix the root cause — don't band-aid.** A failing job is a signal; `|| true` / re-deselecting / silencing it just moves the failure downstream to prod or a fresh environment. (Exception: a genuinely environment-fragile test may be deselected in CI *with a comment explaining why* and kept running in the local lane.)

5. **Smoke an LLM-path question ≥3 times before calling it a defect.** LLM SQL/chart output is nondeterministic; a one-off failure that doesn't reproduce is variance, not a bug. The deterministic-builder path is the reproducible signal — trust it.

6. **A render-boundary "missing unit_metadata" is the SAFE-DEGRADE trigger (chart → table + note), not a bug.** The real risk is OVER-degrade: a *legit* metric column missing its metadata. Validate that legit metrics are always covered; a degrade on an unknown column is the fail-loud safety net working as designed.

---

## 6. Branding

The product is named **ORCA**. The name **PTSC** is a legacy demo customer — it only appears in the `ptsc-chat-data/` directory name (unchanged because deploy paths depend on it). Don't use PTSC in new content (docs, UI strings, commit messages, comments).

---

## 7. When you're stuck

Priority order when you hit a problem:

1. Read `docs/troubleshooting/common-errors.md`
2. Read the relevant ADR in `docs/adr/` (read it before proposing an architecture change)
3. Run `python scripts/check_schema_sync.py` if you suspect schema drift
4. **Ask the owner** — don't improvise a workaround

Never delete `ptsc_demo.db` or `.cache/` to "fix" something without asking — that's production demo data.
