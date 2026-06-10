"""Feature-based answer confidence scoring.

Confidence is metadata only — it never changes SQL, rows, or any numeric
answer field. It replaces the hardcoded constants that previously lived in
``insight.py`` and ``_query_pipeline.py`` with a small, deterministic, and
testable scoring function.

The score is built from a base (driven by the planning strategy) plus a set
of additive adjustments keyed off pipeline features. Floors/ceilings clamp
the result into ``[0.0, 1.0]`` before band mapping.
"""

from __future__ import annotations

from dataclasses import dataclass, field

BAND_HIGH = 0.72
BAND_MEDIUM = 0.52


@dataclass
class ConfidenceResult:
    score: float  # 0.0–1.0
    band: str  # "high" | "medium" | "low"
    reasons: list[str] = field(default_factory=list)


def _band_for(score: float) -> str:
    if score >= BAND_HIGH:
        return "high"
    if score >= BAND_MEDIUM:
        return "medium"
    return "low"


def compute_confidence(features: dict) -> ConfidenceResult:
    """Compute a calibrated confidence score from pipeline features.

    All keys are optional with sensible defaults. The input dict is never
    mutated (answer invariance — confidence is pure metadata).
    """
    feats = features or {}
    reasons: list[str] = []

    strategy = feats.get("strategy")
    source_kind = feats.get("source_kind")
    row_count = feats.get("row_count")
    has_numeric_cols = feats.get("has_numeric_cols", True)
    has_data = feats.get("has_data", True)
    validator_passed = feats.get("validator_passed", True)
    ast_clean = feats.get("ast_clean", True)
    data_coverage = feats.get("data_coverage")
    decision_confidence = feats.get("decision_confidence")

    # Base score from planning strategy (highest signal).
    if strategy == "deterministic":
        score = 0.78
    else:
        # llm or unknown strategy
        score = 0.63

    # Source provenance: document-only answers are weaker than computed SQL.
    if source_kind == "document":
        score -= 0.12
        reasons.append("Câu trả lời dựa trên tài liệu, không phải số liệu tính toán.")
    elif source_kind == "fusion":
        score -= 0.03

    # Row count signals.
    if row_count is not None:
        if row_count == 0:
            score -= 0.25
            reasons.append("Truy vấn không trả về dòng dữ liệu nào.")
        elif row_count > 500:
            score -= 0.05
            reasons.append("Kết quả lớn bất thường (>500 dòng so với LIMIT mặc định).")

    # Measurable KPI present?
    if not has_numeric_cols:
        score -= 0.12
        reasons.append("Kết quả không có cột số để đo lường KPI.")

    # Validator / AST cleanliness.
    if not validator_passed:
        score -= 0.15
        reasons.append("SQL không vượt qua bộ kiểm tra allowlist.")
    if not ast_clean:
        score -= 0.15
        reasons.append("SQL không vượt qua kiểm tra cú pháp AST.")

    # Blend in an upstream decision-layer confidence if provided.
    if isinstance(decision_confidence, (int, float)):
        score = 0.7 * score + 0.3 * float(decision_confidence)

    # Clamp before applying hard floors/ceilings.
    score = max(0.0, min(1.0, score))

    # Data coverage hard rules.
    if data_coverage == "missing":
        reasons.append("Không có dữ liệu cho chỉ số yêu cầu trong schema hiện tại.")
        return ConfidenceResult(score=0.0, band=_band_for(0.0), reasons=reasons)

    # No data → floor at 0.40 (still a valid, if uninformative, answer).
    if not has_data and score > 0.40:
        score = 0.40
        if "Truy vấn không trả về dòng dữ liệu nào." not in reasons:
            reasons.append("Không có dữ liệu để phân tích.")

    score = round(max(0.0, min(1.0, score)), 4)
    return ConfidenceResult(score=score, band=_band_for(score), reasons=reasons)
