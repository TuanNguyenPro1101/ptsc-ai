# ruff: noqa: E402
"""RAG pilot hardening regressions on the real Postgres document store."""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import settings
from request_context import RequestContext, request_context_scope
from schemas import QueryRequest

pytestmark = pytest.mark.postgres


def _database_url() -> str:
    return (
        os.environ.get("TEST_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or "postgresql://ptsc:ptsc@localhost:5432/ptsc_ai"
    ).strip()


@pytest.fixture()
def pg_url() -> str:
    url = _database_url()
    if not url.startswith("postgres"):
        pytest.skip("no Postgres DATABASE_URL for the postgres lane")
    try:
        import psycopg

        with psycopg.connect(url, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"Postgres not reachable ({exc}); `docker compose up -d postgres --wait`")
    return url


@pytest.fixture()
def rag_pg_config(monkeypatch: pytest.MonkeyPatch, pg_url: str):
    from operational_store import OperationalStore, reset_pg_ops_tables_ensured
    from postgres_pool import close_all_pools

    monkeypatch.setattr(settings, "ENABLE_RAG", True)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(settings, "APP_API_KEY", "local-secret")
    monkeypatch.setattr(settings, "AUTH_ENABLED", False)
    monkeypatch.setattr(settings, "RBAC_ENABLED", True)
    monkeypatch.setattr(settings, "DATA_CONNECTOR", "postgres")
    monkeypatch.setattr(settings, "DATABASE_URL", pg_url)
    monkeypatch.setattr(settings, "RAG_DATABASE_URL", pg_url)
    monkeypatch.setattr(settings, "OPERATIONS_STORE", "postgres")
    monkeypatch.setattr(settings, "OPERATIONS_DATABASE_URL", pg_url)
    monkeypatch.setattr(settings, "RAG_EMBEDDING_MODEL", "local-hash-v1")
    monkeypatch.setattr(settings, "RAG_RERANKER_ENABLED", False)
    monkeypatch.setattr(settings, "RAG_CONFIDENCE_GATE", 0.0)
    monkeypatch.setattr(settings, "RAG_DISPLAY_SCORE_GATE", 0.0)
    close_all_pools()
    reset_pg_ops_tables_ensured()
    OperationalStore("unused.db").ensure_tables()
    yield pg_url
    close_all_pools()
    reset_pg_ops_tables_ensured()


def _cleanup_public_rows(pg_url: str, *, tenant_ids: list[str], user_ids: list[str]) -> None:
    import psycopg

    with psycopg.connect(pg_url, connect_timeout=10) as conn:
        conn.execute("DELETE FROM public.document_chunks WHERE tenant_id = ANY(%s)", (tenant_ids,))
        conn.execute("DELETE FROM public.documents WHERE tenant_id = ANY(%s)", (tenant_ids,))
        conn.execute("DELETE FROM public.pilot_user_policy WHERE user_id = ANY(%s)", (user_ids,))
        conn.commit()


def _insert_policy(pg_url: str, *, user_id: str, role: str, scope_type: str, scope_value: str) -> None:
    import psycopg

    with psycopg.connect(pg_url, connect_timeout=10) as conn:
        conn.execute(
            """
            INSERT INTO public.pilot_user_policy (user_id, role, scope_type, scope_value)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (user_id, scope_type, scope_value) DO NOTHING
            """,
            (user_id, role, scope_type, scope_value),
        )
        conn.commit()


def _headers(*, org_id: str, user_id: str, role: str = "viewer", department: str = "ops") -> dict[str, str]:
    return {
        "X-App-Key": "local-secret",
        "X-App-Org-Id": org_id,
        "X-App-User": user_id,
        "X-App-Role": role,
        "X-App-Department": department,
    }


def test_postgres_document_identity_is_tenant_scoped_for_same_source_path(
    tmp_path: Path,
    rag_pg_config: str,
) -> None:
    from document_store import delete_document, ingest_document, list_documents

    tenant_a = f"ragtenanta_{uuid.uuid4().hex[:8]}"
    tenant_b = f"ragtenantb_{uuid.uuid4().hex[:8]}"
    source = tmp_path / "shared_sample.md"
    source.write_text("same path shared sample corpus content", encoding="utf-8")

    try:
        doc_a = ingest_document(source, tenant_id=tenant_a, metadata={"bootstrap": "sample_corpus"})
        doc_b = ingest_document(source, tenant_id=tenant_b, metadata={"bootstrap": "sample_corpus"})

        assert doc_a.doc_id != doc_b.doc_id
        assert [item["doc_id"] for item in list_documents(tenant_a)] == [doc_a.doc_id]
        assert [item["doc_id"] for item in list_documents(tenant_b)] == [doc_b.doc_id]

        assert delete_document(tenant_id=tenant_b, doc_id=doc_b.doc_id) is True
        assert [item["doc_id"] for item in list_documents(tenant_a)] == [doc_a.doc_id]
        assert list_documents(tenant_b) == []
    finally:
        _cleanup_public_rows(rag_pg_config, tenant_ids=[tenant_a, tenant_b], user_ids=[])


def test_rag_search_cannot_widen_scope_and_matches_query_pipeline_scope(
    tmp_path: Path,
    rag_pg_config: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import main
    from document_store import ingest_document
    from routers import _query_pipeline

    class _SessionStore:
        def get_last_rag_doc_ids(self, _session_id: str) -> list[str]:
            return []

    tenant_id = f"ragscope_{uuid.uuid4().hex[:8]}"
    user_id = f"viewer_{uuid.uuid4().hex[:8]}"
    allowed_path = tmp_path / "allowed.md"
    forbidden_path = tmp_path / "forbidden.md"
    allowed_path.write_text("scopeallowedtoken payment terms", encoding="utf-8")
    forbidden_path.write_text("scopeforbiddentoken hidden terms", encoding="utf-8")

    try:
        allowed_doc = ingest_document(
            allowed_path,
            tenant_id=tenant_id,
            allowed_departments=["ops"],
            project_ids=["ALLOWED_PROJECT"],
        )
        ingest_document(
            forbidden_path,
            tenant_id=tenant_id,
            allowed_departments=["finance"],
            project_ids=["FORBIDDEN_PROJECT"],
        )
        _insert_policy(
            rag_pg_config,
            user_id=user_id,
            role="viewer",
            scope_type="project",
            scope_value="ALLOWED_PROJECT",
        )

        with TestClient(main.app) as client:
            safe_response = client.post(
                "/api/rag/search",
                headers=_headers(org_id=tenant_id, user_id=user_id, department="ops"),
                json={"question": "scopeallowedtoken", "top_k": 5},
            )
            assert safe_response.status_code == 200, safe_response.text
            safe_hits = safe_response.json()["hits"]
            assert [item["doc_id"] for item in safe_hits] == [allowed_doc.doc_id]

            forged_response = client.post(
                "/api/rag/search",
                headers=_headers(org_id=tenant_id, user_id=user_id, department="ops"),
                json={
                    "question": "scopeforbiddentoken",
                    "department": "finance",
                    "project_ids": ["FORBIDDEN_PROJECT"],
                    "top_k": 5,
                },
            )
            assert forged_response.status_code == 200, forged_response.text
            assert forged_response.json()["hits"] == []

        access_context = {
            "org_id": tenant_id,
            "user_id": user_id,
            "role": "viewer",
            "department": "ops",
            "policy": {"project": ["ALLOWED_PROJECT"]},
        }
        query_req = QueryRequest(question="scopeallowedtoken", session_id="rag_scope_sync")
        with request_context_scope(
            RequestContext(org_id=tenant_id, user_id=user_id, role="viewer", department="ops")
        ):
            pipeline_hits = asyncio.run(
                _query_pipeline._search_rag_hits(
                    req=query_req,
                    access_context=access_context,
                    session_context_store=_SessionStore(),
                )
            )
        assert [item["doc_id"] for item in pipeline_hits] == [allowed_doc.doc_id]
    finally:
        _cleanup_public_rows(rag_pg_config, tenant_ids=[tenant_id], user_ids=[user_id])


def test_postgres_lexical_leg_survives_vector_threshold_gate(
    tmp_path: Path,
    rag_pg_config: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from document_store import ingest_document, search_documents
    from rag_embeddings import embed_one

    tenant_id = f"raglex_{uuid.uuid4().hex[:8]}"
    source = tmp_path / "lexical_only.md"
    query = "lexicalrescuetoken2026"
    source.write_text(
        "Điều khoản thanh toán tham chiếu lexicalrescuetoken2026 trong phụ lục hợp đồng.",
        encoding="utf-8",
    )

    try:
        doc = ingest_document(source, tenant_id=tenant_id)
        monkeypatch.setattr("document_store.embed_query", lambda _text: embed_one("orthogonalvectortoken9999"))

        hits = search_documents(query, top_k=5, tenant_id=tenant_id)

        assert [item["doc_id"] for item in hits] == [doc.doc_id]
        assert hits[0]["vector_score"] < settings.RAG_SIMILARITY_THRESHOLD
        assert hits[0]["text_score"] > 0.0
        assert hits[0]["fusion_score"] > 0.0
    finally:
        _cleanup_public_rows(rag_pg_config, tenant_ids=[tenant_id], user_ids=[])


def test_postgres_ingest_document_is_idempotent_by_checksum_across_paths(
    tmp_path: Path,
    rag_pg_config: str,
) -> None:
    from document_store import ingest_document, list_documents

    tenant_id = f"ragdup_{uuid.uuid4().hex[:8]}"
    first = tmp_path / "first_copy.md"
    second = tmp_path / "second_copy.md"
    payload = "duplicate checksum content for partner upload"
    first.write_text(payload, encoding="utf-8")
    second.write_text(payload, encoding="utf-8")

    try:
        doc_a = ingest_document(first, tenant_id=tenant_id)
        doc_b = ingest_document(second, tenant_id=tenant_id)

        assert doc_a.doc_id == doc_b.doc_id
        assert doc_b.telemetry["idempotent"] is True
        assert doc_b.telemetry["duplicate_of_doc_id"] == doc_a.doc_id
        assert len(list_documents(tenant_id)) == 1
    finally:
        _cleanup_public_rows(rag_pg_config, tenant_ids=[tenant_id], user_ids=[])


def test_postgres_pool_resets_public_search_path_after_tenant_only_checkout(
    rag_pg_config: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from postgres_pool import acquire, close_all_pools
    from tenant_provisioner import drop_tenant, provision_tenant

    org_id = f"ragpool_{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(settings, "POSTGRES_POOL_MIN", 1)
    monkeypatch.setattr(settings, "POSTGRES_POOL_MAX", 1)
    close_all_pools()

    try:
        provision_tenant(org_id, industry="heavy_industry", database_url=rag_pg_config)

        with acquire(rag_pg_config, org_id=org_id, include_public=False) as conn:
            row = conn.execute("SHOW search_path").fetchone()
            search_path = str((row or {}).get("search_path") or "")
            assert search_path == f"org_{org_id}"
            assert "public" not in search_path

        with acquire(rag_pg_config) as conn:
            row = conn.execute("SHOW search_path").fetchone()
            search_path = str((row or {}).get("search_path") or "")
            assert search_path == "public"
    finally:
        close_all_pools()
        try:
            drop_tenant(org_id, database_url=rag_pg_config)
        except Exception:
            pass


def test_display_gate_filters_weak_sources_at_production_threshold(
    rag_pg_config: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from routers._query_pipeline import _select_rag_hits_for_answer

    monkeypatch.setattr(settings, "RAG_CONFIDENCE_GATE", 0.0)
    monkeypatch.setattr(settings, "RAG_DISPLAY_SCORE_GATE", 0.25)
    monkeypatch.setattr(settings, "RAG_MAX_DISPLAY_SOURCES", 3)

    hits = [
        {"score": 0.031, "vector_score": 0.31, "title": "Strong source", "content": "tooling inspection"},
        {"score": 0.030, "vector_score": 0.24, "title": "Near miss", "content": "sensor check"},
        {"score": 0.029, "vector_score": 0.18, "title": "Weak source", "content": "generic note"},
    ]

    result = _select_rag_hits_for_answer("downtime do may CNC", hits)

    assert [item["title"] for item in result] == ["Strong source"]


def test_query_pipeline_abstains_on_identifier_query_without_grounded_match(
    tmp_path: Path,
    rag_pg_config: str,
) -> None:
    from document_store import ingest_document
    from routers import _query_pipeline

    class _SessionStore:
        def get_last_rag_doc_ids(self, _session_id: str) -> list[str]:
            return []

    tenant_id = f"ragabstain_{uuid.uuid4().hex[:8]}"
    source = tmp_path / "contract.md"
    source.write_text(
        "Hợp đồng Honda quy định thanh toán Net 45 ngày và bảo hành 12 tháng.",
        encoding="utf-8",
    )

    try:
        ingest_document(source, tenant_id=tenant_id)
        access_context = {
            "org_id": tenant_id,
            "user_id": "viewer",
            "role": "viewer",
            "department": "ops",
            "policy": {},
        }
        query_req = QueryRequest(
            question="mã hợp đồng ZXQ-998877 có điều khoản đặc biệt nào",
            session_id="rag_identifier_abstain",
        )
        with request_context_scope(
            RequestContext(org_id=tenant_id, user_id="viewer", role="viewer", department="ops")
        ):
            hits = asyncio.run(
                _query_pipeline._search_rag_hits(
                    req=query_req,
                    access_context=access_context,
                    session_context_store=_SessionStore(),
                )
            )
        assert hits == []
    finally:
        _cleanup_public_rows(rag_pg_config, tenant_ids=[tenant_id], user_ids=[])


def test_rag_search_ignores_tenant_schema_shadow_tables(tmp_path, rag_pg_config, pg_url):
    """Regression: RAG reads must hit public.documents even inside a tenant request
    context whose schema carries EMPTY documents/document_chunks shadow tables.

    A schema-provisioned (paid) tenant's pooled connection resolves to
    search_path='org_<tenant>', public; without pinning to public the unqualified
    RAG query resolves to the empty tenant shadow -> 0 hits (this surfaced as SQL+RAG
    fusion returning zero RAG for paid tenants)."""
    import psycopg

    from document_store import ensure_document_tables, ingest_document, search_documents

    tenant = f"shadowtest_{uuid.uuid4().hex[:8]}"
    schema = f"org_{tenant}"
    ensure_document_tables()
    with psycopg.connect(pg_url) as conn:
        conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
        conn.execute(f'CREATE TABLE IF NOT EXISTS "{schema}".documents (LIKE public.documents INCLUDING ALL)')
        conn.execute(f'CREATE TABLE IF NOT EXISTS "{schema}".document_chunks (LIKE public.document_chunks INCLUDING ALL)')
        conn.commit()

    source = tmp_path / "shadow_probe.md"
    source.write_text("shadowprobetoken huong dan bao tri CNC va nguong downtime", encoding="utf-8")
    try:
        ingest_document(source, tenant_id=tenant)
        with request_context_scope(RequestContext(org_id=tenant, user_id="shadow-user", role="admin")):
            hits = search_documents("shadowprobetoken", tenant_id=tenant, top_k=5)
        assert hits, "RAG search returned 0 hits inside a tenant context — empty tenant-schema shadow shadowed public"
    finally:
        with psycopg.connect(pg_url) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            conn.commit()
        _cleanup_public_rows(rag_pg_config, tenant_ids=[tenant], user_ids=[])
