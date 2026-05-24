"""Hybrid fusion quality evaluation.

Checks that SQL+RAG fusion produces coherent narratives that:
1. Cite both data sources (SQL numbers + document passages)
2. Don't hallucinate numbers not in the SQL result
3. Properly attribute document citations
"""

from __future__ import annotations

from eval.config import EvalConfig
from eval.runner import EvalResult


def run_fusion_eval(config: EvalConfig) -> list[EvalResult]:
    """Evaluate hybrid fusion response quality."""
    raise NotImplementedError(
        "fusion_eval not yet implemented. "
        "Next step: run hybrid questions, check narrative cites SQL numbers "
        "and doc sources correctly, no hallucinated data."
    )
