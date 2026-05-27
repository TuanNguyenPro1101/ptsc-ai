<!--
MEMORY.md — ORCA AI collective engineering memory (multi-agent steering).
Operational tribal knowledge: gotchas, hard-won learnings, locked decisions.
NOT a rules file (see CLAUDE.md for rules, AGENTS.md for universal agent rules,
docs/adr/ for full decisions). Keep < ~350 lines, bullets, token-efficient.
Prune stale entries; append durable learnings to §10.
-->

# MEMORY.md

## 1. Product Mental Model
- ORCA = multi-tenant **chat-to-data** for VN SMB/enterprise. Vietnamese question → planned intent → **guarded SQL** (allowlist + validator) on per-tenant DB → rows + chart + narrative, plus **RAG** over tenant docs and **SQL+RAG fusion**.
- Moat (do not erode): (1) trusted **semantic layer**, (2) **tenant isolation**, (3) **hybrid SQL+RAG fusion**, (4) governance/auditability.
- 4 industry templates: `heavy_industry` (the original; most code paths were built for it), `commerce_logistics`, `real_estate_services`, `mechanical_manufacturing`.
- Correctness / auditability / reproducibility / tenant-safety **>** UX polish. Never trade a trust guarantee for UX.

## 2. Critical Constraints (agents forget these)
- **Demo DB frozen:** never reseed `ptsc-chat-data/ptsc_demo.db` without approval (demo scripts depend on seed values).
- **Bump `CACHE_KEY_VERSION`** (`backend/cache.py`) on ANY planner/SQL/metric/prompt semantic change, else cached answers hide the change. Current: `sql-v37-briefing-pg-round`.
- **`templates/*/schema.sql` is source of truth.** `semantic.py` `ALLOWED_TABLES` + `SCHEMA_DDL` must stay in sync → run `scripts/check_schema_sync.py` (only compares heavy_industry's 16 tables).
- **Pre-aggregate billing per project/contract** before joining `fact_contract_billing` → `dim_contract` (direct join fans out installments and inflates `contract_value`/revenue).
- **Personas = narrative tone only.** Never affect SQL or numbers.
- **VAS overlay is per-tenant** (migration 011 creates only the matching `v_journal_entry_<industry>` view). No UNION across templates.
- **New signups = `role="trial"`**, not admin. Trial gated 14 days; promotion needs activation key (`POST /api/orgs/current/activate`).
- **Do not touch Stripe files** (`billing_webhooks.py`, `stripe_state_machine.py`, `pilot_expiration.py`, Stripe sections of `billing.py`) — dormant; activation-key model is the VN path.
- Frontend lives in `ptsc-chat-data/frontend/`. Root `/package.json` + `/src` are an unrelated scaffold — ignore.
- Never amend / `--no-verify` / force-push without explicit user confirmation.

## 3. Known Failure Patterns (lived through these — check first)
- **Planner is heavy_industry-biased everywhere.** The #1 recurring class of bug for non-heavy templates. Symptoms: a `mechanical`/`commerce`/`real_estate` workspace gets SQL against `fact_project_finance`/`dim_project` (heavy tables that don't exist) → "Câu hỏi này cần dữ liệu từ sheet 'project finance'". Root causes, in layers (all must be template-scoped):
  1. `metric_registry.get_current_org_template()` had a hardcoded allowlist that omitted new templates → silent fallback to heavy. Now derives from `templates/` dir.
  2. `metric_prompt_catalog()` seeded static heavy `REGISTRY` metrics (`revenue`/`cost`/`profit`) into **every** template's KPI catalog → LLM picks heavy `revenue`. Now seeds `REGISTRY` only when template == heavy_industry.
  3. `prompts/sql.py` had hardcoded heavy entity-mapping ("Revenue from fact_project_finance…"). Now template-agnostic + `{entity_hints}` built from the scoped catalog.
  4. **Heavy deterministic SQL builders** (`planner_sql.py build_deterministic_sql`) are hardcoded to `fact_project_finance`; gated via `_is_heavy_industry()`. **Non-heavy now has its OWN deterministic builders** (`planner_sql_nonheavy.py`, dispatched from `build_deterministic_sql` when `not _is_heavy_industry()`) covering common SMB questions per template (revenue/margin/AOV/orders/returns, OTD, inventory, production/OEE/downtime/defect, AR, ADR/occupancy/commission/units). They match on `plan.dimensions[0]` + `plan.kpis[0]`/`ranking_metric`; return `None` (→ LLM) when no pattern matches. (v8.1)
  5. **`QUERY_COMPILER` (`metadata_registry.py`) is heavy-only** and NOT template-aware: `compile_metric_query('revenue')` emits `FROM fact_project_finance` for any template. The `sql_engine.py` deterministic-fallback is now gated to heavy so non-heavy falls to the template-aware LLM path. (Anti-pattern: assuming QUERY_COMPILER is template-aware — it is NOT.)
  6. **The SQL column validator `_validate_sql_column_references` (`sql_engine.py`) was heavy-coupled.** It validates `validate_sql_or_raise` output against `SCHEMA_COLUMNS`/`KNOWN_FIELD_NAMES` parsed from the *heavy* `SCHEMA_DDL`, so valid non-heavy **bare** columns (`SELECT product_id`, `channel`) were false-rejected as "Unknown selected column" — aliased columns (`p.product_name`) slipped through (unknown table → empty colset → skip), which is why some prod queries worked and others didn't. Fixed (v8-pilot) to be template-aware via `_current_validation_sets()` / `_template_validation_sets(template)` (lru-cached, unions heavy baseline + current template's `schema.sql` columns). This was the real cause of the eval's non-heavy "low coverage" (commerce 24%/real_estate 50%) — NOT missing builders; after the fix all 4 templates score 100%.
  - When debugging a non-heavy SQL bug: trace intent → strategy(deterministic/llm) → builders → QUERY_COMPILER fallback → LLM → **column validator (`validate_sql_or_raise`)**. Any heavy-hardcoded layer not gated = the bug.
  - **Routing gotcha (v8.1):** `build_deterministic_sql` returns `None` unless `plan.strategy == "deterministic"`. Non-heavy questions only reach the builders if the planner (a) detects a template dimension/KPI (`planner_intent.TEMPLATE_KPI_KEYWORDS` + `_detect_nonheavy_dimensions`) and (b) keeps `strategy="deterministic"` (the non-heavy gate in `_sanitize_plan` keeps it when a non-heavy dim OR template KPI is present). Also: the heavy deterministic-**profile** block in `_sanitize_plan` is gated to heavy — it must NOT run for non-heavy (it clobbers `ranking_metric`→"revenue"). And causal phrasings ("tại sao/nguyên nhân"…) hit `HARD_PATTERN`→strategy=llm by design.
  - **Measuring non-heavy coverage:** `eval_sql_accuracy.py`'s pass-rate is SQL-validity (it falls back to validating the golden's hand-written SQL when no builder fires) — NOT coverage. Use the **`deterministic_rate`** line, or `tests/backend/test_nonheavy_core_coverage.py` (role-played common-question bank, ≥90% gate). Design coverage tests by role-playing a real SMB user, never by cherry-picking questions you know fire.
