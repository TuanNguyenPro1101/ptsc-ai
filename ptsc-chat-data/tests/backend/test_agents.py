"""Tests for W3 Data Quality agent and W4 Investigation agent."""

import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))


def _seed_heavy_industry_db(db_path: str):
    """Seed a minimal heavy_industry test DB for agents."""
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS orgs (
            org_id TEXT PRIMARY KEY,
            org_name TEXT NOT NULL,
            industry TEXT NOT NULL DEFAULT 'heavy_industry',
            plan TEXT NOT NULL DEFAULT 'trial',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT OR IGNORE INTO orgs (org_id, org_name, industry) VALUES ('test_org', 'Test Corp', 'heavy_industry');

        CREATE TABLE IF NOT EXISTS dim_project (
            project_id TEXT PRIMARY KEY,
            project_name TEXT NOT NULL
        );
        INSERT INTO dim_project VALUES ('P001', 'Project Alpha');
        INSERT INTO dim_project VALUES ('P002', 'Project Beta');

        CREATE TABLE IF NOT EXISTS dim_customer (
            customer_id TEXT PRIMARY KEY,
            customer_name TEXT NOT NULL
        );
        INSERT INTO dim_customer VALUES ('C001', 'Customer One');

        CREATE TABLE IF NOT EXISTS fact_project_finance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id TEXT,
            period_date TEXT,
            revenue REAL,
            cost REAL,
            profit REAL
        );
        -- Q1 2024 data
        INSERT INTO fact_project_finance (project_id, period_date, revenue, cost, profit)
        VALUES ('P001', '2024-01-15', 1000000, 700000, 300000);
        INSERT INTO fact_project_finance (project_id, period_date, revenue, cost, profit)
        VALUES ('P001', '2024-02-15', 1200000, 800000, 400000);
        INSERT INTO fact_project_finance (project_id, period_date, revenue, cost, profit)
        VALUES ('P002', '2024-03-15', 500000, 400000, 100000);
        -- Q4 2023 data (previous period)
        INSERT INTO fact_project_finance (project_id, period_date, revenue, cost, profit)
        VALUES ('P001', '2023-10-15', 1500000, 900000, 600000);
        INSERT INTO fact_project_finance (project_id, period_date, revenue, cost, profit)
        VALUES ('P001', '2023-11-15', 1400000, 850000, 550000);
        INSERT INTO fact_project_finance (project_id, period_date, revenue, cost, profit)
        VALUES ('P002', '2023-12-15', 800000, 500000, 300000);
        -- Bad data for quality checks
        INSERT INTO fact_project_finance (project_id, period_date, revenue, cost, profit)
        VALUES ('P_ORPHAN', '2024-01-01', -50000, 100000, -150000);
        INSERT INTO fact_project_finance (project_id, period_date, revenue, cost, profit)
        VALUES ('P001', '2030-01-01', 100, 50, 50);
    """)
    conn.commit()
    conn.close()


def _seed_mechanical_db(db_path: str):
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS orgs (
            org_id TEXT PRIMARY KEY,
            org_name TEXT NOT NULL,
            industry TEXT NOT NULL DEFAULT 'mechanical_manufacturing',
            plan TEXT NOT NULL DEFAULT 'trial',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT OR IGNORE INTO orgs (org_id, org_name, industry) VALUES ('mech_org', 'Mechanical Test', 'mechanical_manufacturing');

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
    """)
    conn.commit()
    conn.close()


def _seed_empty_org_db(db_path: str, *, org_id: str, industry: str):
    conn = sqlite3.connect(db_path)
    conn.executescript(f"""
        CREATE TABLE IF NOT EXISTS orgs (
            org_id TEXT PRIMARY KEY,
            org_name TEXT NOT NULL,
            industry TEXT NOT NULL DEFAULT '{industry}',
            plan TEXT NOT NULL DEFAULT 'trial',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT OR IGNORE INTO orgs (org_id, org_name, industry) VALUES ('{org_id}', 'Empty Org', '{industry}');
    """)
    conn.commit()
    conn.close()


