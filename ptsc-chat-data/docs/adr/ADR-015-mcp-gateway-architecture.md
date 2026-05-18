# ADR-015: MCP Gateway architecture — external agent governance

- **Status:** Accepted — Option A (Year 1 prototype, feature-flagged `MCP_GATEWAY_ENABLED=false`)
- **Date:** 2026-05-17
- **Deciders:** Brian Nguyen (+ Tech Lead)

## Context

Commercialization Strategy §4 (Cross-Agent Orchestration) requires ORCA to coordinate external agents — Claude, OpenAI Assistants, ERP copilots, internal workflows. The problem: today's external agents would call enterprise systems (ERP, CRM, contract DBs) directly, bypassing ORCA's governance layer (RBAC, audit log, rate limiting, KPI validation, PII masking).

The **MCP Gateway** is a thin adapter that exposes ORCA's governed capabilities as [Model Context Protocol](https://modelcontextprotocol.io) tools. External agents call ORCA tools — not enterprise systems directly. ORCA enforces policy at the gateway boundary, writes to the audit log, and returns structured, trusted responses.

Year 1 scope: **architecture design only.** PM decision at end of this ADR: Year 1 prototype or Year 2 backlog.

## Decision

**HTTP MCP transport + scoped JWT/API key per external agent + thin gateway adapter that re-uses existing ORCA routers.**

The gateway is a new FastAPI sub-application mounted at `/mcp/v1/`. It exposes 3 tools initially (expandable via capability registry, ADR-014). Auth, RBAC, rate limiting, and audit logging reuse the existing `routers/_deps.py` and `routers/_audit.py` — the gateway is a mapping layer, not a new governance stack.

## Architecture diagram

```
External agent (Claude / OpenAI / copilot)
       │
       │  MCP over HTTP (POST /mcp/v1/call)
       │  Authorization: Bearer <scoped_jwt>
       ▼
┌──────────────────────────────────────────────┐
│  ORCA MCP Gateway  (/mcp/v1/)                │
│                                              │
│  1. Verify JWT → extract org_id + scopes     │
│  2. Look up tool name in capability registry │
│  3. Check RBAC: agent scopes ⊇ tool.perms?  │
│  4. Apply rate limit (per org_id + tool)     │
│  5. Write audit_log: action=<tool.name>      │
│  6. Call existing ORCA router handler        │
│  7. Strip PII from response (NĐ13/P3)        │
│  8. Return MCP-formatted result              │
└──────────────────────────────────────────────┘
       │
       │  Internal function call (same process)
       ▼
┌─────────────────────────────────────────────┐
│  Existing ORCA routers                      │
│  (routers/query.py, routers/orgs.py, etc.)  │
│  — no changes to existing handlers          │
└─────────────────────────────────────────────┘
       │
       ▼
  SQLite / Postgres tenant mart
  + LLM (OpenAI)
  + RAG corpus
```

## Tool definitions

### Tool 1: `orca.query`

Wraps `POST /api/query`.

```json
{
  "name": "orca.query",
  "description": "Run a Vietnamese natural-language analytics question against the org's data mart. Returns rows, chart config, and narrative insight.",
  "input_schema": {
    "type": "object",
    "properties": {
      "question": {"type": "string", "description": "Question in Vietnamese or English"},
      "persona_id": {"type": "string", "description": "Optional persona for narrative tone (e.g. 'cfo', 'ops_manager')"},
      "session_id": {"type": "string", "description": "Optional session ID for follow-up context"}
    },
    "required": ["question"]
  },
  "output_schema": {
    "type": "object",
    "properties": {
      "sql": {"type": "string"},
      "rows": {"type": "array", "items": {"type": "object"}},
      "chart_configs": {"type": "array"},
      "insight": {"type": "string"},
      "query_id": {"type": "string"}
    }
  },
  "auth_scope": "read:tenant_data",
  "audit_action": "orca.query",
  "error_codes": {
    "401": "Invalid or expired JWT",
    "403": "Agent scopes do not include read:tenant_data",
    "429": "Rate limit exceeded",
    "422": "Question violates SQL allowlist or schema drift"
  }
}
```

