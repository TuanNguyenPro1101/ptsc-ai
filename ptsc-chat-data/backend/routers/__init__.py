"""HTTP routers for ORCA backend.

Each router module exposes a single `router: APIRouter` object that
`main.py` mounts via `app.include_router(...)`. Underscore-prefixed
modules (`_deps`, `_public`, `_audit`, `_query_pipeline`) hold shared
helpers used by ≥2 routers and are not mounted directly.

See `docs/refactor/main-router-split-plan.md` and `docs/adr/ADR-013-*`.
"""
