import sqlite3
import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agents.investigation_decomposition import rank_drivers
from agents.investigation_evidence import gather_evidence
from agents.investigation import run_investigation


def _seed_heavy_db(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE orgs (
            org_id TEXT PRIMARY KEY,
            org_name TEXT NOT NULL,
            industry TEXT NOT NULL DEFAULT 'heavy_industry',
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT INTO orgs (org_id, org_name, industry)
        VALUES ('test_org', 'Test Corp', 'heavy_industry');

        CREATE TABLE fact_project_finance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id TEXT,
            period_date TEXT,
            revenue REAL,
            cost REAL,
            profit REAL
        );
        INSERT INTO fact_project_finance (project_id, period_date, revenue, cost, profit) VALUES
            ('P001', '2023-10-15', 1500, 900, 600),
            ('P002', '2023-11-15', 500, 300, 200),
            ('P001', '2024-01-15', 900, 500, 400),
            ('P002', '2024-02-15', 1700, 1000, 700);
        """
    )
    conn.commit()
    conn.close()


def test_rank_drivers_returns_top_members_for_period_delta() -> None:
    rows_by_sql = {
        "SELECT SUM(CASE WHEN \"period_date\" >= '2024-01-01' AND \"period_date\" < '2024-04-01' THEN \"revenue\" END) AS cur, SUM(CASE WHEN \"period_date\" >= '2023-10-01' AND \"period_date\" < '2024-01-01' THEN \"revenue\" END) AS prev FROM \"fact_project_finance\"": [
            {"cur": 2600, "prev": 2000}
        ],
        "SELECT \"project_id\" AS member, SUM(CASE WHEN \"period_date\" >= '2024-01-01' AND \"period_date\" < '2024-04-01' THEN \"revenue\" END) AS cur, SUM(CASE WHEN \"period_date\" >= '2023-10-01' AND \"period_date\" < '2024-01-01' THEN \"revenue\" END) AS prev FROM \"fact_project_finance\" GROUP BY \"project_id\"": [
            {"member": "P001", "cur": 900, "prev": 1500},
            {"member": "P002", "cur": 1700, "prev": 500},
        ],
    }

    drivers = rank_drivers(
        table="fact_project_finance",
        value_column="revenue",
        date_column="period_date",
        group_columns=("project_id",),
        period_current=("2024-01-01", "2024-04-01"),
        period_previous=("2023-10-01", "2024-01-01"),
        run_sql=lambda sql: rows_by_sql[sql],
    )

    assert [driver.member for driver in drivers] == ["P002", "P001"]
    assert drivers[0].contribution == 1200
    assert round(float(drivers[0].share_pct or 0), 1) == 200.0


def test_gather_evidence_labels_observed_inferred_and_unknown() -> None:
    driver = type(
        "Driver",
        (),
        {
            "member": "P001",
            "share_pct": 55.5,
            "evidence_sql": "SELECT ...",
        },
    )()

    bundle = gather_evidence(
        org_id="test_org",
        template="heavy_industry",
        metric_id="revenue",
        drivers=[driver],
        involved_tables=("fact_project_finance",),
        period_label="Q1 2024",
        data_health_findings=[
            {
                "id": "dq_1",
                "title": "Thiếu dữ liệu kỳ trước",
                "scope": {"table": "fact_project_finance"},
            }
        ],
        rag_search=lambda _query: [
            {"doc_id": "doc_1", "title": "Biên bản họp", "snippet": "Đề cập biến động doanh thu"}
        ],
    )

    classes = [item.evidence_class for item in bundle.items]
    assert "observed" in classes
    assert "unknown" in classes
    assert "inferred" in classes
    assert bundle.data_health_exclusions[0]["id"] == "dq_1"


def test_investigation_enrichment_failure_degrades_without_error(tmp_path) -> None:
    db_path = str(tmp_path / "investigation_enrichment.db")
    _seed_heavy_db(db_path)

    with patch("agents.investigation.settings") as mock_settings, patch(
        "agents.investigation.rank_drivers",
        side_effect=RuntimeError("driver enrichment failed"),
    ):
        mock_settings.DB_PATH = db_path
        mock_settings.DATA_CONNECTOR = "sqlite"
        mock_settings.DATABASE_URL = ""
        mock_settings.ENABLE_RAG = False

        result = run_investigation(
            metric="revenue",
            period="Q1 2024",
            db_path=db_path,
            tenant_id="test_org",
        )

    assert "error" not in result
    assert result["variance"]["current_value"] == 2600
    assert result["variance"]["previous_value"] == 2000
    assert result["degraded"] is True
    assert "driver enrichment failed" in result["degrade_reason"]
    assert result["contributors"], "baseline contributors must survive enrichment failure"


def test_investigation_adds_driver_decomposition_and_evidence_bundle(tmp_path) -> None:
    db_path = str(tmp_path / "investigation_enrichment_success.db")
    _seed_heavy_db(db_path)

    with patch("agents.investigation.settings") as mock_settings:
        mock_settings.DB_PATH = db_path
        mock_settings.DATA_CONNECTOR = "sqlite"
        mock_settings.DATABASE_URL = ""
        mock_settings.ENABLE_RAG = False

        result = run_investigation(
            metric="revenue",
            period="Q1 2024",
            db_path=db_path,
            tenant_id="test_org",
        )

    assert result["degraded"] is False
    assert result["driver_decomposition"]
    assert result["driver_decomposition"][0]["dimension"] == "project_id"
    assert result["evidence_bundle"]["items"]
