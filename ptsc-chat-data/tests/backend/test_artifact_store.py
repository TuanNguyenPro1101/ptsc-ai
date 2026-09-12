"""Tests for artifact_store — W1 Artifact System."""

from pathlib import Path
from unittest.mock import patch

import pytest

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from artifact_store import (
    archive_artifact,
    create_artifact,
    export_artifact_html,
    get_artifact,
    list_artifacts,
)


@pytest.fixture
def tmp_db(tmp_path):
    db_path = str(tmp_path / "test_artifacts.db")
    with patch("artifact_store.settings") as mock_settings:
        mock_settings.DB_PATH = db_path
        mock_settings.DATA_CONNECTOR = "sqlite"
        mock_settings.DATABASE_URL = ""
        yield db_path, mock_settings


def test_create_artifact_basic(tmp_db):
    db_path, mock_settings = tmp_db
    with patch("artifact_store.settings", mock_settings), \
         patch("artifact_store.get_current_org_id", return_value="tenant_a"), \
         patch("artifact_store.get_current_user_id", return_value="agent:test"):
        art = create_artifact(
            type="data_health",
            title="Test Health Report",
            summary="3 issues found",
            content_json={"findings": ["issue1", "issue2", "issue3"]},
            generated_by_capability="data_quality_review",
            model="deterministic",
            prompt_version="v1",
            evidence=[
                {"source_type": "sql", "source_ref": "SELECT 1", "citation": "row count", "confidence": 1.0},
            ],
            lineage={
                "query_id": "dq_test",
                "semantic_version": "v36",
                "dataset_version": "heavy_industry",
                "cache_key": "sql-v36",
                "prompt_version": "v1",
            },
        )
    assert art.id.startswith("art_")
    assert art.type == "data_health"
    assert art.title == "Test Health Report"
    assert art.status == "saved"
    assert art.tenant_id == "tenant_a"
    assert art.content == {"findings": ["issue1", "issue2", "issue3"]}
    assert len(art.evidence) == 1
    assert art.lineage["query_id"] == "dq_test"
    assert art.lineage["semantic_version"] == "v36"


def test_get_artifact_tenant_isolation(tmp_db):
    db_path, mock_settings = tmp_db
    # Create artifact for tenant_a
    with patch("artifact_store.settings", mock_settings), \
         patch("artifact_store.get_current_org_id", return_value="tenant_a"), \
         patch("artifact_store.get_current_user_id", return_value="agent"):
        art = create_artifact(type="investigation", title="TenantA Report")

    # Try to get from tenant_b — should return None
    with patch("artifact_store.settings", mock_settings), \
         patch("artifact_store.get_current_org_id", return_value="tenant_b"):
        result = get_artifact(art.id)
    assert result is None

    # Get from tenant_a — should succeed
    with patch("artifact_store.settings", mock_settings), \
         patch("artifact_store.get_current_org_id", return_value="tenant_a"):
        result = get_artifact(art.id)
    assert result is not None
    assert result.title == "TenantA Report"


def test_list_artifacts_type_filter(tmp_db):
    db_path, mock_settings = tmp_db
    with patch("artifact_store.settings", mock_settings), \
         patch("artifact_store.get_current_org_id", return_value="tenant_a"), \
         patch("artifact_store.get_current_user_id", return_value="agent"):
        create_artifact(type="data_health", title="Health 1")
        create_artifact(type="investigation", title="Invest 1")
        create_artifact(type="data_health", title="Health 2")

    with patch("artifact_store.settings", mock_settings), \
         patch("artifact_store.get_current_org_id", return_value="tenant_a"):
        all_arts = list_artifacts()
        health_arts = list_artifacts(type="data_health")
        invest_arts = list_artifacts(type="investigation")

    assert len(all_arts) == 3
    assert len(health_arts) == 2
    assert len(invest_arts) == 1


def test_archive_artifact(tmp_db):
    db_path, mock_settings = tmp_db
    with patch("artifact_store.settings", mock_settings), \
         patch("artifact_store.get_current_org_id", return_value="tenant_a"), \
         patch("artifact_store.get_current_user_id", return_value="agent"):
        art = create_artifact(type="data_health", title="To Archive")

    with patch("artifact_store.settings", mock_settings), \
         patch("artifact_store.get_current_org_id", return_value="tenant_a"):
        success = archive_artifact(art.id)
        assert success is True
        archived = get_artifact(art.id)
        assert archived.status == "archived"


