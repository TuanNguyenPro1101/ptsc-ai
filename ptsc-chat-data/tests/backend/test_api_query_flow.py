import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
import insight
import rate_limit
import sql_engine
from auth import AuthPrincipal
from conversation_context import SessionContextStore


@pytest.fixture(autouse=True)
def reset_demo_runtime_settings():
    original_public_demo_mode = main.settings.PUBLIC_DEMO_MODE
    original_block_admin = main.settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS
    original_internal_secret = main.settings.INTERNAL_CRON_SECRET
    original_rate_limit_enabled = main.settings.RATE_LIMIT_ENABLED
    original_rate_limit_window = main.settings.RATE_LIMIT_WINDOW_SECONDS
    original_rate_limit_max = main.settings.RATE_LIMIT_MAX_REQUESTS
    original_feedback_rate_limit_enabled = main.settings.FEEDBACK_RATE_LIMIT_ENABLED
    original_feedback_rate_limit_window = main.settings.FEEDBACK_RATE_LIMIT_WINDOW_SECONDS
    original_feedback_rate_limit_max = main.settings.FEEDBACK_RATE_LIMIT_MAX_REQUESTS
    original_feedback_sheet_url = main.settings.FEEDBACK_SHEET_WEBHOOK_URL
    original_feedback_sheet_secret = main.settings.FEEDBACK_SHEET_WEBHOOK_SECRET

    main.settings.PUBLIC_DEMO_MODE = False
    main.settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS = True
    main.settings.INTERNAL_CRON_SECRET = ""
    main.settings.FEEDBACK_SHEET_WEBHOOK_URL = ""
    main.settings.FEEDBACK_SHEET_WEBHOOK_SECRET = ""
    main._RATE_LIMIT_EVENTS.clear()
    rate_limit._fallback_buckets.clear()

    try:
        yield
    finally:
        main.settings.PUBLIC_DEMO_MODE = original_public_demo_mode
        main.settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS = original_block_admin
        main.settings.INTERNAL_CRON_SECRET = original_internal_secret
        main.settings.RATE_LIMIT_ENABLED = original_rate_limit_enabled
        main.settings.RATE_LIMIT_WINDOW_SECONDS = original_rate_limit_window
        main.settings.RATE_LIMIT_MAX_REQUESTS = original_rate_limit_max
        main.settings.FEEDBACK_RATE_LIMIT_ENABLED = original_feedback_rate_limit_enabled
        main.settings.FEEDBACK_RATE_LIMIT_WINDOW_SECONDS = original_feedback_rate_limit_window
        main.settings.FEEDBACK_RATE_LIMIT_MAX_REQUESTS = original_feedback_rate_limit_max
        main.settings.FEEDBACK_SHEET_WEBHOOK_URL = original_feedback_sheet_url
        main.settings.FEEDBACK_SHEET_WEBHOOK_SECRET = original_feedback_sheet_secret
        main._RATE_LIMIT_EVENTS.clear()
        rate_limit._fallback_buckets.clear()


def test_api_query_returns_non_empty_rows_with_db_seed(tmp_path: Path, monkeypatch) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    session_id = "session_api_seed_rows"

    async def fake_generate_sql(_system_prompt: str, _user_prompt: str) -> str:
        return "SELECT project_id, revenue FROM fact_project_finance LIMIT 5"

    async def fake_insight(_question: str, _sql: str, _rows: list[dict], tables: list[str]):
        return {
            "summary": "ok",
            "trends": [],
            "anomalies": [],
            "causes": [],
            "actions": [],
            "confidence": 0.9,
            "data_sources": tables,
        }

    async def fake_charts(_question: str, _sql: str, _rows: list[dict], _columns: list[str], _tables: list[str]):
        return []

    monkeypatch.setattr(sql_engine, "generate_sql", fake_generate_sql)
    monkeypatch.setattr(insight, "generate_insight_payload", fake_insight)
    monkeypatch.setattr(insight, "generate_chart_configs", fake_charts)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    # The query pipeline resolves its DB via resolve_workspace_db_path(settings.DB_PATH,
    # org_id) — NOT main.DB_PATH. Without pinning settings.DB_PATH too, startup seeds
    # the tmp DB while the query reads the ambient ./ptsc_demo.db: locally that file
    # exists (test passes for the wrong reason); in CI it doesn't → "no such table:
    # fact_project_finance" → 400. Pin both so the test reads its own seed (hermetic).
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
            # Diagnostic: this test has historically returned 400 in the CI env
            # (Py3.11) while passing locally (Py3.14). Surface the response body so a
            # CI failure is actionable instead of a bare `assert 400 == 200`.
            assert response.status_code == 200, (
                f"/api/query returned {response.status_code}: {response.text[:600]}"
            )
            payload = response.json()
            assert payload["rows"]
            assert payload["columns"]
            assert payload["insight"]["summary"] == "ok"
            assert payload["column_labels"]
            assert payload["column_labels"].get("revenue") == "doanh thu"
            assert payload["debug_metadata"]
            assert payload["query_id"]
            assert payload["decision"]
            assert payload["decision"]["mode"] in {"auto", "auto_with_explain", "clarification"}
            assert "answer_scope" in payload["debug_metadata"]
            assert "source_scope" in payload["debug_metadata"]
            assert "anchor_scope" in payload["debug_metadata"]
            assert "lineage" in payload["debug_metadata"]
            assert "filter_applied" in payload["debug_metadata"]
            assert "filters_applied" in payload["debug_metadata"]

            feedback_response = client.post(
                "/api/feedback",
                json={"query_id": payload["query_id"], "rating": "up"},
            )
            assert feedback_response.status_code == 200
            assert feedback_response.json()["ok"] is True

            main.settings.INTERNAL_CRON_SECRET = "logs-secret"
            logs_response = client.get(
                "/api/internal/logs",
                headers={"X-Cron-Secret": "logs-secret"},
            )
            assert logs_response.status_code == 200
            logs_payload = logs_response.json()
            assert logs_payload["summary"]["feedback_total"] >= 1
            assert logs_payload["summary"]["feedback_positive"] >= 1

            audit_conn = main.sqlite3.connect(db_path)
            try:
                audit_row = audit_conn.execute(
                    "SELECT query_id, user_id, user_role, status, row_count FROM audit_log WHERE query_id = ?",
                    (payload["query_id"],),
                ).fetchone()
                assert audit_row is not None
                assert audit_row[1] == "anonymous"
                assert audit_row[2] == "Finance Viewer"
                assert audit_row[3] == "success"
                assert audit_row[4] > 0
            finally:
                audit_conn.close()
    finally:
        main.session_context_store.clear_session(session_id)


def test_api_query_requires_user_header_when_auth_enabled(tmp_path: Path) -> None:
    original_db_path = main.DB_PATH
    original_openai_key = main.settings.OPENAI_API_KEY
    original_auth_enabled = main.settings.AUTH_ENABLED

    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.AUTH_ENABLED = True

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "xin chao", "session_id": "session_auth"},
            )
            assert response.status_code == 401
    finally:
        main.DB_PATH = original_db_path
        main.settings.OPENAI_API_KEY = original_openai_key
        main.settings.AUTH_ENABLED = original_auth_enabled


