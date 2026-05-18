"""Google Drive connector stub — F-CONN.2 (Year 1 roadmap item, not yet shipped).

STUB: all methods raise NotImplementedError until OAuth2 + Drive API v3
integration is implemented. See ADR-016 for the planned implementation.

Config keys (for future use):
  - credentials_json (str | dict): service account JSON or OAuth2 client credentials
  - folder_id        (str, optional): root folder to enumerate (default: Drive root)
  - shared_drive_id  (str, optional): Shared Drive (Team Drive) ID
"""
from __future__ import annotations

from typing import Any

from connectors.base import ConnectorBase, ConnectorDocument, ConnectorError, ConnectorScope


class GoogleDriveConnector(ConnectorBase):
    source_type = "gdrive"

    def test_connection(self) -> dict[str, Any]:
        raise NotImplementedError(
            "Google Drive connector is not yet implemented. "
            "See ADR-016 for the planned Drive API v3 OAuth2 integration."
        )

    def introspect(self) -> dict[str, Any]:
        raise NotImplementedError("Google Drive connector not yet implemented.")

    def list_documents(self) -> list[ConnectorDocument]:
        raise NotImplementedError("Google Drive connector not yet implemented.")

    def fetch(self, scope: ConnectorScope | None = None) -> list[dict[str, Any]]:
        raise NotImplementedError("Google Drive connector not yet implemented.")

    # ── Planned implementation sketch (for future engineer) ──────────────────
    # def _build_service(self):
    #     from googleapiclient.discovery import build
    #     from google.oauth2.service_account import Credentials
    #     creds = Credentials.from_service_account_info(self.config["credentials_json"])
    #     return build("drive", "v3", credentials=creds)
    #
    # def list_documents(self) -> list[ConnectorDocument]:
    #     svc = self._build_service()
    #     folder_id = self.config.get("folder_id") or "root"
    #     results = svc.files().list(
    #         q=f"'{folder_id}' in parents and trashed=false",
    #         fields="files(id,name,mimeType,size,modifiedTime)",
    #     ).execute()
    #     return [ConnectorDocument(doc_id=f["id"], name=f["name"], ...) for f in results["files"]]
