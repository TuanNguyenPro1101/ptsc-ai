"""RBAC completeness evaluation.

Checks that row-level security filters are correctly applied for each role,
and that audit trails capture all query executions with full lineage.
"""

from __future__ import annotations

from eval.config import EvalConfig
from eval.runner import EvalResult


def run_rbac_eval(config: EvalConfig) -> list[EvalResult]:
    """Verify RBAC filter completeness and audit trail coverage."""
    raise NotImplementedError(
        "rbac_eval not yet implemented. "
        "Next step: for each role (admin/viewer/trial), run queries and verify "
        "row-level filters are applied + audit log entries are written."
    )