def test_api_query_requires_pilot_key_when_configured(tmp_path: Path) -> None:
    original_db_path = main.DB_PATH
    original_openai_key = main.settings.OPENAI_API_KEY
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_ptsc_key = main.settings.APP_API_KEY

    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.AUTH_ENABLED = False
    main.settings.APP_API_KEY = "local-secret"

    try:
        with TestClient(main.app) as client:
            missing = client.post(
                "/api/query",
                json={"question": "xin chao", "session_id": "session_key_missing"},
            )
            assert missing.status_code == 401

            ok = client.post(
                "/api/query",
                json={"question": "xin chao", "session_id": "session_key_ok"},
                headers={"X-App-Key": "local-secret"},
            )
            assert ok.status_code == 200
    finally:
        main.DB_PATH = original_db_path
        main.settings.OPENAI_API_KEY = original_openai_key
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.APP_API_KEY = original_ptsc_key


def test_api_query_returns_409_for_ambiguous_generic_followup() -> None:
    original_store = main.session_context_store
    original_run_pipeline = sql_engine.run_pipeline
    original_api_key = main.settings.OPENAI_API_KEY

    store = SessionContextStore()
    store.record_turn(
        session_id="session_ambiguous",
        question="top dự án",
        sql="SELECT project_name FROM dim_project LIMIT 2",
        columns=["project_name"],
        rows=[{"project_name": "A"}, {"project_name": "B"}],
    )
    store.record_turn(
        session_id="session_ambiguous",
        question="top khách hàng",
        sql="SELECT customer_name FROM dim_customer LIMIT 2",
        columns=["customer_name"],
        rows=[{"customer_name": "X"}, {"customer_name": "Y"}],
    )

    async def should_not_run_pipeline(_question: str, _db_path: str, conversation_context=None):
        raise AssertionError("run_pipeline should not be called when ambiguity requires clarification")

    main.session_context_store = store
    sql_engine.run_pipeline = should_not_run_pipeline
    main.settings.OPENAI_API_KEY = "sk-test-key"

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "so sánh các cái này", "session_id": "session_ambiguous"},
            )
            assert response.status_code == 409
            payload = response.json()
            assert "chưa đủ rõ" in payload.get("detail", "").lower()
    finally:
        main.session_context_store = original_store
        sql_engine.run_pipeline = original_run_pipeline
        main.settings.OPENAI_API_KEY = original_api_key


# ---------------------------------------------------------------------------
# Chat-trust batch Fix 3 — a refinement-style question ("so với tháng 5 thì
# sao?") in a brand-new session (no prior turns) has no metric to refine; the
# pipeline used to answer it anyway with a generic, metric-less LLM narrative
# that silently dropped the "so với" referent. Now it asks which metric
# instead. Guarded tightly: must not affect a normal fresh question (no
# refinement markers) or a real follow-up where history exists.
# ---------------------------------------------------------------------------

def test_api_query_refinement_phrasing_with_empty_session_returns_clarification() -> None:
    """THE FIX: a refinement marker with zero prior turns -> 409, not a guess."""
    original_store = main.session_context_store
    original_run_pipeline = sql_engine.run_pipeline
    original_api_key = main.settings.OPENAI_API_KEY

    session_id = "session_refine_empty"
    store = SessionContextStore()  # brand new: no record_turn calls at all

    async def should_not_run_pipeline(_question: str, _db_path: str, conversation_context=None):
        raise AssertionError("run_pipeline should not be called for an empty-session refinement question")

    main.session_context_store = store
    sql_engine.run_pipeline = should_not_run_pipeline
    main.settings.OPENAI_API_KEY = "sk-test-key"

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "so với tháng 5 thì sao?", "session_id": session_id},
            )
            assert response.status_code == 409, response.text
            payload = response.json()
            assert "chỉ số" in payload.get("detail", "").lower()
    finally:
        main.session_context_store = original_store
        sql_engine.run_pipeline = original_run_pipeline
        main.settings.OPENAI_API_KEY = original_api_key


def test_api_query_normal_fresh_question_is_unaffected_by_refinement_guard(tmp_path: Path) -> None:
    """GUARD (a): a normal fresh question with no refinement markers must be
    completely unaffected — it still reaches the SQL pipeline and returns 200."""
    db_path = str(tmp_path / "ptsc_demo.db")
    session_id = "session_refine_guard_normal_fresh"

    async def fake_generate_sql(_system_prompt: str, _user_prompt: str) -> str:
        return "SELECT project_id, revenue FROM fact_project_finance LIMIT 5"

    async def fake_insight(_question: str, _sql: str, _rows: list[dict], tables: list[str]):
        return {
            "summary": "ok", "trends": [], "anomalies": [], "causes": [], "actions": [],
            "confidence": 0.9, "data_sources": tables,
        }

    async def fake_charts(_question: str, _sql: str, _rows: list[dict], _columns: list[str], _tables: list[str]):
        return []

    monkeypatch_targets = [
        (sql_engine, "generate_sql", fake_generate_sql),
        (insight, "generate_insight_payload", fake_insight),
        (insight, "generate_chart_configs", fake_charts),
    ]
    originals = [(obj, name, getattr(obj, name)) for obj, name, _ in monkeypatch_targets]
    for obj, name, fn in monkeypatch_targets:
        setattr(obj, name, fn)
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_ops_store = main.settings.OPERATIONS_STORE
    original_connector = main.settings.DATA_CONNECTOR
    main.DB_PATH = db_path
    main.settings.DB_PATH = db_path
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.AUTH_ENABLED = False
    main.settings.OPERATIONS_STORE = "sqlite"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.session_context_store.clear_session(session_id)

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "Doanh thu theo tháng", "session_id": session_id},
            )
            assert response.status_code == 200, response.text
            assert response.json()["insight"]["summary"] == "ok"
    finally:
        for obj, name, fn in originals:
            setattr(obj, name, fn)
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.OPERATIONS_STORE = original_ops_store
        main.settings.DATA_CONNECTOR = original_connector
        main.session_context_store.clear_session(session_id)


def test_api_query_fresh_complete_comparison_naming_a_metric_is_not_clarified(tmp_path: Path) -> None:
    """GUARD (c): a fresh first question that carries a dangling-comparison
    marker ("so với") but is a COMPLETE comparison naming its own metric
    ("doanh thu ... so với ...") must be answered (200), not clarified (409).
    Locks the detect_kpis defense — the marker alone is not enough to clarify."""
    db_path = str(tmp_path / "ptsc_demo.db")
    session_id = "session_refine_guard_complete_comparison"

    async def fake_generate_sql(_system_prompt: str, _user_prompt: str) -> str:
        return "SELECT project_id, revenue FROM fact_project_finance LIMIT 5"

    async def fake_insight(_question: str, _sql: str, _rows: list[dict], tables: list[str]):
        return {
            "summary": "ok", "trends": [], "anomalies": [], "causes": [], "actions": [],
            "confidence": 0.9, "data_sources": tables,
        }

    async def fake_charts(_question: str, _sql: str, _rows: list[dict], _columns: list[str], _tables: list[str]):
        return []

    monkeypatch_targets = [
        (sql_engine, "generate_sql", fake_generate_sql),
        (insight, "generate_insight_payload", fake_insight),
        (insight, "generate_chart_configs", fake_charts),
    ]
    originals = [(obj, name, getattr(obj, name)) for obj, name, _ in monkeypatch_targets]
    for obj, name, fn in monkeypatch_targets:
        setattr(obj, name, fn)
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_ops_store = main.settings.OPERATIONS_STORE
    original_connector = main.settings.DATA_CONNECTOR
    main.DB_PATH = db_path
    main.settings.DB_PATH = db_path
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.AUTH_ENABLED = False
    main.settings.OPERATIONS_STORE = "sqlite"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.session_context_store.clear_session(session_id)

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "Doanh thu tháng 6 so với tháng 5", "session_id": session_id},
            )
            assert response.status_code == 200, response.text
    finally:
        for obj, name, fn in originals:
            setattr(obj, name, fn)
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.OPERATIONS_STORE = original_ops_store
        main.settings.DATA_CONNECTOR = original_connector
        main.session_context_store.clear_session(session_id)


