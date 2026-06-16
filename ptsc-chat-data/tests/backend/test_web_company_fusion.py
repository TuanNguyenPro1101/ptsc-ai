import datetime as dt
import json
import sys
import unicodedata
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from agents import web_company_fusion
import feature_settings_store
from request_intent import classify_request_intent
from schemas import QueryRequest, RequestIntentDecision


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


def test_web_search_call_receives_public_query_not_internal_evidence(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class FakeResponses:
        def create(self, **kwargs):
            captured["web_kwargs"] = kwargs
            return {
                "model": "gpt-5",
                "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
                "output": [
                    {
                        "type": "web_search_call",
                        "action": {
                            "sources": [
                                {"url": "https://moit.gov.vn/report"}
                            ]
                        },
                    },
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": "Bối cảnh ngành cơ khí đang biến động theo chi phí đầu vào.",
                                "annotations": [
                                    {
                                        "type": "url_citation",
                                        "url": "https://moit.gov.vn/report",
                                        "title": "MOIT report",
                                        "start_index": 0,
                                        "end_index": 12,
                                    }
                                ],
                            }
                        ],
                    },
                ],
            }

    class FakeClient:
        responses = FakeResponses()

    def fake_synthesis(**kwargs):
        captured["synthesis_prompt"] = kwargs["user_prompt"]
        return "Final fused answer"

    monkeypatch.setattr(web_company_fusion.settings, "OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(web_company_fusion.settings, "WEB_SEARCH_MODEL", "gpt-5")
    monkeypatch.setattr(web_company_fusion, "get_sync_client", lambda: FakeClient())
    monkeypatch.setattr(web_company_fusion, "generate_text_sync", fake_synthesis)

    answer, sources, model = web_company_fusion._search_web_and_summarize(
        "So sánh Secret Project 987,654,321 VND với thông tin từ MOIT",
        sql_summary={
            "available": True,
            "text": "Secret Project: profit 987654321 VND",
            "rows": [{"project_name": "Secret Project", "profit": 987654321}],
            "columns": ["project_name", "profit"],
        },
        rag_summary={"available": False, "text": "Không có tài liệu nội bộ liên quan.", "hits": []},
    )

    web_prompt = json.dumps(captured["web_kwargs"]["input"], ensure_ascii=False)
    # Non-negotiable: internal evidence derived from the tenant DB (sql_summary /
    # rag_summary text + rows) must never reach the external web search.
    assert "company_sql_evidence" not in web_prompt
    assert "internal_document_evidence" not in web_prompt
    assert "profit" not in web_prompt          # token only in sql_summary, not in the question
    assert "987654321" not in web_prompt        # long financial figures are stripped from the query
    # The user's own question topic IS sent for relevance now (free web search), so the
    # external source named in the question reaches the search.
    assert "MOIT" in web_prompt
    assert "Final fused answer" == answer
    assert sources[0]["domain"] == "moit.gov.vn"
    assert model == "gpt-5"
    assert "Secret Project" in str(captured["synthesis_prompt"])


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
            assert payload["ai_excel_import"]["feature_key"] == "ai_excel_import"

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


def test_api_org_features_and_patch_ai_excel_import(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_ai_enabled = main.settings.AI_EXCEL_IMPORT_ENABLED
    original_ai_tiers = main.settings.AI_EXCEL_IMPORT_TIERS

    main.DB_PATH = str(tmp_path / "org_features_ai_excel.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.AI_EXCEL_IMPORT_ENABLED = True
    main.settings.AI_EXCEL_IMPORT_TIERS = "growth,business"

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
                    "industry": "mechanical_manufacturing",
                    "role": "admin",
                    "plan": "growth",
                },
            )
            assert create_res.status_code == 200

            features_res = client.get("/api/orgs/current/features", headers=_auth_headers("growth-org"))
            assert features_res.status_code == 200, features_res.text
            payload = features_res.json()
            assert payload["ai_excel_import"]["allowed"] is True
            assert payload["ai_excel_import"]["enabled"] is True

            patch_res = client.patch(
                "/api/orgs/current/features/ai-excel-import",
                headers=_auth_headers("growth-org"),
                json={"enabled": False},
            )
            assert patch_res.status_code == 200, patch_res.text
            patched = patch_res.json()
            assert patched["ai_excel_import"]["allowed"] is True
            assert patched["ai_excel_import"]["enabled"] is False
            assert isinstance(patched["ai_excel_import"]["updated_at"], str)
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.AI_EXCEL_IMPORT_ENABLED = original_ai_enabled
        main.settings.AI_EXCEL_IMPORT_TIERS = original_ai_tiers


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


def test_resolve_web_search_feature_state_defaults_off_until_explicitly_enabled(monkeypatch) -> None:
    monkeypatch.setattr(feature_settings_store.settings, "WEB_SEARCH_AGENT_ENABLED", True)
    monkeypatch.setattr(feature_settings_store.settings, "WEB_SEARCH_AGENT_DEFAULT_ON", False)
    monkeypatch.setattr(feature_settings_store.settings, "WEB_SEARCH_AGENT_TIERS", "growth,business")
    monkeypatch.setattr(feature_settings_store, "get_org", lambda org_id: {"org_id": org_id, "plan": "growth"})
    monkeypatch.setattr(feature_settings_store, "get_feature_setting", lambda feature_key, *, org_id=None: None)

    payload = feature_settings_store.resolve_web_search_feature_state(org_id="growth-org")

    assert payload["allowed"] is True
    assert payload["enabled"] is False


def test_api_query_web_search_mode_off_routes_to_internal_pipeline(monkeypatch, tmp_path) -> None:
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

    called = {"web": False}

    def fake_run_web_company_fusion(*_args, **_kwargs):
        called["web"] = True
        raise AssertionError("web_company_fusion must not run when web_search_mode=off")

    async def fake_pipeline(question, db_path, followup_context, access_context):
        return {
            "question": question,
            "sql": "SELECT 1 AS internal_only",
            "columns": ["internal_only"],
            "rows": [{"internal_only": 1}],
            "charts": [],
            "entity_resolutions": [],
            "cached": False,
            "tables_used": [],
            "query_mode": "generic",
            "planner": {},
        }

    async def fake_postprocess(**_kwargs):
        return {
            "summary": "Kết quả nội bộ.",
            "trends": [],
            "anomalies": [],
            "causes": [],
            "actions": [],
            "confidence": 0.9,
            "data_sources": [],
        }, []

    monkeypatch.setattr(main, "classify_request_intent", fake_classify_request_intent)
    monkeypatch.setattr(web_company_fusion, "run_web_company_fusion", fake_run_web_company_fusion)
    monkeypatch.setattr(main, "_run_pipeline_with_access", fake_pipeline)
    monkeypatch.setattr(main, "_resolve_postprocess_results", fake_postprocess)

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
            assert payload.get("response_type") != "web_fusion"
            assert payload["request_intent"]["request_intent"] == "analytics_query"
            assert payload["rows"] == [{"internal_only": 1}]
            assert called["web"] is False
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


def _intent(name: str) -> RequestIntentDecision:
    return RequestIntentDecision(
        request_intent=name, confidence=0.5, reason="t", blocked=False, suggested_questions=[],
    )


def test_apply_web_search_intent_override_forces_web_only_when_toggle_allows(monkeypatch) -> None:
    """The shared override (used by BOTH /api/query and /api/query/stream) forces the
    web-fusion route when auto mode is allowed. Founder decision R2-6: explicit
    mode=off is a hard privacy/cost stop, even for web-search keywords."""
    from routers import query as query_router

    monkeypatch.setattr(
        query_router, "resolve_web_search_feature_state",
        lambda *, org_id=None: {"allowed": True, "enabled": True},
    )
    access = {"org_id": "growth-org"}

    # toggle ON (mode=auto) forces web even for a non-web intent like greeting_or_help
    req = QueryRequest(question="xin chào", session_id="s1", web_search_mode="auto")
    out = query_router._apply_web_search_intent_override(req, _intent("greeting_or_help"), access)
    assert out.request_intent == "web_company_fusion"

    # toggle OFF + keyword stays internal; no hidden keyword override.
    req = QueryRequest(question="tỷ giá hôm nay", session_id="s2", web_search_mode="off")
    out = query_router._apply_web_search_intent_override(req, _intent("out_of_scope"), access)
    assert out.request_intent == "out_of_scope"
    assert req.web_search_mode == "off"

    # diacritic-safe input still stays off when the user explicitly disables web.
    nfd = unicodedata.normalize("NFD", "tỷ giá hôm nay")
    assert nfd != "tỷ giá hôm nay"  # genuinely decomposed
    req = QueryRequest(question=nfd, session_id="s3", web_search_mode="off")
    out = query_router._apply_web_search_intent_override(req, _intent("out_of_scope"), access)
    assert out.request_intent == "out_of_scope"
    assert req.web_search_mode == "off"

    # toggle OFF + no keyword stays on the original (analytics) route, mode untouched
    req = QueryRequest(question="doanh thu quý này theo dự án", session_id="s4", web_search_mode="off")
    out = query_router._apply_web_search_intent_override(req, _intent("analytics_query"), access)
    assert out.request_intent == "analytics_query"
    assert req.web_search_mode == "off"


def test_apply_web_search_intent_override_respects_disabled_feature(monkeypatch) -> None:
    """When the workspace has web search disabled, neither the toggle nor a keyword
    can force the web route — the feature gate wins."""
    from routers import query as query_router

    monkeypatch.setattr(
        query_router, "resolve_web_search_feature_state",
        lambda *, org_id=None: {"allowed": True, "enabled": False},
    )
    req = QueryRequest(question="tỷ giá hôm nay", session_id="s1", web_search_mode="auto")
    out = query_router._apply_web_search_intent_override(req, _intent("out_of_scope"), {"org_id": "growth-org"})
    assert out.request_intent == "out_of_scope"
    assert req.web_search_mode == "auto"  # unchanged


def test_api_query_stream_web_mode_off_does_not_auto_activate_keyword(monkeypatch, tmp_path) -> None:
    """End-to-end R2-6 regression: toggle OFF must not stream web_sources even
    when the question contains a web keyword."""
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_web_enabled = main.settings.WEB_SEARCH_AGENT_ENABLED
    original_default_on = main.settings.WEB_SEARCH_AGENT_DEFAULT_ON
    original_tiers = main.settings.WEB_SEARCH_AGENT_TIERS

    main.DB_PATH = str(tmp_path / "web_stream_kw.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.WEB_SEARCH_AGENT_ENABLED = True
    main.settings.WEB_SEARCH_AGENT_DEFAULT_ON = True
    main.settings.WEB_SEARCH_AGENT_TIERS = "growth,business"

    def fake_classify_request_intent(question: str, template_slug: str | None = None):
        # Deliberately NON-web — the override is what must route this to web fusion.
        return RequestIntentDecision(
            request_intent="out_of_scope", confidence=0.8, reason="kw_test",
            blocked=False, suggested_questions=[],
        )

    captured: dict = {}

    def fake_run_web_company_fusion(question: str, *, web_search_enabled: bool = True, **kwargs):
        captured["web_search_enabled"] = web_search_enabled
        return {
            "question": question,
            "answer": "Tỷ giá hôm nay theo nguồn web.",
            "external_sources": [{
                "title": "Vietcombank", "url": "https://vietcombank.com.vn/ty-gia",
                "domain": "vietcombank.com.vn", "excerpt": "Tỷ giá USD/VND",
                "confidence": 0.9, "published_at": None, "source_type": "web",
            }],
            "company_data": {"available": False, "rows": [], "columns": [], "sql": "", "tables_used": []},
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
                    "user_id": "owner@example.com", "email": "owner@example.com",
                    "org_name": "Growth Org", "org_id": "growth-org",
                    "industry": "heavy_industry", "role": "admin", "plan": "growth",
                },
            )
            assert create_res.status_code == 200

            response = client.post(
                "/api/query/stream",
                headers=_auth_headers("growth-org"),
                json={
                    "question": "tỷ giá hôm nay",
                    "session_id": "webfusion_kw_off_1",
                    "web_search_mode": "off",
                },
            )
            assert response.status_code == 200, response.text
            chunks = [
                json.loads(line[6:])
                for line in response.text.splitlines()
                if line.startswith("data: ")
            ]
            events = [item["event"] for item in chunks]
            assert "web_sources" not in events
            assert captured == {}
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.WEB_SEARCH_AGENT_ENABLED = original_web_enabled
        main.settings.WEB_SEARCH_AGENT_DEFAULT_ON = original_default_on
        main.settings.WEB_SEARCH_AGENT_TIERS = original_tiers