- **Cache masking:** change "has no effect" → bump `CACHE_KEY_VERSION` and/or clear `ptsc-chat-data/.cache/`. Per-org cache version also exists (`bump_org_cache_version`).
- **RAG / fusion routing:**
  - RAG is **off** unless `ENABLE_RAG=true` (prod sets it; **local default is false** → RAG branches silently skipped). Repros of intent/RAG routing MUST set `ENABLE_RAG=true` or you get false negatives.
  - Document questions route via `request_intent.py` `DOCUMENT_LOOKUP_PATTERN` (matches on diacritic-stripped text, e.g. `bao gia`). Mixed analytics+doc → hybrid (`fusion.py detect_hybrid_intent` → `_handle_hybrid_query`).
  - Retrieval (`document_store.search_documents`) is tenant-scoped by `tenant_id`. `_connect()` resolves the tenant schema from request-context org_id.
- **Feedback path:** SQL/RAG/Fusion assistant bubbles all submit feedback through `/api/feedback` using `query_id`. Prod feedback must use the hydrated access context (Supabase/JWT), not legacy pilot API key only. Dislike rows include optional reason + email/role/query_mode/answer preview; negative feedback is exported best-effort to Google Sheets via Apps Script webhook env vars, with DB as source of truth.
- **Prelaunch security hardening:** public browser code must NOT call ops/log/eval routes. `/api/logs`, `/api/ops/summary`, `/api/evals/run`, and briefing replay are internal-only (`/api/internal/...`) and require `X-Cron-Secret`; frontend `adminApi`/`LogsView` were intentionally removed. Prod disables `/docs` + `/openapi.json`, requires JWT auth, rejects `MCP_GATEWAY_ENABLED=true`, and unauthenticated `/api/sessions` must return 401. Chat sessions are scoped by `(org_id, user_id, id)`; migration 024 intentionally resets legacy unowned session rows (prelaunch/test accounts only, owner-approved).
- **Auth modes differ:** prod = Supabase JWT (role hydrated from DB membership); local/tests = header mode (`X-PTSC-Role`/`X-PTSC-Org-Id`, role = header value, NO DB hydration). A "trial RBAC regression" in header-mode tests is usually a false positive.
- **Orphaned UI:** `frontend/src/components/WorkspaceSetupPanel.tsx` is NOT mounted; the live onboarding is `SetupWizard.tsx` (route `/dashboard/setup`). Don't assume a built component is reachable — grep for its mount.