def test_archive_wrong_tenant(tmp_db):
    db_path, mock_settings = tmp_db
    with patch("artifact_store.settings", mock_settings), \
         patch("artifact_store.get_current_org_id", return_value="tenant_a"), \
         patch("artifact_store.get_current_user_id", return_value="agent"):
        art = create_artifact(type="data_health", title="TenantA Only")

    with patch("artifact_store.settings", mock_settings), \
         patch("artifact_store.get_current_org_id", return_value="tenant_b"):
        success = archive_artifact(art.id)
        assert success is False


def test_export_artifact_html(tmp_db):
    db_path, mock_settings = tmp_db
    with patch("artifact_store.settings", mock_settings), \
         patch("artifact_store.get_current_org_id", return_value="tenant_a"), \
         patch("artifact_store.get_current_user_id", return_value="agent"):
        art = create_artifact(
            type="investigation",
            title="Revenue Investigation",
            summary="Revenue dropped 15%",
            content_json={
                "narrative": "Revenue declined significantly",
                "findings": ["Revenue down 15%", "Top contributor: Project X"],
                "recommendations": ["Review Project X budget"],
            },
            evidence=[
                {"source_type": "sql", "source_ref": "SELECT ...", "citation": "Variance query", "confidence": 1.0},
                {"source_type": "rag", "source_ref": "doc_abc", "citation": "Contract report", "confidence": 0.85},
            ],
            lineage={"query_id": "inv_test", "semantic_version": "v36", "dataset_version": "heavy", "cache_key": "v36", "prompt_version": "v1"},
        )

    with patch("artifact_store.settings", mock_settings), \
         patch("artifact_store.get_current_org_id", return_value="tenant_a"):
        html = export_artifact_html(art.id)

    assert html is not None
    assert "Revenue Investigation" in html
    assert "Revenue dropped 15%" in html
    assert "Revenue down 15%" in html
    assert "ORCA AI Platform" in html
    assert "Variance query" in html


def test_lineage_has_5_fields(tmp_db):
    db_path, mock_settings = tmp_db
    with patch("artifact_store.settings", mock_settings), \
         patch("artifact_store.get_current_org_id", return_value="tenant_a"), \
         patch("artifact_store.get_current_user_id", return_value="agent"):
        art = create_artifact(
            type="data_health",
            title="Lineage test",
            lineage={
                "query_id": "q1",
                "semantic_version": "v36",
                "dataset_version": "heavy_industry",
                "cache_key": "sql-v36-org-memory",
                "prompt_version": "deterministic-v1",
            },
        )

    with patch("artifact_store.settings", mock_settings), \
         patch("artifact_store.get_current_org_id", return_value="tenant_a"):
        fetched = get_artifact(art.id)

    assert fetched.lineage is not None
    assert set(fetched.lineage.keys()) == {"query_id", "semantic_version", "dataset_version", "cache_key", "prompt_version"}
    assert fetched.lineage["query_id"] == "q1"
    assert fetched.lineage["cache_key"] == "sql-v36-org-memory"


def test_export_escapes_tenant_authored_html(tmp_db):
    """Artifact titles, narratives and citations are tenant-authored. The export
    is opened as a document in the user's browser, so an unescaped <script> in
    any of them executes."""
    db_path, mock_settings = tmp_db
    with patch("artifact_store.settings", mock_settings), \
         patch("artifact_store.get_current_org_id", return_value="tenant_a"), \
         patch("artifact_store.get_current_user_id", return_value="agent"):
        art = create_artifact(
            type="investigation",
            title="<script>alert('title')</script>",
            summary="<img src=x onerror=alert('summary')>",
            content_json={
                "findings": ["<script>alert('finding')</script>"],
                "narrative": "<svg onload=alert('narrative')>",
                "recommendations": ["<iframe src=javascript:alert(1)>"],
            },
            evidence=[{
                "source_type": "sql",
                "source_ref": "SELECT 1",
                "citation": "<script>alert('citation')</script>",
                "confidence": 1.0,
            }],
            lineage={"snapshot": "<script>alert('lineage')</script>"},
        )
        html = export_artifact_html(art.id)

    assert html is not None
    for payload in ("title", "summary", "finding", "narrative", "citation", "lineage"):
        assert f"alert('{payload}')" not in html, payload
    # No tenant-authored tag survives as markup; the attributes stay as inert text.
    for tag in ("<script>", "<img", "<svg", "<iframe"):
        assert tag not in html, tag
    # The text is still present, just inert.
    assert "&lt;script&gt;" in html
