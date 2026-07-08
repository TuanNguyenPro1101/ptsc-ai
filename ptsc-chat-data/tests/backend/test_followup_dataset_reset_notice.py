from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main  # noqa: E402
from schemas import InsightResponse, RequestIntentDecision  # noqa: E402


def test_followup_after_reimport_surfaces_reset_notice(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_openai_key = main.settings.OPENAI_API_KEY
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_app_key = main.settings.APP_API_KEY

    dataset_state = {"value": "batch-a"}

    async def fake_run_pipeline(question: str, db_path: str, followup_context, access_context):
        return {
            "question": question,
            "sql": "SELECT period, sales_revenue FROM fact_sales_order",
            "columns": ["period", "sales_revenue"],
            "rows": [{"period": "2026-05", "sales_revenue": 2400}],
            "entity_resolutions": [],
            "cached": False,
            "tables_used": ["fact_sales_order"],
            "query_mode": "trend",
            "planner": {"intent": "generic", "query_mode": "trend", "kpis": ["sales_revenue"], "time_grain": "month"},
        }

    async def fake_postprocess_results(**kwargs):
        return (
            InsightResponse(
                summary="Doanh thu tháng 05/2026 là 2.400.",
                trends=[],
                anomalies=[],
                causes=[],
                actions=[],
                confidence=0.9,
                data_sources=["fact_sales_order"],
            ),
            [],
        )

    try:
        main.DB_PATH = str(tmp_path / "followup-reset.db")
        main.settings.DB_PATH = main.DB_PATH
        main.settings.OPENAI_API_KEY = "sk-test-key"
        main.settings.AUTH_ENABLED = False
        main.settings.APP_API_KEY = "local-secret"
        main.session_context_store.clear_session("session-reset")

        with patch.object(
            main,
            "classify_request_intent",
            return_value=RequestIntentDecision(
                request_intent="analytics_query",
                confidence=0.95,
                reason="test",
                blocked=False,
                suggested_questions=[],
            ),
        ), patch.object(main, "_run_pipeline_with_access", side_effect=fake_run_pipeline), patch.object(
            main, "_resolve_postprocess_results", side_effect=fake_postprocess_results
        ), patch(
            "sql_engine.resolve_dataset_cache_state",
            side_effect=lambda _access_context: ({"dataset_version": dataset_state["value"]}, True),
        ), patch("routers.query._enforce_subscription_active", lambda *_args, **_kwargs: None), patch(
            "routers.query._enforce_trial_query_access", lambda *_args, **_kwargs: {"enforced": False, "should_warn_on_success": False}
        ), patch("routers.query._check_rate_limit", lambda *_args, **_kwargs: None), patch(
            "routers.query._record_trial_query_success", lambda *_args, **_kwargs: 0
            ):
                with TestClient(main.app) as client:
                    headers = {"X-App-Key": "local-secret"}
                    first = client.post("/api/query", json={"question": "Doanh thu tháng 5", "session_id": "session-reset"}, headers=headers)
                    assert first.status_code == 200, first.text
                    assert first.json().get("data_period_notice") is None

                    dataset_state["value"] = "batch-b"
                    second = client.post(
                        "/api/query",
                        json={"question": "còn nhóm này thì sao", "session_id": "session-reset"},
                        headers=headers,
                    )

        assert second.status_code == 200, second.text
        assert second.json().get("data_period_notice") == "Ngữ cảnh hội thoại đã được đặt lại vì dữ liệu vừa được import lại."
    finally:
        main.session_context_store.clear_session("session-reset")
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_openai_key
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.APP_API_KEY = original_app_key
