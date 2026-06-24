# ruff: noqa: E402
"""Regression: control-plane reads must ignore tenant-schema shadow tables.

Each test simulates the prod leak condition: a pooled connection arrives with
`search_path = org_<tenant>, public`. The read must still resolve against
`public.<table>`, never the tenant shadow.
"""

from __future__ import annotations

import json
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
from request_context import RequestContext, request_context_scope
from schemas import ChatSessionUpsertRequest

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


def _set_common_postgres(monkeypatch: pytest.MonkeyPatch, pg_url: str) -> None:
    monkeypatch.setattr(settings, "DATA_CONNECTOR", "postgres")
    monkeypatch.setattr(settings, "DATABASE_URL", pg_url)
    monkeypatch.setattr(settings, "LEARNING_DATABASE_URL", "")
    monkeypatch.setattr(settings, "RAG_DATABASE_URL", "")
    monkeypatch.setattr(settings, "OPERATIONS_STORE", "postgres")
    monkeypatch.setattr(settings, "OPERATIONS_DATABASE_URL", pg_url)
    monkeypatch.setattr(settings, "USER_MEMORY_ENABLED", True)


def _chat_req(session_id: str) -> ChatSessionUpsertRequest:
    return ChatSessionUpsertRequest(
        id=session_id,
        title="Public session",
        first_question="câu hỏi đầu",
        messages=[{"role": "user", "content": "xin chào"}],
    )


def _create_shadow_table(conn, schema: str, table_name: str) -> None:
    conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
    conn.execute(
        f'CREATE TABLE IF NOT EXISTS "{schema}".{table_name} '
        f"(LIKE public.{table_name} INCLUDING ALL)"
    )


def _hostile_search_path(monkeypatch: pytest.MonkeyPatch, schema: str) -> None:
    import postgres_pool

    real_acquire = postgres_pool.acquire

    @contextmanager
    def hostile_acquire(database_url: str, org_id: str | None = None, *, include_public: bool = True):
        with real_acquire(database_url, org_id=org_id, include_public=include_public) as conn:
            conn.execute(f'SET search_path TO "{schema}", public')
            yield conn

    monkeypatch.setattr(postgres_pool, "acquire", hostile_acquire)


def test_artifact_store_reads_public_artifacts(monkeypatch: pytest.MonkeyPatch, pg_url: str) -> None:
    import psycopg

    import artifact_store as store
    from postgres_pool import close_all_pools

    _set_common_postgres(monkeypatch, pg_url)
    store._pg_tables_ensured = False
    close_all_pools()

    tenant = f"artifact_{uuid.uuid4().hex[:10]}"
    schema = f"org_{tenant}"
    artifact = store.create_artifact(
        type="investigation",
        title="Public artifact",
        tenant_id=tenant,
        created_by="agent:test",
    )

    with psycopg.connect(pg_url, autocommit=True) as conn:
        _create_shadow_table(conn, schema, "artifacts")
        conn.execute(
            f"""
            INSERT INTO "{schema}".artifacts
                (id, tenant_id, type, title, status, summary, created_by, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, now(), now())
            """,
            (artifact.id, tenant, "investigation", "Shadow artifact", "saved", None, "shadow"),
        )

    _hostile_search_path(monkeypatch, schema)
    try:
        rows = store.list_artifacts(tenant_id=tenant)
        assert [row["title"] for row in rows] == ["Public artifact"]
    finally:
        with psycopg.connect(pg_url, autocommit=True) as conn:
            conn.execute("DELETE FROM public.artifacts WHERE tenant_id = %s", (tenant,))
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        close_all_pools()


