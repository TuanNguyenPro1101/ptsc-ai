"""Tests for F-TRUST.1 — EvidencePackage response contract."""
from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main  # noqa: E402
import insight  # noqa: E402
import sql_engine  # noqa: E402
from schemas import EvidencePackage  # noqa: E402


# ---------------------------------------------------------------------------
# EvidencePackage.build() unit tests
# ---------------------------------------------------------------------------

def test_evidence_build_sql_path():
    pkg = EvidencePackage.build(
        sql="SELECT SUM(revenue) FROM fact_project_finance",
        question="Total revenue?",
        schema_version="1.0",
        cache_key_version="sql-v24-evidence",
        persona_id="cfo",
        source_tables=["fact_project_finance"],
    )
    assert pkg.sql_lineage == "SELECT SUM(revenue) FROM fact_project_finance"
    assert len(pkg.sources) == 1
    assert pkg.sources[0].name == "fact_project_finance"
    assert pkg.sources[0].type == "table"
    assert pkg.confidence == 1.0
    assert len(pkg.reproducibility_token) == 64  # SHA256 hex


def test_evidence_build_rag_path():
    chunks = [{"doc_id": "d1", "score": 0.9, "source_url": "https://example.com"}]
    pkg = EvidencePackage.build(
        sql=None,
        question="What does contract clause 5.2 say?",
        schema_version="",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=[],
        rag_chunks=chunks,
    )
    assert pkg.sql_lineage is None
    assert pkg.rag_chunks == chunks
    assert pkg.confidence == 0.7
    assert pkg.sources == []


def test_evidence_build_direct_path():
    pkg = EvidencePackage.build(
        sql=None,
        question="Hello",
        schema_version="",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=[],
    )
    assert pkg.confidence == 0.5
    assert pkg.rag_chunks is None


def test_evidence_reproducibility_token_is_deterministic():
    kwargs = dict(
        sql="SELECT 1",
        question="Q1",
        schema_version="1.0",
        cache_key_version="sql-v24-evidence",
        persona_id="analyst",
        source_tables=["fact_sales"],
    )
    t1 = EvidencePackage.build(**kwargs).reproducibility_token
    t2 = EvidencePackage.build(**kwargs).reproducibility_token
    assert t1 == t2


def test_evidence_token_changes_with_different_sql():
    base = dict(
        question="Q",
        schema_version="",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=[],
    )
    t1 = EvidencePackage.build(sql="SELECT 1", **base).reproducibility_token
    t2 = EvidencePackage.build(sql="SELECT 2", **base).reproducibility_token
    assert t1 != t2


def test_evidence_policy_status_fields():
    pkg = EvidencePackage.build(
        sql="SELECT * FROM dim_contract",
        question="Contracts?",
        schema_version="1.0",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=["dim_contract"],
        pii_masked=True,
        rbac_role="analyst",
        cache_layer="hit",
    )
    assert pkg.policy_status["pii_masked"] is True
    assert pkg.policy_status["rbac_role"] == "analyst"
    assert pkg.policy_status["cache_layer"] == "hit"
    assert "dim_contract" in pkg.policy_status["allowed_tables"]


def test_evidence_generated_at_is_iso():
    pkg = EvidencePackage.build(
        sql="SELECT 1",
        question="Test",
        schema_version="",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=[],
    )
    assert pkg.generated_at.endswith("Z")
    assert "T" in pkg.generated_at


def test_evidence_cache_key_version_stored():
    pkg = EvidencePackage.build(
        sql="SELECT 1",
        question="Test",
        schema_version="",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=[],
    )
    assert pkg.cache_key_version == "sql-v24-evidence"


def test_evidence_multiple_sources():
    pkg = EvidencePackage.build(
        sql="SELECT * FROM fact_contract_billing JOIN dim_contract ON ...",
        question="Billing gap?",
        schema_version="1.0",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=["fact_contract_billing", "dim_contract"],
    )
    names = {s.name for s in pkg.sources}
    assert names == {"fact_contract_billing", "dim_contract"}


# ---------------------------------------------------------------------------
# QueryResponse.evidence field integration
# ---------------------------------------------------------------------------

