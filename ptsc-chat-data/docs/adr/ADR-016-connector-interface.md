# ADR-016 — Connector Interface Design

**Status:** Accepted  
**Date:** 2026-05-18  
**Deciders:** Brian Nguyen (PM), Engineering lead  
**Related:** ADR-015 (MCP Gateway), PM decision F-CONN.1 (2026-05-18 CTO brief)

---

## Context

ORCA needs to ingest structured data from multiple sources: Excel uploads (already shipped), SharePoint document libraries, and Google Drive. Each source has a different auth model, discovery mechanism, and fetch pattern. Without a common interface, every new source requires end-to-end changes across the router, pipeline, and UI.

PM decision F-CONN.1 (recorded 2026-05-18): ship SharePoint + Google Drive connectors as Year-1 roadmap items; DB connector (direct Postgres/MySQL read) deferred to Year 2.

---

## Decision

**Define a `ConnectorBase` ABC in `backend/connectors/base.py`** with five abstract methods:

| Method | Purpose |
|---|---|
| `test_connection() → dict` | Verify credentials and reachability |
| `introspect() → dict` | Return schema/field metadata for the source |
| `list_documents() → list[ConnectorDocument]` | Enumerate available documents |
| `fetch(scope) → list[dict]` | Return rows for a requested scope |
| `audit_action(action, detail)` | Write audit-log entry (default no-op) |

**Three implementations ship now:**

| Connector | File | Status |
|---|---|---|
| `ExcelConnector` | `connectors/excel.py` | Implemented — thin adapter over `data_uploader.py` |
| `SharePointConnector` | `connectors/sharepoint.py` | Stub — raises `NotImplementedError` |
| `GoogleDriveConnector` | `connectors/gdrive.py` | Stub — raises `NotImplementedError` |

**Design choices:**

- **Adapter pattern for Excel**: `ExcelConnector` wraps `data_uploader.import_excel` and `read_import_source` rather than moving their code. This avoids breaking existing callers and keeps the migration surgical (CLAUDE.md principle 3).
- **Stubs raise `NotImplementedError`**: clearer than returning empty results. The error message names the ADR so future engineers know where to start.
- **`ConnectorDocument` dataclass**: standardized metadata record — enables a unified document-picker UI regardless of source.
- **`ConnectorScope` dataclass**: parameterizes fetch (by doc_id, date range, row limit) without overloading method signatures.
- **No factory / registry yet**: with only 1 real + 2 stub connectors, a factory adds no value. Add when there are 4+ connectors.

---

## Consequences

**Positive:**
- New connector = new file in `connectors/` + register in one dict; no router changes.
- Stubs are importable and testable (interface compliance) even before OAuth is wired.
- Audit hook is available to all connectors from day one.

**Negative:**
- Stubs will raise `NotImplementedError` at runtime until implemented — UI must guard.
- `ConnectorBase.audit_action` default no-op means implementors can forget to override it.

---

## Alternatives considered

**A. Protocol (structural subtyping)** — no ABC, just duck-typing. Rejected: no IDE autocompletion, no enforcement at class definition.

**B. Plugin architecture (entry_points)** — connectors registered as package extras. Overkill for 3 connectors with a single team.

**C. Generic SDK wrapper** — wrap a third-party multi-connector library. No mature Python library covers Excel + SharePoint + GDrive uniformly at our security requirements.

---

## Implementation plan (SharePoint)

1. Register Azure app, request `Files.Read.All` scope.
2. Implement `_acquire_token()` using MSAL device flow or client credentials.
3. `list_documents()` → `GET /sites/{site}/drives/{drive}/root/children` (MS Graph v1.0).
4. `fetch()` → download file → delegate to `ExcelConnector.fetch()` for `.xlsx`.
5. Wire `audit_action()` to `OperationalStore.append_audit_log`.

## Implementation plan (Google Drive)

1. Create service account in GCP, grant Drive read scope.
2. `_build_service()` via `google-api-python-client`.
3. `list_documents()` → `files().list(q="'{folder}' in parents")`.
4. `fetch()` → export as CSV/xlsx → delegate to `ExcelConnector.fetch()`.
5. Wire audit.

---

## References

- [PM decision F-CONN.1](../../GTM%20strategy/04-execution-todos.md)
- [ADR-015 MCP Gateway](ADR-015-mcp-gateway-architecture.md)
- MS Graph Files API: https://learn.microsoft.com/en-us/graph/api/driveitem-list-children
- Google Drive API v3: https://developers.google.com/drive/api/v3/reference/files/list
