# Architecture Decision Records (ADRs)

This folder captures **load-bearing architectural decisions** that shape how ORCA is built. Each ADR explains a problem we faced, the option we chose, and the trade-offs we accepted.

**Why ADRs exist:** ORCA is built with heavy AI-agent assistance (Claude Code primarily). Without written decisions, every new session risks re-litigating settled trade-offs — "should we use a real `fact_journal_entry` table?", "should personas affect SQL or only narrative?", "where do KPI formulas live?". ADRs short-circuit that loop.

**When to write a new ADR:**
- A choice between ≥ 2 reasonable architectural paths
- The reasoning would not be obvious from reading the code alone
- The decision is expensive to reverse (touches schema, public API, prompt versions, or cache keys)
- A future maintainer (human or AI) would benefit from knowing *why* this path was taken

**When NOT to write one:**
- Trivial refactors, naming choices, single-file utilities
- Decisions that are self-evident from the code
- Implementation details that can be changed locally without ripples

## Format

Each ADR is a single Markdown file named `ADR-NNN-short-slug.md` with this structure:

```markdown
# ADR-NNN: Short Title

- **Status:** Accepted | Superseded by ADR-XXX | Deprecated
- **Date:** YYYY-MM-DD
- **Deciders:** Brian Nguyen (+ contributors)

## Context
What problem are we facing? What constraints apply? What alternatives exist?

## Decision
What did we choose, in one sentence + a short paragraph.

## Consequences
- Positive: …
- Negative / cost: …
- Neutral / future work: …

## Alternatives considered
What other options did we look at, and why did we reject them?

## References
- Files / modules implementing this decision
- Related commits / PRs
- Related ADRs
```

## Status legend

- **Accepted** — currently in force, reflects the live codebase
- **Superseded by ADR-NNN** — replaced; keep file for history
- **Deprecated** — no longer in force, no replacement (e.g., feature removed)

## Index

| # | Title | Status | Date |
|---|---|---|---|
| [ADR-001](ADR-001-cache-key-versioning-protocol.md) | Cache key versioning protocol | Accepted | 2026-05-17 |
| [ADR-002](ADR-002-metric-registry-precedence.md) | Metric Registry as single source of truth with 3-level precedence | Accepted | 2026-05-17 |
| [ADR-003](ADR-003-template-schema-source-of-truth.md) | Template `schema.sql` is the source of truth, runtime mirrors via drift guard | Accepted | 2026-05-17 |
| [ADR-004](ADR-004-vas-overlay-light.md) | VAS TT200 overlay is "light" (extend `orgs` + view-based journal) | Accepted | 2026-05-17 |
| [ADR-005](ADR-005-single-tenant-per-db.md) | Single-tenant-per-database SQLite model | Accepted | 2026-05-17 |
| [ADR-006](ADR-006-persona-contextvar-scope.md) | Persona modulation via narrow ContextVar, insight-only | Accepted | 2026-05-17 |
| [ADR-007](ADR-007-few-shot-reuse-learning-store.md) | Reuse `learning_store.few_shot_examples` for curated examples | Accepted | 2026-05-17 |
| [ADR-008](ADR-008-pydantic-dtos-internal-and-http.md) | Pydantic DTOs for both HTTP boundary and internal pipeline | Accepted | 2026-05-17 |
| [ADR-009](ADR-009-rag-intent-routing-and-hybrid-fusion.md) | RAG intent routing in planner + parallel SQL+RAG hybrid fusion | Accepted | 2026-05-17 |
| [ADR-010](ADR-010-decision-layer-confidence-routing.md) | Decision Layer confidence-based routing (auto / explain / clarify) | Accepted | 2026-05-17 |
| [ADR-011](ADR-011-prompts-package.md) | Centralized `backend/prompts/` package, one prompt per file | Accepted | 2026-05-17 |
| [ADR-012](ADR-012-planner-module-split.md) | Split `backend/planner.py` (2882→747 LOC) into 4 cohesive modules | Accepted | 2026-05-17 |
| [ADR-013](ADR-013-main-router-split.md) | Split `backend/main.py` (3230→322 LOC) into 9 routers + 4 helper modules | Accepted | 2026-05-17 |
| [ADR-014](ADR-014-agent-capability-registry.md) | Agent Capability Registry v0 — YAML schema + hybrid storage (Year 1 design) | Proposed | 2026-05-17 |
| [ADR-015](ADR-015-mcp-gateway-architecture.md) | MCP Gateway architecture — external agent governance via HTTP MCP (Year 1 design) | Accepted | 2026-05-17 |
| [ADR-016](ADR-016-connector-interface.md) | Connector interface ABC — ExcelConnector + SharePoint/Drive stubs (F-CONN.2) | Accepted | 2026-05-18 |

## Future ADRs to write (when the decisions arise)

- Convert `build_deterministic_sql` dispatcher (724 LOC) to registry-based pattern (follow-up to ADR-012)
- Remove `main.py` compat wrappers + lazy main imports once tests patch new module locations (follow-up to ADR-013)
- Multi-tenant Postgres migration strategy (when single-tenant SQLite hits scale limits)
- Hybrid prompt-cache + LLM tier routing tuning (deferred, requires production telemetry)
