# ruff: noqa: E402
"""#2b — RAG document endpoints: upload / list / delete.

Tests cover:
- Successful upload returns OrgDocumentUploadResponse shape
- Invalid extension → 400
- RagDocLimitError → 402
- Non-admin → 403
- Trial user → 402
- List: empty then populated after upload
- Tenant isolation: org-A docs not visible to org-B
- Delete: 204 on success, 404 when missing or wrong tenant
- Invite seat-limit enforcement (#1 AC)
"""

import sys
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from openpyxl import Workbook

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _setup_settings(tmp_path, monkeypatch, db_name: str = "rag_docs.db"):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / db_name))
    monkeypatch.setattr(main.settings, "DB_PATH", str(tmp_path / db_name))
    monkeypatch.setattr(main.settings, "OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(main.settings, "APP_API_KEY", "local-secret")
    monkeypatch.setattr(main.settings, "DATA_CONNECTOR", "sqlite")


def _admin_headers(org_id: str = "rag-org", user: str = "admin@example.com") -> dict[str, str]:
    return {
        "X-App-Key": "local-secret",
        "X-App-Org-Id": org_id,
        "X-App-User": user,
        "X-App-Role": "admin",
    }


def _viewer_headers(org_id: str = "rag-org", user: str = "viewer@example.com") -> dict[str, str]:
    return {
        "X-App-Key": "local-secret",
        "X-App-Org-Id": org_id,
        "X-App-User": user,
        "X-App-Role": "viewer",
    }


def _trial_headers(org_id: str = "rag-org", user: str = "trial@example.com") -> dict[str, str]:
    return {
        "X-App-Key": "local-secret",
        "X-App-Org-Id": org_id,
        "X-App-User": user,
        "X-App-Role": "trial",
    }


def _provision_org(client: TestClient, org_id: str = "rag-org", user: str = "admin@example.com") -> None:
    res = client.post(
        "/api/auth/post-signup",
        headers={"X-App-Key": "local-secret"},
        json={
            "user_id": user,
            "email": user,
            "org_name": "RAG Test Org",
            "org_id": org_id,
            "industry": "heavy_industry",
            "role": "admin",
            "plan": "trial",
        },
    )
    assert res.status_code == 200


def _fake_ingest_result(
    doc_id: str = "doc_abc123",
    chunks: int = 3,
    *,
    doc_type: str = "policy",
    telemetry: dict | None = None,
):
    return SimpleNamespace(
        doc_id=doc_id,
        title="Test Doc",
        doc_type=doc_type,
        chunks=chunks,
        telemetry=telemetry or {},
    )


def _fake_doc_record(doc_id: str = "doc_abc123", tenant_id: str = "rag-org") -> dict:
    return {
        "doc_id": doc_id,
        "title": "Test Doc",
        "doc_type": "policy",
        "created_at": "2026-05-23T00:00:00+00:00",
        "size": 1024,
    }


def _txt_upload(filename: str = "policy.txt") -> tuple[str, tuple]:
    return ("file", (filename, b"dummy content", "text/plain"))


def _xlsx_bytes(rows: list[list[object]]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Upload tests
# ---------------------------------------------------------------------------


def test_upload_document_returns_upload_response(tmp_path, monkeypatch) -> None:
    _setup_settings(tmp_path, monkeypatch)
    monkeypatch.setattr("document_store.ingest_document", lambda *a, **kw: _fake_ingest_result())

    with TestClient(main.app) as client:
        _provision_org(client)
        res = client.post(
            "/api/orgs/current/documents",
            headers=_admin_headers(),
            files=[_txt_upload("report.txt")],
        )
    assert res.status_code == 200
    payload = res.json()
    assert payload["doc_id"] == "doc_abc123"
    assert payload["chunks"] == 3
    assert payload["doc_type"] == "policy"


def test_upload_document_surfaces_ingest_telemetry(tmp_path, monkeypatch) -> None:
    _setup_settings(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "document_store.ingest_document",
        lambda *a, **kw: _fake_ingest_result(
            telemetry={
                "conversion_status": "failed",
                "parser_used": "openpyxl",
                "sheet_count": 2,
                "table_count": 1,
                "checksum": "abc123",
                "idempotent": True,
                "duplicate_of_doc_id": "doc_abc123",
                "warnings": ["MarkItDown produced empty output"],
            }
        ),
    )

    with TestClient(main.app) as client:
        _provision_org(client)
        res = client.post(
            "/api/orgs/current/documents",
            headers=_admin_headers(),
            files=[_txt_upload("report.xlsx")],
        )
    assert res.status_code == 200
    payload = res.json()
    assert payload["conversion_status"] == "failed"
    assert payload["parser_used"] == "openpyxl"
    assert payload["sheet_count"] == 2
    assert payload["table_count"] == 1
    assert payload["checksum"] == "abc123"
    assert payload["idempotent"] is True
    assert payload["duplicate_of_doc_id"] == "doc_abc123"
    assert payload["warnings"] == ["MarkItDown produced empty output"]
    assert payload["conversion_warning"] == "MarkItDown produced empty output"


def test_tabular_numeric_detector_honors_boundary(tmp_path) -> None:
    from document_store import (
        TABULAR_NUMERIC_MIN_ROWS,
        TABULAR_NUMERIC_RATIO,
        detect_structured_data_nudge,
    )

    rows_above = [["sku", "qty", "revenue"]] + [[f"SKU-{i}", i, i * 1000] for i in range(TABULAR_NUMERIC_MIN_ROWS)]
    above = tmp_path / "sales_numeric.xlsx"
    above.write_bytes(_xlsx_bytes(rows_above))
    hint = detect_structured_data_nudge(above)
    assert hint is not None
    assert hint["type"] == "structured_data_nudge"
    assert hint["source_kind"] == "document"
    assert hint["numeric_ratio"] >= TABULAR_NUMERIC_RATIO

    rows_below = [["sku", "customer", "qty"]] + [[f"SKU-{i}", f"Customer {i}", i] for i in range(TABULAR_NUMERIC_MIN_ROWS)]
    below = tmp_path / "sales_mixed.xlsx"
    below.write_bytes(_xlsx_bytes(rows_below))
    assert detect_structured_data_nudge(below) is None


def test_upload_tabular_xlsx_returns_structured_data_nudge(tmp_path, monkeypatch) -> None:
    _setup_settings(tmp_path, monkeypatch)
    monkeypatch.setattr("document_store.ingest_document", lambda *a, **kw: _fake_ingest_result())

    content = _xlsx_bytes([["sku", "qty", "revenue"]] + [[f"SKU-{i}", i, i * 1000] for i in range(5)])
    with TestClient(main.app) as client:
        _provision_org(client)
        res = client.post(
            "/api/orgs/current/documents",
            headers=_admin_headers(),
            files=[(
                "file",
                (
                    "monthly_sales.xlsx",
                    content,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            )],
        )
    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["upload_hints"][0]["type"] == "structured_data_nudge"
    assert "nhập như bộ dữ liệu" in payload["upload_hints"][0]["message"]


def test_upload_document_accepts_markitdown_office_formats(tmp_path, monkeypatch) -> None:
    """R2-13: Growth RAG upload should accept Office formats that MarkItDown can
    normalize, including PPTX and XLSX.
    """
    _setup_settings(tmp_path, monkeypatch)
    monkeypatch.setattr(main.settings, "MARKITDOWN_ENABLED", False)

    uploaded: list[str] = []

    def _fake_ingest(*args, **_kw):
        uploaded.append(Path(args[0]).suffix.lower())
        return _fake_ingest_result(doc_id=f"doc_{len(uploaded)}", chunks=1)

    monkeypatch.setattr("document_store.ingest_document", _fake_ingest)

    with TestClient(main.app) as client:
        _provision_org(client)
        for filename, content_type in (
            ("bao_cao_san_xuat.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
            ("bao_gia_gia_cong.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ):
            res = client.post(
                "/api/orgs/current/documents",
                headers=_admin_headers(),
                files=[("file", (filename, b"dummy office content", content_type))],
            )
            assert res.status_code == 200, res.text

    assert uploaded == [".pptx", ".xlsx"]


def test_upload_document_rejects_unsupported_extension(tmp_path, monkeypatch) -> None:
    _setup_settings(tmp_path, monkeypatch)

    with TestClient(main.app) as client:
        _provision_org(client)
        res = client.post(
            "/api/orgs/current/documents",
            headers=_admin_headers(),
            files=[("file", ("archive.zip", b"PK", "application/zip"))],
        )
    assert res.status_code == 400
    assert "Định dạng" in res.json()["detail"]


def test_upload_document_returns_402_when_rag_limit_reached(tmp_path, monkeypatch) -> None:
    _setup_settings(tmp_path, monkeypatch)
    from document_store import RagDocLimitError

    def _raise(*a, **kw):
        raise RagDocLimitError("Đã đạt giới hạn tài liệu RAG của gói.")

    monkeypatch.setattr("document_store.ingest_document", _raise)

    with TestClient(main.app) as client:
        _provision_org(client)
        res = client.post(
            "/api/orgs/current/documents",
            headers=_admin_headers(),
            files=[_txt_upload("policy.txt")],
        )
    assert res.status_code == 402


# ---------------------------------------------------------------------------
# Add-from-URL tests (Firecrawl P1 — URL ingested as a standalone RAG doc)
# ---------------------------------------------------------------------------


def _fake_scrape(*_a, **_kw):
    from firecrawl_client import ScrapeResult
    return ScrapeResult(markdown="# Tiêu đề\n\nNội dung trang web.", title="Trang ví dụ", source_url="https://example.com")


def test_add_url_document_returns_upload_response(tmp_path, monkeypatch) -> None:
    _setup_settings(tmp_path, monkeypatch)
    monkeypatch.setattr(main.settings, "FIRECRAWL_ENABLED", True)
    monkeypatch.setattr("firecrawl_client.scrape_url", _fake_scrape)
    monkeypatch.setattr(
        "document_store.ingest_document",
        lambda *a, **kw: _fake_ingest_result(doc_id="doc_url_1", chunks=2),
    )

    with TestClient(main.app) as client:
        _provision_org(client)
        res = client.post(
            "/api/orgs/current/documents/from-url",
            headers=_admin_headers(),
            json={"url": "https://example.com"},
        )
    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["doc_id"] == "doc_url_1"
    assert payload["chunks"] == 2


def test_add_url_document_403_when_feature_disabled(tmp_path, monkeypatch) -> None:
    _setup_settings(tmp_path, monkeypatch)
    monkeypatch.setattr(main.settings, "FIRECRAWL_ENABLED", False)

    with TestClient(main.app) as client:
        _provision_org(client)
        res = client.post(
            "/api/orgs/current/documents/from-url",
            headers=_admin_headers(),
            json={"url": "https://example.com"},
        )
    assert res.status_code == 403


def test_add_url_document_503_when_firecrawl_unavailable(tmp_path, monkeypatch) -> None:
    _setup_settings(tmp_path, monkeypatch)
    monkeypatch.setattr(main.settings, "FIRECRAWL_ENABLED", True)

    def _unavailable(*_a, **_kw):
        from firecrawl_client import FirecrawlUnavailable
        raise FirecrawlUnavailable("Không kết nối được Firecrawl.")

    monkeypatch.setattr("firecrawl_client.scrape_url", _unavailable)

    with TestClient(main.app) as client:
        _provision_org(client)
        res = client.post(
            "/api/orgs/current/documents/from-url",
            headers=_admin_headers(),
            json={"url": "https://example.com"},
        )
    assert res.status_code == 503


def test_add_url_document_402_when_rag_limit_reached(tmp_path, monkeypatch) -> None:
    """URL ingestion counts against the per-tier RAG doc limit, like a file upload."""
    _setup_settings(tmp_path, monkeypatch)
    monkeypatch.setattr(main.settings, "FIRECRAWL_ENABLED", True)
    monkeypatch.setattr("firecrawl_client.scrape_url", _fake_scrape)
    from document_store import RagDocLimitError

    def _raise(*a, **kw):
        raise RagDocLimitError("Đã đạt giới hạn tài liệu RAG của gói.")

    monkeypatch.setattr("document_store.ingest_document", _raise)

    with TestClient(main.app) as client:
        _provision_org(client)
        res = client.post(
            "/api/orgs/current/documents/from-url",
            headers=_admin_headers(),
            json={"url": "https://example.com"},
        )
    assert res.status_code == 402


def test_add_url_document_403_for_non_admin(tmp_path, monkeypatch) -> None:
    _setup_settings(tmp_path, monkeypatch)
    monkeypatch.setattr(main.settings, "FIRECRAWL_ENABLED", True)

    with TestClient(main.app) as client:
        _provision_org(client)
        res = client.post(
            "/api/orgs/current/documents/from-url",
            headers=_viewer_headers(),
            json={"url": "https://example.com"},
        )
    assert res.status_code == 403


def test_upload_document_returns_403_for_non_admin(tmp_path, monkeypatch) -> None:
    _setup_settings(tmp_path, monkeypatch)

    with TestClient(main.app) as client:
        _provision_org(client)
        res = client.post(
            "/api/orgs/current/documents",
            headers=_viewer_headers(),
            files=[_txt_upload("policy.txt")],
        )
    assert res.status_code == 403


def test_upload_document_returns_402_for_trial_user(tmp_path, monkeypatch) -> None:
    _setup_settings(tmp_path, monkeypatch)

    with TestClient(main.app) as client:
        _provision_org(client)
        res = client.post(
            "/api/orgs/current/documents",
            headers=_trial_headers(),
            files=[_txt_upload("policy.txt")],
        )
    assert res.status_code == 402


# ---------------------------------------------------------------------------
# List tests
# ---------------------------------------------------------------------------


def test_list_documents_returns_empty_initially(tmp_path, monkeypatch) -> None:
    _setup_settings(tmp_path, monkeypatch)
    monkeypatch.setattr("document_store.list_documents", lambda tenant_id: [])

    with TestClient(main.app) as client:
        _provision_org(client)
        res = client.get("/api/orgs/current/documents", headers=_admin_headers())
    assert res.status_code == 200
    assert res.json() == []


def test_list_documents_returns_docs_for_tenant(tmp_path, monkeypatch) -> None:
    _setup_settings(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "document_store.list_documents",
        lambda tenant_id: [_fake_doc_record(tenant_id=tenant_id)] if tenant_id == "rag-org" else [],
    )

    with TestClient(main.app) as client:
        _provision_org(client)
        res = client.get("/api/orgs/current/documents", headers=_admin_headers())
    assert res.status_code == 200
    docs = res.json()
    assert len(docs) == 1
    assert docs[0]["doc_id"] == "doc_abc123"


def test_list_documents_tenant_isolation(tmp_path, monkeypatch) -> None:
    """Org-A's documents are not returned for org-B."""
    _setup_settings(tmp_path, monkeypatch)

    def _scoped_list(tenant_id):
        if tenant_id == "org-a":
            return [_fake_doc_record(doc_id="doc_org_a", tenant_id="org-a")]
        return []

    monkeypatch.setattr("document_store.list_documents", _scoped_list)

    with TestClient(main.app) as client:
        _provision_org(client, org_id="org-a", user="admin-a@example.com")
        _provision_org(client, org_id="org-b", user="admin-b@example.com")

        res_a = client.get("/api/orgs/current/documents", headers=_admin_headers(org_id="org-a"))
        res_b = client.get("/api/orgs/current/documents", headers=_admin_headers(org_id="org-b", user="admin-b@example.com"))

    assert res_a.status_code == 200
    assert len(res_a.json()) == 1
    assert res_b.status_code == 200
    assert len(res_b.json()) == 0


# ---------------------------------------------------------------------------
# Delete tests
# ---------------------------------------------------------------------------


def test_delete_document_returns_204(tmp_path, monkeypatch) -> None:
    _setup_settings(tmp_path, monkeypatch)
    monkeypatch.setattr("document_store.delete_document", lambda tenant_id, doc_id: True)

    with TestClient(main.app) as client:
        _provision_org(client)
        res = client.delete("/api/orgs/current/documents/doc_abc123", headers=_admin_headers())
    assert res.status_code == 204


def test_delete_document_returns_404_when_not_found(tmp_path, monkeypatch) -> None:
    _setup_settings(tmp_path, monkeypatch)
    monkeypatch.setattr("document_store.delete_document", lambda tenant_id, doc_id: False)

    with TestClient(main.app) as client:
        _provision_org(client)
        res = client.delete("/api/orgs/current/documents/doc_missing", headers=_admin_headers())
    assert res.status_code == 404


def test_delete_document_returns_403_for_non_admin(tmp_path, monkeypatch) -> None:
    _setup_settings(tmp_path, monkeypatch)

    with TestClient(main.app) as client:
        _provision_org(client)
        res = client.delete("/api/orgs/current/documents/doc_abc123", headers=_viewer_headers())
    assert res.status_code == 403


def test_delete_document_tenant_scoped(tmp_path, monkeypatch) -> None:
    """Delete with wrong tenant_id returns 404 (doc exists for org-a, not org-b)."""
    _setup_settings(tmp_path, monkeypatch)

    def _scoped_delete(tenant_id, doc_id):
        return tenant_id == "org-a" and doc_id == "doc_org_a"

    monkeypatch.setattr("document_store.delete_document", _scoped_delete)

    with TestClient(main.app) as client:
        _provision_org(client, org_id="org-a", user="admin-a@example.com")
        _provision_org(client, org_id="org-b", user="admin-b@example.com")

        res_wrong_tenant = client.delete(
            "/api/orgs/current/documents/doc_org_a",
            headers=_admin_headers(org_id="org-b", user="admin-b@example.com"),
        )

    assert res_wrong_tenant.status_code == 404


# ---------------------------------------------------------------------------
# Invite seat-limit test (#1 AC)
# ---------------------------------------------------------------------------


def test_invite_blocked_when_seat_limit_reached(tmp_path, monkeypatch) -> None:
    """Inviting beyond the org's seat_limit returns a 403 plan-limit error."""
    _setup_settings(tmp_path, monkeypatch)
    monkeypatch.setattr("routers.orgs._send_supabase_email_invite", lambda **_kw: None)

    import sqlite3

    with TestClient(main.app) as client:
        _provision_org(client, org_id="seat-org", user="owner@example.com")

        # Force seat_limit = 1 directly on the orgs row so the owner fills the seat
        conn = sqlite3.connect(main.DB_PATH)
        try:
            conn.execute("UPDATE orgs SET seat_limit = 1 WHERE org_id = ?", ("seat-org",))
            conn.commit()
        finally:
            conn.close()

        res = client.post(
            "/api/orgs/current/members/invite",
            headers=_admin_headers(org_id="seat-org", user="owner@example.com"),
            json={"email": "newmember@example.com", "role": "viewer"},
        )

    assert res.status_code == 403
    detail = res.json()["detail"]
    assert detail["code"] == "seat_limit_reached"
    assert detail["limit"] == 1
