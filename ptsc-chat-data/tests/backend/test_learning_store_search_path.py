# ruff: noqa: E402
"""Regression: learning-store Postgres paths must stay in public.*

The learning tables (few_shot_examples / semantic_sql_cache) are control-plane.
Even when a pooled connection arrives with `search_path = org_<tenant>, public`,
DDL and reads/writes must still hit `public.*`, never create tenant shadows.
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


def test_learning_store_ignores_tenant_schema_shadow(monkeypatch: pytest.MonkeyPatch, pg_url: str) -> None:
    import psycopg

    import learning_store as store
    import postgres_pool

    monkeypatch.setattr(settings, "LEARNING_STORE", "postgres")
    monkeypatch.setattr(settings, "LEARNING_DATABASE_URL", pg_url)
    monkeypatch.setattr(settings, "DATABASE_URL", pg_url)
    monkeypatch.setattr(settings, "RAG_EMBEDDING_MODEL", "local-hash-v1")

    tenant = f"learning_{uuid.uuid4().hex[:10]}"
    schema = f"org_{tenant}"

    with psycopg.connect(pg_url, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')

    postgres_pool.close_all_pools()
    real_acquire = postgres_pool.acquire

    @contextmanager
    def hostile_acquire(database_url: str, org_id: str | None = None, *, include_public: bool = True):
        with real_acquire(database_url, org_id=org_id, include_public=include_public) as conn:
            conn.execute(f'SET search_path TO "{schema}", public')
            yield conn

    monkeypatch.setattr(postgres_pool, "acquire", hostile_acquire)

    try:
        store.ensure_postgres_learning_tables()
        store.promote_feedback_example_postgres(
            query_id="feedback-1",
            question="Top doanh thu theo khách hàng",
            sql="SELECT 'public-fewshot'",
            tables_used='["fact_sales_order"]',
            user_id="agent:test",
            tenant_id=tenant,
        )
        few_shots = store.retrieve_few_shots_postgres(
            question="Top doanh thu theo khách hàng",
            required_tables=["fact_sales_order"],
            limit=3,
            tenant_id=tenant,
        )
        assert [row["sql"] for row in few_shots] == ["SELECT 'public-fewshot'"]

        store.upsert_semantic_sql_cache_postgres(
            question="Doanh thu khách hàng ACME",
            sql="SELECT 'public-cache'",
            tables_used='["fact_sales_order"]',
            schema_version="semantic-sql-v1",
            tenant_id=tenant,
        )
        cache_hit = store.lookup_semantic_sql_cache_postgres(
            question="Doanh thu khách hàng ACME",
            required_tables=["fact_sales_order"],
            schema_version="semantic-sql-v1",
            threshold=0.0,
            tenant_id=tenant,
        )
        assert cache_hit is not None
        assert cache_hit["sql"] == "SELECT 'public-cache'"

        with psycopg.connect(pg_url, autocommit=True) as conn:
            fewshot_count = conn.execute(
                "SELECT COUNT(*) FROM public.few_shot_examples WHERE tenant_id = %s",
                (tenant,),
            ).fetchone()[0]
            cache_count = conn.execute(
                "SELECT COUNT(*) FROM public.semantic_sql_cache WHERE tenant_id = %s",
                (tenant,),
            ).fetchone()[0]
            fewshot_shadow = conn.execute(
                "SELECT to_regclass(%s)",
                (f"{schema}.few_shot_examples",),
            ).fetchone()[0]
            cache_shadow = conn.execute(
                "SELECT to_regclass(%s)",
                (f"{schema}.semantic_sql_cache",),
            ).fetchone()[0]

        assert fewshot_count == 1
        assert cache_count == 1
        assert fewshot_shadow is None
        assert cache_shadow is None
    finally:
        with psycopg.connect(pg_url, autocommit=True) as conn:
            conn.execute("DELETE FROM public.few_shot_examples WHERE tenant_id = %s", (tenant,))
            conn.execute("DELETE FROM public.semantic_sql_cache WHERE tenant_id = %s", (tenant,))
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        postgres_pool.close_all_pools()