def test_api_query_real_followup_with_history_is_unaffected_by_refinement_guard() -> None:
    """GUARD (b): a real follow-up where history exists and successfully
    resolves a scope must be unaffected — followup_context is not None, so the
    new guard never even evaluates has_history()."""
    original_store = main.session_context_store
    original_run_pipeline = sql_engine.run_pipeline
    original_api_key = main.settings.OPENAI_API_KEY

    session_id = "session_refine_guard_real_followup"
    store = SessionContextStore()
    store.record_turn(
        session_id=session_id,
        question="top 5 dự án theo doanh thu",
        sql="SELECT project_name, revenue FROM dim_project LIMIT 5",
        columns=["project_name", "revenue"],
        rows=[{"project_name": "A", "revenue": 100}, {"project_name": "B", "revenue": 90}],
    )

    async def fake_pipeline(_question: str, _db_path: str, conversation_context=None):
        return {
            "question": "top 5 dự án theo doanh thu, chỉ lấy top 3 thôi",
            "sql": "SELECT project_name, revenue FROM dim_project LIMIT 3",
            "columns": ["project_name", "revenue"],
            "rows": [{"project_name": "A", "revenue": 100}],
            "entity_resolutions": [],
            "cached": False,
            "tables_used": ["dim_project"],
            "query_mode": "ranking",
            "planner": {"strategy": "deterministic", "complexity": "low"},
        }

    main.session_context_store = store
    sql_engine.run_pipeline = fake_pipeline
    main.settings.OPENAI_API_KEY = "sk-test-key"

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "chỉ lấy top 3 thôi", "session_id": session_id},
            )
            assert response.status_code == 200, response.text
    finally:
        main.session_context_store = original_store
        sql_engine.run_pipeline = original_run_pipeline
        main.settings.OPENAI_API_KEY = original_api_key


def test_api_query_topic_switch_with_history_is_not_treated_as_empty_session() -> None:
    """Regression guard beyond the brief's literal ask: a session that HAS
    history, but where get_followup_context returns None for some other
    reason (e.g. the KPI-topic-switch guard — "OEE theo ngày trong tháng gần
    nhất" after a customer/revenue query, see test_followup_topic_switch.py),
    must NOT be treated as an "empty session" — that would re-ask for a metric
    the question already named. has_history() is what tells these apart from
    a genuinely brand-new session."""
    original_store = main.session_context_store
    original_run_pipeline = sql_engine.run_pipeline
    original_api_key = main.settings.OPENAI_API_KEY

    session_id = "session_refine_guard_topic_switch"
    store = SessionContextStore()
    store.record_turn(
        session_id=session_id,
        question="Top 5 khách hàng theo doanh thu",
        sql="SELECT customer_name, sales_revenue FROM x",
        columns=["customer_name", "sales_revenue"],
        rows=[{"customer_name": "Acme", "sales_revenue": 337}],
        planner={"intent": "customer", "kpis": ["sales_revenue"]},
    )
    # Force get_followup_context to behave as it does for a real topic switch
    # (returns None) without depending on the KPI-detection heuristic's own
    # correctness here — that mechanism has its own dedicated regression tests.
    store.get_followup_context = lambda *a, **k: None

    async def fake_pipeline(_question: str, _db_path: str, conversation_context=None):
        return {
            "question": "OEE theo ngày trong tháng gần nhất",
            "sql": "SELECT run_date, oee FROM fact_production_run LIMIT 5",
            "columns": ["run_date", "oee"],
            "rows": [{"run_date": "2026-06-01", "oee": 0.8}],
            "entity_resolutions": [],
            "cached": False,
            "tables_used": ["fact_production_run"],
            "query_mode": "trend",
            "planner": {"strategy": "deterministic", "complexity": "low"},
        }

    main.session_context_store = store
    sql_engine.run_pipeline = fake_pipeline
    main.settings.OPENAI_API_KEY = "sk-test-key"

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "OEE theo ngày trong tháng gần nhất", "session_id": session_id},
            )
            assert response.status_code == 200, response.text
    finally:
        main.session_context_store = original_store
        sql_engine.run_pipeline = original_run_pipeline
        main.settings.OPENAI_API_KEY = original_api_key


def test_api_query_greeting_or_help_bypasses_pipeline_and_logs_request_intent(tmp_path: Path) -> None:
    original_run_pipeline = sql_engine.run_pipeline
    original_api_key = main.settings.OPENAI_API_KEY
    original_log_file = main.settings.LOG_FILE
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.LOG_FILE = str(tmp_path / "query_log.jsonl")

    async def should_not_run_pipeline(_question: str, _db_path: str, conversation_context=None):
        raise AssertionError("run_pipeline should not be called for greeting/help")

    sql_engine.run_pipeline = should_not_run_pipeline

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "Chào bạn, bạn có thể giúp gì cho tôi?", "session_id": "session_help"},
            )
            assert response.status_code == 200
            payload = response.json()
            assert payload["request_intent"]["request_intent"] == "greeting_or_help"
            assert payload["sql"] == ""
            assert payload["rows"] == []
            assert payload["charts"] == []
            assert "dim_project" not in payload["insight"]["summary"]
            assert "Top 5" in payload["insight"]["summary"]

        log_text = Path(main.settings.LOG_FILE).read_text(encoding="utf-8")
        assert '"request_intent": "greeting_or_help"' in log_text
    finally:
        sql_engine.run_pipeline = original_run_pipeline
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.LOG_FILE = original_log_file


