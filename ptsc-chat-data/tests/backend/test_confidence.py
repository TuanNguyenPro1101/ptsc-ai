"""Unit tests for feature-based confidence scoring.

Confidence is metadata only — these tests pin the ordering invariants, band
mapping, degraded-reason surfacing, and answer-invariance (the scorer never
mutates its input nor the rows/sql/columns of an InsightResponse).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from confidence import compute_confidence
from schemas import InsightResponse


def _base(**overrides):
    feats = {
        "strategy": "llm",
        "has_data": True,
        "has_numeric_cols": True,
        "row_count": 5,
    }
    feats.update(overrides)
    return feats


def test_deterministic_beats_llm():
    det = compute_confidence(_base(strategy="deterministic")).score
    llm = compute_confidence(_base(strategy="llm")).score
    assert det > llm


def test_sql_beats_document_only():
    sql = compute_confidence(_base(source_kind="sql")).score
    doc = compute_confidence(_base(source_kind="document")).score
    assert sql > doc


def test_zero_rows_lowers_score():
    full = compute_confidence(_base(row_count=5)).score
    empty = compute_confidence(_base(row_count=0)).score
    assert empty < full


def test_ast_unclean_lowers_score():
    clean = compute_confidence(_base(ast_clean=True)).score
    dirty = compute_confidence(_base(ast_clean=False)).score
    assert dirty < clean


def test_validator_failure_lowers_score():
    ok = compute_confidence(_base(validator_passed=True)).score
    bad = compute_confidence(_base(validator_passed=False)).score
    assert bad < ok


def test_data_coverage_missing_is_zero():
    assert compute_confidence({"data_coverage": "missing"}).score == 0.0
    # Even with otherwise-strong features, missing coverage floors to 0.
    strong = compute_confidence(
        _base(strategy="deterministic", data_coverage="missing")
    )
    assert strong.score == 0.0
    assert strong.band == "low"


def test_band_mapping():
    assert compute_confidence({"strategy": "deterministic"}).band == "high"
    assert compute_confidence({"strategy": "llm"}).band == "medium"
    low = compute_confidence(_base(strategy="llm", source_kind="document"))
    assert low.band == "low"


def test_band_boundaries():
    # >= 0.72 -> high, >= 0.52 -> medium, else low.
    assert compute_confidence({"decision_confidence": None, "strategy": "deterministic"}).band == "high"
    # A degraded score lands in low.
    assert compute_confidence({"strategy": "llm", "row_count": 0}).band == "low"


def test_reasons_nonempty_when_degraded():
    degraded = compute_confidence(_base(row_count=0, ast_clean=False))
    assert degraded.reasons  # non-empty
    healthy = compute_confidence(_base(strategy="deterministic"))
    assert healthy.reasons == []


def test_input_dict_not_mutated():
    feats = _base(strategy="deterministic", source_kind="sql")
    snapshot = dict(feats)
    compute_confidence(feats)
    assert feats == snapshot


def test_score_clamped_to_unit_interval():
    for feats in (
        _base(strategy="deterministic"),
        _base(strategy="llm", source_kind="document", row_count=0, ast_clean=False, validator_passed=False),
        {"data_coverage": "missing"},
        {"decision_confidence": 1.0, "strategy": "deterministic"},
    ):
        score = compute_confidence(feats).score
        assert 0.0 <= score <= 1.0


def test_confidence_is_pure_metadata_on_insight_response():
    """Confidence must not affect rows/sql/columns — it is a separate field."""
    rows = [{"name": "A", "revenue": 100.0}]
    base = InsightResponse(
        summary="s",
        trends=[],
        anomalies=[],
        causes=[],
        actions=[],
        confidence=0.5,
        data_sources=["fact_sales"],
    )
    patched_score = compute_confidence(
        {"strategy": "deterministic", "has_data": True, "has_numeric_cols": True, "row_count": len(rows)}
    ).score
    patched = InsightResponse(**{**base.model_dump(), "confidence": patched_score})
    # Only confidence changed; every other field is identical.
    assert patched.confidence == patched_score
    assert patched.confidence != base.confidence
    base_dump = base.model_dump()
    patched_dump = patched.model_dump()
    base_dump.pop("confidence")
    patched_dump.pop("confidence")
    assert base_dump == patched_dump
