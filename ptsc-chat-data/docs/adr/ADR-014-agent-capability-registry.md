# ADR-014: Agent Capability Registry v0 — schema + storage

- **Status:** Proposed (Year 1 design only; runtime enforcement in Year 2)
- **Date:** 2026-05-17
- **Deciders:** Brian Nguyen (+ contributors)

## Context

ORCA's Year 1 north-star (Commercialization Strategy §6) requires an **Agent Identity & Capability Registry** as one of six moats. The problem: enterprises adopting ORCA will run dozens of agents (FinanceVarianceAgent, ProcurementAgent, ContractAgent, PMOAgent, RiskAgent) with overlapping access patterns, unclear ownership, and no audit trail per capability.

Year 1 scope: **design + inventory only.** Runtime governance (policy enforcement at call time, reliability scoring from production telemetry) defers to Year 2. The registry must be designed now so that ORCA's audit log, export bundles, and MCP gateway (ADR-015) can reference a stable capability identifier from day one.

Existing ORCA capabilities already running that need to be modeled as the first registry entries:
1. `orca.query` — SQL analytics (POST /api/query)
2. `orca.rag.search` — document search (POST /api/rag/search)
3. `orca.template.apply` — template provisioning (POST /api/orgs/current/template)
4. `orca.data.import` — data ingestion (POST /api/orgs/current/data/import)
5. `orca.org.export` — org bundle export (GET /api/orgs/current/export)

## Decision

**YAML as source-of-truth, DB table as runtime cache (Option C — hybrid).**

A file `registry/capabilities.yaml` is the authoritative definition. On startup, the backend reads it into an in-memory dict (and optionally syncs to a DB table for future JOIN with audit_log). This mirrors how `templates/*/metrics.yml` is the KPI source-of-truth.

No runtime enforcement in Year 1 — the registry is read-only metadata used for documentation, audit log enrichment (populating `action` and `source` fields), and MCP gateway tool definitions (ADR-015).

## Schema

Each registry entry has the following fields:

```yaml
# registry/capabilities.yaml
- name: orca.query              # unique dotted identifier — used in audit_log.action
  display_name: SQL Analytics Query
  description: Runs a Vietnamese NL question through the planner → SQL → rows pipeline.
  owner: backend-core
  version: "1.0.0"
  permissions:
    - read:tenant_data          # can read org's SQLite mart
    - write:audit_log           # writes every call to audit_log
    - read:schema_ddl           # reads SCHEMA_DDL / ALLOWED_TABLES
  restrictions:
    - cannot_access_other_tenants
    - cannot_write_tenant_data
  endpoint: POST /api/query
  cost_profile:
    avg_cost_usd: 0.002         # LLM token cost per call (gpt-4o-mini)
    p95_latency_ms: 1500        # from hybrid_eval baseline
  reliability_score: null       # computed from audit_log in Year 2
  audit_history_ref: audit_log  # tenant_id + action=query
  created_at: "2026-05-17"
  updated_at: "2026-05-17"
```

**Full field spec:**

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes | Unique dotted identifier — also used as `action` in audit_log |
| `display_name` | string | yes | Human-readable name for UI / registry browser |
| `description` | string | yes | One-sentence purpose statement |
| `owner` | string | yes | Team or person responsible |
| `version` | semver string | yes | Capability schema version |
| `permissions` | list[string] | yes | Scopes granted: `read:tenant_data`, `write:audit_log`, etc. |
| `restrictions` | list[string] | no | Hard exclusions: `cannot_export_payroll`, etc. |
| `endpoint` | string | no | Primary HTTP endpoint this capability wraps |
| `cost_profile.avg_cost_usd` | float | no | Average cost per call in USD |
| `cost_profile.p95_latency_ms` | int | no | P95 latency from telemetry |
| `reliability_score` | float 0-100 | no | Computed from audit_log — null until Year 2 telemetry available |
| `audit_history_ref` | string | no | DB table or pointer (e.g. `audit_log WHERE action=orca.query`) |
| `created_at` | ISO date | yes | When this capability was first registered |
| `updated_at` | ISO date | yes | Last definition update |

## 5 existing ORCA capabilities as concrete registry entries

