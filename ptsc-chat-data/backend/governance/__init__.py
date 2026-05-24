"""ORCA Governance scaffold — policy engine and execution lineage types.

Enterprise buyers purchase governance, not chatbots. This module provides:
- Policy engine: declarative rules for what queries/actions are allowed per role
- Execution lineage: full trace from question → plan → SQL → result → insight
- Reproducibility: tokens that allow re-executing any past query identically
- Audit enrichment: structured metadata for compliance reporting

The query pipeline does not enforce this package yet; existing RBAC and audit
paths remain the runtime source of truth until governance integration lands.
"""

from governance.lineage import ExecutionLineage, build_lineage
from governance.policy import PolicyEngine, PolicyDecision

__all__ = [
    "ExecutionLineage",
    "PolicyEngine",
    "PolicyDecision",
    "build_lineage",
]