def test_api_query_greeting_or_help_uses_workspace_template_examples() -> None:
    original_run_pipeline = sql_engine.run_pipeline
    original_api_key = main.settings.OPENAI_API_KEY
    original_auth_enabled = main.settings.AUTH_ENABLED
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.AUTH_ENABLED = False

    async def should_not_run_pipeline(_question: str, _db_path: str, conversation_context=None):
        raise AssertionError("run_pipeline should not be called for greeting/help")

    sql_engine.run_pipeline = should_not_run_pipeline

    from routers import query as query_router

    original_get_org = query_router.get_org
    query_router.get_org = lambda _org_id: {
        "org_id": "org_mech",
        "industry": "mechanical_manufacturing",
        "setup_template": "mechanical_manufacturing",
    }

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "bạn làm được gì", "session_id": "session_help_mech"},
                headers={"X-PTSC-Org-Id": "org_mech", "X-PTSC-Role": "Admin", "X-PTSC-User": "owner@example.com"},
            )
            assert response.status_code == 200
            payload = response.json()
            summary = payload["insight"]["summary"]
            assert payload["request_intent"]["request_intent"] == "greeting_or_help"
            assert "PTSC" not in summary
            assert "Mechanical Manufacturing" in summary
            assert "OEE" in summary
    finally:
        query_router.get_org = original_get_org
        sql_engine.run_pipeline = original_run_pipeline
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.AUTH_ENABLED = original_auth_enabled


def test_api_query_zero_rows_uses_empty_table_insight(monkeypatch) -> None:
    from routers import query as query_router

    async def fake_run_pipeline(_question: str, _db_path: str, conversation_context=None, access_context=None):
        return {
            "question": "Doanh thu theo khách hàng",
            "sql": "SELECT customer_name, revenue FROM fact_sales_order WHERE 1 = 0",
            "columns": ["customer_name", "revenue"],
            "rows": [],
            "entity_resolutions": [],
            "cached": False,
            "tables_used": ["fact_sales_order"],
            "query_mode": "ranking",
            "planner": {"intent": "customer", "query_mode": "ranking"},
            "decision": {"mode": "auto", "confidence": 0.9, "explanation": "ranking", "options": []},
        }

    async def fake_empty_insight(*, res, query_db_path, access_context):
        return query_router.InsightResponse(
            summary="Câu hỏi này cần sheet 'Đơn hàng' chưa có dữ liệu. Vui lòng import thêm dữ liệu trong Setup để ORCA trả lời chính xác.",
            trends=[],
            anomalies=[],
            causes=[],
            actions=[],
            confidence=0.0,
            data_sources=[],
        )

    async def should_not_postprocess(**_kwargs):
        raise AssertionError("postprocess should be skipped when empty-table guidance is available")

    monkeypatch.setattr(main, "_run_pipeline_with_access", fake_run_pipeline)
    monkeypatch.setattr(query_router, "_resolve_empty_table_insight", fake_empty_insight)
    monkeypatch.setattr(main, "_resolve_postprocess_results", should_not_postprocess)
    monkeypatch.setattr(main.settings, "OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(main.settings, "AUTH_ENABLED", False)

    with TestClient(main.app) as client:
        response = client.post(
            "/api/query",
            json={"question": "Doanh thu theo khách hàng", "session_id": "session_zero_rows_guidance"},
        )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert "sheet 'Đơn hàng' chưa có dữ liệu" in payload["insight"]["summary"]
    assert payload["rows"] == []
    assert payload["charts"] == []


def test_api_query_stream_partial_does_not_record_followup_turn(monkeypatch) -> None:
    async def fake_run_pipeline(_question: str, _db_path: str, conversation_context=None, access_context=None):
        return {
            "question": "Top khách hàng theo doanh thu",
            "sql": "SELECT customer_name, revenue FROM fact_sales_order LIMIT 2",
            "columns": ["customer_name", "revenue"],
            "rows": [{"customer_name": "ACME", "revenue": 1200}],
            "entity_resolutions": [],
            "cached": False,
            "tables_used": ["fact_sales_order"],
            "query_mode": "ranking",
            "planner": {"intent": "customer", "query_mode": "ranking"},
            "decision": {"mode": "auto", "confidence": 0.9, "explanation": "ranking", "options": []},
        }

    async def fake_postprocess(**_kwargs):
        raise RuntimeError("postprocess exploded after table")

    recorded_turns: list[dict[str, object]] = []

    class _Store:
        def clear_session(self, _session_id: str) -> None:
            return None

        def get_followup_context(self, _session_id: str, _question: str, current_dataset_version=None):
            return None

        def consume_pending_notice(self, _session_id: str):
            return None

        def record_turn(self, **kwargs):
            recorded_turns.append(kwargs)

    monkeypatch.setattr(main, "_run_pipeline_with_access", fake_run_pipeline)
    monkeypatch.setattr(main, "_resolve_postprocess_results", fake_postprocess)
    monkeypatch.setattr(main, "session_context_store", _Store())
    monkeypatch.setattr(main.settings, "OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(main.settings, "AUTH_ENABLED", False)

    with TestClient(main.app) as client:
        response = client.post(
            "/api/query/stream",
            json={"question": "Top khách hàng theo doanh thu", "session_id": "session_partial_stream"},
        )

    assert response.status_code == 200, response.text
    events = []
    for raw_line in response.text.splitlines():
        if not raw_line.startswith("data: "):
            continue
        events.append(main.json.loads(raw_line[6:]))

    assert any(item["event"] == "table" for item in events)
    assert any(item["event"] == "error" for item in events)
    assert recorded_turns == []


def test_api_query_out_of_scope_bypasses_pipeline() -> None:
    original_run_pipeline = sql_engine.run_pipeline
    original_api_key = main.settings.OPENAI_API_KEY
    main.settings.OPENAI_API_KEY = "sk-test-key"

    async def should_not_run_pipeline(_question: str, _db_path: str, conversation_context=None):
        raise AssertionError("run_pipeline should not be called for out-of-scope requests")

    sql_engine.run_pipeline = should_not_run_pipeline

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "Thời tiết hôm nay ở Vũng Tàu thế nào và nên mua cổ phiếu nào?", "session_id": "session_oos"},
            )
            assert response.status_code == 200
            payload = response.json()
            assert payload["request_intent"]["request_intent"] == "out_of_scope"
            assert payload["sql"] == ""
            assert payload["rows"] == []
            assert payload["charts"] == []
            assert "mua/bán" in payload["insight"]["summary"]
            assert "top 20" not in payload["insight"]["summary"].lower()
    finally:
        sql_engine.run_pipeline = original_run_pipeline
        main.settings.OPENAI_API_KEY = original_api_key