def test_org_memory_store_reads_public_entries(monkeypatch: pytest.MonkeyPatch, pg_url: str) -> None:
    import psycopg

    import org_memory_store as store
    from postgres_pool import close_all_pools

    _set_common_postgres(monkeypatch, pg_url)
    store._pg_tables_ensured = False
    close_all_pools()

    tenant = f"orgmem_{uuid.uuid4().hex[:10]}"
    schema = f"org_{tenant}"
    entry = store.create_entry(
        category="glossary",
        key="public-term",
        value="public-value",
        tenant_id=tenant,
        created_by="admin:test",
    )

    with psycopg.connect(pg_url, autocommit=True) as conn:
        _create_shadow_table(conn, schema, "org_memory")
        conn.execute(
            f"""
            INSERT INTO "{schema}".org_memory
                (id, tenant_id, category, key, value, aliases_json, status, confidence, source, created_by, approved_by, created_at)
            VALUES (%s, %s, %s, %s, %s, '[]'::jsonb, %s, NULL, %s, %s, '', now())
            """,
            (entry["id"], tenant, "glossary", "public-term", "shadow-value", "proposed", "shadow", "shadow"),
        )

    _hostile_search_path(monkeypatch, schema)
    try:
        fetched = store.get_entry(entry["id"], tenant_id=tenant)
        assert fetched is not None
        assert fetched["value"] == "public-value"
    finally:
        with psycopg.connect(pg_url, autocommit=True) as conn:
            conn.execute("DELETE FROM public.org_memory WHERE tenant_id = %s", (tenant,))
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        close_all_pools()


def test_operational_store_reads_public_audit_log(monkeypatch: pytest.MonkeyPatch, pg_url: str) -> None:
    import psycopg

    from operational_store import OperationalStore, reset_pg_ops_tables_ensured
    from postgres_pool import close_all_pools

    _set_common_postgres(monkeypatch, pg_url)
    reset_pg_ops_tables_ensured()
    close_all_pools()

    tenant = f"ops_{uuid.uuid4().hex[:10]}"
    schema = f"org_{tenant}"
    store = OperationalStore(":unused:")
    store.ensure_tables()
    store.append_audit_log(
        {
            "tenant_id": tenant,
            "query_id": "ops-public-q",
            "user_id": "u1",
            "user_role": "Admin",
            "session_id": "s1",
            "question": "public audit question",
            "sql": "SELECT 1",
            "tables_used": [],
            "row_count": 1,
            "duration_ms": 1,
            "connector": "postgres",
            "status": "success",
        }
    )

    with psycopg.connect(pg_url, autocommit=True) as conn:
        _create_shadow_table(conn, schema, "audit_log")
        conn.execute(
            f"""
            INSERT INTO "{schema}".audit_log
                (tenant_id, query_id, user_id, user_role, session_id, question, sql, tables_used,
                 row_count, duration_ms, connector, status, error, decision_mode, llm_tier,
                 prompt_tokens, completion_tokens, estimated_cost_usd, cache_layer, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, '[]', %s, %s, %s, %s, NULL, '', '', 0, 0, 0.0, '', now())
            """,
            (tenant, "ops-public-q", "u1", "Admin", "s1", "shadow audit question", "SELECT 0", 0, 1, "postgres", "success"),
        )

    _hostile_search_path(monkeypatch, schema)
    try:
        with request_context_scope(RequestContext(org_id=tenant, user_id="u1", role="admin")):
            row = store.find_audit_log("ops-public-q")
        assert row["question"] == "public audit question"
    finally:
        with psycopg.connect(pg_url, autocommit=True) as conn:
            conn.execute("DELETE FROM public.audit_log WHERE tenant_id = %s", (tenant,))
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        close_all_pools()


