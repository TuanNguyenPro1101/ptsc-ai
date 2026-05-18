"""Tests for F-CONN.2 connector interface — ConnectorBase ABC + stubs."""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import pytest

from connectors.base import ConnectorBase, ConnectorDocument, ConnectorError, ConnectorScope
from connectors.excel import ExcelConnector
from connectors.sharepoint import SharePointConnector
from connectors.gdrive import GoogleDriveConnector


# ---------------------------------------------------------------------------
# ConnectorBase ABC contract
# ---------------------------------------------------------------------------

def test_connectorbase_is_abstract():
    with pytest.raises(TypeError):
        ConnectorBase({})  # cannot instantiate abstract class


def test_concrete_must_implement_all_abstract_methods():
    class Incomplete(ConnectorBase):
        source_type = "incomplete"
        def test_connection(self): ...
        def introspect(self): ...
        def list_documents(self): ...
        # fetch is missing

    with pytest.raises(TypeError):
        Incomplete({})


def test_full_concrete_can_be_instantiated():
    class Full(ConnectorBase):
        source_type = "full"
        def test_connection(self): return {"ok": True, "message": "ok"}
        def introspect(self): return {}
        def list_documents(self): return []
        def fetch(self, scope=None): return []

    conn = Full({"key": "val"})
    assert conn.config == {"key": "val"}
    assert conn.source_type == "full"


def test_audit_action_default_is_noop():
    class Full(ConnectorBase):
        source_type = "full"
        def test_connection(self): return {"ok": True, "message": "ok"}
        def introspect(self): return {}
        def list_documents(self): return []
        def fetch(self, scope=None): return []

    conn = Full({})
    # Should not raise
    conn.audit_action("test.action", {"detail": "value"})


# ---------------------------------------------------------------------------
# ConnectorDocument dataclass
# ---------------------------------------------------------------------------

def test_connector_document_defaults():
    doc = ConnectorDocument(doc_id="abc", name="file.xlsx")
    assert doc.doc_id == "abc"
    assert doc.name == "file.xlsx"
    assert doc.mime_type == ""
    assert doc.size_bytes == 0
    assert doc.extra == {}


def test_connector_scope_defaults():
    scope = ConnectorScope()
    assert scope.doc_id is None
    assert scope.date_from is None
    assert scope.max_rows is None


# ---------------------------------------------------------------------------
# ExcelConnector
# ---------------------------------------------------------------------------

def test_excel_connector_source_type():
    conn = ExcelConnector({"file_path": "/tmp/x.xlsx", "db_path": "/tmp/x.db"})
    assert conn.source_type == "excel"


def test_excel_test_connection_missing_path():
    conn = ExcelConnector({})
    result = conn.test_connection()
    assert result["ok"] is False
    assert "file_path" in result["message"].lower()


def test_excel_test_connection_file_not_found():
    conn = ExcelConnector({"file_path": "/nonexistent/path/file.xlsx"})
    result = conn.test_connection()
    assert result["ok"] is False
    assert "not found" in result["message"].lower()


def test_excel_test_connection_file_exists(tmp_path):
    f = tmp_path / "data.xlsx"
    f.write_bytes(b"fake-xlsx-content")
    conn = ExcelConnector({"file_path": str(f)})
    result = conn.test_connection()
    assert result["ok"] is True
    assert result["size_bytes"] > 0


def test_excel_list_documents_empty_when_file_missing():
    conn = ExcelConnector({"file_path": "/nonexistent/path.xlsx"})
    docs = conn.list_documents()
    assert docs == []


def test_excel_list_documents_returns_one_doc(tmp_path):
    f = tmp_path / "report.xlsx"
    f.write_bytes(b"fake")
    conn = ExcelConnector({"file_path": str(f)})
    docs = conn.list_documents()
    assert len(docs) == 1
    assert docs[0].name == "report.xlsx"
    assert docs[0].doc_id == str(f.resolve())


