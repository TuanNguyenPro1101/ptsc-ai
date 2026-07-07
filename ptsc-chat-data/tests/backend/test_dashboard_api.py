from __future__ import annotations

import asyncio
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main  # noqa: E402
from artifact_store import create_artifact  # noqa: E402
from data_connector import build_data_connector  # noqa: E402
from org_store import update_org_dataset_state  # noqa: E402
from planner_sql_nonheavy import build_nonheavy_deterministic_sql  # noqa: E402
from request_context import RequestContext, request_context_scope  # noqa: E402
from schemas import QueryPlan  # noqa: E402
from sql_engine import validate_sql_or_raise  # noqa: E402


def _create_org(client: TestClient, *, org_id: str, industry: str = "mechanical_manufacturing") -> None:
    response = client.post(
        "/api/auth/post-signup",
        headers={"X-App-Key": "local-secret"},
        json={
            "user_id": f"owner-{org_id}@example.com",
            "email": f"owner-{org_id}@example.com",
            "org_name": f"Org {org_id}",
            "org_id": org_id,
            "industry": industry,
            "role": "admin",
            "plan": "trial",
        },
    )
    assert response.status_code == 200


def _set_org_plan(db_path: str, org_id: str, plan: str) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("UPDATE orgs SET plan = ?, updated_at = datetime('now') WHERE org_id = ?", (plan, org_id))
        conn.commit()
    finally:
        conn.close()


