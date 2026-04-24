import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
import sql_engine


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

    original_sql_generator = sql_engine.generate_sql
    original_insight = main.generate_insight_payload
    original_db_path = main.DB_PATH
    original_openai_key = main.settings.OPENAI_API_KEY

    sql_engine.generate_sql = fake_generate_sql
    main.generate_insight_payload = fake_insight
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
    finally:
        sql_engine.generate_sql = original_sql_generator
        main.generate_insight_payload = original_insight
        main.DB_PATH = original_db_path
        main.settings.OPENAI_API_KEY = original_openai_key
