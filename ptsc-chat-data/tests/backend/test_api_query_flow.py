import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
import sql_engine
from conversation_context import SessionContextStore


def test_api_query_returns_non_empty_rows_with_db_seed(tmp_path: Path) -> None:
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

    original_sql_generator = sql_engine.generate_sql
    original_insight = main.generate_insight_payload
    original_charts = main.generate_chart_configs
    original_db_path = main.DB_PATH
    original_openai_key = main.settings.OPENAI_API_KEY
    original_auth_enabled = main.settings.AUTH_ENABLED

    sql_engine.generate_sql = fake_generate_sql
    main.generate_insight_payload = fake_insight
    main.generate_chart_configs = fake_charts
    main.DB_PATH = db_path
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.AUTH_ENABLED = False
    main.session_context_store.clear_session(session_id)

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "billing chậm theo tháng", "session_id": session_id},
            )
            assert response.status_code == 200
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

            logs_response = client.get("/api/logs")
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
        sql_engine.generate_sql = original_sql_generator
        main.generate_insight_payload = original_insight
        main.generate_chart_configs = original_charts
        main.DB_PATH = original_db_path
        main.settings.OPENAI_API_KEY = original_openai_key
        main.settings.AUTH_ENABLED = original_auth_enabled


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
    original_ptsc_key = main.settings.PTSC_API_KEY

    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.AUTH_ENABLED = False
    main.settings.PTSC_API_KEY = "local-secret"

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
                headers={"X-PTSC-Key": "local-secret"},
            )
            assert ok.status_code == 200
    finally:
        main.DB_PATH = original_db_path
        main.settings.OPENAI_API_KEY = original_openai_key
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.PTSC_API_KEY = original_ptsc_key


def test_api_query_returns_409_for_ambiguous_generic_followup() -> None:
    original_store = main.session_context_store
    original_run_pipeline = main.run_pipeline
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
    main.run_pipeline = should_not_run_pipeline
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
        main.run_pipeline = original_run_pipeline
        main.settings.OPENAI_API_KEY = original_api_key


def test_api_query_greeting_or_help_bypasses_pipeline_and_logs_request_intent(tmp_path: Path) -> None:
    original_run_pipeline = main.run_pipeline
    original_api_key = main.settings.OPENAI_API_KEY
    original_log_file = main.settings.LOG_FILE
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.LOG_FILE = str(tmp_path / "query_log.jsonl")

    async def should_not_run_pipeline(_question: str, _db_path: str, conversation_context=None):
        raise AssertionError("run_pipeline should not be called for greeting/help")

    main.run_pipeline = should_not_run_pipeline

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
        main.run_pipeline = original_run_pipeline
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.LOG_FILE = original_log_file


def test_api_query_out_of_scope_bypasses_pipeline() -> None:
    original_run_pipeline = main.run_pipeline
    original_api_key = main.settings.OPENAI_API_KEY
    main.settings.OPENAI_API_KEY = "sk-test-key"

    async def should_not_run_pipeline(_question: str, _db_path: str, conversation_context=None):
        raise AssertionError("run_pipeline should not be called for out-of-scope requests")

    main.run_pipeline = should_not_run_pipeline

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
        main.run_pipeline = original_run_pipeline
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

    original_run_pipeline = main.run_pipeline
    original_insight = main.generate_insight_payload
    original_charts = main.generate_chart_configs
    original_api_key = main.settings.OPENAI_API_KEY
    original_rate_limit_enabled = main.settings.RATE_LIMIT_ENABLED
    original_rate_limit_window = main.settings.RATE_LIMIT_WINDOW_SECONDS
    original_rate_limit_max = main.settings.RATE_LIMIT_MAX_REQUESTS

    main.run_pipeline = fake_run_pipeline
    main.generate_insight_payload = fake_insight
    main.generate_chart_configs = fake_charts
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
        main.run_pipeline = original_run_pipeline
        main.generate_insight_payload = original_insight
        main.generate_chart_configs = original_charts
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.RATE_LIMIT_ENABLED = original_rate_limit_enabled
        main.settings.RATE_LIMIT_WINDOW_SECONDS = original_rate_limit_window
        main.settings.RATE_LIMIT_MAX_REQUESTS = original_rate_limit_max
        main._RATE_LIMIT_EVENTS.clear()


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

    original_run_pipeline = main.run_pipeline
    original_insight = main.generate_insight_payload
    original_charts = main.generate_chart_configs
    original_db_path = main.DB_PATH
    original_openai_key = main.settings.OPENAI_API_KEY
    original_auth_enabled = main.settings.AUTH_ENABLED

    main.run_pipeline = fake_run_pipeline
    main.generate_insight_payload = fake_insight
    main.generate_chart_configs = fake_charts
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
        main.run_pipeline = original_run_pipeline
        main.generate_insight_payload = original_insight
        main.generate_chart_configs = original_charts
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

    original_run_pipeline = main.run_pipeline
    original_insight = main.generate_insight_payload
    original_charts = main.generate_chart_configs
    original_db_path = main.DB_PATH
    original_openai_key = main.settings.OPENAI_API_KEY
    original_auth_enabled = main.settings.AUTH_ENABLED

    main.run_pipeline = fake_run_pipeline
    main.generate_insight_payload = fake_insight
    main.generate_chart_configs = fake_charts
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
        main.run_pipeline = original_run_pipeline
        main.generate_insight_payload = original_insight
        main.generate_chart_configs = original_charts
        main.DB_PATH = original_db_path
        main.settings.OPENAI_API_KEY = original_openai_key
        main.settings.AUTH_ENABLED = original_auth_enabled