def _seed_mechanical_workspace_db(path: Path, *, include_downtime: bool = True, revenue_scale: float = 1.0) -> str:
    schema = Path(__file__).resolve().parents[2] / "templates" / "mechanical_manufacturing" / "schema.sql"
    conn = sqlite3.connect(path)
    try:
        conn.row_factory = sqlite3.Row
        conn.executescript(schema.read_text())
        conn.execute(
            "INSERT INTO dim_machine (machine_code, machine_name, production_line, capacity_per_hour) VALUES "
            "('M1', 'CNC 1', 'LINE-A', 60), ('M2', 'CNC 2', 'LINE-B', 40)"
        )
        conn.execute(
            "INSERT INTO dim_product (sku, product_name, category, unit_cost, unit_price) VALUES "
            "('SKU-1', 'Gear Housing', 'finished_good', 60, 100), "
            "('SKU-2', 'Valve Body', 'finished_good', 80, 130)"
        )
        conn.execute(
            "INSERT INTO dim_customer (customer_code, customer_name, channel) VALUES "
            "('C1', 'ACME', 'oem'), ('C2', 'BETA', 'direct')"
        )

        machine_ids = {
            row["machine_code"]: row["machine_id"]
            for row in conn.execute("SELECT machine_id, machine_code FROM dim_machine").fetchall()
        }
        product_ids = {
            row["sku"]: row["product_id"]
            for row in conn.execute("SELECT product_id, sku FROM dim_product").fetchall()
        }
        customer_ids = {
            row["customer_code"]: row["customer_id"]
            for row in conn.execute("SELECT customer_id, customer_code FROM dim_customer").fetchall()
        }

        conn.executemany(
            """
            INSERT INTO fact_production_run
            (run_id, machine_id, product_id, run_date, shift, planned_qty, actual_qty, defect_qty, downtime_minutes, setup_minutes, run_time_minutes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("R-APR-1", machine_ids["M1"], product_ids["SKU-1"], "2026-04-10", "day", 100, 92, 4, 20, 30, 480),
                ("R-APR-2", machine_ids["M2"], product_ids["SKU-2"], "2026-04-12", "night", 90, 78, 5, 35, 20, 420),
                ("R-MAY-1", machine_ids["M1"], product_ids["SKU-1"], "2026-05-11", "day", 120, 110, 3, 10, 25, 500),
                ("R-MAY-2", machine_ids["M2"], product_ids["SKU-2"], "2026-05-14", "night", 100, 88, 4, 18, 15, 450),
            ],
        )

        conn.executemany(
            """
            INSERT INTO fact_sales_order
            (order_id, product_id, customer_id, order_date, promised_date, actual_ship_date, qty, unit_price, revenue, cogs, channel, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("SO-APR-1", product_ids["SKU-1"], customer_ids["C1"], "2026-04-08", "2026-04-15", "2026-04-14", 10, 100, 1000 * revenue_scale, 650 * revenue_scale, "oem", "shipped"),
                ("SO-APR-2", product_ids["SKU-2"], customer_ids["C2"], "2026-04-18", "2026-04-25", "2026-04-27", 8, 130, 1040 * revenue_scale, 720 * revenue_scale, "direct", "shipped"),
                ("SO-MAY-1", product_ids["SKU-1"], customer_ids["C1"], "2026-05-06", "2026-05-12", "2026-05-11", 14, 100, 1400 * revenue_scale, 840 * revenue_scale, "oem", "shipped"),
                ("SO-MAY-2", product_ids["SKU-2"], customer_ids["C2"], "2026-05-16", "2026-05-24", "2026-05-28", 9, 130, 1170 * revenue_scale, 780 * revenue_scale, "direct", "shipped"),
            ],
        )

        if include_downtime:
            conn.executemany(
                """
                INSERT INTO fact_downtime
                (downtime_id, machine_id, incident_date, shift, reason_code, duration_minutes)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    ("DT-APR-1", machine_ids["M1"], "2026-04-09", "day", "tooling", 45),
                    ("DT-APR-2", machine_ids["M2"], "2026-04-19", "night", "electrical", 60),
                    ("DT-MAY-1", machine_ids["M1"], "2026-05-09", "day", "changeover", 30),
                    ("DT-MAY-2", machine_ids["M2"], "2026-05-21", "night", "material", 42),
                ],
            )

        conn.executemany(
            """
            INSERT INTO fact_inventory_on_hand
            (product_id, snapshot_date, qty_on_hand, qty_wip, qty_reserved, unit_cost)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (product_ids["SKU-1"], "2026-06-01", 120, 18, 12, 60),
                (product_ids["SKU-2"], "2026-06-01", 90, 10, 8, 80),
            ],
        )

        conn.executemany(
            """
            INSERT INTO fact_invoice
            (invoice_id, order_id, customer_id, invoice_date, due_date, gross_amount, vat_amount, net_amount, paid_amount, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("INV-1", "SO-MAY-1", customer_ids["C1"], "2026-05-20", "2026-06-20", 1200 * revenue_scale, 120 * revenue_scale, 1320 * revenue_scale, 0, "open"),
                ("INV-2", "SO-MAY-2", customer_ids["C2"], "2026-05-22", "2026-06-22", 800 * revenue_scale, 80 * revenue_scale, 880 * revenue_scale, 0, "open"),
            ],
        )

        conn.executemany(
            """
            INSERT INTO fact_ar_aging
            (invoice_id, customer_id, snapshot_date, outstanding_amount, days_outstanding, bucket)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                ("INV-1", customer_ids["C1"], "2026-06-01", 1200 * revenue_scale, 35, "31-60"),
                ("INV-2", customer_ids["C2"], "2026-06-01", 800 * revenue_scale, 18, "0-30"),
            ],
        )
        conn.commit()
    finally:
        conn.close()
    return str(path)


def _activate_workspace(*, org_id: str, workspace_db: str, batch_id: str) -> None:
    update_org_dataset_state(
        org_id=org_id,
        active_import_batch_id=batch_id,
        active_sqlite_db_path=workspace_db,
        active_import_source_path=f"/tmp/{org_id}.xlsx",
        active_imported_at="2026-06-19T09:00:00Z",
    )


