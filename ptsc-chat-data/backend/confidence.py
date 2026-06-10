"""Feature-based answer confidence scoring.

Confidence is metadata only — it never changes SQL, rows, or any numeric
answer field. It replaces the hardcoded constants that previously lived in
``insight.py`` and ``_query_pipeline.py`` with a small, deterministic, and
testable scoring function.

The score is built from a base (driven by the planning strategy) plus a set
of additive adjustments keyed off pipeline features. Floors/ceilings clamp
the result into ``[0.0, 1.0]`` before band mapping.

T2 additions (Phase 2):
  - ``self_verify_passed``: True if the self-verify loop ran and found no anomaly.
  - ``abstained``: True if the pipeline decided to abstain (unanswerable question).
  - ``ast_enforced``: True if AST enforce mode was active for this query.
  When ``abstained=True`` the score is forced to the low band regardless of other
  features — an explicit abstain is more trustworthy than a confident wrong answer.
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

    T2 keys (optional):
      self_verify_passed (bool | None): result of self-verify sanity check.
          True → small boost. False → penalty. None / absent → neutral.
      abstained (bool): pipeline chose to abstain (unanswerable).
          Forces score to low band — explicit abstain must never be high/medium.
      ast_enforced (bool): AST enforcement was active for this query.
          Adds a small boost when clean (query passed a stricter gate).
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

    # T2 features
    self_verify_passed = feats.get("self_verify_passed")  # True / False / None
    abstained = bool(feats.get("abstained", False))
    ast_enforced = bool(feats.get("ast_enforced", False))

    # --- Abstain hard-override: forced to low band immediately. ---
    # An explicit abstain response is correct behaviour — it must not look
    # high-confidence to the user (that was the "over-confident-abstain" P1 finding).
    if abstained:
        reasons.append("Hệ thống không đủ dữ liệu để trả lời chắc chắn — đã từ chối trả lời.")
        return ConfidenceResult(score=0.30, band="low", reasons=reasons)

    # Base score from planning strategy (highest signal).
    if strategy == "deterministic":
        score = 0.78
    else:
        # llm or unknown strategy
        score = 0.63

    # AST enforce active + clean → small boost (query passed a stricter structural gate).
    if ast_enforced and ast_clean:
        score += 0.04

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

    # T2: self-verify result adjustment.
    if self_verify_passed is True:
        score += 0.05  # small boost: anomaly check ran and found nothing suspect
    elif self_verify_passed is False:
        score -= 0.10
        reasons.append("Kết quả tự kiểm tra phát hiện dữ liệu bất thường (đã thử lại).")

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
