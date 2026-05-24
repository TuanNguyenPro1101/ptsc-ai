"""Template schema coverage evaluation.

Verifies that SQL generated for a given template only references tables/columns
that exist in that template's schema. Detects cross-template leakage.
"""

from __future__ import annotations

from eval.config import EvalConfig
from eval.runner import EvalResult


def run_schema_coverage(config: EvalConfig) -> list[EvalResult]:
    """Verify SQL table usage stays within template boundaries."""
    raise NotImplementedError(
        "schema_coverage eval not yet implemented. "
        "Next step: load templates/*/schema.sql, parse table names, "
        "run planner for golden questions, verify SQL references only valid tables."
    )
