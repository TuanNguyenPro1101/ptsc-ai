# ADR-013: Split `backend/main.py` into per-domain APIRouter modules

- **Status:** Accepted
- **Date:** 2026-05-17
- **Deciders:** Brian Nguyen (+ Claude)

## Context

`backend/main.py` had grown to **3230 LOC** containing **48 FastAPI route decorators**, ~38 distinct route paths, and a large pool of cross-cutting helpers (auth, rate-limiting, sanitization, audit logging, pipeline orchestration, session storage). The file mixed Stripe webhook handling with chat-streaming SSE plumbing and SQLite session CRUD — bounded contexts were not visible from the file structure.

Pain points:
1. **Navigation cost** — reading top-to-bottom forced context switching between unrelated domains.
2. **Diff noise** — a 2-line endpoint tweak produced a diff that touched the imports block 1500 lines above.
3. **AI agent confusion** — every session re-litigated where a helper belonged.
4. **Test-patching surface** — many tests patched `main.X` directly, complicating any reorganization.

Successful precedent: ADR-012 split `planner.py` (2882 → 774 LOC) using the same approach.

## Decision

Split `main.py` into a **composition root** plus **9 domain routers** and **4 shared helper modules**, all under `backend/routers/`:

```
backend/main.py                  # 322 LOC: app, middleware, lifecycle, include_router, compat wrappers
backend/routers/
├── _deps.py                    # auth, rate limit, quota, plan enforcement (cross-cutting)
├── _audit.py                   # audit_log writes, JSONL query log, retention loop
├── _public.py                  # public-demo sanitization helpers
├── _query_pipeline.py          # pipeline orchestration, hybrid SQL+RAG, RAG-only fallback
├── health.py                   # /api/health (GET, HEAD)
├── auth.py                     # /api/auth/* (2 routes)
├── billing.py                  # billing catalog/webhook/checkout/portal (5 routes)
├── templates.py                # template catalog, personas, Excel download (3 routes)
├── orgs.py                     # current-org lifecycle (13 routes)
├── privacy.py                  # /api/privacy/mask
├── ops.py                      # ops summary, logs, evals, suggestions (4 routes)
├── feedback.py                 # /api/feedback
├── query.py                    # query, query/stream, tasks, rag/search (4 routes)
└── sessions.py                 # chat session CRUD (5 routes)
```

**Underscore-prefix convention** (`_deps`, `_audit`, `_public`, `_query_pipeline`) signals "internal shared utility, not a public router" — same convention as `planner_text` / `planner_intent` / `planner_sql` from ADR-012.

`main.py` retains:
- App construction (`FastAPI(...)`)
- Middleware (CORS, security headers, request_context with header fallback via `get_header_value`)
- Startup/shutdown lifecycle
- Module-level `DB_PATH`, `session_context_store`, `_BACKGROUND_TASKS`
- **Compat wrappers** for `_run_pipeline_with_access`, `_resolve_postprocess_results`, `_handle_document_lookup`, `_handle_hybrid_query`
- **Backward-compat re-exports** of helpers from `routers/_*` (tests patch `main.X`)
- `app.include_router(...)` calls for all 9 routers

## Consequences

**Positive:**
- `main.py`: 3230 → 322 LOC (-90%). Composition root is now scannable in one screen.
- Each bounded context lives in its own file (10–555 LOC each).
- Diff scope for a new endpoint is now its router file, not main.py.
- AI sessions read one router file at a time instead of paging through all 48 routes.
- Tests untouched: 696 pass + 23 skip baseline preserved; demo 9q remains 9/9.

**Negative / cost:**
- **Compat wrappers** for pipeline functions remain in `main.py` because tests patch `main.run_pipeline`, `main.generate_insight_payload`, `main.generate_chart_configs`. The wrappers swap `routers._query_pipeline.{generate_insight_payload, generate_chart_configs}` bindings to point at main's versions before delegating, then restore. ~40 LOC of glue.
- **Lazy `import main as _main`** inside `routers/query.py` handlers to call wrappers + `_main.session_context_store` + `_main.classify_request_intent`. Avoids circular imports at module load but slightly obscures the dependency.
- **DB_PATH resolution** in `routers/_deps.py` uses a `_db_path()` helper that lazy-imports `main` to read `main.DB_PATH` at call time — tests patch `main.DB_PATH` without touching `settings.DB_PATH`.

**Neutral / future work:**
- Migrate `on_event("startup")` / `on_event("shutdown")` to FastAPI's `lifespan` context manager (deprecation warning). Not blocking.
- Remove the compat wrappers + lazy main imports once tests are updated to patch the actual modules (`routers._query_pipeline.X`, `evals.X`, etc.). Separate cleanup.
- Future router additions follow this template; no further large refactor expected for HTTP surface.

## Alternatives considered

1. **Leave `main.py` as a single 3230-LOC file.** Rejected: pain points compounded over time, especially with AI-assisted edits. Already had precedent from ADR-012.

2. **3–4 mega-routers (e.g., `workspace.py`, `chat.py`, `ops.py`).** Considered. Rejected: weaker cohesion; reviewers would still need to scroll through unrelated route handlers when reading any one file.

3. **12 single-route routers.** Rejected: over-fragmentation; small endpoints like `/api/privacy/mask` don't need their own file.

4. **Move compat wrappers into `routers/_query_pipeline.py`.** Rejected: would require tests to patch `routers._query_pipeline.X` instead of `main.X`, defeating the backward-compat goal.

5. **Eliminate compat wrappers by updating tests to patch the new modules.** Deferred: in scope of a separate PR; current refactor is "zero test changes" by design.

## References

- Plan doc: [docs/refactor/main-router-split-plan.md](../refactor/main-router-split-plan.md)
- Related: [ADR-011](ADR-011-prompts-package.md) (centralized prompts), [ADR-012](ADR-012-planner-module-split.md) (planner split precedent)
- Code: [backend/main.py](../../backend/main.py), [backend/routers/](../../backend/routers/)
