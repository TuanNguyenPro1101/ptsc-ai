"""Semantic drift detection.

Compares current pipeline answers against a baseline using embedding similarity.
Detects when prompt changes, model updates, or code changes cause the system
to produce semantically different answers for the same questions.

Drift categories:
- STABLE: cosine distance < threshold (answer unchanged)
- DRIFT: cosine distance >= threshold (answer changed meaningfully)
- IMPROVEMENT: drift + new answer scores better on quality metrics
- REGRESSION: drift + new answer scores worse
"""

from __future__ import annotations

from eval.config import EvalConfig
from eval.runner import EvalResult


def run_drift_detection(config: EvalConfig) -> list[EvalResult]:
    """Compare current answers against semantic baseline."""
    raise NotImplementedError(
        "drift detection not yet implemented. "
        "Next step: embed baseline answers + current answers, "
        "compute cosine distance, flag drifts above threshold."
    )