def test_briefing_store_reads_public_schedule(monkeypatch: pytest.MonkeyPatch, pg_url: str) -> None:
    import psycopg

    from briefing_store import BriefingStore
    from operational_store import OperationalStore, reset_pg_ops_tables_ensured
    from postgres_pool import close_all_pools

    _set_common_postgres(monkeypatch, pg_url)
    reset_pg_ops_tables_ensured()
    close_all_pools()

    org_id = f"brief_{uuid.uuid4().hex[:10]}"
    schema = f"org_{org_id}"
    OperationalStore(":unused:").ensure_tables()
    store = BriefingStore()
    created = store.create_schedule(
        {
            "org_id": org_id,
            "owner_user_id": "owner-1",
            "name": "Public schedule",
            "frequency": "daily",
            "send_time": "07:30",
            "timezone": "Asia/Ho_Chi_Minh",
            "enabled": True,
            "kpi_set": [],
            "sections": {},
            "recipients": [],
            "created_by": "owner-1",
        }
    )

    with psycopg.connect(pg_url, autocommit=True) as conn:
        _create_shadow_table(conn, schema, "briefing_schedule")
        conn.execute(
            f"""
            INSERT INTO "{schema}".briefing_schedule
                (id, org_id, owner_user_id, name, frequency, send_time, timezone, enabled,
                 kpi_set, sections, recipients, created_by, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, '[]'::jsonb, '{{}}'::jsonb, '[]'::jsonb, %s, now(), now())
            """,
            (created["id"], org_id, "owner-1", "Shadow schedule", "daily", "07:30", "Asia/Ho_Chi_Minh", True, "shadow"),
        )

    _hostile_search_path(monkeypatch, schema)
    try:
        fetched = store.get_schedule(org_id=org_id, schedule_id=int(created["id"]))
        assert fetched is not None
        assert fetched["name"] == "Public schedule"
    finally:
        with psycopg.connect(pg_url, autocommit=True) as conn:
            conn.execute("DELETE FROM public.briefing_schedule WHERE org_id = %s", (org_id,))
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        close_all_pools()


def test_user_memory_store_reads_public_entries(monkeypatch: pytest.MonkeyPatch, pg_url: str) -> None:
    import psycopg

    import user_memory_store as store
    from postgres_pool import close_all_pools

    _set_common_postgres(monkeypatch, pg_url)
    store._pg_tables_ensured = False
    close_all_pools()

    org_id = f"umem_{uuid.uuid4().hex[:10]}"
    user_id = "user-1"
    schema = f"org_{org_id}"
    store.upsert_signal(org_id=org_id, user_id=user_id, kind="kpi_affinity", key="revenue")

    with psycopg.connect(pg_url, autocommit=True) as conn:
        _create_shadow_table(conn, schema, "user_memory")
        conn.execute(
            f"""
            INSERT INTO "{schema}".user_memory
                (id, org_id, user_id, kind, key, payload_json, hits, last_seen_at, created_at)
            VALUES (%s, %s, %s, %s, %s, '{{}}'::jsonb, %s, now(), now())
            """,
            (f"shadow_{uuid.uuid4().hex[:10]}", org_id, user_id, "kpi_affinity", "shadow_metric", 3),
        )

    _hostile_search_path(monkeypatch, schema)
    try:
        rows = store.list_entries(org_id=org_id, user_id=user_id)
        assert [row["key"] for row in rows] == ["revenue"]
    finally:
        with psycopg.connect(pg_url, autocommit=True) as conn:
            conn.execute("DELETE FROM public.user_memory WHERE org_id = %s", (org_id,))
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        close_all_pools()


def test_import_mapping_store_reads_public_plan(monkeypatch: pytest.MonkeyPatch, pg_url: str) -> None:
    import psycopg

    import import_mapping_store as store
    from postgres_pool import close_all_pools

    _set_common_postgres(monkeypatch, pg_url)
    store._pg_tables_ensured = False
    close_all_pools()

    org_id = f"imap_{uuid.uuid4().hex[:10]}"
    schema = f"org_{org_id}"
    plan = store.create_mapping_plan(
        template_slug="mechanical_manufacturing",
        source_signature="public-signature",
        file_hashes=[{"file": "public.xlsx", "sha256": "abc"}],
        plan_json={"mode": "public"},
        org_id=org_id,
        created_by="owner:test",
    )

    with psycopg.connect(pg_url, autocommit=True) as conn:
        _create_shadow_table(conn, schema, "import_mapping_plans")
        conn.execute(
            f"""
            INSERT INTO "{schema}".import_mapping_plans
                (id, org_id, template_slug, source_signature, file_hashes_json, plan_json,
                 status, created_by, created_at, expires_at, applied_at)
            VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, now(), now() + interval '1 day', NULL)
            """,
            (
                plan["id"],
                org_id,
                "mechanical_manufacturing",
                "shadow-signature",
                json.dumps([{"file": "shadow.xlsx", "sha256": "def"}]),
                json.dumps({"mode": "shadow"}),
                "draft",
                "shadow",
            ),
        )

    _hostile_search_path(monkeypatch, schema)
    try:
        fetched = store.get_mapping_plan(plan["id"], org_id=org_id)
        assert fetched is not None
        assert fetched["source_signature"] == "public-signature"
        assert fetched["plan_json"] == {"mode": "public"}
    finally:
        with psycopg.connect(pg_url, autocommit=True) as conn:
            conn.execute("DELETE FROM public.import_mapping_plans WHERE org_id = %s", (org_id,))
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        close_all_pools()