def test_query_response_has_evidence_field():
    from schemas import QueryResponse, InsightResponse
    qr = QueryResponse(
        query_id="qid-1",
        question="Test?",
        sql="SELECT 1",
        columns=["col"],
        rows=[{"col": 1}],
        charts=[],
        insight=InsightResponse(
            summary="ok", trends=[], anomalies=[], causes=[], actions=[],
            confidence=1.0, data_sources=[],
        ),
        entity_resolutions=[],
        cached=False,
        latency_ms=100,
    )
    # Default is None
    assert qr.evidence is None

    pkg = EvidencePackage.build(
        sql="SELECT 1",
        question="Test?",
        schema_version="",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=["fact_sales"],
    )
    qr2 = qr.model_copy(update={"evidence": pkg})
    assert qr2.evidence is not None
    assert qr2.evidence.cache_key_version == "sql-v24-evidence"


def test_evidence_package_serializes_to_dict():
    pkg = EvidencePackage.build(
        sql="SELECT 1",
        question="Test",
        schema_version="",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=["fact_project_finance"],
    )
    d = pkg.model_dump()
    assert "reproducibility_token" in d
    assert "sources" in d
    assert d["sources"][0]["name"] == "fact_project_finance"
    assert "policy_status" in d


# ---------------------------------------------------------------------------
# Chat-trust batch Fix 2 — evidence on the main (plain-analytics) /api/query
# and /api/query/stream paths. EvidencePackage.build() was already attached to
# direct/RAG/hybrid responses, but the ~90% plain-analytics path set no
# `evidence=` — EvidenceCard never rendered there, and the audit log lacked
# the reproducibility token. Additive only: no number/insight/SQL change.
# ---------------------------------------------------------------------------

def test_plain_analytics_query_response_carries_evidence_with_reproducibility_token(tmp_path: Path, monkeypatch) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    session_id = "session_evidence_plain_analytics"

    async def fake_generate_sql(_system_prompt: str, _user_prompt: str) -> str:
        return "SELECT project_id, revenue FROM fact_project_finance LIMIT 5"

    async def fake_insight(_question: str, _sql: str, _rows: list[dict], tables: list[str]):
        return {
            "summary": "ok", "trends": [], "anomalies": [], "causes": [], "actions": [],
            "confidence": 0.9, "data_sources": tables,
        }

    async def fake_charts(_question: str, _sql: str, _rows: list[dict], _columns: list[str], _tables: list[str]):
        return []

    monkeypatch.setattr(sql_engine, "generate_sql", fake_generate_sql)
    monkeypatch.setattr(insight, "generate_insight_payload", fake_insight)
    monkeypatch.setattr(insight, "generate_chart_configs", fake_charts)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    # settings.DB_PATH must be pinned too — the query pipeline resolves its DB via
    # resolve_workspace_db_path(settings.DB_PATH, org_id), not main.DB_PATH (see
    # the identical note in test_api_query_flow.py::test_api_query_returns_non_empty_rows_with_db_seed).
    monkeypatch.setattr(main.settings, "DB_PATH", db_path)
    monkeypatch.setattr(main.settings, "OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(main.settings, "AUTH_ENABLED", False)
    monkeypatch.setattr(main.settings, "OPERATIONS_STORE", "sqlite")
    monkeypatch.setattr(main.settings, "DATA_CONNECTOR", "sqlite")
    main.session_context_store.clear_session(session_id)

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "billing chậm theo tháng", "session_id": session_id},
            )
            assert response.status_code == 200, (
                f"/api/query returned {response.status_code}: {response.text[:600]}"
            )
            payload = response.json()
            assert payload["response_type"] == "analytics"

            evidence = payload.get("evidence")
            assert evidence is not None
            assert evidence.get("reproducibility_token")
            assert len(evidence["reproducibility_token"]) == 64  # SHA256 hex
            assert "fact_project_finance" in {s["name"] for s in evidence.get("sources", [])}
            assert evidence.get("cache_key_version")
    finally:
        main.session_context_store.clear_session(session_id)


