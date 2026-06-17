import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
import insight
import personas
import sql_engine


def test_load_personas_for_templates_returns_common_persona_set() -> None:
    expected_counts = {
        "heavy_industry": 7,
        "commerce_logistics": 7,
        "real_estate_services": 8,
        "mechanical_manufacturing": 11,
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
        if slug == "mechanical_manufacturing":
            assert {"production_manager", "qc_lead", "planning_manager"}.issubset(set(ids))
            for persona in items:
                assert persona["time_horizon"]
                assert persona["decision_context"]
                assert persona["example_insight"]


def test_mechanical_personas_expose_distinct_shopfloor_lenses() -> None:
    items = {item["id"]: item for item in personas.load_personas("mechanical_manufacturing")}

    production = items["production_manager"]
    qa = items["qc_lead"]
    planning = items["planning_manager"]
    ceo = items["ceo"]

    assert "ca hiện tại đến hết tuần" == production["time_horizon"]
    assert "24 giờ tới và 1-2 tuần kiểm soát lại" == qa["time_horizon"]
    assert "2-7 ngày tới" == planning["time_horizon"]
    assert "quý hiện tại và 2 quý tới" == ceo["time_horizon"]

    assert "mc-a2" in production["example_insight"].lower()
    assert "containment" in qa["example_insight"].lower()
    assert "đơn oem" in planning["example_insight"].lower()
    assert "khách chiến lược" in ceo["example_insight"].lower()

    assert set(production["default_metrics"]) != set(qa["default_metrics"])
    assert set(planning["default_metrics"]) != set(ceo["default_metrics"])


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


def test_persona_only_changes_narrative_not_sql_or_rows() -> None:
    original_run_pipeline = sql_engine.run_pipeline
    original_insight = insight.generate_insight_payload
    original_charts = insight.generate_chart_configs
    original_api_key = main.settings.OPENAI_API_KEY
    original_auth_enabled = main.settings.AUTH_ENABLED

    async def fake_run_pipeline(_question: str, _db_path: str, conversation_context=None):
        return {
            "question": _question,
            "sql": "SELECT machine_name, oee FROM oee_snapshot ORDER BY oee ASC LIMIT 2",
            "columns": ["machine_name", "oee"],
            "rows": [
                {"machine_name": "MC-A2", "oee": 0.71},
                {"machine_name": "MC-B1", "oee": 0.82},
            ],
            "entity_resolutions": [],
            "cached": False,
            "tables_used": ["oee_snapshot"],
            "query_mode": "ranking",
            "planner": {},
        }

    async def fake_insight(_question: str, _sql: str, _rows: list[dict], tables: list[str]):
        persona = personas.get_current_persona_hint("mechanical_manufacturing")
        assert persona is not None
        return {
            "summary": f"{persona['label']} | {persona['time_horizon']} | {persona['focus'][0]}",
            "trends": [],
            "anomalies": [],
            "causes": [],
            "actions": [],
            "confidence": 0.9,
            "data_sources": tables,
        }

    async def fake_charts(_question: str, _sql: str, _rows: list[dict], _columns: list[str], _tables: list[str]):
        return []

    from routers import query as query_router

    sql_engine.run_pipeline = fake_run_pipeline
    insight.generate_insight_payload = fake_insight
    insight.generate_chart_configs = fake_charts
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.AUTH_ENABLED = False

    original_get_org = query_router.get_org
    query_router.get_org = lambda _org_id: {
        "org_id": "org_mech",
        "industry": "mechanical_manufacturing",
        "setup_template": "mechanical_manufacturing",
    }

    try:
        with TestClient(main.app) as client:
            headers = {
                "X-PTSC-Org-Id": "org_mech",
                "X-PTSC-Role": "Admin",
                "X-PTSC-User": "owner@example.com",
            }
            production = client.post(
                "/api/query",
                json={
                    "question": "OEE line A hiện tại thế nào",
                    "session_id": "persona_prod",
                    "persona_id": "production_manager",
                },
                headers=headers,
            )
            ceo = client.post(
                "/api/query",
                json={
                    "question": "OEE line A hiện tại thế nào",
                    "session_id": "persona_ceo",
                    "persona_id": "ceo",
                },
                headers=headers,
            )

        assert production.status_code == 200
        assert ceo.status_code == 200

        prod_payload = production.json()
        ceo_payload = ceo.json()

        assert prod_payload["sql"] == ceo_payload["sql"]
        assert prod_payload["rows"] == ceo_payload["rows"]
        assert prod_payload["columns"] == ceo_payload["columns"]
        assert prod_payload["insight"]["summary"] != ceo_payload["insight"]["summary"]
        assert "Quản đốc Xưởng" in prod_payload["insight"]["summary"]
        assert "CEO / Tổng Giám đốc" in ceo_payload["insight"]["summary"]
    finally:
        query_router.get_org = original_get_org
        sql_engine.run_pipeline = original_run_pipeline
        insight.generate_insight_payload = original_insight
        insight.generate_chart_configs = original_charts
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.AUTH_ENABLED = original_auth_enabled