## 4. Architecture Decisions (compressed — see docs/adr/)
- **Multi-tenancy:** prod `DATA_CONNECTOR=postgres`, per-tenant schema `org_<org_id>` (Supabase pooler 6543, pgBouncer → `prepare_threshold=None`); control-plane (orgs/members/keys/audit/documents) in `public`. Local = sqlite per tenant. Data-plane `acquire(..., include_public=False)`.
- **Activation key model** (ADR-017): trial → key `ORCA-<TIER>-xxxx` → `plan='active'` + `tier` (starter/growth/business). Limits by tier: queries 500/2000/10000, seats 3/10/30, RAG docs 15/50/200 (`billing.py` `_BASE_PLANS`).
- **Planner philosophy:** deterministic > creative; allowlist-first; explicit `validate_sql_or_raise`. Template-scope everything before assuming heavy.
- **RAG policy (locked):** trial auto-seeds **2** showcase sample-corpus docs (matched to starter questions); paid uploads **own** docs (no sample); **activation purges** sample docs (`delete_sample_corpus_docs`). Doc upload/list/delete = admin-only `/api/orgs/current/documents`.
- **Module splits:** `main.py` = composition root (ADR-013, routers in `backend/routers/`); planner split into `planner.py`/`planner_text.py`/`planner_intent.py`/`planner_sql.py` (ADR-012); prompts one-per-file in `backend/prompts/` (ADR-011).

## 5. Engineering Workflow
- **Before coding:** read the existing impl + its tests + relevant ADR. State assumptions; surface trade-offs; don't pick silently on cascade points.
- **Verify gates (must be green before "done"):**
  - `REDIS_URL= .venv/bin/pytest tests/backend -q` (latest baseline: 1238 pass / 33 skip on 2026-05-26) — needs `sqlglot==25.34.1` installed
  - `python scripts/eval_sql_accuracy.py --strict` (SQL accuracy + non-heavy `deterministic_rate`)
  - `python scripts/verify_demo_9q_local.py` → 9/9 (heavy regression guard) — then `git restore` the `docs/demo-9q-local-verify*.json` artifacts (they get dirtied; do NOT commit them).
  - `python scripts/check_schema_sync.py`
  - `cd frontend && npm run test:run && npm run build` (latest frontend: 109 pass on 2026-05-26)
  - pg-gated tests: `PTSC_TEST_POSTGRES_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai` (Docker: `docker compose up -d postgres redis`).