### Tool 2: `orca.rag.search`

Wraps `POST /api/rag/search`.

```json
{
  "name": "orca.rag.search",
  "description": "Semantic search over the org's document corpus. Returns ranked passages with source attribution.",
  "input_schema": {
    "type": "object",
    "properties": {
      "question": {"type": "string"},
      "top_k": {"type": "integer", "default": 5},
      "doc_types": {"type": "array", "items": {"type": "string"}, "description": "Filter by doc type: contract, policy, report"}
    },
    "required": ["question"]
  },
  "output_schema": {
    "type": "object",
    "properties": {
      "passages": {"type": "array", "items": {"type": "object", "properties": {"text": {"type": "string"}, "source": {"type": "string"}, "score": {"type": "number"}}}},
      "answer": {"type": "string"}
    }
  },
  "auth_scope": "read:tenant_corpus",
  "audit_action": "orca.rag.search",
  "error_codes": {"401": "Invalid JWT", "403": "Scope missing", "429": "Rate limit"}
}
```

### Tool 3: `orca.semantic.lookup`

New read-only endpoint (or wraps capability registry). Returns the definition of a named KPI or metric.

```json
{
  "name": "orca.semantic.lookup",
  "description": "Look up the definition, formula, and grain of a named KPI or metric.",
  "input_schema": {
    "type": "object",
    "properties": {
      "metric_name": {"type": "string", "description": "e.g. 'gross_margin', 'billing_gap', 'ar_days'"}
    },
    "required": ["metric_name"]
  },
  "output_schema": {
    "type": "object",
    "properties": {
      "name": {"type": "string"},
      "display_name": {"type": "string"},
      "formula": {"type": "string"},
      "grain": {"type": "string"},
      "unit": {"type": "string"},
      "template": {"type": "string"}
    }
  },
  "auth_scope": "read:schema_ddl",
  "audit_action": "orca.semantic.lookup",
  "error_codes": {"404": "Metric not found", "401": "Invalid JWT"}
}
```

**Implementation note for `orca.semantic.lookup`:** Can be implemented in ~30 LOC as a new `GET /api/orgs/current/semantic/metric/{name}` endpoint that reads from `metrics.yml` via the existing semantic registry. This is the only net-new endpoint; tools 1 and 2 wrap existing routes.

## Auth flow

```
External agent token issuance (Year 2 full: OAuth2 client_credentials)
Year 1 prototype: API key issued via admin dashboard → stored as JWT signed with SUPABASE_JWT_SECRET

JWT payload:
{
  "sub": "agent:<agent_name>",        ← used as user_id in audit_log
  "org_id": "<tenant_id>",
  "scopes": ["read:tenant_data", "read:tenant_corpus", "read:schema_ddl"],
  "agent_name": "ExternalCopilot",
  "iat": ..., "exp": ...
}

Gateway extracts:
  org_id   → X-App-Org-Id (existing header convention)
  sub      → X-App-User
  scopes   → validated against tool.auth_scope before dispatch
```

Auth is tenant-scoped: a gateway token for org A cannot call org B's data (same isolation as the existing `_build_access_context` check).

## Policy enforcement

| Policy layer | Where it runs | Implementation |
|---|---|---|
| JWT verification | Gateway entry | `auth.py:_verify_supabase_jwt()` (reused) |
| Scope check | Gateway, pre-dispatch | New: `if tool.auth_scope not in jwt.scopes → 403` |
| RBAC (role) | Existing routers | Unchanged — routers check role from request context |
| Rate limiting | Gateway entry | `routers/_deps.py:_check_rate_limit()` (reused, keyed by org_id + tool) |
| Audit log | Gateway post-dispatch | `routers/_audit.py:_append_audit_log()` (reused, action=tool.name) |
| PII masking | Gateway response | `pii.mask()` applied to narrative fields before returning |