@pytest.fixture(autouse=True)
def _stub_dashboard_summary(monkeypatch):
    # Keep the dashboard endpoint tests hermetic: the AI overview makes an LLM
    # call on a cache miss, which would hit the network with the fake test key.
    import dashboard

    monkeypatch.setattr(dashboard, "resolve_dashboard_summary", lambda **kwargs: ("Tóm tắt thử nghiệm.", "ai"))
    monkeypatch.setattr(main.settings, "ENABLE_RAG", False)


def _dashboard_headers(org_id: str, role: str = "viewer") -> dict[str, str]:
    return {
        "X-App-Key": "local-secret",
        "X-PTSC-Org-Id": org_id,
        "X-PTSC-Role": role,
        "X-PTSC-User": f"{role}-{org_id}@example.com",
    }


def _card(payload: dict[str, object], metric_id: str) -> dict[str, object]:
    for item in payload.get("cards", []):
        if item.get("metric_id") == metric_id:
            return item
    raise AssertionError(f"card {metric_id} not found")


def test_dashboard_endpoint_returns_mechanical_cards_and_matches_canonical_sql(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR

    main.DB_PATH = str(tmp_path / "dashboard.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"

    try:
        with TestClient(main.app) as client:
            _create_org(client, org_id="dash-alpha")
            _set_org_plan(main.DB_PATH, "dash-alpha", "growth")
            workspace_db = _seed_mechanical_workspace_db(tmp_path / "dash-alpha-workspace.db")
            _activate_workspace(org_id="dash-alpha", workspace_db=workspace_db, batch_id="batch-dash-alpha")

            res = client.get("/api/orgs/current/dashboard", headers=_dashboard_headers("dash-alpha"))

        assert res.status_code == 200, res.text
        payload = res.json()
        assert payload["supported"] is True
        assert payload["template"] == "mechanical_manufacturing"
        assert len(payload["cards"]) == 9
        assert len(payload["charts"]) == 8
        assert payload["freshness_ts"]
        assert payload["ai_summary"] == "Tóm tắt thử nghiệm."
        chart_ids = {item["chart_id"] for item in payload["charts"]}
        assert {
            "oee_trend",
            "oee_by_machine",
            "production_line_output",
            "downtime_pareto",
            "defect_by_line",
            "defect_by_product",
            "sales_channel_mom",
            "revenue_margin_by_sku",
        }.issubset(chart_ids)

        revenue_card = _card(payload, "sales_revenue")
        assert revenue_card["state"] == "ok"
        assert revenue_card["comparison_period"] == "So với 2026-04"
        assert revenue_card["investigation_supported"] is True

        oee_card = _card(payload, "oee")
        assert oee_card["investigation_supported"] is False

        plan = QueryPlan(
            intent="generic",
            query_mode="trend",
            strategy="deterministic",
            complexity="low",
            detail_level="summary",
            dimensions=[],
            kpis=["sales_revenue"],
            time_grain="month",
            limit=6,
        )
        with request_context_scope(RequestContext(org_id="dash-alpha")):
            sql = validate_sql_or_raise(build_nonheavy_deterministic_sql(plan, None) or "")
        connector = build_data_connector(workspace_db, connector_type="sqlite")
        rows, _columns = asyncio.run(connector.execute(sql))
        assert rows[-1]["sales_revenue"] == revenue_card["value"]
        downtime_chart = next(item for item in payload["charts"] if item["chart_id"] == "downtime_pareto")
        assert "cumulative_share_pct" in downtime_chart["columns"]
        assert downtime_chart["rows"][0]["reason_rank"] == 1
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector


def test_dashboard_honest_state_when_metric_has_no_resolvable_data(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR

    main.DB_PATH = str(tmp_path / "dashboard-no-downtime.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"

    try:
        with TestClient(main.app) as client:
            _create_org(client, org_id="dash-missing")
            _set_org_plan(main.DB_PATH, "dash-missing", "growth")
            workspace_db = _seed_mechanical_workspace_db(
                tmp_path / "dash-missing-workspace.db",
                include_downtime=False,
            )
            _activate_workspace(org_id="dash-missing", workspace_db=workspace_db, batch_id="batch-dash-missing")

            res = client.get("/api/orgs/current/dashboard", headers=_dashboard_headers("dash-missing"))

        assert res.status_code == 200, res.text
        payload = res.json()
        downtime_card = _card(payload, "downtime_hours_by_reason")
        assert downtime_card["state"] == "locked"
        assert downtime_card["value"] is None
        assert downtime_card["change_abs"] is None
        assert downtime_card["change_pct"] is None
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector


def test_dashboard_marks_card_partial_when_metric_has_open_data_issue(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR

    main.DB_PATH = str(tmp_path / "dashboard-issues.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"

    try:
        with TestClient(main.app) as client:
            _create_org(client, org_id="dash-issues")
            _set_org_plan(main.DB_PATH, "dash-issues", "growth")
            workspace_db = _seed_mechanical_workspace_db(tmp_path / "dash-issues-workspace.db")
            _activate_workspace(org_id="dash-issues", workspace_db=workspace_db, batch_id="batch-dash-issues")

            create_artifact(
                type="data_health",
                tenant_id="dash-issues",
                created_by="agent:dq",
                title="Data Health Report — mechanical_manufacturing",
                content_json={
                    "checked_at": "2026-06-19T10:00:00Z",
                    "data_issues": [
                        {
                            "id": "issue_sales_revenue",
                            "title": "Một phần doanh thu tháng gần nhất có thể thiếu vì dòng import bị drop.",
                            "severity": "high",
                            "scope": {"table": "fact_sales_order", "field": "revenue", "period": "2026-05", "entity": None},
                            "impacted": {"count": 2, "pct": 25.0},
                            "sample_values": ["SO-MAY-2"],
                            "affected_kpis": ["sales_revenue"],
                            "business_impact": None,
                            "likely_cause": "Thiếu product master khi import.",
                            "remediation_steps": ["Sửa product master", "Upload batch sửa", "Chạy recheck"],
                            "actions": [{"type": "recheck"}],
                            "owner": None,
                            "status": "open",
                            "source_batch_id": "batch-dash-issues",
                            "created_at": "2026-06-19T10:00:00Z",
                            "resolved_at": None,
                            "evidence": [],
                        }
                    ],
                    "resolved_issues": [],
                },
                generated_by_capability="orca.data.quality",
                model="deterministic",
                prompt_version="deterministic-v2",
            )

            res = client.get("/api/orgs/current/dashboard", headers=_dashboard_headers("dash-issues"))

        assert res.status_code == 200, res.text
        payload = res.json()
        revenue_card = _card(payload, "sales_revenue")
        assert payload["data_issue_count"] == 1
        assert payload["issues"][0]["id"] == "issue_sales_revenue"
        assert revenue_card["state"] == "partial"
        assert "doanh thu" in (revenue_card["state_note"] or "").lower()
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector


def test_dashboard_reads_current_issues_from_detailed_findings_when_data_issues_key_is_missing(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR

    main.DB_PATH = str(tmp_path / "dashboard-fallback-issues.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"

    try:
        with TestClient(main.app) as client:
            _create_org(client, org_id="dash-fallback")
            _set_org_plan(main.DB_PATH, "dash-fallback", "growth")
            workspace_db = _seed_mechanical_workspace_db(tmp_path / "dash-fallback-workspace.db")
            _activate_workspace(org_id="dash-fallback", workspace_db=workspace_db, batch_id="batch-dash-fallback")

            create_artifact(
                type="data_health",
                tenant_id="dash-fallback",
                created_by="agent:dq",
                title="Data Health Report — mechanical_manufacturing",
                content_json={
                    "detailed_findings": [
                        {
                            "check": "fk_orphan",
                            "table": "fact_sales_order",
                            "column": "product_id",
                            "severity": "critical",
                            "message_vi": "Một phần doanh thu tháng gần nhất có thể thiếu vì dòng import bị drop.",
                            "suggested_fix_vi": "Sửa product master rồi upload lại batch.",
                            "impact_vi": "Có thể làm lệch doanh thu và margin.",
                            "sample_values": ["SO-MAY-2"],
                        }
                    ]
                },
                generated_by_capability="orca.data.quality",
                model="deterministic",
                prompt_version="deterministic-v2",
            )

            res = client.get("/api/orgs/current/dashboard", headers=_dashboard_headers("dash-fallback"))

        assert res.status_code == 200, res.text
        payload = res.json()
        revenue_card = _card(payload, "sales_revenue")
        assert payload["data_issue_count"] == 1
        assert payload["issues"][0]["affected_kpis"] == ["sales_revenue", "gross_margin_by_sku", "otd_pct"]
        assert revenue_card["state"] == "partial"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector


def test_dashboard_investigation_matches_card_current_value_for_same_metric_and_period(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_rag = main.settings.ENABLE_RAG

    main.DB_PATH = str(tmp_path / "dashboard-investigation.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.ENABLE_RAG = False

    try:
        with TestClient(main.app) as client:
            _create_org(client, org_id="dash-invest")
            _set_org_plan(main.DB_PATH, "dash-invest", "growth")
            workspace_db = _seed_mechanical_workspace_db(tmp_path / "dash-invest-workspace.db")
            _activate_workspace(org_id="dash-invest", workspace_db=workspace_db, batch_id="batch-dash-invest")

            dashboard_res = client.get("/api/orgs/current/dashboard", headers=_dashboard_headers("dash-invest", role="analyst"))
            assert dashboard_res.status_code == 200, dashboard_res.text
            revenue_card = _card(dashboard_res.json(), "sales_revenue")
            assert revenue_card["drill_context"]["period"]["current"] == "2026-05"
            assert revenue_card["drill_context"]["period"]["previous"] == "2026-04"

            investigation_res = client.post(
                "/api/agents/investigation/run",
                headers=_dashboard_headers("dash-invest", role="analyst"),
                json={"metric": "sales_revenue", "period": "2026-05"},
            )

        assert investigation_res.status_code == 200, investigation_res.text
        payload = investigation_res.json()
        assert payload["content"]["variance"]["current_value"] == revenue_card["value"]
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.ENABLE_RAG = original_rag


def test_dashboard_is_tenant_scoped_to_current_org(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR

    main.DB_PATH = str(tmp_path / "dashboard-tenant-scope.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"

    try:
        with TestClient(main.app) as client:
            _create_org(client, org_id="dash-one")
            _create_org(client, org_id="dash-two")
            _set_org_plan(main.DB_PATH, "dash-one", "growth")
            _set_org_plan(main.DB_PATH, "dash-two", "growth")

            db_one = _seed_mechanical_workspace_db(tmp_path / "dash-one.db", revenue_scale=1.0)
            db_two = _seed_mechanical_workspace_db(tmp_path / "dash-two.db", revenue_scale=2.0)
            _activate_workspace(org_id="dash-one", workspace_db=db_one, batch_id="batch-one")
            _activate_workspace(org_id="dash-two", workspace_db=db_two, batch_id="batch-two")

            res_one = client.get("/api/orgs/current/dashboard", headers=_dashboard_headers("dash-one"))
            res_two = client.get("/api/orgs/current/dashboard", headers=_dashboard_headers("dash-two"))

        assert res_one.status_code == 200, res_one.text
        assert res_two.status_code == 200, res_two.text
        revenue_one = _card(res_one.json(), "sales_revenue")["value"]
        revenue_two = _card(res_two.json(), "sales_revenue")["value"]
        assert revenue_one != revenue_two
        assert res_one.json()["template"] == "mechanical_manufacturing"
        assert res_two.json()["template"] == "mechanical_manufacturing"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector
