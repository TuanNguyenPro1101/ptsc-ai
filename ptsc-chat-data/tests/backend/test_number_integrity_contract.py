"""Cross-surface number-integrity contract.

Rule: a surface that emits a number must abstain or show an honest degraded state
when the input is degenerate, never fabricate a plausible number.

Applicability matrix used here:
- Chat: unsupported/out-of-schema measure applies; dashboard-style variance cases do not.
- Dashboard: no-data card state applies; unknown metric does not (curated metric ids only).
- Investigation: unsupported metric, empty/all-NULL current window, and no prior baseline apply.
- Briefing: all-NULL measurement applies; unsupported metric does not (selection is validated).
- Data health: no data and coverage-gap cases apply; "unknown metric" does not.
"""

from __future__ import annotations

import asyncio
import sqlite3
import sys
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main  # noqa: E402
import insight as insight_module  # noqa: E402
from cache import cache  # noqa: E402
from org_store import update_org_dataset_state  # noqa: E402
from request_context import RequestContext, request_context_scope  # noqa: E402
from routers._query_pipeline import _resolve_postprocess_results  # noqa: E402
from schemas import InsightResponse  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


def _create_org(client: TestClient, *, org_id: str, industry: str) -> None:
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
            "plan": "growth",
        },
    )
    assert response.status_code == 200, response.text


def _dashboard_headers(org_id: str, role: str = "viewer") -> dict[str, str]:
    return {
        "X-App-Key": "local-secret",
        "X-PTSC-Org-Id": org_id,
        "X-PTSC-Role": role,
        "X-PTSC-User": f"{role}-{org_id}@example.com",
    }


def _set_org_plan(db_path: str, org_id: str, plan: str) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("UPDATE orgs SET plan = ?, updated_at = datetime('now') WHERE org_id = ?", (plan, org_id))
        conn.commit()
    finally:
        conn.close()


def _seed_dashboard_workspace(path: Path, *, include_downtime: bool = True) -> str:
    schema = Path(__file__).resolve().parents[2] / "templates" / "mechanical_manufacturing" / "schema.sql"
    conn = sqlite3.connect(path)
    try:
        conn.row_factory = sqlite3.Row
        conn.executescript(schema.read_text())
        conn.execute(
            "INSERT INTO dim_machine (machine_code, machine_name, production_line, capacity_per_hour) VALUES "
            "('M1', 'CNC 1', 'LINE-A', 60)"
        )
        conn.execute(
            "INSERT INTO dim_product (sku, product_name, category, unit_cost, unit_price) VALUES "
            "('SKU-1', 'Gear Housing', 'finished_good', 60, 100)"
        )
        conn.execute(
            "INSERT INTO dim_customer (customer_code, customer_name, channel) VALUES "
            "('C1', 'ACME', 'oem')"
        )

        machine_id = conn.execute("SELECT machine_id FROM dim_machine WHERE machine_code='M1'").fetchone()[0]
        product_id = conn.execute("SELECT product_id FROM dim_product WHERE sku='SKU-1'").fetchone()[0]
        customer_id = conn.execute("SELECT customer_id FROM dim_customer WHERE customer_code='C1'").fetchone()[0]

        conn.execute(
            """
            INSERT INTO fact_production_run
            (run_id, machine_id, product_id, run_date, shift, planned_qty, actual_qty, defect_qty, downtime_minutes, setup_minutes, run_time_minutes)
            VALUES ('R-MAY-1', ?, ?, '2026-05-11', 'day', 120, 110, 3, 10, 25, 500)
            """,
            (machine_id, product_id),
        )
        conn.execute(
            """
            INSERT INTO fact_sales_order
            (order_id, product_id, customer_id, order_date, promised_date, actual_ship_date, qty, unit_price, revenue, cogs, channel, status)
            VALUES ('SO-APR-1', ?, ?, '2026-04-10', '2026-04-15', '2026-04-14', 10, 100, 1000, 650, 'oem', 'shipped')
            """,
            (product_id, customer_id),
        )
        conn.execute(
            """
            INSERT INTO fact_sales_order
            (order_id, product_id, customer_id, order_date, promised_date, actual_ship_date, qty, unit_price, revenue, cogs, channel, status)
            VALUES ('SO-MAY-1', ?, ?, '2026-05-06', '2026-05-12', '2026-05-11', 14, 100, 1400, 840, 'oem', 'shipped')
            """,
            (product_id, customer_id),
        )
        conn.execute(
            """
            INSERT INTO fact_inventory_on_hand
            (product_id, snapshot_date, qty_on_hand, qty_wip, qty_reserved, unit_cost)
            VALUES (?, '2026-06-01', 120, 18, 12, 60)
            """,
            (product_id,),
        )
        conn.execute(
            """
            INSERT INTO fact_invoice
            (invoice_id, order_id, customer_id, invoice_date, due_date, gross_amount, vat_amount, net_amount, paid_amount, status)
            VALUES ('INV-1', 'SO-MAY-1', ?, '2026-05-20', '2026-06-20', 1200, 120, 1320, 0, 'open')
            """,
            (customer_id,),
        )
        conn.execute(
            """
            INSERT INTO fact_ar_aging
            (invoice_id, customer_id, snapshot_date, outstanding_amount, days_outstanding, bucket)
            VALUES ('INV-1', ?, '2026-06-01', 1200, 35, '31-60')
            """,
            (customer_id,),
        )
        if include_downtime:
            conn.execute(
                """
                INSERT INTO fact_downtime
                (downtime_id, machine_id, incident_date, shift, reason_code, duration_minutes)
                VALUES ('DT-MAY-1', ?, '2026-05-09', 'day', 'changeover', 30)
                """,
                (machine_id,),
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
        active_imported_at="2026-07-06T10:00:00Z",
    )