def test_feature_settings_store_reads_public_settings(monkeypatch: pytest.MonkeyPatch, pg_url: str) -> None:
    import psycopg

    import feature_settings_store as store
    import org_store
    from postgres_pool import close_all_pools

    _set_common_postgres(monkeypatch, pg_url)
    store._pg_tables_ensured = False
    org_store._tables_ensured = False
    close_all_pools()

    org_id = f"feat_{uuid.uuid4().hex[:10]}"
    schema = f"org_{org_id}"
    org_store.ensure_org_tables()

    with psycopg.connect(pg_url, autocommit=True) as conn:
        conn.execute(
            """
            INSERT INTO public.orgs (org_id, org_name, industry, plan, created_at, updated_at)
            VALUES (%s, %s, %s, %s, now(), now())
            ON CONFLICT (org_id) DO NOTHING
            """,
            (org_id, "Feature Org", "heavy_industry", "growth"),
        )

    store.upsert_feature_setting(store.FEATURE_KEY_WEB_SEARCH, enabled=True, org_id=org_id, updated_by="admin:test")

    with psycopg.connect(pg_url, autocommit=True) as conn:
        _create_shadow_table(conn, schema, "org_feature_settings")
        conn.execute(
            f"""
            INSERT INTO "{schema}".org_feature_settings
                (org_id, feature_key, enabled, updated_by, updated_at)
            VALUES (%s, %s, %s, %s, now())
            """,
            (org_id, store.FEATURE_KEY_WEB_SEARCH, False, "shadow"),
        )

    _hostile_search_path(monkeypatch, schema)
    try:
        payload = store.get_feature_setting(store.FEATURE_KEY_WEB_SEARCH, org_id=org_id)
        assert payload is not None
        assert payload["enabled"] is True
    finally:
        with psycopg.connect(pg_url, autocommit=True) as conn:
            conn.execute("DELETE FROM public.org_feature_settings WHERE org_id = %s", (org_id,))
            conn.execute("DELETE FROM public.orgs WHERE org_id = %s", (org_id,))
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        close_all_pools()


def test_chat_sessions_read_public_rows(monkeypatch: pytest.MonkeyPatch, pg_url: str) -> None:
    import psycopg

    import routers.sessions as store
    from postgres_pool import close_all_pools

    _set_common_postgres(monkeypatch, pg_url)
    store._pg_tables_ensured = False
    close_all_pools()

    org_id = f"chat_{uuid.uuid4().hex[:10]}"
    user_id = "user-1"
    session_id = f"s_{uuid.uuid4().hex[:8]}"
    schema = f"org_{org_id}"
    public_row = store._upsert_session_sync(org_id, user_id, _chat_req(session_id))

    with psycopg.connect(pg_url, autocommit=True) as conn:
        _create_shadow_table(conn, schema, "chat_sessions")
        conn.execute(
            f"""
            INSERT INTO "{schema}".chat_sessions
                (org_id, user_id, id, title, first_question, messages, created_at, updated_at, message_count)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                org_id,
                user_id,
                session_id,
                "Shadow session",
                "shadow question",
                json.dumps([{"role": "user", "content": "shadow"}], ensure_ascii=False),
                public_row.created_at,
                public_row.updated_at,
                1,
            ),
        )

    _hostile_search_path(monkeypatch, schema)
    try:
        fetched = store._get_session_sync(org_id, user_id, session_id)
        assert fetched is not None
        assert fetched.title == "Public session"
    finally:
        with psycopg.connect(pg_url, autocommit=True) as conn:
            conn.execute("DELETE FROM public.chat_sessions WHERE org_id = %s", (org_id,))
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        close_all_pools()
