import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from request_intent import classify_request_intent
from schemas import RequestIntentDecision
from agents import web_company_fusion


def test_classify_request_intent_routes_company_website_questions(monkeypatch) -> None:
    monkeypatch.setattr(main.settings, "WEB_FUSION_ENABLED", True)

    decision = classify_request_intent("Website cong ty ORCA co thong tin lien he nao?")

    assert decision.request_intent == "web_company_fusion"
    assert decision.blocked is False


def test_collect_external_sources_only_fetches_whitelisted_domains(monkeypatch) -> None:
    called_urls: list[str] = []

    def fake_fetch_page(url: str, *, timeout_seconds: float):
        called_urls.append(url)
        if "allowed.com" in url:
            return {
                "title": "Allowed Company",
                "url": url,
                "domain": "allowed.com",
                "excerpt": "Allowed source excerpt",
                "body": "Allowed source body",
            }
        if "trusted.vn" in url:
            return {
                "title": "Trusted VN",
                "url": url,
                "domain": "trusted.vn",
                "excerpt": "Trusted source excerpt",
                "body": "Trusted source body",
            }
        raise AssertionError(f"Unexpected fetch for non-whitelisted URL: {url}")

    monkeypatch.setattr(web_company_fusion.settings, "WEB_FUSION_ENABLED", True)
    monkeypatch.setattr(web_company_fusion.settings, "WEB_FUSION_ALLOWED_DOMAINS", "allowed.com, trusted.vn")
    monkeypatch.setattr(web_company_fusion.settings, "WEB_FUSION_MAX_RESULTS", 3)
    monkeypatch.setattr(web_company_fusion, "_fetch_page", fake_fetch_page)

    sources = web_company_fusion.collect_external_sources(
        "Tin cong ty tai https://evil.com/press va https://allowed.com/newsroom",
    )

    assert called_urls
    assert all("evil.com" not in url for url in called_urls)
    assert {item["domain"] for item in sources} <= {"allowed.com", "trusted.vn"}
    assert any(item["url"] == "https://allowed.com/newsroom" for item in sources)


def test_api_query_returns_web_fusion_payload(monkeypatch, tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY

    main.DB_PATH = str(tmp_path / "web_fusion_query.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"

    def fake_classify_request_intent(question: str, template_slug: str | None = None):
        return RequestIntentDecision(
            request_intent="web_company_fusion",
            confidence=0.92,
            reason="test_web_fusion",
            blocked=False,
            suggested_questions=[],
        )

    def fake_run_web_company_fusion(
        question: str,
        *,
        tenant_id: str | None = None,
        sql_answer: dict | None = None,
        rag_answer: dict | None = None,
        create_artifact_record: bool = False,
    ):
        assert tenant_id == "web-org"
        return {
            "question": question,
            "answer": "Nguon ngoai workspace cho thay ORCA co trang gioi thieu cong ty va kenh lien he cong khai.",
            "external_sources": [
                {
                    "title": "ORCA Homepage",
                    "url": "https://allowed.com",
                    "domain": "allowed.com",
                    "excerpt": "Cong ty ORCA cung cap nen tang AI doanh nghiep.",
                    "confidence": 0.91,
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
                    "org_name": "Web Fusion Org",
                    "org_id": "web-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            response = client.post(
                "/api/query",
                headers={
                    "X-App-Key": "local-secret",
                    "X-PTSC-User": "owner@example.com",
                    "X-PTSC-Role": "Admin",
                    "X-PTSC-Org-Id": "web-org",
                },
                json={
                    "question": "Website cong ty ORCA co thong tin gi?",
                    "session_id": "webfusion1",
                },
            )
            assert response.status_code == 200, response.text
            payload = response.json()
            assert payload["response_type"] == "web_fusion"
            assert payload["query_mode"] == "web_company_fusion"
            assert payload["sql"] == ""
            assert payload["rows"] == []
            assert payload["external_sources"][0]["domain"] == "allowed.com"
            assert payload["direct_response"].startswith("Nguon ngoai workspace")
            assert payload["request_intent"]["request_intent"] == "web_company_fusion"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
