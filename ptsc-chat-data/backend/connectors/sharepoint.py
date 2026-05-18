"""SharePoint connector stub — F-CONN.2 (Year 1 roadmap item, not yet shipped).

STUB: all methods raise NotImplementedError until OAuth2 + MS Graph integration
is implemented. See ADR-016 for the planned implementation.

Config keys (for future use):
  - tenant_id    (str): Azure AD tenant
  - client_id    (str): App registration client ID
  - client_secret(str): App secret (or use device-flow)
  - site_url     (str): SharePoint site URL
  - drive_id     (str, optional): specific document library
"""
from __future__ import annotations

from typing import Any

from connectors.base import ConnectorBase, ConnectorDocument, ConnectorError, ConnectorScope


class SharePointConnector(ConnectorBase):
    source_type = "sharepoint"

    def test_connection(self) -> dict[str, Any]:
        raise NotImplementedError(
            "SharePoint connector is not yet implemented. "
            "See ADR-016 for the planned MS Graph OAuth2 integration."
        )

    def introspect(self) -> dict[str, Any]:
        raise NotImplementedError("SharePoint connector not yet implemented.")

    def list_documents(self) -> list[ConnectorDocument]:
        raise NotImplementedError("SharePoint connector not yet implemented.")

    def fetch(self, scope: ConnectorScope | None = None) -> list[dict[str, Any]]:
        raise NotImplementedError("SharePoint connector not yet implemented.")

    # ── Planned implementation sketch (for future engineer) ──────────────────
    # def _acquire_token(self) -> str:
    #     """OAuth2 device-flow: https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"""
    #     ...
    #
    # def _graph_get(self, path: str) -> dict:
    #     """GET https://graph.microsoft.com/v1.0/{path}"""
    #     ...
    #
    # def list_documents(self) -> list[ConnectorDocument]:
    #     drive_id = self.config.get("drive_id") or "root"
    #     items = self._graph_get(f"sites/{self.config['site_url']}/drives/{drive_id}/root/children")
    #     return [ConnectorDocument(doc_id=i["id"], name=i["name"], ...) for i in items["value"]]
