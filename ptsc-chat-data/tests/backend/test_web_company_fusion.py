import datetime as dt
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from agents import web_company_fusion
import feature_settings_store
from request_intent import classify_request_intent
from schemas import RequestIntentDecision


def _auth_headers(org_id: str) -> dict[str, str]:
    return {
        "X-App-Key": "local-secret",
        str(main.settings.AUTH_USER_HEADER or "X-App-User"): "owner@example.com",
        str(main.settings.AUTH_ROLE_HEADER or "X-App-Role"): "Admin",
        str(main.settings.AUTH_ORG_HEADER or "X-App-Org-Id"): org_id,
    }


def test_classify_request_intent_routes_workspace_plus_web_questions() -> None:
    decision = classify_request_intent(
        "Dựa trên dữ liệu nội bộ và thông tin từ MOIT/GSO, rủi ro nào đáng chú ý cho các dự án lợi nhuận thấp?"
    )

    assert decision.request_intent == "web_company_fusion"
    assert decision.blocked is False


def test_run_web_company_fusion_falls_back_to_internal_only_when_web_is_off() -> None:
    payload = web_company_fusion.run_web_company_fusion(
        "So sánh dữ liệu nội bộ với bối cảnh ngành hiện tại",
        sql_answer={
            "rows": [{"project_name": "P1", "profit": 1000}],
            "columns": ["project_name", "profit"],
            "sql": "SELECT project_name, profit FROM x",
            "tables_used": ["fact_project_finance"],
        },
        web_search_enabled=False,
        web_search_status="off",
        web_search_notice="Web Search đã được tắt cho câu hỏi này.",
    )

    assert payload["response_type"] == "web_fusion"
    assert payload["web_search_status"] == "off"
    assert payload["external_sources"] == []
    assert "Web Search đã được tắt cho câu hỏi này." in payload["answer"]
    assert payload["company_data"]["available"] is True


def test_api_org_features_and_patch_web_search(monkeypatch, tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_web_enabled = main.settings.WEB_SEARCH_AGENT_ENABLED
    original_default_on = main.settings.WEB_SEARCH_AGENT_DEFAULT_ON
    original_tiers = main.settings.WEB_SEARCH_AGENT_TIERS

    main.DB_PATH = str(tmp_path / "org_features.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.WEB_SEARCH_AGENT_ENABLED = True
    main.settings.WEB_SEARCH_AGENT_DEFAULT_ON = True
    main.settings.WEB_SEARCH_AGENT_TIERS = "growth,business"

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@example.com",
                    "email": "owner@example.com",
                    "org_name": "Growth Org",
                    "org_id": "growth-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "growth",
                },
            )
            assert create_res.status_code == 200

            features_res = client.get("/api/orgs/current/features", headers=_auth_headers("growth-org"))
            assert features_res.status_code == 200, features_res.text
            payload = features_res.json()
            assert payload["web_search"]["allowed"] is True
            assert payload["web_search"]["enabled"] is True

            patch_res = client.patch(
                "/api/orgs/current/features/web-search",
                headers=_auth_headers("growth-org"),
                json={"enabled": False},
            )
            assert patch_res.status_code == 200, patch_res.text
            patched = patch_res.json()
            assert patched["web_search"]["allowed"] is True
            assert patched["web_search"]["enabled"] is False
            assert isinstance(patched["web_search"]["updated_at"], str)

            refreshed_res = client.get("/api/orgs/current/features", headers=_auth_headers("growth-org"))
            assert refreshed_res.status_code == 200, refreshed_res.text
            refreshed = refreshed_res.json()
            assert refreshed["web_search"]["enabled"] is False
            assert isinstance(refreshed["web_search"]["updated_at"], str)
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.WEB_SEARCH_AGENT_ENABLED = original_web_enabled
        main.settings.WEB_SEARCH_AGENT_DEFAULT_ON = original_default_on
        main.settings.WEB_SEARCH_AGENT_TIERS = original_tiers


def test_resolve_web_search_feature_state_normalizes_datetime_updated_at(monkeypatch) -> None:
    monkeypatch.setattr(feature_settings_store.settings, "WEB_SEARCH_AGENT_ENABLED", True)
    monkeypatch.setattr(feature_settings_store.settings, "WEB_SEARCH_AGENT_TIERS", "growth,business")
    monkeypatch.setattr(feature_settings_store, "get_org", lambda org_id: {"org_id": org_id, "plan": "growth"})
    monkeypatch.setattr(
        feature_settings_store,
        "get_feature_setting",
        lambda feature_key, *, org_id=None: {
            "feature_key": feature_key,
            "enabled": True,
            "updated_by": "owner@example.com",
            "updated_at": dt.datetime(2026, 6, 1, 13, 7, 20, tzinfo=dt.timezone.utc),
        },
    )

    payload = feature_settings_store.resolve_web_search_feature_state(org_id="growth-org")

    assert payload["allowed"] is True
    assert payload["enabled"] is True
    assert payload["updated_at"] == "2026-06-01T13:07:20Z"


