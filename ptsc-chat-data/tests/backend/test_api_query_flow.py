import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
import sql_engine
from conversation_context import SessionContextStore
from sql_engine import PipelineExecutionError


def test_api_query_returns_non_empty_rows_with_db_seed(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")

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

    sql_engine.generate_sql = fake_generate_sql
    main.generate_insight_payload = fake_insight
    main.generate_chart_configs = fake_charts
    main.DB_PATH = db_path
    main.settings.OPENAI_API_KEY = "sk-test-key"

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "billing chậm theo tháng", "session_id": "session_123"},
            )
            assert response.status_code == 200
            payload = response.json()
            assert payload["rows"]
            assert payload["columns"]
            assert payload["insight"]["summary"] == "ok"
            assert payload["column_labels"]
            assert payload["column_labels"].get("revenue") == "doanh thu"
            assert payload["debug_metadata"]
            assert "answer_scope" in payload["debug_metadata"]
            assert "source_scope" in payload["debug_metadata"]
            assert "anchor_scope" in payload["debug_metadata"]
            assert "lineage" in payload["debug_metadata"]
            assert "filter_applied" in payload["debug_metadata"]
            assert "filters_applied" in payload["debug_metadata"]
    finally:
        sql_engine.generate_sql = original_sql_generator
        main.generate_insight_payload = original_insight
        main.generate_chart_configs = original_charts
        main.DB_PATH = original_db_path
        main.settings.OPENAI_API_KEY = original_openai_key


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


def test_health_endpoint_exposes_cache_and_schema_checks() -> None:
    original_api_key = main.settings.OPENAI_API_KEY
    original_cache_validator = main.validate_cache_version_lock
    original_schema_validator = main.validate_schema_matches_semantic_model
    original_rate_limit_enabled = main.settings.RATE_LIMIT_ENABLED
    original_rate_limit_window = main.settings.RATE_LIMIT_WINDOW_SECONDS
    original_rate_limit_max = main.settings.RATE_LIMIT_MAX_REQUESTS
    original_db_path = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.DB_PATH = "./ptsc_demo.db"
    main.settings.RATE_LIMIT_ENABLED = True
    main.settings.RATE_LIMIT_WINDOW_SECONDS = 60
    main.settings.RATE_LIMIT_MAX_REQUESTS = 10
    main.validate_cache_version_lock = lambda: {"status": "ok", "message": "cache ok"}
    main.validate_schema_matches_semantic_model = lambda _db_path: {
        "status": "warning",
        "message": "schema warning",
    }

    try:
        with TestClient(main.app) as client:
            response = client.get("/api/health")
            assert response.status_code == 200
            payload = response.json()
            assert payload["status"] == "warning"
            assert payload["checks"]["cache"]["status"] == "ok"
            assert payload["checks"]["schema"]["status"] == "warning"
            assert payload["checks"]["rate_limit"]["status"] == "ok"
            assert payload["checks"]["rate_limit"]["max_requests"] == 10
    finally:
        main.settings.OPENAI_API_KEY = original_api_key
        main.validate_cache_version_lock = original_cache_validator
        main.validate_schema_matches_semantic_model = original_schema_validator
        main.settings.RATE_LIMIT_ENABLED = original_rate_limit_enabled
        main.settings.RATE_LIMIT_WINDOW_SECONDS = original_rate_limit_window
        main.settings.RATE_LIMIT_MAX_REQUESTS = original_rate_limit_max
        main.DB_PATH = original_db_path


def test_schema_check_endpoint_returns_503_on_schema_error() -> None:
    original_api_key = main.settings.OPENAI_API_KEY
    original_cache_validator = main.validate_cache_version_lock
    original_schema_validator = main.validate_schema_matches_semantic_model
    original_db_path = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.DB_PATH = "./ptsc_demo.db"

    main.validate_cache_version_lock = lambda: {"status": "ok", "message": "cache ok"}
    main.validate_schema_matches_semantic_model = lambda _db_path: {
        "status": "error",
        "message": "schema mismatch",
        "missing_tables": ["dim_project"],
    }

    try:
        with TestClient(main.app) as client:
            response = client.get("/api/health/schema-check")
            assert response.status_code == 503
            payload = response.json()
            assert payload["detail"]["schema"]["status"] == "error"
            assert payload["detail"]["schema"]["missing_tables"] == ["dim_project"]
    finally:
        main.settings.OPENAI_API_KEY = original_api_key
        main.validate_cache_version_lock = original_cache_validator
        main.validate_schema_matches_semantic_model = original_schema_validator
        main.DB_PATH = original_db_path


def test_api_query_logs_pipeline_failure_details(tmp_path: Path) -> None:
    original_run_pipeline = main.run_pipeline
    original_api_key = main.settings.OPENAI_API_KEY
    original_log_file = main.settings.LOG_FILE
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.LOG_FILE = str(tmp_path / "query_log.jsonl")

    async def fake_run_pipeline(_question: str, _db_path: str, conversation_context=None):
        raise PipelineExecutionError(
            "schema mismatch while running demo query",
            sql="SELECT missing_col FROM dim_project",
            error_type="validation",
            correction_attempts=2,
            correction_reasons=["schema_mismatch", "planner_profile_violation"],
            correction_steps=[
                {"attempt_num": 1, "reason": "schema_mismatch", "error": "missing_col", "sql_preview": "SELECT missing_col FROM dim_project"},
                {"attempt_num": 2, "reason": "planner_profile_violation", "error": "missing metric", "sql_preview": "SELECT missing_col FROM dim_project"},
            ],
            sql_generation_attempts=2,
            planner_profile="project:ranking:summary:profit",
            plan_violations=["missing metric alias"],
        )

    main.run_pipeline = fake_run_pipeline

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/query",
                json={"question": "bad query", "session_id": "session_failure_log"},
            )
            assert response.status_code == 400

        log_text = Path(main.settings.LOG_FILE).read_text(encoding="utf-8")
        assert '"error_type": "validation"' in log_text
        assert '"sql_attempted": "SELECT missing_col FROM dim_project"' in log_text
        assert '"planner_profile": "project:ranking:summary:profit"' in log_text
        assert '"correction_steps": [' in log_text

        failing_log = tmp_path / "failing_queries.jsonl"
        assert failing_log.exists()
        failing_text = failing_log.read_text(encoding="utf-8")
        assert '"error_message": "schema mismatch while running demo query"' in failing_text
    finally:
        main.run_pipeline = original_run_pipeline
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.LOG_FILE = original_log_file
