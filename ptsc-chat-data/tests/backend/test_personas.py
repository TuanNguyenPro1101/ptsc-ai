import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
import personas


def test_load_personas_for_templates_returns_common_persona_set() -> None:
    expected_counts = {
        "heavy_industry": 7,
        "commerce_logistics": 7,
        "real_estate_services": 8,
        "mechanical_manufacturing": 8,
    }
    for slug, expected_count in expected_counts.items():
        items = personas.load_personas(slug)
        assert len(items) == expected_count, f"{slug} should expose {expected_count} personas, got {len(items)}"
        ids = [p["id"] for p in items]
        assert len(set(ids)) == expected_count
        assert {"ceo", "cfo", "coo", "cto", "consultant"}.issubset(set(ids))
        for p in items:
            assert p["label"]
            assert p["narrative_style"]
            assert p["definition_version"].startswith(f"{slug}:")
            assert isinstance(p["focus"], list) and p["focus"]
            assert isinstance(p["default_metrics"], list)


def test_load_personas_unknown_template_returns_empty() -> None:
    assert personas.load_personas("does_not_exist") == []
    assert personas.load_personas("") == []


def test_persona_scope_sets_and_resets_context() -> None:
    assert personas.get_current_persona_id() == ""
    with personas.persona_scope("cfo"):
        assert personas.get_current_persona_id() == "cfo"
        hint = personas.get_current_persona_hint("heavy_industry")
        assert hint is not None
        assert hint["id"] == "cfo"
        assert "Giám đốc Tài chính" in hint["label"]
        assert hint["definition_version"].startswith("heavy_industry:")
    assert personas.get_current_persona_id() == ""


def test_get_current_persona_hint_returns_none_when_unset() -> None:
    assert personas.get_current_persona_hint("heavy_industry") is None


def test_api_list_personas_returns_payload(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    main.DB_PATH = str(tmp_path / "personas_api.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    try:
        with TestClient(main.app) as client:
            res = client.get("/api/templates/heavy_industry/personas")
            assert res.status_code == 200
            body = res.json()
            assert body["template"] == "heavy_industry"
            assert len(body["personas"]) == 7
            ids = {p["id"] for p in body["personas"]}
            assert {"ceo", "cfo", "coo", "cto", "consultant", "pmo", "sales"} == ids

            bad = client.get("/api/templates/..%2F/personas")
            assert bad.status_code in (400, 404)

            unknown = client.get("/api/templates/no_such_template/personas")
            assert unknown.status_code == 200
            assert unknown.json()["personas"] == []
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key


def test_query_request_accepts_persona_id() -> None:
    from schemas import QueryRequest

    req = QueryRequest(question="doanh thu thang nay", session_id="abc", persona_id="cfo")
    assert req.persona_id == "cfo"

    # Empty / None still valid
    req2 = QueryRequest(question="q", session_id="abc")
    assert req2.persona_id is None
