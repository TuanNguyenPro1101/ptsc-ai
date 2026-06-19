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
            date TEXT,
            revenue REAL,
            cost REAL,
            profit REAL
        );
        -- Q1 2024 data
        INSERT INTO fact_project_finance (project_id, date, revenue, cost, profit)
        VALUES ('P001', '2024-01-15', 1000000, 700000, 300000);
        INSERT INTO fact_project_finance (project_id, date, revenue, cost, profit)
        VALUES ('P001', '2024-02-15', 1200000, 800000, 400000);
        INSERT INTO fact_project_finance (project_id, date, revenue, cost, profit)
        VALUES ('P002', '2024-03-15', 500000, 400000, 100000);
        -- Q4 2023 data (previous period)
        INSERT INTO fact_project_finance (project_id, date, revenue, cost, profit)
        VALUES ('P001', '2023-10-15', 1500000, 900000, 600000);
        INSERT INTO fact_project_finance (project_id, date, revenue, cost, profit)
        VALUES ('P001', '2023-11-15', 1400000, 850000, 550000);
        INSERT INTO fact_project_finance (project_id, date, revenue, cost, profit)
        VALUES ('P002', '2023-12-15', 800000, 500000, 300000);
        -- Bad data for quality checks
        INSERT INTO fact_project_finance (project_id, date, revenue, cost, profit)
        VALUES ('P_ORPHAN', '2024-01-01', -50000, 100000, -150000);
        INSERT INTO fact_project_finance (project_id, date, revenue, cost, profit)
        VALUES ('P001', '2030-01-01', 100, 50, 50);
    """)
    conn.commit()
    conn.close()


@pytest.fixture
def heavy_db(tmp_path):
    db_path = str(tmp_path / "test_agents.db")
    _seed_heavy_industry_db(db_path)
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
             patch("artifact_store.get_current_user_id", return_value="agent:dq"), \
             patch("agents.data_quality.get_latest_committed_batch", return_value={"batch_id": "batch-123", "row_counts": {"fact_project_finance": 8}}):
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
        assert result["content"]["data_issues"]
        assert all("source_batch_id" in item for item in result["content"]["data_issues"])
        assert len(result.get("evidence", [])) > 0
        assert result.get("lineage") is not None

    def test_import_drop_is_emitted_as_data_issue(self, heavy_db):
        with patch("agents.data_quality.settings") as mock_settings, \
             patch("artifact_store.settings") as art_settings, \
             patch("artifact_store.get_current_org_id", return_value="test_org"), \
             patch("artifact_store.get_current_user_id", return_value="agent:dq"), \
             patch("agents.data_quality.get_latest_committed_batch", return_value={"batch_id": "batch-123", "row_counts": {"fact_project_finance": 8}}):
            mock_settings.DB_PATH = heavy_db
            mock_settings.DATA_CONNECTOR = "sqlite"
            mock_settings.DATABASE_URL = ""
            art_settings.DB_PATH = heavy_db
            art_settings.DATA_CONNECTOR = "sqlite"
            art_settings.DATABASE_URL = ""
            from artifact_store import create_artifact
            from agents.data_quality import run_and_create_artifact

            pending = create_artifact(
                type="data_health",
                tenant_id="test_org",
                created_by="agent:dq",
                status="pending",
                title="Data Health Report — heavy_industry",
                content_json={
                    "template": "heavy_industry",
                    "import_context": {
                        "source_batch_id": "batch-123",
                        "row_counts": {"fact_project_finance": 8},
                        "dropped_rows": [
                            {
                                "sheet": "fact_project_finance",
                                "fk_column": "project_id",
                                "target_table": "dim_project",
                                "count": 2,
                                "sample_values": ["P-MISSING"],
                            }
                        ],
                    },
                },
                generated_by_capability="orca.data.quality",
                model="deterministic",
                prompt_version="deterministic-v2",
            )
            result = run_and_create_artifact(
                db_path=heavy_db,
                tenant_id="test_org",
                artifact_id=pending.id,
            )

        import_drop_issues = [
            item for item in result["content"]["data_issues"]
            if item.get("scope", {}).get("field") == "project_id"
        ]
        assert import_drop_issues
        assert import_drop_issues[0]["sample_values"] == ["P-MISSING"]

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
        assert "revenue" in results["narrative"].lower() or "Revenue" in results["narrative"]

    def test_variance_matches_manual_sql(self, heavy_db):
        """Verify variance numbers match a manual SQL calculation."""
        conn = sqlite3.connect(heavy_db)
        # Q1 2024: P001(1000000+1200000) + P002(500000) = 2700000
        # Q4 2023: P001(1500000+1400000) + P002(800000) = 3700000
        # But our agent also picks up the bad data row (-50000) + future row (100) in Q1
        # Q1 2024 actual: 1000000 + 1200000 + 500000 + (-50000) = 2650000
        row = conn.execute(
            "SELECT SUM(revenue) FROM fact_project_finance WHERE date BETWEEN '2024-01-01' AND '2024-03-31'"
        ).fetchone()
        q1_actual = row[0]
        row = conn.execute(
            "SELECT SUM(revenue) FROM fact_project_finance WHERE date BETWEEN '2023-10-01' AND '2023-12-31'"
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