def test_api_query_web_search_mode_off_returns_internal_only_web_fusion(monkeypatch, tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_web_enabled = main.settings.WEB_SEARCH_AGENT_ENABLED
    original_default_on = main.settings.WEB_SEARCH_AGENT_DEFAULT_ON
    original_tiers = main.settings.WEB_SEARCH_AGENT_TIERS

    main.DB_PATH = str(tmp_path / "web_mode_off.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.WEB_SEARCH_AGENT_ENABLED = True
    main.settings.WEB_SEARCH_AGENT_DEFAULT_ON = True
    main.settings.WEB_SEARCH_AGENT_TIERS = "growth,business"

    def fake_classify_request_intent(question: str, template_slug: str | None = None):
        return RequestIntentDecision(
            request_intent="web_company_fusion",
            confidence=0.91,
            reason="test_web_search_mode_off",
            blocked=False,
            suggested_questions=[],
        )

    def fake_run_web_company_fusion(
        question: str,
        *,
        tenant_id: str | None = None,
        sql_answer: dict | None = None,
        rag_answer: dict | None = None,
        web_search_enabled: bool = True,
        web_search_status: str = "enabled",
        web_search_notice: str | None = None,
        create_artifact_record: bool = False,
    ):
        assert tenant_id == "growth-org"
        assert web_search_enabled is False
        assert web_search_status == "off"
        assert "tắt" in str(web_search_notice or "")
        return {
            "question": question,
            "answer": "Kết quả đang dùng dữ liệu nội bộ vì Web Search đã được tắt cho câu hỏi này.",
            "external_sources": [],
            "company_data": {
                "available": False,
                "rows": [],
                "columns": [],
                "sql": "",
                "tables_used": [],
            },
            "internal_documents": {"available": False, "hits": []},
            "response_type": "web_fusion",
            "web_search_status": "off",
            "web_search_notice": web_search_notice,
        }

    monkeypatch.setattr(main, "classify_request_intent", fake_classify_request_intent)
    monkeypatch.setattr(web_company_fusion, "run_web_company_fusion", fake_run_web_company_fusion)

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@example.com",
                    "email": "owner@example.com",
                    "org_name": "Growth Org",
                    "org_id": "growth-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "growth",
                },
            )
            assert create_res.status_code == 200

            response = client.post(
                "/api/query",
                headers=_auth_headers("growth-org"),
                json={
                    "question": "Website công ty ORCA có thông tin gì?",
                    "session_id": "webfusion_off_1",
                    "web_search_mode": "off",
                },
            )
            assert response.status_code == 200, response.text
            payload = response.json()
            assert payload["response_type"] == "web_fusion"
            assert payload["web_search_status"] == "off"
            assert payload["external_sources"] == []
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.WEB_SEARCH_AGENT_ENABLED = original_web_enabled
        main.settings.WEB_SEARCH_AGENT_DEFAULT_ON = original_default_on
        main.settings.WEB_SEARCH_AGENT_TIERS = original_tiers


def test_api_query_stream_emits_web_sources_event(monkeypatch, tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_web_enabled = main.settings.WEB_SEARCH_AGENT_ENABLED
    original_default_on = main.settings.WEB_SEARCH_AGENT_DEFAULT_ON
    original_tiers = main.settings.WEB_SEARCH_AGENT_TIERS

    main.DB_PATH = str(tmp_path / "web_stream.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.WEB_SEARCH_AGENT_ENABLED = True
    main.settings.WEB_SEARCH_AGENT_DEFAULT_ON = True
    main.settings.WEB_SEARCH_AGENT_TIERS = "growth,business"

    def fake_classify_request_intent(question: str, template_slug: str | None = None):
        return RequestIntentDecision(
            request_intent="web_company_fusion",
            confidence=0.93,
            reason="test_web_sources_stream",
            blocked=False,
            suggested_questions=[],
        )

    def fake_run_web_company_fusion(
        question: str,
        *,
        tenant_id: str | None = None,
        sql_answer: dict | None = None,
        rag_answer: dict | None = None,
        web_search_enabled: bool = True,
        web_search_status: str = "enabled",
        web_search_notice: str | None = None,
        create_artifact_record: bool = False,
    ):
        assert web_search_enabled is True
        return {
            "question": question,
            "answer": "Đã kết hợp dữ liệu nội bộ với nguồn web.",
            "external_sources": [
                {
                    "title": "MOIT",
                    "url": "https://moit.gov.vn/report",
                    "domain": "moit.gov.vn",
                    "excerpt": "Cập nhật ngành cơ khí",
                    "confidence": 0.92,
                    "published_at": None,
                    "source_type": "web",
                }
            ],
            "company_data": {
                "available": False,
                "rows": [],
                "columns": [],
                "sql": "",
                "tables_used": [],
            },
            "internal_documents": {"available": False, "hits": []},
            "response_type": "web_fusion",
            "web_search_status": "enabled",
            "web_search_notice": None,
        }

    monkeypatch.setattr(main, "classify_request_intent", fake_classify_request_intent)
    monkeypatch.setattr(web_company_fusion, "run_web_company_fusion", fake_run_web_company_fusion)

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@example.com",
                    "email": "owner@example.com",
                    "org_name": "Growth Org",
                    "org_id": "growth-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "growth",
                },
            )
            assert create_res.status_code == 200

            response = client.post(
                "/api/query/stream",
                headers=_auth_headers("growth-org"),
                json={
                    "question": "So sánh dữ liệu nội bộ với thông tin từ MOIT",
                    "session_id": "webfusion_stream_1",
                },
            )
            assert response.status_code == 200, response.text
            chunks = [
                json.loads(line[6:])
                for line in response.text.splitlines()
                if line.startswith("data: ")
            ]
            events = [item["event"] for item in chunks]
            assert "web_sources" in events
            web_sources_event = next(item for item in chunks if item["event"] == "web_sources")
            assert web_sources_event["data"]["external_sources"][0]["domain"] == "moit.gov.vn"
            assert web_sources_event["data"]["web_search_status"] == "enabled"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.WEB_SEARCH_AGENT_ENABLED = original_web_enabled
        main.settings.WEB_SEARCH_AGENT_DEFAULT_ON = original_default_on
        main.settings.WEB_SEARCH_AGENT_TIERS = original_tiers