```yaml
capabilities:

  - name: orca.query
    display_name: SQL Analytics Query
    description: Plans + executes a Vietnamese NL question against org's SQLite mart.
    owner: backend-core
    version: "1.0.0"
    permissions: [read:tenant_data, write:audit_log, read:schema_ddl]
    restrictions: [cannot_access_other_tenants, cannot_write_tenant_data]
    endpoint: POST /api/query
    cost_profile: {avg_cost_usd: 0.002, p95_latency_ms: 1500}
    reliability_score: null
    audit_history_ref: audit_log
    created_at: "2026-05-17"
    updated_at: "2026-05-17"

  - name: orca.rag.search
    display_name: Document Search (RAG)
    description: Semantic search over org's document corpus via embedding similarity.
    owner: backend-core
    version: "1.0.0"
    permissions: [read:tenant_corpus, write:audit_log]
    restrictions: [cannot_access_other_tenants]
    endpoint: POST /api/rag/search
    cost_profile: {avg_cost_usd: 0.001, p95_latency_ms: 500}
    reliability_score: null
    audit_history_ref: audit_log
    created_at: "2026-05-17"
    updated_at: "2026-05-17"

  - name: orca.template.apply
    display_name: Template Provisioning
    description: Applies an industry template (schema + KPIs + personas) to an org.
    owner: backend-core
    version: "1.0.0"
    permissions: [write:tenant_schema, write:audit_log, read:template_catalog]
    restrictions: [admin_role_required, cannot_apply_to_other_tenants]
    endpoint: POST /api/orgs/current/template
    cost_profile: {avg_cost_usd: 0.000, p95_latency_ms: 200}
    reliability_score: null
    audit_history_ref: audit_log
    created_at: "2026-05-17"
    updated_at: "2026-05-17"

  - name: orca.data.import
    display_name: Data Import (Excel → SQLite)
    description: Ingests an Excel workbook into an isolated per-org SQLite mart.
    owner: backend-core
    version: "1.0.0"
    permissions: [write:tenant_data, write:audit_log, read:template_schema]
    restrictions: [admin_role_required, sqlite_only_in_v1, 50mb_limit_trial]
    endpoint: POST /api/orgs/current/data/import
    cost_profile: {avg_cost_usd: 0.000, p95_latency_ms: 5000}
    reliability_score: null
    audit_history_ref: audit_log
    created_at: "2026-05-17"
    updated_at: "2026-05-17"

  - name: orca.org.export
    display_name: Org Bundle Export
    description: Exports full org data bundle (queries, feedback, audit log) with optional PII masking.
    owner: backend-core
    version: "1.0.0"
    permissions: [read:tenant_data, read:audit_log, read:feedback]
    restrictions: [admin_role_required, cannot_export_other_tenants]
    endpoint: GET /api/orgs/current/export
    cost_profile: {avg_cost_usd: 0.000, p95_latency_ms: 300}
    reliability_score: null
    audit_history_ref: audit_log
    created_at: "2026-05-17"
    updated_at: "2026-05-17"
```

## Storage decision

**Option C (hybrid) chosen.** Reasoning:

- **YAML source-of-truth**: version-controlled, reviewable in PRs, static analysis possible (e.g. check that every endpoint has a registry entry). Mirrors how `templates/*/metrics.yml` works.
- **In-memory dict at runtime**: loaded once on startup, O(1) name lookup. No DB round-trip for audit_log enrichment.
- **Optional DB sync (Year 2)**: when reliability scoring needs JOIN with audit_log (`SELECT COUNT(*) FROM audit_log WHERE action = capability.name`), sync YAML → `dim_capability` table on startup.

Option A (DB only) rejected: editing capabilities requires a migration, not a PR.
Option B (YAML only) accepted for Year 1: DB cache deferred until JOIN is needed.

## Consequences

**Positive:**
- MCP gateway (ADR-015) can read `registry/capabilities.yaml` to auto-generate tool schemas.
- Audit log entries can reference `name` (e.g. `action="orca.query"`) for structured querying.
- Org export bundles can include capability metadata, satisfying enterprise compliance requirements.
- Year 2 reliability scoring has a clean foreign key (`audit_log.action` → `capability.name`).

**Negative / cost:**
- Manual maintenance: adding a new endpoint requires updating `registry/capabilities.yaml`.
- No enforcement in Year 1 — the registry is a paper record, not a runtime gate.

**Future work (Year 2):**
- Runtime enforcement: capability check before route handler executes (middleware or decorator).
- Reliability scoring: nightly job reads `audit_log` GROUP BY action → populates `reliability_score`.
- Admin UI: simple CRUD for registry entries (non-blocking until partner onboarding).

## Alternatives considered

1. **DB table only** — rejected: migrations required for every field change; no Git diff visibility.
2. **YAML only, no DB** — accepted for Year 1 (see above).
3. **External registry vendor (OPA, Styra)** — rejected: overkill for Year 1; adds external dependency.
4. **Flat list in CLAUDE.md** — rejected: CLAUDE.md is for coding conventions, not runtime metadata.

## References

- Commercialization Strategy §6 — AI Identity & Capability Registry
- `backend/operational_store.py` — audit_log schema (`tenant_id`, `user_id`, `action`, `source`)
- `templates/*/metrics.yml` — YAML-as-source-of-truth pattern (precedent)
- ADR-015 (MCP Gateway) — gateway reads capability registry for tool schema generation
