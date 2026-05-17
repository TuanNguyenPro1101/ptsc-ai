# ADR-008: Pydantic DTOs for both HTTP boundary and internal pipeline

- **Status:** Accepted
- **Date:** 2026-05-17 (codified retroactively; convention established early)
- **Deciders:** Brian Nguyen

## Context

Most Python web stacks split data shapes into two zones:

- **HTTP DTOs** — request/response models, validated and serialized at the FastAPI boundary (Pydantic)
- **Internal data** — passed as raw dicts, dataclasses, or domain objects between modules

The split makes intuitive sense (web zone = strict, internal = flexible). The downside: each handoff between layers risks silent shape drift, and AI-generated code defaults to `dict[str, Any]` everywhere unless the contract is enforced.

Early in ORCA we noticed real bugs from this drift:

- Planner returning `{"sql": "...", "tables": [...]}` and an LLM step adding/removing keys → insight generator gets a different shape than tests assume
- Frontend types declared in `frontend/src/types.ts` drifting from backend response shapes → silent rendering bugs after a backend tweak
- Pydantic models for `/api/query` response repeatedly extended without updating the internal pipeline that built them → the response had `field_labels` because the handler hand-built it; the internal computation never returned it

We needed a single shape system that worked **both at the HTTP boundary and inside the pipeline**.

## Decision

**Use Pydantic models as the lingua franca for almost all structured data**, including internal pipeline boundaries — not just HTTP. `backend/schemas.py` is the canonical home (currently **89 classes, 846 LOC**).

Specifics:

1. **HTTP request/response models** — `QueryRequest`, `QueryResponse`, `InsightResponse`, `ChartConfig`, `TaskRequest`, etc. — declared in `schemas.py` and referenced from `main.py` route signatures via `response_model=`.
2. **Internal pipeline DTOs** — `EntityResolution`, `QueryPlan`, `RequestIntentDecision`, `ObservabilitySummary`, `PersonaItem`, `PersonaListResponse` — *also* declared in `schemas.py`. Planner / insight / SQL engine accept and return these typed objects.
3. **`dict[str, Any]` is allowed only for**:
   - Local helpers within a module that don't cross a module boundary
   - Raw LLM JSON before structured parsing
   - Migration / seeding scripts that work with arbitrary input shapes
4. **Frontend types** — `frontend/src/types.ts` is hand-maintained to mirror the backend Pydantic shapes. (A future ADR may automate this via OpenAPI codegen.)

Audit count as of 2026-05-17: 14 functions in `planner.py`, `insight.py`, `sql_engine.py` still return `dict[str, Any]`. All are private (underscore-prefixed) helpers, not cross-module contracts. They will be incrementally migrated to typed dataclasses as touched.

## Consequences

**Positive:**
- One source of truth for any data shape — `schemas.py` is searchable, diffable, reviewable
- Pydantic validation runs at every model construction, catching shape drift inside the pipeline (not just at HTTP boundary)
- IDE / type-checker support across the whole codebase
- AI agents (Claude) writing new code default to "import existing Pydantic model" instead of "compose a dict on the fly"

**Negative / cost:**
- `schemas.py` has grown large (846 LOC, 89 classes) — needs periodic splitting by domain (`schemas/query.py`, `schemas/billing.py`, …). Tracked as future work.
- Pydantic v2 has per-construction overhead; mostly negligible at our throughput. Hot paths (e.g., inner loops over rows) bypass with TypedDict where measured.
- Refactoring an internal contract now requires updating the Pydantic class + all consumers. Acceptable cost; this is the point.

**Neutral / future work:**
- Split `schemas.py` into a `schemas/` package keyed by domain (query, rag, billing, persona, org)
- OpenAPI codegen for frontend types to remove the manual mirror in `frontend/src/types.ts`
- Replace remaining 14 `dict[str, Any]` returns in core pipeline with named dataclasses, as touched

## Alternatives considered

1. **Pydantic only at HTTP boundary, dicts internally** — what we started with. Caused the bugs that motivated this ADR.
2. **`@dataclass` for internal, Pydantic for HTTP** — two systems for the same job; lost the validation benefit on internal handoffs.
3. **Protocol / TypedDict everywhere** — static-only, no runtime validation; doesn't catch shape drift from LLM outputs.
4. **One model class per layer (request → planner → executor → response), with explicit converters** — clean DDD, but ~3x the class count. Premature for current scale.

## References

- `backend/schemas.py` — canonical model definitions
- `backend/planner.py`, `backend/insight.py`, `backend/sql_engine.py` — use models as internal contracts
- `backend/main.py` — `response_model=` declarations
- `frontend/src/types.ts` — hand-mirrored frontend shapes
- Related: ADR-002 (`MetricSpec` dataclass is a sibling case for the metric registry)