The gateway adds one new check (scope) and reuses all existing policy infrastructure. No new enforcement code beyond the scope check.

## Transport: HTTP vs stdio

**HTTP MCP chosen.** Reasoning:
- ORCA is a web service, not a local process — stdio MCP requires local process co-location.
- HTTP MCP matches existing FastAPI deployment model (Railway, future K8s).
- Auth header (`Authorization: Bearer`) is standard HTTP; no special transport needed.
- Claude Code and OpenAI Assistants both support HTTP MCP endpoints.

Stdio MCP deferred: only relevant if ORCA is embedded as a local tool in a developer's environment (future CLI product).

## PM Decision Point

> **Choose one and confirm before engineering starts:**

- **[ ] Option A — Year 1 prototype (~5-7 engineering days):**
  - Implement `/mcp/v1/` sub-app with `orca.query` tool only
  - JWT-based auth (reuse existing HS256 path)
  - Wire to `POST /api/query` handler (no business logic changes)
  - Validates architecture before first MCP-enabled partner appears
  - Estimated cost: 5 days backend + 1 day integration test

- **[ ] Option B — Year 2 backlog:**
  - ADR documented, design frozen, implementation deferred
  - Revisit when first external-agent pilot is confirmed
  - Risk: if a partner asks for MCP support before Year 2, 5-7 day gap is tight

**Recommended: Option A.** The `orca.query` tool is a 50-LOC adapter over an existing handler. Shipping it in Year 1 lets ORCA claim "MCP-compatible" in GTM materials and validates the auth + audit flow before multi-tool complexity arrives.

## Consequences

**Positive:**
- External agents (Claude, OpenAI, Copilot) can use ORCA as a governed analytics tool without direct DB access.
- All external agent calls flow through ORCA's audit log — enterprise compliance requirement met.
- Gateway is thin: no new business logic, no new DB tables (Year 1).
- Capability registry (ADR-014) feeds gateway tool list — adding a new tool is a YAML edit.

**Negative / cost:**
- One new sub-app to maintain (`mcp/v1/`).
- JWT issuance for external agents needs admin UX (Year 2) — Year 1 uses manual key generation.
- `orca.semantic.lookup` requires a new endpoint (~30 LOC) — small but non-zero.

**Future work (Year 2):**
- OAuth2 client_credentials flow for enterprise SSO integration.
- All 5 capabilities from ADR-014 exposed as MCP tools.
- Async tool execution (long-running queries via `POST /mcp/v1/tasks`, `GET /mcp/v1/tasks/{id}`).
- MCP streaming support for `orca.query` via SSE.

## Alternatives considered

1. **Custom HTTP API (no MCP standard)** — rejected: each external agent would need a custom integration; MCP gives us interoperability with Claude, OpenAI, and any MCP-compatible agent framework.
2. **Vendor-specific integrations (OpenAI Functions, Anthropic Tools separately)** — rejected: N integrations vs 1 MCP adapter; maintenance burden scales with agent ecosystem.
3. **Expose existing REST API directly to agents** — rejected: agents bypass governance (RBAC, audit, rate limit) and need full API knowledge; MCP gives a curated, governed surface.
4. **GraphQL gateway** — rejected: MCP is the emerging standard for LLM tool use; GraphQL adds query complexity for this use case.

## References

- Commercialization Strategy §4 — Cross-Agent Orchestration Graph
- [ADR-014](ADR-014-agent-capability-registry.md) — capability registry feeds gateway tool list
- [ADR-009](ADR-009-rag-intent-routing-and-hybrid-fusion.md) — hybrid SQL+RAG fusion (tool 1+2 pipeline)
- MCP spec: https://modelcontextprotocol.io
- `backend/routers/_deps.py` — auth, rate limit, quota (reused by gateway)
- `backend/routers/_audit.py` — audit log writes (reused by gateway)
- `backend/auth.py` — JWT verification (reused by gateway)