def _seed_real_estate_amount_db(db_path: str, *, missing_amount: bool = False):
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS orgs (
            org_id TEXT PRIMARY KEY,
            org_name TEXT NOT NULL,
            industry TEXT NOT NULL DEFAULT 'real_estate_services',
            plan TEXT NOT NULL DEFAULT 'trial',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT OR IGNORE INTO orgs (org_id, org_name, industry) VALUES ('re_org', 'Real Estate Test', 'real_estate_services');
    """)
    if missing_amount:
        conn.executescript("""
            CREATE TABLE fact_revenue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                period_date TEXT NOT NULL,
                revenue_type TEXT NOT NULL DEFAULT 'service',
                cogs REAL
            );
        """)
        conn.execute(
            "INSERT INTO fact_revenue (period_date, revenue_type, cogs) VALUES ('2026-05-01', 'service', 200)"
        )
    else:
        conn.executescript("""
            CREATE TABLE fact_revenue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                period_date TEXT NOT NULL,
                amount REAL,
                revenue_type TEXT NOT NULL DEFAULT 'service',
                cogs REAL
            );
        """)
        conn.execute(
            "INSERT INTO fact_revenue (period_date, amount, revenue_type, cogs) VALUES ('2026-05-01', -500, 'service', 200)"
        )
    conn.commit()
    conn.close()


@pytest.fixture
def heavy_db(tmp_path):
    db_path = str(tmp_path / "test_agents.db")
    _seed_heavy_industry_db(db_path)
    return db_path


@pytest.fixture
def mechanical_db(tmp_path):
    db_path = str(tmp_path / "test_mechanical_agents.db")
    _seed_mechanical_db(db_path)
    return db_path


@pytest.fixture
def empty_real_estate_db(tmp_path):
    db_path = str(tmp_path / "empty_real_estate.db")
    _seed_empty_org_db(db_path, org_id="empty_re", industry="real_estate_services")
    return db_path


@pytest.fixture
def real_estate_amount_db(tmp_path):
    db_path = str(tmp_path / "real_estate_amount.db")
    _seed_real_estate_amount_db(db_path)
    return db_path


@pytest.fixture
def real_estate_missing_amount_db(tmp_path):
    db_path = str(tmp_path / "real_estate_missing_amount.db")
    _seed_real_estate_amount_db(db_path, missing_amount=True)
    return db_path


class TestDataQualityAgent:
    def test_run_basic_checks(self, heavy_db):
        with patch("agents.data_quality.settings") as mock_settings:
            mock_settings.DB_PATH = heavy_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            from agents.data_quality import run_data_quality_checks
            results = run_data_quality_checks(db_path=heavy_db, tenant_id="test_org")

        assert results["checks_run"] > 0
        assert results["template"] == "heavy_industry"
        assert isinstance(results["findings"], list)
        assert isinstance(results["evidence"], list)

    def test_detects_negative_revenue(self, heavy_db):
        with patch("agents.data_quality.settings") as mock_settings:
            mock_settings.DB_PATH = heavy_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            from agents.data_quality import run_data_quality_checks
            results = run_data_quality_checks(db_path=heavy_db, tenant_id="test_org")

        neg_findings = [f for f in results["findings"] if f.get("check") == "negative_revenue"]
        assert len(neg_findings) > 0

    def test_detects_future_dates(self, heavy_db):
        with patch("agents.data_quality.settings") as mock_settings:
            mock_settings.DB_PATH = heavy_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            from agents.data_quality import run_data_quality_checks
            results = run_data_quality_checks(db_path=heavy_db, tenant_id="test_org")

        future_findings = [f for f in results["findings"] if f.get("check") == "future_date"]
        assert len(future_findings) > 0

    def test_creates_artifact(self, heavy_db):
        with patch("agents.data_quality.settings") as mock_settings, \
             patch("artifact_store.settings") as art_settings, \
             patch("artifact_store.get_current_org_id", return_value="test_org"), \
             patch("artifact_store.get_current_user_id", return_value="agent:dq"):
            mock_settings.DB_PATH = heavy_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            art_settings.DB_PATH = heavy_db
            art_settings.DATA_CONNECTOR = "sqlite"
            art_settings.DATABASE_URL = ""
            from agents.data_quality import run_and_create_artifact
            result = run_and_create_artifact(db_path=heavy_db, tenant_id="test_org")

        assert result["type"] == "data_health"
        assert "Data Health Report" in result["title"]
        assert result["content"]["issues_found"] >= 0
        assert len(result.get("evidence", [])) > 0
        assert result.get("lineage") is not None

    def test_deterministic_no_llm(self, heavy_db):
        """Verify data quality agent does NOT call any LLM."""
        with patch("agents.data_quality.settings") as mock_settings:
            mock_settings.DB_PATH = heavy_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            # If LLM was called, it would fail because there's no OpenAI key
            from agents.data_quality import run_data_quality_checks
            results = run_data_quality_checks(db_path=heavy_db, tenant_id="test_org")
        # If we get here without error, no LLM was called
        assert results["checks_run"] > 0

    def test_empty_workspace_returns_insufficient_data_not_healthy(self, empty_real_estate_db):
        with patch("agents.data_quality.settings") as mock_settings, \
             patch("artifact_store.settings") as art_settings, \
             patch("artifact_store.get_current_org_id", return_value="empty_re"), \
             patch("artifact_store.get_current_user_id", return_value="agent:dq"):
            mock_settings.DB_PATH = empty_real_estate_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            art_settings.DB_PATH = empty_real_estate_db
            art_settings.DATA_CONNECTOR = "sqlite"
            art_settings.DATABASE_URL = ""
            from agents.data_quality import run_and_create_artifact
            result = run_and_create_artifact(
                db_path=empty_real_estate_db,
                tenant_id="empty_re",
                template_slug="real_estate_services",
            )

        assert result["type"] == "data_health"
        assert result["content"]["issues_found"] == 0
        assert result["content"]["checks_run"] == 0
        assert result["content"]["readiness_status"] == "insufficient_data"
        assert "chưa đủ dữ liệu" in str(result["summary"]).lower()

    def test_real_estate_kpi_sanity_uses_amount_alias(self, real_estate_amount_db):
        with patch("agents.data_quality.settings") as mock_settings:
            mock_settings.DB_PATH = real_estate_amount_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            from agents.data_quality import run_data_quality_checks
            results = run_data_quality_checks(
                db_path=real_estate_amount_db,
                tenant_id="re_org",
                template_slug="real_estate_services",
            )

        neg_findings = [f for f in results["findings"] if f.get("check") == "negative_revenue"]
        assert neg_findings
        assert results["skipped_checks"] == []

    def test_missing_kpi_column_reports_coverage_gap_honestly(self, real_estate_missing_amount_db):
        with patch("agents.data_quality.settings") as mock_settings:
            mock_settings.DB_PATH = real_estate_missing_amount_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            from agents.data_quality import run_data_quality_checks
            results = run_data_quality_checks(
                db_path=real_estate_missing_amount_db,
                tenant_id="re_org",
                template_slug="real_estate_services",
            )

        assert results["issues_found"] == 0
        assert results["readiness_status"] == "usable_with_warnings"
        assert results["coverage_status"] == "partial"
        assert any("doanh thu" in str(item.get("reason_vi") or "").lower() for item in results["skipped_checks"])


class TestInvestigationAgent:
    def test_run_investigation_heavy(self, heavy_db):
        with patch("agents.investigation.settings") as mock_settings:
            mock_settings.DB_PATH = heavy_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            mock_settings.ENABLE_RAG = False
            from agents.investigation import run_investigation
            results = run_investigation(metric="revenue", period="Q1 2024", db_path=heavy_db, tenant_id="test_org")

        assert "error" not in results
        assert results["metric"] == "revenue"
        assert results["variance"]["current_value"] > 0
        assert results["variance"]["previous_value"] > 0
        assert results["variance"]["percent_change"] != 0
        assert results["narrative"]
        assert "doanh thu" in results["narrative"].lower()

    def test_variance_matches_manual_sql(self, heavy_db):
        """Verify variance numbers match a manual SQL calculation."""
        conn = sqlite3.connect(heavy_db)
        # Q1 2024: P001(1000000+1200000) + P002(500000) = 2700000
        # Q4 2023: P001(1500000+1400000) + P002(800000) = 3700000
        # But our agent also picks up the bad data row (-50000) + future row (100) in Q1
        # Q1 2024 actual: 1000000 + 1200000 + 500000 + (-50000) = 2650000
        row = conn.execute(
            "SELECT SUM(revenue) FROM fact_project_finance WHERE period_date BETWEEN '2024-01-01' AND '2024-03-31'"
        ).fetchone()
        q1_actual = row[0]
        row = conn.execute(
            "SELECT SUM(revenue) FROM fact_project_finance WHERE period_date BETWEEN '2023-10-01' AND '2023-12-31'"
        ).fetchone()
        q4_actual = row[0]
        conn.close()

        with patch("agents.investigation.settings") as mock_settings:
            mock_settings.DB_PATH = heavy_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            mock_settings.ENABLE_RAG = False
            from agents.investigation import run_investigation
            results = run_investigation(metric="revenue", period="Q1 2024", db_path=heavy_db, tenant_id="test_org")

        assert results["variance"]["current_value"] == q1_actual
        assert results["variance"]["previous_value"] == q4_actual

    def test_investigation_accepts_vietnamese_quarter_format(self, heavy_db):
        with patch("agents.investigation.settings") as mock_settings:
            mock_settings.DB_PATH = heavy_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            mock_settings.ENABLE_RAG = False
            from agents.investigation import run_investigation
            result = run_investigation(metric="revenue", period="Quý 1 2024", db_path=heavy_db, tenant_id="test_org")

        assert "error" not in result
        assert result["variance"]["current_value"] > 0

    def test_investigation_abstains_on_unrecognized_period_instead_of_defaulting_to_now(self, heavy_db):
        with patch("agents.investigation.settings") as mock_settings:
            mock_settings.DB_PATH = heavy_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            mock_settings.ENABLE_RAG = False
            from agents.investigation import run_investigation
            result = run_investigation(metric="revenue", period="gần đây nha", db_path=heavy_db, tenant_id="test_org")

        assert result["error"] == "unrecognized_period"
        assert "định dạng kỳ" in result["message"].lower()

    def test_investigation_month_window_includes_february_29(self, heavy_db):
        conn = sqlite3.connect(heavy_db)
        conn.execute(
            "INSERT INTO fact_project_finance (project_id, period_date, revenue, cost, profit) VALUES (?, ?, ?, ?, ?)",
            ("P001", "2024-02-29", 290000.0, 100000.0, 190000.0),
        )
        conn.commit()
        conn.close()

        with patch("agents.investigation.settings") as mock_settings:
            mock_settings.DB_PATH = heavy_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            mock_settings.ENABLE_RAG = False
            from agents.investigation import run_investigation
            result = run_investigation(metric="revenue", period="02/2024", db_path=heavy_db, tenant_id="test_org")

        assert "error" not in result
        assert result["variance"]["current_value"] >= 290000.0

    def test_creates_artifact(self, heavy_db):
        with patch("agents.investigation.settings") as mock_settings, \
             patch("artifact_store.settings") as art_settings, \
             patch("artifact_store.get_current_org_id", return_value="test_org"), \
             patch("artifact_store.get_current_user_id", return_value="agent:inv"):
            mock_settings.DB_PATH = heavy_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            mock_settings.ENABLE_RAG = False
            art_settings.DB_PATH = heavy_db
            art_settings.DATA_CONNECTOR = "sqlite"
            art_settings.DATABASE_URL = ""
            from agents.investigation import run_and_create_artifact
            result = run_and_create_artifact(metric="revenue", period="Q1 2024", db_path=heavy_db, tenant_id="test_org")

        assert result["type"] == "investigation"
        assert "revenue" in result["title"].lower()
        assert result["content"]["narrative"]
        assert len(result["content"]["findings"]) > 0
        assert result.get("evidence")
        assert result.get("lineage")

    def test_no_decomposer_called(self, heavy_db):
        """Verify investigation does NOT use query decomposition."""
        with patch("agents.investigation.settings") as mock_settings:
            mock_settings.DB_PATH = heavy_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            mock_settings.ENABLE_RAG = False
            # decomposer import would fail if called, since it's not mocked
            from agents.investigation import run_investigation
            results = run_investigation(metric="revenue", period="Q1 2024", db_path=heavy_db, tenant_id="test_org")
        assert "error" not in results

    def test_top_contributors(self, heavy_db):
        with patch("agents.investigation.settings") as mock_settings:
            mock_settings.DB_PATH = heavy_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            mock_settings.ENABLE_RAG = False
            from agents.investigation import run_investigation
            results = run_investigation(metric="revenue", period="Q1 2024", db_path=heavy_db, tenant_id="test_org")

        # Should have contributors broken down by project_id
        assert len(results["contributors"]) > 0
        assert results["contributors"][0].get("dimension")
        assert results["contributors"][0].get("value")

    def test_mechanical_allowlist_abstains_for_unsupported_dashboard_metrics(self, mechanical_db):
        with patch("agents.investigation.settings") as mock_settings, \
             patch("artifact_store.create_artifact") as create_artifact:
            mock_settings.DB_PATH = mechanical_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            mock_settings.ENABLE_RAG = False
            from agents.investigation import run_and_create_artifact
            for metric in (
                "oee",
                "otd_pct",
                "gross_margin_by_sku",
                "defect_rate",
                "production_yield",
                "ar_days_outstanding",
                "inventory_on_hand_days",
            ):
                result = run_and_create_artifact(
                    metric=metric,
                    period="05/2026",
                    db_path=mechanical_db,
                    tenant_id="mech_org",
                    template_slug="mechanical_manufacturing",
                )
                assert result["error"] == "unsupported_metric"
                assert "chưa hỗ trợ" in result["message"].lower()
            create_artifact.assert_not_called()

    def test_mechanical_dashboard_card_metric_ids_stay_in_sync_with_investigation_allowlist(self):
        from agents.investigation import investigation_supported, resolve_investigation_metric_source
        from dashboard import _CARD_SPECS

        expected_supported = {"sales_revenue", "downtime_hours_by_reason"}
        for spec in _CARD_SPECS:
            metric_id = str(spec.get("metric_id") or "")
            if metric_id in expected_supported:
                assert investigation_supported("mechanical_manufacturing", metric_id) is True
                assert resolve_investigation_metric_source("mechanical_manufacturing", metric_id) is not None
            else:
                assert investigation_supported("mechanical_manufacturing", metric_id) is False
                assert resolve_investigation_metric_source("mechanical_manufacturing", metric_id) is None

    def test_investigation_abstains_when_current_window_has_no_contributing_rows(self, mechanical_db):
        conn = sqlite3.connect(mechanical_db)
        conn.execute("UPDATE fact_sales_order SET revenue = NULL WHERE order_id IN ('SO-CURR-1', 'SO-CURR-2')")
        conn.commit()
        conn.close()

        with patch("agents.investigation.settings") as mock_settings:
            mock_settings.DB_PATH = mechanical_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            mock_settings.ENABLE_RAG = False
            from agents.investigation import run_investigation
            result = run_investigation(
                metric="sales_revenue",
                period="05/2026",
                db_path=mechanical_db,
                tenant_id="mech_org",
                template_slug="mechanical_manufacturing",
            )

        assert result["error"] == "no_data"
        assert "chưa có dữ liệu" in result["message"].lower()

    def test_investigation_abstains_when_prior_window_has_no_baseline(self, mechanical_db):
        # Current window (May 2026) keeps its data; the prior window (April) loses its
        # only contributing row -> no baseline -> abstain, NOT a fabricated "giảm 0.0%".
        conn = sqlite3.connect(mechanical_db)
        conn.execute("UPDATE fact_sales_order SET revenue = NULL WHERE order_id = 'SO-PREV-1'")
        conn.commit()
        conn.close()

        with patch("agents.investigation.settings") as mock_settings:
            mock_settings.DB_PATH = mechanical_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            mock_settings.ENABLE_RAG = False
            from agents.investigation import run_and_create_artifact
            with patch("agents.investigation.create_artifact") as create_artifact:
                result = run_and_create_artifact(
                    metric="sales_revenue",
                    period="05/2026",
                    db_path=mechanical_db,
                    tenant_id="mech_org",
                    template_slug="mechanical_manufacturing",
                )

        assert result["error"] == "no_prior_baseline"
        assert "kỳ trước" in result["message"].lower()
        create_artifact.assert_not_called()

    def test_investigation_returns_numeric_variance_when_current_window_has_data(self, mechanical_db):
        with patch("agents.investigation.settings") as mock_settings:
            mock_settings.DB_PATH = mechanical_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            mock_settings.ENABLE_RAG = False
            from agents.investigation import run_investigation
            result = run_investigation(
                metric="sales_revenue",
                period="05/2026",
                db_path=mechanical_db,
                tenant_id="mech_org",
                template_slug="mechanical_manufacturing",
            )

        assert "error" not in result
        assert result["variance"]["current_value"] == pytest.approx(2400.0)
        assert result["variance"]["previous_value"] == pytest.approx(1200.0)
