"""Data-source connector package.

ConnectorBase ABC defines the common interface. Each submodule implements one
source type: Excel (wraps data_uploader), SharePoint (stub), Google Drive (stub).

Feature flag: connectors are always importable; OAuth-based connectors require
external credentials to be configured before `test_connection()` succeeds.
"""
from connectors.base import ConnectorBase, ConnectorScope, ConnectorDocument

__all__ = ["ConnectorBase", "ConnectorScope", "ConnectorDocument"]