def test_plain_analytics_audit_log_call_receives_the_response_evidence_token(tmp_path: Path, monkeypatch) -> None:
    """_append_audit_log must receive the SAME token as response.evidence (not
    a separately-derived one) — spies on the call rather than round-tripping
    through OperationalStore, which has a pre-existing, separate gap: its
    audit_log DDL has no evidence_token column, so the value passed here isn't
    actually persisted yet for ANY evidence call site (hybrid/RAG/direct
    included) — out of scope for this additive-only fix."""
    import routers.query as query_router

    db_path = str(tmp_path / "ptsc_demo.db")
    session_id = "session_evidence_audit_wiring"

    async def fake_generate_sql(_system_prompt: str, _user_prompt: str) -> str:
        return "SELECT project_id, revenue FROM fact_project_finance LIMIT 5"

    async def fake_insight(_question: str, _sql: str, _rows: list[dict], tables: list[str]):
        return {
            "summary": "ok", "trends": [], "anomalies": [], "causes": [], "actions": [],
            "confidence": 0.9, "data_sources": tables,
        }

    async def fake_charts(_question: str, _sql: str, _rows: list[dict], _columns: list[str], _tables: list[str]):
        return []

    captured_calls: list[dict] = []
    original_append_audit_log = query_router._append_audit_log

    def spy_append_audit_log(**kwargs):
        captured_calls.append(kwargs)
        return original_append_audit_log(**kwargs)

    monkeypatch.setattr(sql_engine, "generate_sql", fake_generate_sql)
    monkeypatch.setattr(insight, "generate_insight_payload", fake_insight)
    monkeypatch.setattr(insight, "generate_chart_configs", fake_charts)
    monkeypatch.setattr(query_router, "_append_audit_log", spy_append_audit_log)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(main.settings, "DB_PATH", db_path)
    monkeypatch.setattr(main.settings, "OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(main.settings, "AUTH_ENABLED", False)
    monkeypatch.setattr(main.settings, "OPERATIONS_STORE", "sqlite")
    monkeypatch.setattr(main.settings, "DATA_CONNECTOR", "sqlite")
    main.session_context_store.clear_session(session_id)

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "billing chậm theo tháng", "session_id": session_id},
            )
            assert response.status_code == 200, (
                f"/api/query returned {response.status_code}: {response.text[:600]}"
            )
            payload = response.json()
            evidence = payload["evidence"]

            success_calls = [c for c in captured_calls if c.get("status") == "success"]
            assert success_calls, "expected at least one success audit-log call"
            assert success_calls[-1].get("evidence_token") == evidence["reproducibility_token"]
    finally:
        main.session_context_store.clear_session(session_id)


def test_plain_analytics_stream_done_event_carries_evidence(tmp_path: Path) -> None:
    """Same contract on the streamed /api/query/stream 'done' event (the
    non-hybrid analytics branch, query_mode != 'hybrid_sql_rag')."""
    async def fake_run_pipeline(_question: str, _db_path: str, conversation_context=None):
        return {
            "question": "Top 5 dự án theo doanh thu",
            "sql": "SELECT project_name, revenue FROM fact_project_finance LIMIT 5",
            "columns": ["project_name", "revenue"],
            "rows": [{"project_name": "A", "revenue": 1000}],
            "entity_resolutions": [],
            "cached": False,
            "tables_used": ["fact_project_finance"],
            "query_mode": "ranking",
            "planner": {"intent": "project", "query_mode": "ranking", "strategy": "deterministic", "complexity": "low"},
            "decision": {"mode": "auto", "confidence": 0.9, "explanation": "ranking", "options": []},
        }

    original_run_pipeline = sql_engine.run_pipeline
    original_db_path = main.DB_PATH
    original_openai_key = main.settings.OPENAI_API_KEY
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_ops_store = main.settings.OPERATIONS_STORE

    sql_engine.run_pipeline = fake_run_pipeline
    main.DB_PATH = str(tmp_path / "ptsc_stream_evidence.db")
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.AUTH_ENABLED = False
    main.settings.OPERATIONS_STORE = "sqlite"
    session_id = "session_evidence_plain_analytics_stream"
    main.session_context_store.clear_session(session_id)

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query/stream",
                json={"question": "Top 5 dự án theo doanh thu", "session_id": session_id},
            )
            assert response.status_code == 200
            events = []
            for raw_line in response.text.splitlines():
                if not raw_line.startswith("data: "):
                    continue
                events.append(main.json.loads(raw_line[6:]))

            done_event = next(item for item in events if item["event"] == "done")
            done_response = done_event["data"]["response"]
            assert done_response["response_type"] == "analytics"
            evidence = done_response.get("evidence")
            assert evidence is not None
            assert evidence.get("reproducibility_token")
            assert "fact_project_finance" in {s["name"] for s in evidence.get("sources", [])}
    finally:
        sql_engine.run_pipeline = original_run_pipeline
        main.DB_PATH = original_db_path
        main.settings.OPENAI_API_KEY = original_openai_key
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.OPERATIONS_STORE = original_ops_store
        main.session_context_store.clear_session(session_id)