def test_api_query_rate_limit_blocks_second_request() -> None:
    async def fake_run_pipeline(_question: str, _db_path: str, conversation_context=None):
        return {
            "question": "q",
            "sql": "SELECT customer_name FROM dim_customer LIMIT 1",
            "columns": ["customer_name"],
            "rows": [{"customer_name": "A"}],
            "entity_resolutions": [],
            "cached": False,
            "tables_used": ["dim_customer"],
            "query_mode": "lookup",
            "planner": {},
        }

    async def fake_insight(_question: str, _sql: str, _rows: list[dict], tables: list[str]):
        return {
            "summary": "ok",
            "trends": [],
            "anomalies": [],
            "causes": [],
            "actions": [],
            "confidence": 0.9,
            "data_sources": tables,
        }

    async def fake_charts(_question: str, _sql: str, _rows: list[dict], _columns: list[str], _tables: list[str]):
        return []

    original_run_pipeline = sql_engine.run_pipeline
    original_insight = insight.generate_insight_payload
    original_charts = insight.generate_chart_configs
    original_api_key = main.settings.OPENAI_API_KEY
    original_rate_limit_enabled = main.settings.RATE_LIMIT_ENABLED
    original_rate_limit_window = main.settings.RATE_LIMIT_WINDOW_SECONDS
    original_rate_limit_max = main.settings.RATE_LIMIT_MAX_REQUESTS

    sql_engine.run_pipeline = fake_run_pipeline
    insight.generate_insight_payload = fake_insight
    insight.generate_chart_configs = fake_charts
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.RATE_LIMIT_ENABLED = True
    main.settings.RATE_LIMIT_WINDOW_SECONDS = 60
    main.settings.RATE_LIMIT_MAX_REQUESTS = 1
    main._RATE_LIMIT_EVENTS.clear()

    try:
        with TestClient(main.app) as client:
            first = client.post(
                "/api/query",
                json={"question": "first", "session_id": "session_rate_limit"},
            )
            second = client.post(
                "/api/query",
                json={"question": "second", "session_id": "session_rate_limit"},
            )

            assert first.status_code == 200
            assert second.status_code == 429
            assert "Rate limit exceeded" in second.json().get("detail", "")
    finally:
        sql_engine.run_pipeline = original_run_pipeline
        insight.generate_insight_payload = original_insight
        insight.generate_chart_configs = original_charts
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.RATE_LIMIT_ENABLED = original_rate_limit_enabled
        main.settings.RATE_LIMIT_WINDOW_SECONDS = original_rate_limit_window
        main.settings.RATE_LIMIT_MAX_REQUESTS = original_rate_limit_max
        main._RATE_LIMIT_EVENTS.clear()


def test_public_demo_quota_limits_requests_per_forwarded_ip(tmp_path: Path) -> None:
    async def fake_run_pipeline(_question: str, _db_path: str, conversation_context=None):
        return {
            "question": "q",
            "sql": "SELECT customer_name FROM dim_customer LIMIT 1",
            "columns": ["customer_name"],
            "rows": [{"customer_name": "A"}],
            "entity_resolutions": [],
            "cached": False,
            "tables_used": ["dim_customer"],
            "query_mode": "lookup",
            "planner": {},
        }

    async def fake_insight(_question: str, _sql: str, _rows: list[dict], tables: list[str]):
        return {
            "summary": "ok",
            "trends": [],
            "anomalies": [],
            "causes": [],
            "actions": [],
            "confidence": 0.9,
            "data_sources": tables,
        }

    async def fake_charts(_question: str, _sql: str, _rows: list[dict], _columns: list[str], _tables: list[str]):
        return []

    original_run_pipeline = sql_engine.run_pipeline
    original_insight = insight.generate_insight_payload
    original_charts = insight.generate_chart_configs
    original_db_path = main.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_public_demo_mode = main.settings.PUBLIC_DEMO_MODE
    original_public_demo_limit = main.settings.PUBLIC_DEMO_MAX_REQUESTS_PER_IP
    original_rate_limit_enabled = main.settings.RATE_LIMIT_ENABLED
    original_enable_rag = main.settings.ENABLE_RAG
    original_ops_store = main.settings.OPERATIONS_STORE

    sql_engine.run_pipeline = fake_run_pipeline
    insight.generate_insight_payload = fake_insight
    insight.generate_chart_configs = fake_charts
    main.DB_PATH = str(tmp_path / "public_demo_quota.db")
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.PUBLIC_DEMO_MODE = True
    main.settings.PUBLIC_DEMO_MAX_REQUESTS_PER_IP = 2
    main.settings.RATE_LIMIT_ENABLED = False
    main.settings.ENABLE_RAG = False
    main.settings.OPERATIONS_STORE = "sqlite"

    try:
        with TestClient(main.app) as client:
            headers = {"X-Forwarded-For": "198.51.100.7"}
            first = client.post("/api/query", json={"question": "first", "session_id": "s1"}, headers=headers)
            second = client.post("/api/query", json={"question": "second", "session_id": "s2"}, headers=headers)
            blocked = client.post("/api/query", json={"question": "third", "session_id": "s3"}, headers=headers)
            other_ip = client.post(
                "/api/query",
                json={"question": "fourth", "session_id": "s4"},
                headers={"X-Forwarded-For": "198.51.100.8"},
            )

            assert first.status_code == 200
            assert second.status_code == 200
            assert blocked.status_code == 429
            assert blocked.json().get("detail", "") == "Demo đang nhận nhiều yêu cầu. Vui lòng thử lại sau ít phút."
            assert other_ip.status_code == 200
    finally:
        sql_engine.run_pipeline = original_run_pipeline
        insight.generate_insight_payload = original_insight
        insight.generate_chart_configs = original_charts
        main.DB_PATH = original_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.PUBLIC_DEMO_MODE = original_public_demo_mode
        main.settings.PUBLIC_DEMO_MAX_REQUESTS_PER_IP = original_public_demo_limit
        main.settings.RATE_LIMIT_ENABLED = original_rate_limit_enabled
        main.settings.ENABLE_RAG = original_enable_rag
        main.settings.OPERATIONS_STORE = original_ops_store


def test_public_demo_blocks_logs_and_evals_endpoints(tmp_path: Path) -> None:
    original_db_path = main.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_public_demo_mode = main.settings.PUBLIC_DEMO_MODE
    original_block_admin = main.settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS
    original_enable_rag = main.settings.ENABLE_RAG

    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.PUBLIC_DEMO_MODE = True
    main.settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS = True
    main.settings.ENABLE_RAG = False

    try:
        with TestClient(main.app) as client:
            logs = client.get("/api/logs")
            evals = client.post("/api/evals/run")

            assert logs.status_code == 404
            assert evals.status_code == 404
    finally:
        main.DB_PATH = original_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.PUBLIC_DEMO_MODE = original_public_demo_mode
        main.settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS = original_block_admin
        main.settings.ENABLE_RAG = original_enable_rag


def test_public_demo_blocks_session_endpoints(tmp_path: Path) -> None:
    original_db_path = main.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_public_demo_mode = main.settings.PUBLIC_DEMO_MODE
    original_block_admin = main.settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS

    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.PUBLIC_DEMO_MODE = True
    main.settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS = True

    try:
        with TestClient(main.app) as client:
            listing = client.get("/api/sessions")
            create = client.post(
                "/api/sessions",
                json={"id": "demo", "title": "Demo", "messages": []},
            )

            assert listing.status_code == 404
            assert create.status_code == 404
    finally:
        main.DB_PATH = original_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.PUBLIC_DEMO_MODE = original_public_demo_mode
        main.settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS = original_block_admin