def test_excel_connector_default_template():
    conn = ExcelConnector({"file_path": "/tmp/x.xlsx"})
    assert conn._template == "heavy_industry"


def test_excel_connector_custom_template():
    conn = ExcelConnector({"file_path": "/tmp/x.xlsx", "template": "commerce_logistics"})
    assert conn._template == "commerce_logistics"


def test_excel_introspect_returns_sheets_and_counts(tmp_path):
    """introspect() must return non-empty sheets + row counts when pointed at a real xlsx."""
    import os
    template_xlsx = Path(__file__).resolve().parents[2] / "templates" / "heavy_industry" / "excel_template.xlsx"
    if not template_xlsx.exists():
        pytest.skip("heavy_industry template xlsx not present in this checkout")
    conn = ExcelConnector({"file_path": str(template_xlsx), "template": "heavy_industry"})
    meta = conn.introspect()
    assert meta["source_type"] == "excel"
    assert meta["template"] == "heavy_industry"
    assert isinstance(meta["sheets"], list) and len(meta["sheets"]) > 0
    assert meta["row_count_estimate"] >= 1
    assert "row_counts_by_sheet" in meta


def test_excel_fetch_returns_rows_with_sheet_tag(tmp_path):
    template_xlsx = Path(__file__).resolve().parents[2] / "templates" / "heavy_industry" / "excel_template.xlsx"
    if not template_xlsx.exists():
        pytest.skip("heavy_industry template xlsx not present in this checkout")
    conn = ExcelConnector({"file_path": str(template_xlsx), "template": "heavy_industry"})
    rows = conn.fetch()
    assert isinstance(rows, list) and len(rows) > 0
    assert all("_sheet" in r for r in rows)


def test_excel_fetch_respects_max_rows(tmp_path):
    template_xlsx = Path(__file__).resolve().parents[2] / "templates" / "heavy_industry" / "excel_template.xlsx"
    if not template_xlsx.exists():
        pytest.skip("heavy_industry template xlsx not present in this checkout")
    conn = ExcelConnector({"file_path": str(template_xlsx), "template": "heavy_industry"})
    rows = conn.fetch(scope=ConnectorScope(max_rows=2))
    assert len(rows) <= 2


# ---------------------------------------------------------------------------
# SharePoint stub
# ---------------------------------------------------------------------------

def test_sharepoint_source_type():
    conn = SharePointConnector({})
    assert conn.source_type == "sharepoint"


def test_sharepoint_test_connection_raises_not_implemented():
    conn = SharePointConnector({})
    with pytest.raises(NotImplementedError):
        conn.test_connection()


def test_sharepoint_list_documents_raises_not_implemented():
    conn = SharePointConnector({})
    with pytest.raises(NotImplementedError):
        conn.list_documents()


def test_sharepoint_fetch_raises_not_implemented():
    conn = SharePointConnector({})
    with pytest.raises(NotImplementedError):
        conn.fetch()


# ---------------------------------------------------------------------------
# Google Drive stub
# ---------------------------------------------------------------------------

def test_gdrive_source_type():
    conn = GoogleDriveConnector({})
    assert conn.source_type == "gdrive"


def test_gdrive_test_connection_raises_not_implemented():
    conn = GoogleDriveConnector({})
    with pytest.raises(NotImplementedError):
        conn.test_connection()


def test_gdrive_list_documents_raises_not_implemented():
    conn = GoogleDriveConnector({})
    with pytest.raises(NotImplementedError):
        conn.list_documents()


def test_gdrive_fetch_raises_not_implemented():
    conn = GoogleDriveConnector({})
    with pytest.raises(NotImplementedError):
        conn.fetch()


# ---------------------------------------------------------------------------
# ConnectorError
# ---------------------------------------------------------------------------

def test_connector_error_is_exception():
    err = ConnectorError("something broke")
    assert isinstance(err, Exception)
    assert str(err) == "something broke"
