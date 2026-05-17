# Refactor plan: `backend/main.py` → APIRouter modules

**Date:** 2026-05-17
**Status:** Proposed — pending approval
**Owner:** Brian Nguyen (+ Claude)
**Related ADR:** to be written as ADR-013 after execution lands

---

## Why

`backend/main.py` is **3230 LOC** with **48 `@app` decorators** covering **~38 distinct route paths** plus a large pool of helpers (sanitization, audit, query pipeline, sessions, feedback, etc.). Pain points:

1. **Navigation cost** — when reading top-to-bottom, Stripe webhook handling is interleaved with chat-streaming SSE plumbing and SQLite session storage. Bounded contexts are not visible from the file structure.
2. **Cognitive load on every change** — even a 2-line tweak to `/api/feedback` requires loading the whole 3230-LOC file in IDE / context.
3. **AI agent confusion** — sessions reinvent decisions about where a helper belongs (does `_sanitize_public_record` go with query, sessions, or auth? answer: public-demo cross-cutting).
4. **Diff noise** — adding one endpoint produces a diff that touches the imports block 1500 lines above; reviewers can't tell whether it's a 5-line route or a refactor.

This is the same pattern that worked for `planner.py` (2882 → 774 LOC, ADR-012). Successful precedent.

---

## Scope (in / out)

