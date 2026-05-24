"""Policy engine skeleton — declarative governance rules.

Policies define what a role/user CAN and CANNOT do. They are evaluated
before query execution and can block, allow, or require approval.

Policy types:
- table_access: which tables a role can query
- column_mask: which columns are redacted for a role
- row_filter: automatic WHERE clause injection per role
- query_limit: max queries per time window
- data_export: whether raw data can be exported
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class PolicyAction(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"
    MASK = "mask"


@dataclass
class PolicyRule:
    """A single governance rule."""
    rule_id: str
    policy_type: str  # table_access | column_mask | row_filter | query_limit | data_export
    role: str  # "*" = all roles
    action: PolicyAction
    conditions: dict[str, Any] = field(default_factory=dict)
    # e.g. {"tables": ["fact_manpower"], "columns": ["salary"]}
    description: str = ""


@dataclass
class PolicyDecision:
    """Result of evaluating policies against a query context."""
    allowed: bool
    action: PolicyAction
    applied_rules: list[str] = field(default_factory=list)
    masked_columns: list[str] = field(default_factory=list)
    injected_filters: list[str] = field(default_factory=list)
    reason: str = ""


class PolicyEngine:
    """Evaluate governance policies against query context.

    Usage:
        engine = PolicyEngine(rules)
        decision = engine.evaluate(role="viewer", tables=["fact_manpower"], columns=["salary"])
        if not decision.allowed:
            raise PermissionError(decision.reason)
    """

    def __init__(self, rules: list[PolicyRule] | None = None):
        self._rules = rules or []

    def add_rule(self, rule: PolicyRule) -> None:
        self._rules.append(rule)

    def evaluate(
        self,
        *,
        role: str,
        tables: list[str] | None = None,
        columns: list[str] | None = None,
        org_id: str = "",
    ) -> PolicyDecision:
        """Evaluate all applicable rules for the given context."""
        applied: list[str] = []
        masked: list[str] = []
        filters: list[str] = []

        for rule in self._rules:
            if rule.role != "*" and rule.role != role:
                continue

            if rule.policy_type == "table_access" and tables:
                restricted = set(rule.conditions.get("tables", []))
                if restricted & set(tables):
                    if rule.action == PolicyAction.DENY:
                        return PolicyDecision(
                            allowed=False,
                            action=PolicyAction.DENY,
                            applied_rules=[rule.rule_id],
                            reason=f"Table access denied by policy {rule.rule_id}: {rule.description}",
                        )
                    applied.append(rule.rule_id)

            elif rule.policy_type == "column_mask" and columns:
                restricted = set(rule.conditions.get("columns", []))
                overlap = restricted & set(columns)
                if overlap:
                    masked.extend(overlap)
                    applied.append(rule.rule_id)

            elif rule.policy_type == "row_filter":
                filter_expr = rule.conditions.get("filter")
                if filter_expr:
                    filters.append(filter_expr)
                    applied.append(rule.rule_id)

        return PolicyDecision(
            allowed=True,
            action=PolicyAction.ALLOW,
            applied_rules=applied,
            masked_columns=list(set(masked)),
            injected_filters=filters,
        )