def _seed_mechanical_investigation_db(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS orgs (
            org_id TEXT PRIMARY KEY,
            org_name TEXT NOT NULL,
            industry TEXT NOT NULL DEFAULT 'mechanical_manufacturing',
            plan TEXT NOT NULL DEFAULT 'trial',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT OR IGNORE INTO orgs (org_id, org_name, industry) VALUES ('mech_contract', 'Mechanical Contract', 'mechanical_manufacturing');
        CREATE TABLE IF NOT EXISTS fact_sales_order (
            order_id TEXT PRIMARY KEY,
            order_date TEXT,
            revenue REAL,
            status TEXT
        );
        INSERT INTO fact_sales_order (order_id, order_date, revenue, status) VALUES
            ('SO-PREV-1', '2026-04-10', 1200, 'shipped'),
            ('SO-CURR-1', '2026-05-10', 1500, 'shipped'),
            ('SO-CURR-2', '2026-05-18', 900, 'shipped');
        """
    )
    conn.commit()
    conn.close()


def _seed_briefing_window(db_path: str, *, current_revenues: list[float | None], prior_revenues: list[float | None]) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE fact_sales_order (
                order_id TEXT PRIMARY KEY,
                order_date TEXT NOT NULL,
                revenue REAL,
                status TEXT NOT NULL
            );
            """
        )
        for idx, revenue in enumerate(prior_revenues, start=1):
            conn.execute(
                "INSERT INTO fact_sales_order (order_id, order_date, revenue, status) VALUES (?, '2026-04-30', ?, 'shipped')",
                (f"SO-PRIOR-{idx}", revenue),
            )
        for idx, revenue in enumerate(current_revenues, start=1):
            conn.execute(
                "INSERT INTO fact_sales_order (order_id, order_date, revenue, status) VALUES (?, '2026-05-07', ?, 'shipped')",
                (f"SO-CURRENT-{idx}", revenue),
            )
        conn.commit()
    finally:
        conn.close()


def _seed_data_health_org_only(db_path: str, *, org_id: str, industry: str) -> None:
    conn = sqlite3.connect(db_path)
    conn.executescript(
        f"""
        CREATE TABLE IF NOT EXISTS orgs (
            org_id TEXT PRIMARY KEY,
            org_name TEXT NOT NULL,
            industry TEXT NOT NULL DEFAULT '{industry}',
            plan TEXT NOT NULL DEFAULT 'trial',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT OR IGNORE INTO orgs (org_id, org_name, industry) VALUES ('{org_id}', 'Contract DQ', '{industry}');
        """
    )
    conn.commit()
    conn.close()


def _seed_data_health_gap_db(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS orgs (
            org_id TEXT PRIMARY KEY,
            org_name TEXT NOT NULL,
            industry TEXT NOT NULL DEFAULT 'real_estate_services',
            plan TEXT NOT NULL DEFAULT 'trial',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT OR IGNORE INTO orgs (org_id, org_name, industry) VALUES ('dq_gap', 'Coverage Gap Org', 'real_estate_services');
        CREATE TABLE fact_revenue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            period_date TEXT NOT NULL,
            revenue_type TEXT NOT NULL DEFAULT 'service',
            cogs REAL
        );
        INSERT INTO fact_revenue (period_date, revenue_type, cogs) VALUES ('2026-05-01', 'service', 200);
        """
    )
    conn.commit()
    conn.close()


def _seed_data_health_issue_db(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS orgs (
            org_id TEXT PRIMARY KEY,
            org_name TEXT NOT NULL,
            industry TEXT NOT NULL DEFAULT 'real_estate_services',
            plan TEXT NOT NULL DEFAULT 'trial',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT OR IGNORE INTO orgs (org_id, org_name, industry) VALUES ('dq_valid', 'Valid DQ Org', 'real_estate_services');
        CREATE TABLE fact_revenue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            period_date TEXT NOT NULL,
            amount REAL,
            revenue_type TEXT NOT NULL DEFAULT 'service',
            cogs REAL
        );
        INSERT INTO fact_revenue (period_date, amount, revenue_type, cogs) VALUES ('2026-05-01', -500, 'service', 200);
        """
    )
    conn.commit()
    conn.close()


def _assert_chat_abstained(result: dict[str, object]) -> None:
    assert result["rows"] == []
    assert isinstance(result.get("data_gap"), dict)
    assert str((result.get("data_gap") or {}).get("gap_kind") or "") in {"unsupported_measure", "coverage"}


def _assert_dashboard_abstained(card: dict[str, object]) -> None:
    assert card["state"] == "locked"
    assert card["value"] is None


def _assert_investigation_abstained(result: dict[str, object]) -> None:
    assert "error" in result
    assert result["error"] in {"unsupported_metric", "no_data", "no_prior_baseline"}


def _assert_briefing_abstained(anomalies: list[dict[str, object]]) -> None:
    types = {str(item.get("type") or "") for item in anomalies}
    assert "missing_rows" in types
    assert "delta_threshold" not in types
    assert "below_target" not in types
    assert "above_target" not in types


def _assert_data_health_insufficient(result: dict[str, object]) -> None:
    content = dict(result.get("content") or {})
    assert content["readiness_status"] == "insufficient_data"
    assert content["checks_run"] == 0


def _assert_data_health_partial(results: dict[str, object]) -> None:
    assert results["coverage_status"] == "partial"
    assert results["readiness_status"] == "usable_with_warnings"
    assert results["skipped_checks"]


def _assert_data_health_valid(results: dict[str, object]) -> None:
    assert results["checks_run"] > 0
    assert results["issues_found"] > 0
    assert results["readiness_status"] != "insufficient_data"


def test_chat_surface_contract_abstains_on_unsupported_measure_and_returns_rows_for_supported_query(tmp_path: Path) -> None:
    from sql_engine import run_pipeline
    from main import init_db

    db_path = str(tmp_path / "contract_chat.db")
    _run(init_db(db_path))
    cache.clear()

    with request_context_scope(RequestContext(org_id="heavy_industry")):
        abstained = _run(run_pipeline("Lượng phát thải carbon theo dự án EPC", db_path))
        supported = _run(run_pipeline("Top 5 dự án theo lợi nhuận", db_path))

    _assert_chat_abstained(abstained)
    assert supported["rows"]


def test_dashboard_surface_contract_locks_card_when_metric_has_no_data_and_shows_value_when_supported(tmp_path, monkeypatch) -> None:
    import dashboard

    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_rag = main.settings.ENABLE_RAG

    main.DB_PATH = str(tmp_path / "contract_dashboard.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.ENABLE_RAG = False
    monkeypatch.setattr(dashboard, "resolve_dashboard_summary", lambda **kwargs: ("Tóm tắt thử nghiệm.", "ai"))

    try:
        with TestClient(main.app) as client:
            _create_org(client, org_id="dash-supported", industry="mechanical_manufacturing")
            _create_org(client, org_id="dash-empty", industry="mechanical_manufacturing")
            _set_org_plan(main.DB_PATH, "dash-supported", "growth")
            _set_org_plan(main.DB_PATH, "dash-empty", "growth")

            supported_db = _seed_dashboard_workspace(tmp_path / "dash-supported.db", include_downtime=True)
            empty_db = _seed_dashboard_workspace(tmp_path / "dash-empty.db", include_downtime=False)
            _activate_workspace(org_id="dash-supported", workspace_db=supported_db, batch_id="batch-supported")
            _activate_workspace(org_id="dash-empty", workspace_db=empty_db, batch_id="batch-empty")

            supported_res = client.get("/api/orgs/current/dashboard", headers=_dashboard_headers("dash-supported"))
            empty_res = client.get("/api/orgs/current/dashboard", headers=_dashboard_headers("dash-empty"))
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.ENABLE_RAG = original_rag

    assert supported_res.status_code == 200, supported_res.text
    assert empty_res.status_code == 200, empty_res.text
    supported_payload = supported_res.json()
    empty_payload = empty_res.json()
    supported_card = next(card for card in supported_payload["cards"] if card["metric_id"] == "sales_revenue")
    empty_card = next(card for card in empty_payload["cards"] if card["metric_id"] == "downtime_hours_by_reason")
    assert supported_card["state"] == "ok"
    assert supported_card["value"] is not None
    _assert_dashboard_abstained(empty_card)


def test_investigation_surface_contract_abstains_on_degenerate_windows_and_returns_variance_when_valid(tmp_path) -> None:
    from agents.investigation import run_and_create_artifact, run_investigation

    db_path = str(tmp_path / "contract_investigation.db")
    _seed_mechanical_investigation_db(db_path)

    with patch("agents.investigation.settings") as mock_settings, \
         patch("artifact_store.create_artifact") as create_artifact:
        mock_settings.DB_PATH = db_path
        mock_settings.DATA_CONNECTOR = "sqlite"
        mock_settings.DATABASE_URL = ""
        mock_settings.ENABLE_RAG = False

        unsupported = run_and_create_artifact(
            metric="oee",
            period="05/2026",
            db_path=db_path,
            tenant_id="mech_contract",
            template_slug="mechanical_manufacturing",
        )

        conn = sqlite3.connect(db_path)
        conn.execute("UPDATE fact_sales_order SET revenue = NULL WHERE order_id IN ('SO-CURR-1', 'SO-CURR-2')")
        conn.commit()
        conn.close()
        # Rows exist in the current window, but the metric column is all-NULL:
        # investigation must abstain rather than fabricating 0.0%.
        all_null_current_window = run_investigation(
            metric="sales_revenue",
            period="05/2026",
            db_path=db_path,
            tenant_id="mech_contract",
            template_slug="mechanical_manufacturing",
        )

        conn = sqlite3.connect(db_path)
        conn.execute("UPDATE fact_sales_order SET revenue = 1500 WHERE order_id = 'SO-CURR-1'")
        conn.execute("UPDATE fact_sales_order SET revenue = 900 WHERE order_id = 'SO-CURR-2'")
        conn.execute("UPDATE fact_sales_order SET revenue = NULL WHERE order_id = 'SO-PREV-1'")
        conn.commit()
        conn.close()
        no_prior = run_and_create_artifact(
            metric="sales_revenue",
            period="05/2026",
            db_path=db_path,
            tenant_id="mech_contract",
            template_slug="mechanical_manufacturing",
        )

        conn = sqlite3.connect(db_path)
        conn.execute("UPDATE fact_sales_order SET revenue = 1200 WHERE order_id = 'SO-PREV-1'")
        conn.commit()
        conn.close()
        valid = run_investigation(
            metric="sales_revenue",
            period="05/2026",
            db_path=db_path,
            tenant_id="mech_contract",
            template_slug="mechanical_manufacturing",
        )

    _assert_investigation_abstained(unsupported)
    _assert_investigation_abstained(all_null_current_window)
    _assert_investigation_abstained(no_prior)
    create_artifact.assert_not_called()
    assert "error" not in valid
    assert valid["variance"]["current_value"] == pytest.approx(2400.0)


def test_investigation_surface_contract_keeps_zero_baseline_as_absolute_only(tmp_path) -> None:
    from agents.investigation import run_investigation

    db_path = str(tmp_path / "contract_investigation_zero_baseline.db")
    _seed_mechanical_investigation_db(db_path)

    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE fact_sales_order SET revenue = 0 WHERE order_id = 'SO-PREV-1'")
    conn.commit()
    conn.close()

    with patch("agents.investigation.settings") as mock_settings:
        mock_settings.DB_PATH = db_path
        mock_settings.DATA_CONNECTOR = "sqlite"
        mock_settings.DATABASE_URL = ""
        mock_settings.ENABLE_RAG = False

        result = run_investigation(
            metric="sales_revenue",
            period="05/2026",
            db_path=db_path,
            tenant_id="mech_contract",
            template_slug="mechanical_manufacturing",
        )

    assert "error" not in result
    assert result["variance"]["previous_value"] == pytest.approx(0.0)
    assert result["variance"]["percent_change"] is None
    assert "không thể tính phần trăm" in result["narrative"].lower()


def test_briefing_surface_contract_marks_all_null_measurement_missing_and_keeps_real_value_path(tmp_path) -> None:
    import briefing_engine
    from dataclasses import asdict

    no_data_db = str(tmp_path / "contract_briefing_null.db")
    valid_db = str(tmp_path / "contract_briefing_valid.db")
    _seed_briefing_window(no_data_db, current_revenues=[None, None], prior_revenues=[1200.0])
    _seed_briefing_window(valid_db, current_revenues=[1500.0], prior_revenues=[1200.0])

    with patch.object(briefing_engine, "resolve_workspace_db_path", return_value=no_data_db):
        missing_snapshot = _run(
            briefing_engine.build_metric_snapshot(
                metric_name="sales_revenue",
                org={"org_id": "org-briefing", "industry": "mechanical_manufacturing"},
                access_context={"org_id": "org-briefing", "role": "admin"},
            )
        )
    with patch.object(briefing_engine, "resolve_workspace_db_path", return_value=valid_db):
        valid_snapshot = _run(
            briefing_engine.build_metric_snapshot(
                metric_name="sales_revenue",
                org={"org_id": "org-briefing", "industry": "mechanical_manufacturing"},
                access_context={"org_id": "org-briefing", "role": "admin"},
            )
        )

    missing_anomalies = briefing_engine.detect_anomalies(snapshots=[asdict(missing_snapshot)], stale_threshold_days=2)
    valid_anomalies = briefing_engine.detect_anomalies(snapshots=[asdict(valid_snapshot)], stale_threshold_days=2)

    _assert_briefing_abstained(missing_anomalies)
    assert valid_snapshot.value == pytest.approx(1500.0)
    assert all(item["type"] != "missing_rows" for item in valid_anomalies)


def test_data_health_surface_contract_reports_insufficient_data_and_partial_coverage_honestly(tmp_path) -> None:
    from agents.data_quality import run_and_create_artifact, run_data_quality_checks

    empty_db = str(tmp_path / "contract_dq_empty.db")
    gap_db = str(tmp_path / "contract_dq_gap.db")
    valid_db = str(tmp_path / "contract_dq_valid.db")
    _seed_data_health_org_only(empty_db, org_id="dq_empty", industry="real_estate_services")
    _seed_data_health_gap_db(gap_db)
    _seed_data_health_issue_db(valid_db)

    with patch("agents.data_quality.settings") as mock_settings, \
         patch("artifact_store.settings") as art_settings, \
         patch("artifact_store.get_current_org_id", return_value="dq_empty"), \
         patch("artifact_store.get_current_user_id", return_value="agent:dq"):
        mock_settings.DB_PATH = empty_db
        mock_settings.DATA_CONNECTOR = "sqlite"
        mock_settings.DATABASE_URL = ""
        art_settings.DB_PATH = empty_db
        art_settings.DATA_CONNECTOR = "sqlite"
        art_settings.DATABASE_URL = ""
        insufficient = run_and_create_artifact(
            db_path=empty_db,
            tenant_id="dq_empty",
            template_slug="real_estate_services",
        )

        mock_settings.DB_PATH = gap_db
        art_settings.DB_PATH = gap_db
        partial = run_data_quality_checks(
            db_path=gap_db,
            tenant_id="dq_gap",
            template_slug="real_estate_services",
        )

        mock_settings.DB_PATH = valid_db
        art_settings.DB_PATH = valid_db
        valid = run_data_quality_checks(
            db_path=valid_db,
            tenant_id="dq_valid",
            template_slug="real_estate_services",
        )

    _assert_data_health_insufficient(insufficient)
    _assert_data_health_partial(partial)
    _assert_data_health_valid(valid)


# ---------------------------------------------------------------------------
# Chat-trust batch Fix 1 — insight number-invariance (digit) gate.
#
# insight.py's LLM narrative had no digit gate (dashboard_summary.py's did),
# so a successful-but-hallucinating LLM insight could print a fabricated
# number. The gate lives in _query_pipeline._insight_digit_gate_passes and
# runs on every InsightResponse text field AFTER _has_renderable_insight
# passes; a rejection substitutes build_deterministic_insight_payload's output
# (the same fallback_insight the pipeline already falls back to on error).
# ---------------------------------------------------------------------------

_DIGIT_GATE_ROWS = [
    {"month": "2026-04", "revenue": 1200000},
    {"month": "2026-05", "revenue": 1500000},
]
_DIGIT_GATE_COLUMNS = ["month", "revenue"]
_DIGIT_GATE_QUESTION = "Doanh thu tháng 4 và tháng 5"
_DIGIT_GATE_TABLES = ["fact_sales_order"]


def _stub_insight(summary: str):
    async def _generate(_question: str, _sql: str, _rows: list[dict], tables: list[str]) -> InsightResponse:
        return InsightResponse(
            summary=summary, trends=[], anomalies=[], causes=[], actions=[],
            confidence=0.9, data_sources=tables,
        )
    return _generate


def test_insight_digit_gate_rejects_fabricated_number_and_falls_back() -> None:
    """A ≥5-digit number absent from rows/question/computed facts must be
    rejected — the served insight equals the deterministic fallback, not the
    hallucinating LLM text."""
    fabricated_summary = "Doanh thu tháng 5 đạt 999888777 đồng, tăng mạnh so với tháng 4."
    with patch.object(insight_module, "generate_insight_payload", _stub_insight(fabricated_summary)):
        insight, _charts = _run(
            _resolve_postprocess_results(
                question=_DIGIT_GATE_QUESTION,
                sql="SELECT month, revenue FROM fact_sales_order",
                rows=_DIGIT_GATE_ROWS,
                columns=_DIGIT_GATE_COLUMNS,
                tables_used=_DIGIT_GATE_TABLES,
                planner={"strategy": "llm"},
            )
        )

    assert "999888777" not in insight.summary
    fallback = insight_module.build_deterministic_insight_payload(
        _DIGIT_GATE_QUESTION, _DIGIT_GATE_ROWS, _DIGIT_GATE_COLUMNS, _DIGIT_GATE_TABLES,
    )
    assert insight.summary == fallback.summary


def test_insight_digit_gate_allows_number_present_in_rows() -> None:
    """A number the LLM echoes verbatim from a row cell must pass unchanged."""
    legit_summary = "Doanh thu tháng 5 đạt 1500000 đồng."
    with patch.object(insight_module, "generate_insight_payload", _stub_insight(legit_summary)):
        insight, _charts = _run(
            _resolve_postprocess_results(
                question=_DIGIT_GATE_QUESTION,
                sql="SELECT month, revenue FROM fact_sales_order",
                rows=_DIGIT_GATE_ROWS,
                columns=_DIGIT_GATE_COLUMNS,
                tables_used=_DIGIT_GATE_TABLES,
                planner={"strategy": "llm"},
            )
        )

    assert insight.summary == legit_summary


def test_insight_digit_gate_allows_legit_computed_delta_not_over_gated() -> None:
    """Guard against over-gating: 300000 (=1500000-1200000) is a delta
    *computed from* the rows — never literally a single cell value — and must
    still be allowed, because the gate's allowlist includes the same
    typed/derived/computed facts insight.py itself feeds the LLM."""
    legit_summary = "Doanh thu tháng 5 tăng 300000 đồng so với tháng 4."
    with patch.object(insight_module, "generate_insight_payload", _stub_insight(legit_summary)):
        insight, _charts = _run(
            _resolve_postprocess_results(
                question=_DIGIT_GATE_QUESTION,
                sql="SELECT month, revenue FROM fact_sales_order",
                rows=_DIGIT_GATE_ROWS,
                columns=_DIGIT_GATE_COLUMNS,
                tables_used=_DIGIT_GATE_TABLES,
                planner={"strategy": "llm"},
            )
        )

    assert insight.summary == legit_summary


def test_insight_digit_gate_fails_open_on_internal_error() -> None:
    """A bug inside the gate itself must never block the pipeline — the LLM
    insight is kept (fail-open), mirroring _warn_if_heavy_leak's contract."""
    summary_with_large_number = "Doanh thu tháng 5 đạt 1500000 đồng."
    with patch.object(insight_module, "generate_insight_payload", _stub_insight(summary_with_large_number)), \
         patch.object(insight_module, "collect_insight_digit_allowlist", side_effect=RuntimeError("boom")):
        insight, _charts = _run(
            _resolve_postprocess_results(
                question=_DIGIT_GATE_QUESTION,
                sql="SELECT month, revenue FROM fact_sales_order",
                rows=_DIGIT_GATE_ROWS,
                columns=_DIGIT_GATE_COLUMNS,
                tables_used=_DIGIT_GATE_TABLES,
                planner={"strategy": "llm"},
            )
        )

    assert insight.summary == summary_with_large_number