**In scope:**
- Split `main.py` route handlers into `backend/routers/*.py` per bounded context using FastAPI `APIRouter`.
- Extract shared helpers used by ≥2 routers into `backend/routers/_*.py` modules (underscore prefix = "shared utilities, not a router itself").
- Keep startup/shutdown events, middleware (CORS, security headers, request_context), and `app` construction in `main.py`.
- Maintain backward-compat re-exports for symbols that tests/scripts access via `main.X` (see Risk #1 below).
- Bump `CACHE_KEY_VERSION` only if route surface changes semantically (it shouldn't — pure refactor).

**Out of scope:**
- No new endpoints, no signature changes, no behavior changes.
- No prompt edits, no schema edits, no SQL changes.
- No frontend changes.
- No dispatcher → registry refactor (`build_deterministic_sql`, follow-up to ADR-012). Separate work.
- No cleanup of unused imports in already-extracted modules (planner_intent / planner_sql cleanup) — also separate.

---

## Target structure

```
backend/
├── main.py                          # ~300 LOC: app + middleware + lifecycle + include_router + re-exports
├── routers/
│   ├── __init__.py                  # exports all router objects for main.include_router
│   ├── _deps.py                     # access_context, verify_api_key, rate-limit + quota enforcement
│   ├── _public.py                   # public-mode sanitization (12 helpers)
│   ├── _audit.py                    # _append_audit_log, _append_query_log, audit retention loop
│   ├── _query_pipeline.py           # _build_direct/_rag/_handle_*/_run_pipeline_with_access
│   ├── health.py                    # 1 route — /api/health
│   ├── auth.py                      # 2 routes — /api/auth/status, /api/auth/post-signup
│   ├── billing.py                   # 5 routes — billing catalog, webhook, plan select, checkout, portal
│   ├── templates.py                 # 3 routes — template catalog, personas, excel download
│   ├── orgs.py                      # 13 routes — biggest router (current org lifecycle)
│   ├── query.py                     # 4 routes — query, query/stream, tasks, rag/search
│   ├── sessions.py                  # 5 routes + session DB helpers (CRUD)
│   ├── ops.py                       # 5 routes — ops summary, logs, evals, suggestions, privacy/mask
│   └── feedback.py                  # 1 route + feedback helpers
```

**Total: 1 main + 4 helper modules + 9 routers = 14 new files.**

### Router-to-route mapping

| Router | Routes | Helpers it owns |
|---|---|---|
| `health.py` | `/api/health` (GET, HEAD) | — |
| `auth.py` | `/api/auth/status`, `/api/auth/post-signup` | — |
| `billing.py` | `/api/billing/catalog`, `/api/billing/webhook` + `/api/webhooks/stripe`, `/api/orgs/current/billing/selection`, `/api/orgs/current/billing/checkout-session`, `/api/orgs/current/billing/portal-session` | — |
| `templates.py` | `/api/templates/catalog`, `/api/templates/{slug}/personas`, `/api/templates/{industry}/excel` | — |
| `orgs.py` | `/api/orgs/current` (GET/PATCH/DELETE), `.../vn-tax`, `.../usage`, `.../members` (GET/POST), `.../template`, `.../data/import-preview`, `.../data/import`, `.../definitions` (GET/PATCH), `.../definitions/auto-suggest`, `.../semantic` (GET/PUT), `.../export`, `.../audit/prune` | — |
| `query.py` | `/api/query`, `/api/query/stream`, `/api/tasks`, `/api/rag/search` | uses `_query_pipeline`, `_audit`, `_public` |
| `sessions.py` | `/api/sessions` (GET/POST), `/api/sessions/{id}` (GET/PATCH/DELETE) | `_connect_sessions_db`, `_row_to_summary`, `_*_session_sync` (8 helpers) |
| `ops.py` | `/api/ops/summary`, `/api/logs`, `/api/evals/run`, `/api/suggestions`, `/api/privacy/mask` | `_read_recent_logs`, `_build_logs_summary`, `_get_cost_summary_sync`, `_sanitize_query_suggestions` (4 helpers) |
| `feedback.py` | `/api/feedback` | `_save_feedback_sync`, `_find_query_log_entry`, `_get_feedback_summary_sync`, `_promote_recent_feedback_sync`, `_feedback_promotion_loop`, `_check_feedback_rate_limit` |

### Helper module ownership

| Module | Helpers | Why grouped |
|---|---|---|
| `_deps.py` | `_build_access_context`, `_verify_api_key`, `_get_pilot_user`, `_get_user_policy_sync`, `_check_rate_limit`, `_check_bucket_rate_limit`, `_rate_limit_key`, `_enforce_*` (5 funcs), `_reject_public_demo_admin_access`, `_extract_forwarded_ip`, `_RATE_LIMIT_EVENTS` global | All cross-cutting request gates — used by query, orgs, billing, sessions |
| `_public.py` | `_sanitize_public_*` (8 funcs), `_to_public_query_response`, `_serialize_query_response`, `_public_error_payload`, `_public_http_exception`, `_map_runtime_error`, `_is_public_internal_id_field`, `_mask_public_identifier_text` | Public-demo sanitization — only used by query.py + ops.py, but tightly coupled |
| `_audit.py` | `_append_audit_log`, `_append_query_log`, `_extract_observability_audit_fields`, `_purge_audit_log_sync`, `_audit_retention_loop`, `_count_planner_llm_calls`, `_emit_runtime_alerts`, `_ALERT_STATE` global | Audit writes + retention + alert emission — used by query, orgs, billing |
| `_query_pipeline.py` | `_build_direct_query_response`, `_build_rag_query_response`, `_handle_document_lookup`, `_handle_hybrid_query`, `_run_pipeline_with_access`, `_resolve_query_db_path`, `_sse_envelope`, `_resolve_postprocess_results`, `_build_missing_data_insight`, `_compute_postprocess_quality`, `_collect_insight_text`, `_has_renderable_insight`, `_build_debug_metadata`, `_entity_vi_label`, `_clarification_*` (2 funcs) | Query pipeline orchestration — only used by query.py, but extracting makes query.py readable |

---

## Risks + mitigations

### Risk 1 — Tests patch `main.X` attributes (HIGH)

Tests access via `import main` and patch:
- `main.app` (FastAPI instance) — **stays in main.py, no change needed**
- `main.DB_PATH` — **stays in main.py, no change needed**
- `main.settings.*` (via re-imported `settings`) — **stays in main.py, no change needed**
- `main._RATE_LIMIT_EVENTS` — moves to `_deps.py`, **re-export from main.py**
- `main._append_query_log` — moves to `_audit.py`, **re-export**
- `main._ensure_pilot_tables` — **stays in main.py (startup helper)**
- `main._extract_forwarded_ip` — moves to `_deps.py`, **re-export**
- `main._get_cost_summary_sync` — moves to `ops.py`, **re-export**
- `main._purge_audit_log_sync` — moves to `_audit.py`, **re-export**
- `main._run_pipeline_with_access` — moves to `_query_pipeline.py`, **re-export**

**Mitigation:** At bottom of `main.py`, add:
```python
# Backward-compat re-exports (tests patch via main.X)
from routers._deps import _RATE_LIMIT_EVENTS, _extract_forwarded_ip  # noqa: F401
from routers._audit import _append_query_log, _purge_audit_log_sync  # noqa: F401
from routers._query_pipeline import _run_pipeline_with_access  # noqa: F401
from routers.ops import _get_cost_summary_sync  # noqa: F401
```

Run **full pytest suite after each extraction step** to catch any patching breakage early.

### Risk 2 — Mutable module globals (`_RATE_LIMIT_EVENTS`, `_ALERT_STATE`, `_BACKGROUND_TASKS`)

These are accessed across many helpers. If we split helpers into different modules, each module must reference the **same** mutable global, not a copy.

**Mitigation:** Put the global definition in **exactly one place** (the helper module that owns it), and import the same reference everywhere else:
- `_RATE_LIMIT_EVENTS` → defined in `_deps.py`, imported by anyone who needs it
- `_ALERT_STATE` → defined in `_audit.py` (used only by alert emission)
- `_BACKGROUND_TASKS` → stays in `main.py` (startup-only, never accessed elsewhere)

Pattern: `from routers._deps import _RATE_LIMIT_EVENTS` — not `_RATE_LIMIT_EVENTS = {}` in two places.

### Risk 3 — Middleware order matters

`CORSMiddleware` + `security_headers` + `request_context_middleware` must be added in the right order to `app`. **Mitigation:** all middleware stays in `main.py` — only route handlers move out.

### Risk 4 — Startup/shutdown event ordering

`init_db` → `run_migrations` → `_ensure_pilot_tables` → optional `ensure_postgres_learning_tables` → optional `ensure_document_tables` → `mdm_resolver.load_from_db` → background tasks. **Mitigation:** entire startup/shutdown stays in `main.py`. No movement.

### Risk 5 — Circular imports

`query.py` needs `_query_pipeline.py`, which needs `_audit.py`, which needs `_deps.py`. Linear, no cycle expected. **Mitigation:** keep the layering strict: routers import from `_*` helpers, never the reverse; `_query_pipeline` may import from `_audit` and `_public` (one direction only).

### Risk 6 — Sentry & background tasks side effects

Sentry init happens at module-load time of `main.py` (before `app = FastAPI(...)`). **Mitigation:** untouched. Stays at top of `main.py`.

---

## Execution plan (day-by-day, with verify gates)

All steps run on `v7-fast-track` branch. After each step: `pytest tests/backend -q` must pass and `python scripts/verify_demo_9q_local.py` must show 9/9.

### Day 1 — Helper modules (lowest risk)
1. Create `routers/__init__.py` (empty for now)
2. Extract `_deps.py` — move 14 functions + `_RATE_LIMIT_EVENTS`. Add backward-compat re-exports in `main.py`.
3. Extract `_public.py` — move 13 sanitization functions.
4. Extract `_audit.py` — move 7 audit functions + `_ALERT_STATE` + retention loop.
5. **Verify:** full pytest + demo 9q. (Helpers don't change behavior — should be 100% pass.)

### Day 2 — Query pipeline + thin routers
6. Extract `_query_pipeline.py` — move 15 pipeline functions.
7. Create `health.py`, `auth.py`, `templates.py` — trivial (1-3 routes each).
8. Create `billing.py` (5 routes).
9. **Verify:** full pytest + demo 9q.

### Day 3 — Big routers
10. Create `orgs.py` (13 routes — biggest). Walk top-to-bottom in main.py extracting each route.
11. Create `query.py` (4 routes including stream — most complex). Imports `_query_pipeline`.
12. Create `sessions.py` (5 routes + 8 session helpers).
13. Create `ops.py` + `feedback.py`.
14. **Verify:** full pytest + demo 9q.

### Day 4 — Slim main.py + final pass
15. Replace remaining `@app.<route>` decorators with `app.include_router(<router>)` calls.
16. Delete the moved functions from `main.py`, keep backward-compat re-exports at bottom.
17. Verify main.py is now ~250-350 LOC.
18. Optional cleanup: unused imports in `main.py` (only the imports that no helper module needs).
19. **Final verify:** `pytest tests/backend -q` (expect 696 pass + 23 skip baseline) + `verify_demo_9q_local.py` 9/9 + `python scripts/check_schema_sync.py` clean.
20. Commit as single refactor commit. Write ADR-013.

**Faster cadence (per user pref "làm dồn"):** collapse Day 1+2 into one session, Day 3+4 into the next. Realistic: **2 working sessions**, ~half day each.

---

## Stop-and-revert criteria

Halt the refactor and `git restore` if any of these happen:
- `pytest tests/backend -q` regresses below 696 pass on any verification gate
- `verify_demo_9q_local.py` shows < 9/9
- `check_schema_sync.py` reports drift (refactor shouldn't touch schema, but guard regardless)
- Hidden circular import discovered that would require new abstraction (signal that grouping is wrong — re-plan before pushing through)

---

## Why this is the right shape

- **9 routers + 4 helpers** is the minimum that gives every bounded context its own file without fragmenting into 25 single-route files.
- **Underscore-prefix `_deps`, `_public`, `_audit`, `_query_pipeline`** signals "internal shared utility, not a public router" — same convention as planner_text / planner_intent / planner_sql.
- **`main.py` stays as the composition root** — lifecycle + middleware + include_router — which is the standard FastAPI pattern and the most discoverable entry point.
- **Backward-compat re-exports** mean zero test changes; previous planner refactor proved this works.

---

## Decisions deferred (write as future ADRs only if they arise)

- Whether `_query_pipeline.py` should later split into pure (no I/O) vs. impure pieces — defer until it has a second consumer.
- Whether `orgs.py` (13 routes) should sub-split into `orgs_lifecycle.py` + `orgs_data.py` + `orgs_definitions.py` — defer until 13 grows to 20+.
- Whether to introduce dependency-injection via `Depends(get_access_context)` for the access helper — separate change, behavioral implications.