def test_feedback_rate_limit_blocks_excess_submissions(tmp_path: Path) -> None:
    original_db_path = main.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_enabled = main.settings.FEEDBACK_RATE_LIMIT_ENABLED
    original_window = main.settings.FEEDBACK_RATE_LIMIT_WINDOW_SECONDS
    original_max = main.settings.FEEDBACK_RATE_LIMIT_MAX_REQUESTS

    main.DB_PATH = str(tmp_path / "ptsc_feedback_rate_limit.db")
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.FEEDBACK_RATE_LIMIT_ENABLED = True
    main.settings.FEEDBACK_RATE_LIMIT_WINDOW_SECONDS = 60
    main.settings.FEEDBACK_RATE_LIMIT_MAX_REQUESTS = 1
    main._RATE_LIMIT_EVENTS.clear()

    try:
        with TestClient(main.app) as client:
            headers = {"X-Forwarded-For": "198.51.100.25"}
            first = client.post(
                "/api/feedback",
                json={"query_id": "query-1", "rating": "up"},
                headers=headers,
            )
            second = client.post(
                "/api/feedback",
                json={"query_id": "query-2", "rating": "down"},
                headers=headers,
            )

            assert first.status_code == 200
            assert second.status_code == 429
            assert "Feedback rate limit exceeded" in second.json().get("detail", "")
    finally:
        main.DB_PATH = original_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.FEEDBACK_RATE_LIMIT_ENABLED = original_enabled
        main.settings.FEEDBACK_RATE_LIMIT_WINDOW_SECONDS = original_window
        main.settings.FEEDBACK_RATE_LIMIT_MAX_REQUESTS = original_max
        main._RATE_LIMIT_EVENTS.clear()


def test_feedback_accepts_supabase_principal_without_app_key_and_stores_reason(tmp_path: Path) -> None:
    original_db_path = main.DB_PATH
    original_ops_store = main.settings.OPERATIONS_STORE
    original_data_connector = main.settings.DATA_CONNECTOR
    original_app_key = main.settings.APP_API_KEY
    original_openai_key = main.settings.OPENAI_API_KEY
    original_resolve = main.resolve_request_principal
    original_hydrate = main.hydrate_principal_membership

    principal = AuthPrincipal(
        user_id="user_feedback",
        email="pilot@example.com",
        role="admin",
        department="",
        org_id="org_feedback",
        source="jwt",
    )
    main.DB_PATH = str(tmp_path / "feedback_supabase.db")
    main.settings.OPERATIONS_STORE = "sqlite"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.APP_API_KEY = "server-only-key"
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.resolve_request_principal = lambda _request: principal
    main.hydrate_principal_membership = lambda p: p

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/feedback",
                json={
                    "query_id": "q_feedback",
                    "rating": "down",
                    "reason": "Sai số liệu",
                    "query_mode": "document_lookup",
                    "answer_preview": "Câu trả lời chưa đúng.",
                },
            )
            assert response.status_code == 200
            assert response.json()["ok"] is True

        conn = main.sqlite3.connect(main.DB_PATH)
        try:
            row = conn.execute(
                """
                SELECT tenant_id, rating, reason, user_id, user_email, user_role, query_mode, answer_preview
                FROM feedback WHERE query_id = ?
                """,
                ("q_feedback",),
            ).fetchone()
            assert row is not None
            assert row[0] == "org_feedback"
            assert row[1] == "down"
            assert row[2] == "Sai số liệu"
            assert row[3] == "user_feedback"
            assert row[4] == "pilot@example.com"
            assert row[5] == "admin"
            assert row[6] == "document_lookup"
            assert row[7] == "Câu trả lời chưa đúng."
        finally:
            conn.close()
    finally:
        main.DB_PATH = original_db_path
        main.settings.OPERATIONS_STORE = original_ops_store
        main.settings.DATA_CONNECTOR = original_data_connector
        main.settings.APP_API_KEY = original_app_key
        main.settings.OPENAI_API_KEY = original_openai_key
        main.resolve_request_principal = original_resolve
        main.hydrate_principal_membership = original_hydrate


def test_api_query_falls_back_when_generated_insight_is_blank(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")

    async def fake_run_pipeline(_question: str, _db_path: str, conversation_context=None):
        return {
            "question": "Top 5 dự án theo doanh thu",
            "sql": "SELECT project_name, revenue FROM fact_project_finance LIMIT 5",
            "columns": ["project_name", "revenue"],
            "rows": [{"project_name": "A", "revenue": 51_000_000}],
            "entity_resolutions": [],
            "cached": False,
            "tables_used": ["fact_project_finance", "dim_project"],
            "query_mode": "ranking",
            "planner": {},
        }

    async def fake_insight(_question: str, _sql: str, _rows: list[dict], tables: list[str]):
        return {
            "summary": "",
            "trends": [],
            "anomalies": [],
            "causes": [],
            "actions": [],
            "confidence": 0.9,
            "data_sources": tables,
        }

    async def fake_charts(_question: str, _sql: str, _rows: list[dict], _columns: list[str], _tables: list[str]):
        return []

    original_run_pipeline = sql_engine.run_pipeline
    original_insight = insight.generate_insight_payload
    original_charts = insight.generate_chart_configs
    original_db_path = main.DB_PATH
    original_openai_key = main.settings.OPENAI_API_KEY
    original_auth_enabled = main.settings.AUTH_ENABLED

    sql_engine.run_pipeline = fake_run_pipeline
    insight.generate_insight_payload = fake_insight
    insight.generate_chart_configs = fake_charts
    main.DB_PATH = db_path
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.AUTH_ENABLED = False

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "Top 5 dự án theo doanh thu", "session_id": "session_blank_insight"},
            )
            assert response.status_code == 200
            payload = response.json()
            assert payload["rows"]
            assert payload["insight"]["summary"].strip()
            assert payload["insight"]["summary"] != "Đang phân tích dữ liệu..."
    finally:
        sql_engine.run_pipeline = original_run_pipeline
        insight.generate_insight_payload = original_insight
        insight.generate_chart_configs = original_charts
        main.DB_PATH = original_db_path
        main.settings.OPENAI_API_KEY = original_openai_key
        main.settings.AUTH_ENABLED = original_auth_enabled


def test_api_query_returns_controlled_missing_data_response(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")

    async def fake_run_pipeline(_question: str, _db_path: str, conversation_context=None):
        return {
            "question": "Hợp đồng nào có tiến độ billing chậm nhất",
            "sql": "SELECT contract_name, billing_gap FROM dim_contract LIMIT 5",
            "columns": ["contract_name", "billing_gap"],
            "rows": [{"contract_name": "HD-01", "billing_gap": 1000}],
            "entity_resolutions": [],
            "cached": False,
            "tables_used": ["dim_contract", "fact_contract_billing"],
            "query_mode": "risk",
            "planner": {"intent": "contract", "query_mode": "risk"},
            "data_gap": {
                "mode": "missing_data",
                "requested_metric": "contract_progress",
                "missing_fields": ["contract_progress"],
                "available_fields": ["contract_name", "billing_gap"],
                "available_metrics": ["billing_gap"],
                "suggested_questions": ["Bạn có thể hỏi theo chỉ số 'Công nợ còn lại (Billing Gap)'."],
                "violations": ["Thiếu metric trong payload cho 'contract_progress'"],
            },
        }

    async def fake_insight(_question: str, _sql: str, _rows: list[dict], tables: list[str]):
        return {
            "summary": "Đang phân tích dữ liệu...",
            "trends": [],
            "anomalies": [],
            "causes": [],
            "actions": [],
            "confidence": 0.2,
            "data_sources": tables,
        }

    async def fake_charts(_question: str, _sql: str, _rows: list[dict], _columns: list[str], _tables: list[str]):
        return [{"type": "bar", "x_key": "contract_name", "y_keys": ["billing_gap"], "title": "t", "description": "d", "colors": ["#1E3A5F"]}]

    original_run_pipeline = sql_engine.run_pipeline
    original_insight = insight.generate_insight_payload
    original_charts = insight.generate_chart_configs
    original_db_path = main.DB_PATH
    original_openai_key = main.settings.OPENAI_API_KEY
    original_auth_enabled = main.settings.AUTH_ENABLED

    sql_engine.run_pipeline = fake_run_pipeline
    insight.generate_insight_payload = fake_insight
    insight.generate_chart_configs = fake_charts
    main.DB_PATH = db_path
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.AUTH_ENABLED = False

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "Hợp đồng nào có tiến độ billing chậm nhất", "session_id": "session_missing_data"},
            )
            assert response.status_code == 200
            payload = response.json()
            assert payload["rows"]
            assert payload["charts"] == []
            assert "Không đủ dữ liệu phù hợp" in payload["insight"]["summary"]
            assert "dừng suy diễn proxy" in " ".join(payload["insight"].get("causes", []))
    finally:
        sql_engine.run_pipeline = original_run_pipeline
        insight.generate_insight_payload = original_insight
        insight.generate_chart_configs = original_charts
        main.DB_PATH = original_db_path
        main.settings.OPENAI_API_KEY = original_openai_key
        main.settings.AUTH_ENABLED = original_auth_enabled


