"""Tests for F-TRUST.1 — EvidencePackage response contract."""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import pytest
from schemas import EvidencePackage, EvidenceSource


# ---------------------------------------------------------------------------
# EvidencePackage.build() unit tests
# ---------------------------------------------------------------------------

def test_evidence_build_sql_path():
    pkg = EvidencePackage.build(
        sql="SELECT SUM(revenue) FROM fact_project_finance",
        question="Total revenue?",
        schema_version="1.0",
        cache_key_version="sql-v24-evidence",
        persona_id="cfo",
        source_tables=["fact_project_finance"],
    )
    assert pkg.sql_lineage == "SELECT SUM(revenue) FROM fact_project_finance"
    assert len(pkg.sources) == 1
    assert pkg.sources[0].name == "fact_project_finance"
    assert pkg.sources[0].type == "table"
    assert pkg.confidence == 1.0
    assert len(pkg.reproducibility_token) == 64  # SHA256 hex


def test_evidence_build_rag_path():
    chunks = [{"doc_id": "d1", "score": 0.9, "source_url": "https://example.com"}]
    pkg = EvidencePackage.build(
        sql=None,
        question="What does contract clause 5.2 say?",
        schema_version="",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=[],
        rag_chunks=chunks,
    )
    assert pkg.sql_lineage is None
    assert pkg.rag_chunks == chunks
    assert pkg.confidence == 0.7
    assert pkg.sources == []


def test_evidence_build_direct_path():
    pkg = EvidencePackage.build(
        sql=None,
        question="Hello",
        schema_version="",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=[],
    )
    assert pkg.confidence == 0.5
    assert pkg.rag_chunks is None


def test_evidence_reproducibility_token_is_deterministic():
    kwargs = dict(
        sql="SELECT 1",
        question="Q1",
        schema_version="1.0",
        cache_key_version="sql-v24-evidence",
        persona_id="analyst",
        source_tables=["fact_sales"],
    )
    t1 = EvidencePackage.build(**kwargs).reproducibility_token
    t2 = EvidencePackage.build(**kwargs).reproducibility_token
    assert t1 == t2


def test_evidence_token_changes_with_different_sql():
    base = dict(
        question="Q",
        schema_version="",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=[],
    )
    t1 = EvidencePackage.build(sql="SELECT 1", **base).reproducibility_token
    t2 = EvidencePackage.build(sql="SELECT 2", **base).reproducibility_token
    assert t1 != t2


def test_evidence_policy_status_fields():
    pkg = EvidencePackage.build(
        sql="SELECT * FROM dim_contract",
        question="Contracts?",
        schema_version="1.0",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=["dim_contract"],
        pii_masked=True,
        rbac_role="analyst",
        cache_layer="hit",
    )
    assert pkg.policy_status["pii_masked"] is True
    assert pkg.policy_status["rbac_role"] == "analyst"
    assert pkg.policy_status["cache_layer"] == "hit"
    assert "dim_contract" in pkg.policy_status["allowed_tables"]


def test_evidence_generated_at_is_iso():
    pkg = EvidencePackage.build(
        sql="SELECT 1",
        question="Test",
        schema_version="",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=[],
    )
    assert pkg.generated_at.endswith("Z")
    assert "T" in pkg.generated_at


def test_evidence_cache_key_version_stored():
    pkg = EvidencePackage.build(
        sql="SELECT 1",
        question="Test",
        schema_version="",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=[],
    )
    assert pkg.cache_key_version == "sql-v24-evidence"


def test_evidence_multiple_sources():
    pkg = EvidencePackage.build(
        sql="SELECT * FROM fact_contract_billing JOIN dim_contract ON ...",
        question="Billing gap?",
        schema_version="1.0",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=["fact_contract_billing", "dim_contract"],
    )
    names = {s.name for s in pkg.sources}
    assert names == {"fact_contract_billing", "dim_contract"}


# ---------------------------------------------------------------------------
# QueryResponse.evidence field integration
# ---------------------------------------------------------------------------

def test_query_response_has_evidence_field():
    from schemas import QueryResponse, InsightResponse
    qr = QueryResponse(
        query_id="qid-1",
        question="Test?",
        sql="SELECT 1",
        columns=["col"],
        rows=[{"col": 1}],
        charts=[],
        insight=InsightResponse(
            summary="ok", trends=[], anomalies=[], causes=[], actions=[],
            confidence=1.0, data_sources=[],
        ),
        entity_resolutions=[],
        cached=False,
        latency_ms=100,
    )
    # Default is None
    assert qr.evidence is None

    pkg = EvidencePackage.build(
        sql="SELECT 1",
        question="Test?",
        schema_version="",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=["fact_sales"],
    )
    qr2 = qr.model_copy(update={"evidence": pkg})
    assert qr2.evidence is not None
    assert qr2.evidence.cache_key_version == "sql-v24-evidence"


def test_evidence_package_serializes_to_dict():
    pkg = EvidencePackage.build(
        sql="SELECT 1",
        question="Test",
        schema_version="",
        cache_key_version="sql-v24-evidence",
        persona_id=None,
        source_tables=["fact_project_finance"],
    )
    d = pkg.model_dump()
    assert "reproducibility_token" in d
    assert "sources" in d
    assert d["sources"][0]["name"] == "fact_project_finance"
    assert "policy_status" in d