- **Prod investigation (read-only):** `railway run -- ./.venv/bin/python -c "...psycopg SELECT..."` injects prod env; scope queries to the tenant schema. Redact secrets in output. Never write to prod without explicit user confirmation.
- **Vercel CLI:** global `vercel` binary may not be on PATH in this workspace; use `npx vercel ...` from `ptsc-chat-data/frontend/`. Vercel auth is already available; `npx vercel ls` resolves project `tuannguyenpro1101s-projects/orca-ai`.
- **CTO/dev split:** dev executes; the human + CTO-agent decide on cascade points. Briefs to dev contain locked decisions + execution + AC only. Trust-but-verify dev reports: re-run gates, repro the actual reported symptom (don't trust "fixed" claims — patches have shipped with wrong root-cause claims).

## 6. Current System State
- Branch: **`v7-fast-track`**. Prod: Railway service `orca-ai` (api.orca.thegeng.com), auto-deploys on push to this branch; frontend Vercel project `orca-ai` serves `https://orca.thegeng.com`; `ENABLE_RAG=true`, `DATA_CONNECTOR=postgres`.
- Latest deployed prod state (2026-05-26, v7 head `405b158`): feedback/dislike + Redis RAG memory + prelaunch security hardening, PLUS the **v8 SQL-hardening** sprint (dialect portability, injection-pattern + LIMIT clamp, sqlglot AST validator in shadow, template-aware column validator, few-shot retrieval ON, query-decomposition + semantic-SQL-cache **flag-OFF**) merged via `sql-v34`, PLUS **v8.1 non-heavy deterministic routing** (`planner_sql_nonheavy.py` builders + planner detection/gate, `sql-v35`). Railway Online (deployment `2f827453`), Vercel Ready, `/api/health` ok.
- Non-heavy deterministic coverage (role-played common-question bank): commerce 100% / real_estate 90% (khách-mới builder queued) / mechanical 100% of data-answerable (OTD + order-status are data-absent → LLM).
- **v9 control plane is LIVE on prod (v7 head `aa85e2a`, `cache=sql-v37-briefing-pg-round`):** artifacts + org-memory + Data-Quality/Investigation agents (backend) + Workspace Hub modal UI (5 tabs admin / 3 member). Org-memory injection in `detect_kpis` is **fail-open** (can't block the planner). New control-plane tables auto-create on the Postgres path (Postgres init 014/015 + sqlite 025/026). All v9 endpoints gated by `_require_authenticated_access`. Briefings need Railway `EMAIL_BRIEFINGS_ENABLED=true` (set). "Enterprise AI control plane" = positioning/fundraising narrative; build user-first, defer capability-registry runtime / multi-agent.
- Security smoke after hardening (2026-05-26): `/docs` 404, `/openapi.json` 404, `/api/logs` 404, `/api/internal/logs` 403 without secret, `/api/sessions` 401 without auth. `INTERNAL_CRON_SECRET` is set in prod; `MCP_GATEWAY_ENABLED=false`.
- Active focus: paid self-serve flow (activation → tier limits → Excel onboarding → RAG), RAG/Fusion answer UX, feedback learning loop, template correctness across all 4 templates.
- Deferred: Next.js migration, advanced docs site, full i18n, Stripe live E2E.

## 7. Technical Debt (don't worsen)
- **Metric registry / QUERY_COMPILER still heavy-only.** `metadata_registry.REGISTRY` + `QUERY_COMPILER` only know heavy metrics. Non-heavy common questions are now served by `planner_sql_nonheavy.py` deterministic builders (v8.1), but the registry/compiler themselves are not template-aware. The non-heavy builders are hand-written per-pattern SQL (maintenance cost grows with coverage). Advanced/long-tail non-heavy questions still use the LLM path.
- `planner_sql.py` ~1640 LOC of heavy SQL templates.
- `semantic.py` SCHEMA_DDL tightly coupled to heavy schema.sql; `check_schema_sync` only checks heavy.
- VAS shared metric `doanh_thu_vas_vs_dieu_hanh` references `fact_project_finance` and leaks into non-heavy catalogs (low-impact; VAS-overlay scoping follow-up).
- `WorkspaceSetupPanel.tsx` orphaned (upload moved to SetupWizard) — candidate for deletion.
- **Security:** a Supabase Postgres password was exposed in chat — rotate before scaling pilots.

## 8. Anti-patterns (do NOT)
- Prompt-only fixes for a structural problem (gate the real path, don't just edit the prompt).
- Assume a template is heavy / assume QUERY_COMPILER or REGISTRY is template-aware.
- Bypass `validate_sql_or_raise` or the table allowlist.
- Add hidden fallback logic; mutate prompts without bumping `*_PROMPT_VERSION` (+ cache).
- Create parallel semantic registries / duplicate setup panels.
- Silently weaken evals or skip tests to make a change "pass".
- Trust `org_id` from request body/query params — only RequestContext (JWT-hydrated) / `access_context`.
- Broad refactors bundled with a fix; reseed demo DB; touch Stripe.

## 9. Success Criteria ("what good looks like")
- Minimal diff, traceable to the request; deterministic; test-backed; tenant-safe; reversible; observable.
- Cascade changes (planner/SQL/cache/schema/prompt/RAG) ship with: version bump + demo-9q green + cross-template consideration (4 templates, not just heavy).
- Bad: magic behavior, hidden state, prompt-only fix, heavy-only assumption applied to all templates, broad refactor.

## 10. Recent Learnings (append durable; prune stale)
- 2026-05: Non-heavy "doanh thu"/financial questions failed because heavy hardcoding spanned 5 layers (see §3). Fixing only the catalog/prompt is insufficient — the deterministic builders AND the QUERY_COMPILER fallback in `sql_engine.py` also had to be gated to heavy. Lesson: when a heavy-only assumption causes a non-heavy bug, audit EVERY SQL-generation layer end-to-end.
- 2026-05: Local repros of RAG/intent routing gave false results because `ENABLE_RAG` defaults to false locally; always set it true to mirror prod.
- 2026-05: A dev patch claimed a fallback was "template-aware" when it wasn't — verify such claims by reading the actual fallback code, not the report.
- 2026-05: `get_current_org_template()` reads `orgs.industry`; the SetupWizard sets `industry` via `applyCurrentOrgTemplate` (mode keep). If a workspace shows the wrong template's schema, check that `industry` (not just `setup_template`) is set.
- 2026-05: Feedback/dislike UX incident: buttons rendered for RAG but backend rejected with "Invalid or missing pilot API key" because `/api/feedback` still used legacy app-key auth. Fix: use `_build_access_context`, keep feedback rate limit, store dislike reason/email/role/query_mode/answer preview, export negative rows best-effort to Google Sheets through Apps Script env vars. Never put the Apps Script secret in repo or MEMORY.
- 2026-05: Redis conversation store must mirror new `SessionContextStore` methods. RAG follow-up state (`record_rag_turn`, `get_last_rag_*`) originally existed only in in-memory store, causing prod Redis `AttributeError`; add Redis round-trip tests whenever SessionContextStore grows.
- 2026-05: Security hardening lesson: moving ops/log/eval endpoints server-side is not enough if stale frontend clients remain. Remove dead browser entrypoints (`adminApi`, `LogsView`, public-demo aliases) so future work cannot accidentally re-expose internal routes. Internal observability/evals should be accessed by server/tooling with `X-Cron-Secret`, not from the app UI.
- 2026-05 (v8-pilot): `QUERY_COMPILER.compile_metric_query` now guards at method level for non-heavy — all callers protected. The `sql_engine.py` gate remains as defense-in-depth.
- 2026-05 (v8-pilot): Deterministic builders migrated from raw `strftime()`/`GROUP_CONCAT`/`julianday` to `sql_dialect.py` helpers. `data_connector.py` regex adapter remains as safety net.
- 2026-05 (v8-pilot): `validate_sql_or_raise` clamps over-limit SQL (LIMIT > 100 → cap) instead of rejecting. Prevents LLM output from causing user-visible errors.
- 2026-05 (v8-pilot): `build_followup_where_clause` + `ScopeCompiler._normalize_values` reject values containing SQL injection patterns. Belt-and-suspenders with `sql_safe()`.
- 2026-05 (v8-pilot): Query decomposition + semantic SQL cache disabled for pilot (`ENABLE_QUERY_DECOMPOSITION=False`, `ENABLE_SEMANTIC_SQL_CACHE=False`) due to variance/accuracy risk with local-hash-v1. Re-enable after pilot with proper embedding model + eval coverage.
- 2026-05 (v8-pilot CTO acceptance): the `eval_sql_accuracy.py` non-heavy "low coverage" (commerce 24%/real_estate 50%) was a **false signal** — root cause was the heavy-coupled column validator (§3 layer 6), not missing builders. Lesson: when an eval shows non-heavy underperformance, repro the actual failure message before assuming "add more builders"; here the fix was one template-aware validator and all 4 templates jumped to 100%. Thresholds then ratcheted to heavy 90% / non-heavy 80%.
- 2026-05 (v8-pilot CTO acceptance): two-instance settings footgun — `verify_demo_9q_local.py` imports backend via `from backend.X` (→ `backend.config.settings`) while backend modules use bare `from config import settings`. These are DIFFERENT singletons; setting one does not affect the other. The demo sqlite branch must set the **bare** `config.settings.DATA_CONNECTOR="sqlite"` or `sql_dialect` (which reads bare `config`) emits Postgres syntax on SQLite. Also: dev report claimed all gates green but pytest had 4 failures + demo-9q was 2/9 — always re-run gates, never trust "structural pass".
- 2026-05 (v8.1): non-heavy deterministic builders existed but fired ~0% — they were never reached because the planner classified non-heavy questions as `strategy="llm"` (no template-dimension/KPI signal) and `build_deterministic_sql` bails when `strategy!="deterministic"`. Wiring fix = detect template dim/KPI + keep deterministic-first when a non-heavy dim or template KPI is present + gate the heavy profile block (which clobbered `ranking_metric`) to heavy. Lesson: a builder that exists ≠ a builder that runs — verify the full route (detection→strategy→dispatch), not just that the builder code is present.
- 2026-05 (v8.1): **coverage claims must be measured by role-playing a real user**, not a curated set. A hand-picked "core" question set scored a misleading 100%; a role-played SMB bank (varied phrasing, time windows) revealed the true 46–60%. Always design coverage gates as a user would ask, and exclude only genuinely data-absent questions (template lacks the table) — documenting why — never questions you simply didn't build.
- 2026-05 (v9 control plane): recurring **stale-base** mistake — both v8 and v9 were branched from an OLD commit, missing the latest v7 work; rebase onto v7 HEAD before review, and have the dev confirm `git log -1 v7-fast-track` as the base. Always `git fetch` before concluding a branch/SHA is missing (a "report SHAs don't exist" was just an un-pushed dev branch).
- 2026-05 (v9): a non-critical enhancement must never sit synchronously on the planner hot path without **fail-open**. Org-memory `get_approved` (called in `detect_kpis`) blocked ~30s on an unreachable control-plane pool → wrapped in try/except → `[]`.
- 2026-05 (v9): **Postgres init scripts (`infra/postgres/init/`) run only on a FRESH DB.** New control-plane tables on existing prod (Supabase) need runtime `CREATE TABLE IF NOT EXISTS` on the Postgres connect path (mirror `document_store`) — the init SQL alone leaves prod endpoints 500-ing.
- 2026-05 (v9): new routers must use `routers._deps._require_authenticated_access` (+`_has_admin_role`) for auth — a local `get_current_user_role()` check returned 200 to anon in prod (sessions correctly 401s). Caught only by a prod smoke (`curl` unauth → 200 vs 401); add unauth-401 to acceptance for every new router.
- 2026-05 (v9): dev frontend reports repeatedly under-counted tests ("78/baseline 59 + 6 supabase fails" when reality was 130–137 green). CTO must run `npm run test:run` + `npm run build` itself; `noUnusedLocals: true` means removing JSX requires removing every orphaned import/state/handler — lean on `npm run build` to enumerate them.
- 2026-05 (briefing PG ROUND): Postgres has **no `round(double precision, integer)`** — only `round(numeric, integer)`. Template columns (`revenue`/`cogs`/`discount_pct`/`room_revenue`) are `REAL` → applied verbatim to PG as float4 → `SUM(real)` is float → `ROUND(real, n)` errors. The briefing-defaults fix cast 12 metrics but **missed `revenue_net`/`aov` (commerce) + `revpar` (real_estate)** — all in `DEFAULT_METRIC_NAMES`, so "Send Test" still 500'd for those tenants. Two-layer lesson: (1) the bug class spans EVERY two-arg ROUND over a float, including the ~20 `planner_sql_nonheavy.py` builders — fixed centrally with `sql_dialect.postgres_round_to_numeric()` (paren-aware, idempotent, recursive) called at the end of `PostgreSQLConnector._adapt_sql`; (2) **briefing/builder SQL is only exercised on SQLite in tests** (`render_sql` strips `::numeric`, eval forces `DATA_CONNECTOR=sqlite`) so PG-only syntax bugs are invisible — add a Postgres-render assertion (every `ROUND(` has one `::numeric`) when touching SQL that runs on prod.
