"""ConnectorBase — abstract interface for ORCA data-source connectors.

All connectors must implement this ABC. The methods mirror the lifecycle of a
data-source integration: authenticate → discover → fetch → ingest → audit.

ADR-016 documents design choices and alternatives considered.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ConnectorDocument:
    """Metadata record for a single document/file available in the source."""
    doc_id: str
    name: str
    mime_type: str = ""
    size_bytes: int = 0
    modified_at: str = ""
    path: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class ConnectorScope:
    """Specifies what to fetch: all docs, a specific id, or a date range."""
    doc_id: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    max_rows: int | None = None


class ConnectorBase(ABC):
    """Abstract base class for all ORCA data-source connectors.

    Implementations live in connectors/<source>.py. Each connector is
    instantiated with a config dict (credentials, site URLs, paths, etc.)
    that is validated at construction time.

    Lifecycle:
      1. `test_connection()` — verify credentials/reachability, raise on failure.
      2. `introspect()` — return schema/field metadata for the source.
      3. `list_documents()` — enumerate available documents/sheets/tables.
      4. `fetch(scope)` — return rows as list[dict] for the requested scope.
      5. `audit_action(action, detail)` — write an audit-log entry.
    """

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = dict(config or {})

    @property
    @abstractmethod
    def source_type(self) -> str:
        """Short identifier: 'excel', 'sharepoint', 'gdrive', etc."""

    @abstractmethod
    def test_connection(self) -> dict[str, Any]:
        """Verify credentials and reachability.

        Returns a dict with at least {"ok": bool, "message": str}.
        Raises ConnectorError on hard failure (bad credentials, network error).
        """

    @abstractmethod
    def introspect(self) -> dict[str, Any]:
        """Return schema/metadata about the source.

        Returns a dict describing available tables/sheets/fields.
        The exact structure is connector-specific.
        """

    @abstractmethod
    def list_documents(self) -> list[ConnectorDocument]:
        """Return metadata for all discoverable documents in the source."""

    @abstractmethod
    def fetch(self, scope: ConnectorScope | None = None) -> list[dict[str, Any]]:
        """Fetch data rows for the given scope.

        Returns a list of dicts (column → value). Scope=None means fetch all.
        """

    def audit_action(self, action: str, detail: dict[str, Any] | None = None) -> None:
        """Write an audit-log entry for a connector action.

        Default implementation is a no-op; override to integrate with
        operational_store or external audit sink.
        """


class ConnectorError(Exception):
    """Raised by connector methods on unrecoverable errors."""