def test_public_demo_query_response_uses_sanitized_schema(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_public_query.db")

    async def fake_run_pipeline(_question: str, _db_path: str, conversation_context=None):
        return {
            "question": "Top 5 dự án theo doanh thu",
            "sql": "SELECT project_name, revenue FROM fact_project_finance LIMIT 5",
            "columns": ["project_name", "revenue"],
            "rows": [{"project_name": "A", "revenue": 1000, "project_id": "PRJ-001"}],
            "entity_resolutions": [{"raw_input": "A", "canonical": "A", "entity_type": "project", "confidence": 0.9, "resolution_method": "exact"}],
            "cached": False,
            "tables_used": ["fact_project_finance"],
            "query_mode": "ranking",
            "planner": {"intent": "project", "query_mode": "ranking", "strategy": "llm", "complexity": "low", "detail_level": "summary", "dimensions": [], "kpis": [], "time_grain": "none", "limit": 5, "hard_reasoning": False, "rationale": ""},
            "decision": {"mode": "auto_with_explain", "confidence": 0.9, "explanation": "planner chose ranking", "options": []},
            "rbac_filters_applied": [{"field": "department", "value": "finance"}],
        }

    async def fake_insight(_question: str, _sql: str, _rows: list[dict], tables: list[str]):
        return {
            "summary": "Dự án A có mã PRJ-001 đang dẫn đầu.",
            "trends": [],
            "anomalies": [],
            "causes": [],
            "actions": [{"title": "Rà soát PRJ-001", "type": "task", "priority": "medium", "target_id": "PRJ-001"}],
            "confidence": 0.9,
            "data_sources": tables,
        }

    async def fake_charts(_question: str, _sql: str, _rows: list[dict], _columns: list[str], _tables: list[str]):
        return []

    original_run_pipeline = sql_engine.run_pipeline
    original_insight = insight.generate_insight_payload
    original_charts = insight.generate_chart_configs
    original_db_path = main.DB_PATH
    original_openai_key = main.settings.OPENAI_API_KEY
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_public_demo_mode = main.settings.PUBLIC_DEMO_MODE
    original_ops_store = main.settings.OPERATIONS_STORE
    original_rate_limit_enabled = main.settings.RATE_LIMIT_ENABLED
    original_demo_quota = main.settings.PUBLIC_DEMO_MAX_REQUESTS_PER_IP

    sql_engine.run_pipeline = fake_run_pipeline
    insight.generate_insight_payload = fake_insight
    insight.generate_chart_configs = fake_charts
    main.DB_PATH = db_path
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.AUTH_ENABLED = False
    main.settings.PUBLIC_DEMO_MODE = True
    main.settings.OPERATIONS_STORE = "sqlite"
    # Disable rate limit + bump demo quota so accumulated in-process state from
    # prior tests does not produce a spurious 429 here.
    main.settings.RATE_LIMIT_ENABLED = False
    main.settings.PUBLIC_DEMO_MAX_REQUESTS_PER_IP = 999999
    main._RATE_LIMIT_EVENTS.clear()
    import rate_limit as _rl
    _rl._fallback_buckets.clear()

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "Top 5 dự án theo doanh thu", "session_id": "session_public_sanitized"},
                headers={"X-Forwarded-For": "203.0.113.10"},
            )
            assert response.status_code == 200
            payload = response.json()
            assert payload["rows"] == [{"project_name": "A", "revenue": 1000}]
            assert payload["query_mode"] == "ranking"
            assert payload["insight"]["summary"] == "Dự án A có mã mã nội bộ đang dẫn đầu."
            assert payload["insight"]["data_sources"] == []
            assert payload["insight"]["actions"][0]["target_id"] is None
            assert payload["insight"]["actions"][0]["title"] == "Rà soát mã nội bộ"
            assert payload["request_intent"]["request_intent"] == "analytics_query"
            assert payload["request_intent"]["reason"] == ""
            for blocked_key in (
                "sql",
                "planner",
                "observability",
                "debug_metadata",
                "unit_metadata",
                "decision",
                "entity_resolutions",
                "user_id",
                "user_role",
                "rbac_filters_applied",
            ):
                assert blocked_key not in payload
    finally:
        sql_engine.run_pipeline = original_run_pipeline
        insight.generate_insight_payload = original_insight
        insight.generate_chart_configs = original_charts
        main.DB_PATH = original_db_path
        main.settings.OPENAI_API_KEY = original_openai_key
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.PUBLIC_DEMO_MODE = original_public_demo_mode
        main.settings.OPERATIONS_STORE = original_ops_store
        main.settings.RATE_LIMIT_ENABLED = original_rate_limit_enabled
        main.settings.PUBLIC_DEMO_MAX_REQUESTS_PER_IP = original_demo_quota


