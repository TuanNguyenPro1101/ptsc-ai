# ruff: noqa: E402
"""Regression: the RAG document count must read public.documents, not a
tenant-schema `documents` shadow that an inherited search_path would expose.

Prod incident (The GenG, 2026-06-24): StatusBar showed "2 tài liệu" while the
workspace held 7. _postgres_count_documents ran an unqualified
`SELECT COUNT(*) FROM documents` on a pooled connection whose search_path was
`org_<tenant>, public`, so it counted the 2-row tenant shadow instead of the
7-row public.documents. The fix pins `search_path = public` + qualifies the
table, mirroring document_store._connect.
"""

from __future__ import annotations

import os
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import settings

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


def test_count_ignores_tenant_schema_shadow(monkeypatch: pytest.MonkeyPatch, pg_url: str):
    import psycopg

    from document_store import ensure_document_tables
    import postgres_pool

    monkeypatch.setattr(settings, "DATA_CONNECTOR", "postgres")
    monkeypatch.setattr(settings, "DATABASE_URL", pg_url)
    monkeypatch.setattr(settings, "RAG_DATABASE_URL", "")
    monkeypatch.setattr(settings, "LEARNING_DATABASE_URL", "")
    # ensure_document_tables() also (re)creates document_chunks.embedding at the
    # configured model's dim. The whole postgres lane runs the offline 256-dim
    # embedder (local-hash-v1); leaving the 1536-dim default here would create the
    # SHARED document_chunks table at vector(1536) first (this file sorts before
    # test_rag_pilot_hardening_postgres) and break their 256-dim inserts. Pin the
    # same model the rest of the lane uses.
    monkeypatch.setattr(settings, "RAG_EMBEDDING_MODEL", "local-hash-v1")

    tenant = f"org_count_{uuid.uuid4().hex[:10]}"
    schema = f"org_{tenant}"  # mirrors the app's per-tenant schema naming
    public_docs = 7  # what list_documents sees
    shadow_docs = 2  # what the leak would miscount

    ensure_document_tables()  # guarantees public.documents exists

    with psycopg.connect(pg_url, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        for i in range(public_docs):
            conn.execute(
                "INSERT INTO public.documents (doc_id, tenant_id, title, source_path, doc_type) "
                "VALUES (%s, %s, %s, %s, %s)",
                (f"{tenant}_doc_{i}", tenant, f"doc {i}", f"/tmp/{i}.pdf", "document"),
            )
        conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
        conn.execute(
            f'CREATE TABLE IF NOT EXISTS "{schema}".documents '
            "(doc_id TEXT PRIMARY KEY, tenant_id TEXT)"
        )
        for i in range(shadow_docs):
            conn.execute(
                f'INSERT INTO "{schema}".documents (doc_id, tenant_id) VALUES (%s, %s)',
                (f"shadow_{i}", tenant),
            )

    # Simulate a tenant request: every pooled connection arrives with the
    # tenant schema first on its search_path (the leak condition).
    real_acquire = postgres_pool.acquire

    @contextmanager
    def hostile_acquire(url):
        with real_acquire(url) as conn:
            conn.execute(f'SET search_path TO "{schema}", public')
            yield conn

    monkeypatch.setattr(postgres_pool, "acquire", hostile_acquire)

    try:
        from usage_metrics import _postgres_count_documents

        # Without the fix this returns shadow_docs (2); with the pin it must be 7.
        assert _postgres_count_documents(tenant) == public_docs
    finally:
        with psycopg.connect(pg_url, autocommit=True) as conn:
            conn.execute("SET search_path TO public")
            conn.execute("DELETE FROM public.documents WHERE tenant_id = %s", (tenant,))
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