def test_public_demo_stream_sanitizes_table_and_done_events(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_public_stream.db")

    async def fake_run_pipeline(_question: str, _db_path: str, conversation_context=None):
        return {
            "question": "Top 5 dự án theo doanh thu",
            "sql": "SELECT project_name, revenue FROM fact_project_finance LIMIT 5",
            "columns": ["project_name", "revenue"],
            "rows": [{"project_name": "A", "revenue": 1000, "project_id": "PRJ-001"}],
            "entity_resolutions": [],
            "cached": False,
            "tables_used": ["fact_project_finance"],
            "query_mode": "ranking",
            "planner": {"intent": "project", "query_mode": "ranking"},
            "decision": {"mode": "auto", "confidence": 0.9, "explanation": "ranking", "options": []},
        }

    async def fake_insight(_question: str, _sql: str, _rows: list[dict], tables: list[str]):
        return {
            "summary": "Dự án A có mã PRJ-001 đang dẫn đầu.",
            "trends": [],
            "anomalies": [],
            "causes": [],
            "actions": [{"title": "Rà soát PRJ-001", "type": "task", "priority": "medium", "target_id": "PRJ-001"}],
            "confidence": 0.9,
            "data_sources": tables,
        }

    async def fake_charts(_question: str, _sql: str, _rows: list[dict], _columns: list[str], _tables: list[str]):
        return []

    original_run_pipeline = sql_engine.run_pipeline
    original_insight = insight.generate_insight_payload
    original_charts = insight.generate_chart_configs
    original_db_path = main.DB_PATH
    original_openai_key = main.settings.OPENAI_API_KEY
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_public_demo_mode = main.settings.PUBLIC_DEMO_MODE
    original_ops_store = main.settings.OPERATIONS_STORE
    original_rate_limit_enabled = main.settings.RATE_LIMIT_ENABLED
    original_demo_quota = main.settings.PUBLIC_DEMO_MAX_REQUESTS_PER_IP

    sql_engine.run_pipeline = fake_run_pipeline
    insight.generate_insight_payload = fake_insight
    insight.generate_chart_configs = fake_charts
    main.DB_PATH = db_path
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.AUTH_ENABLED = False
    main.settings.PUBLIC_DEMO_MODE = True
    main.settings.OPERATIONS_STORE = "sqlite"
    # Disable rate limit + bump demo quota so accumulated in-process state from
    # prior tests does not produce a spurious 429 here.
    main.settings.RATE_LIMIT_ENABLED = False
    main.settings.PUBLIC_DEMO_MAX_REQUESTS_PER_IP = 999999
    main._RATE_LIMIT_EVENTS.clear()
    import rate_limit as _rl
    _rl._fallback_buckets.clear()

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query/stream",
                json={"question": "Top 5 dự án theo doanh thu", "session_id": "session_public_stream"},
                headers={"X-Forwarded-For": "203.0.113.11"},
            )
            assert response.status_code == 200
            events = []
            for raw_line in response.text.splitlines():
                if not raw_line.startswith("data: "):
                    continue
                events.append(main.json.loads(raw_line[6:]))

            table_event = next(item for item in events if item["event"] == "table")
            insight_event = next(item for item in events if item["event"] == "insight")
            done_event = next(item for item in events if item["event"] == "done")

            assert table_event["data"]["rows"] == [{"project_name": "A", "revenue": 1000}]
            assert table_event["data"]["request_intent"]["reason"] == ""
            assert insight_event["data"]["insight"]["data_sources"] == []
            assert insight_event["data"]["insight"]["actions"][0]["target_id"] is None
            assert done_event["data"]["response"]["request_intent"]["reason"] == ""
            assert done_event["data"]["response"]["insight"]["data_sources"] == []
            assert done_event["data"]["response"]["insight"]["actions"][0]["target_id"] is None
            for blocked_key in ("sql", "planner", "observability", "debug_metadata", "unit_metadata", "decision", "entity_resolutions"):
                assert blocked_key not in table_event["data"]
                assert blocked_key not in done_event["data"]["response"]
    finally:
        sql_engine.run_pipeline = original_run_pipeline
        insight.generate_insight_payload = original_insight
        insight.generate_chart_configs = original_charts
        main.DB_PATH = original_db_path
        main.settings.OPENAI_API_KEY = original_openai_key
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.PUBLIC_DEMO_MODE = original_public_demo_mode
        main.settings.OPERATIONS_STORE = original_ops_store
        main.settings.RATE_LIMIT_ENABLED = original_rate_limit_enabled
        main.settings.PUBLIC_DEMO_MAX_REQUESTS_PER_IP = original_demo_quota


def test_public_demo_errors_are_standardized() -> None:
    import sqlite3 as _sqlite3

    original_openai_key = main.settings.OPENAI_API_KEY
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_public_demo_mode = main.settings.PUBLIC_DEMO_MODE
    original_rate_limit_enabled = main.settings.RATE_LIMIT_ENABLED
    original_rate_limit_window = main.settings.RATE_LIMIT_WINDOW_SECONDS
    original_rate_limit_max = main.settings.RATE_LIMIT_MAX_REQUESTS

    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.AUTH_ENABLED = False
    main.settings.PUBLIC_DEMO_MODE = True
    main.settings.RATE_LIMIT_ENABLED = True
    main.settings.RATE_LIMIT_WINDOW_SECONDS = 60
    main.settings.RATE_LIMIT_MAX_REQUESTS = 1
    # Reset demo-IP quota in the real DB and in-process rate-limit dict so the
    # test is idempotent across repeated runs (quota otherwise accumulates).
    try:
        conn = _sqlite3.connect(main.DB_PATH)
        conn.execute("DELETE FROM demo_ip_usage WHERE client_ip = '203.0.113.20'")
        conn.commit()
        conn.close()
    except Exception:
        pass
    # Also clean postgres demo_ip_usage when DATA_CONNECTOR=postgres
    try:
        import psycopg as _pg
        from config import settings as _cfg
        with _pg.connect(str(_cfg.DATABASE_URL)) as _pc:
            _pc.execute("DELETE FROM demo_ip_usage WHERE client_ip = '203.0.113.20'")
            _pc.commit()
    except Exception:
        pass
    main._RATE_LIMIT_EVENTS.clear()
    import rate_limit as _rl
    _rl._fallback_buckets.clear()

    try:
        with TestClient(main.app) as client:
            first = client.post(
                "/api/query",
                json={"question": "xin chao", "session_id": "public_error_1"},
                headers={"X-Forwarded-For": "203.0.113.20"},
            )
            second = client.post(
                "/api/query",
                json={"question": "xin chao", "session_id": "public_error_2"},
                headers={"X-Forwarded-For": "203.0.113.20"},
            )
            assert first.status_code == 200
            assert second.status_code == 429
            assert second.json()["detail"] == "Demo đang nhận nhiều yêu cầu. Vui lòng thử lại sau ít phút."
    finally:
        main.settings.OPENAI_API_KEY = original_openai_key
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.PUBLIC_DEMO_MODE = original_public_demo_mode
        main.settings.RATE_LIMIT_ENABLED = original_rate_limit_enabled
        main.settings.RATE_LIMIT_WINDOW_SECONDS = original_rate_limit_window
        main.settings.RATE_LIMIT_MAX_REQUESTS = original_rate_limit_max


def test_health_is_minimal() -> None:
    original_openai_key = main.settings.OPENAI_API_KEY
    main.settings.OPENAI_API_KEY = "sk-test-key"
    try:
        with TestClient(main.app) as client:
            response = client.get("/api/health")
            assert response.status_code == 200
            assert response.json() == {"status": "ok"}
    finally:
        main.settings.OPENAI_API_KEY = original_openai_key


def test_public_demo_blocks_tasks_endpoint() -> None:
    original_openai_key = main.settings.OPENAI_API_KEY
    original_public_demo_mode = main.settings.PUBLIC_DEMO_MODE
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.PUBLIC_DEMO_MODE = True
    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/tasks",
                json={"action": {"title": "x", "type": "task", "priority": "low"}},
            )
            assert response.status_code == 404
    finally:
        main.settings.OPENAI_API_KEY = original_openai_key
        main.settings.PUBLIC_DEMO_MODE = original_public_demo_mode
