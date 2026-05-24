"""Execution lineage — full provenance chain from question to response.

Every query produces a lineage record that captures:
- Input: question, user context, session state
- Planning: intent classification, planner output, strategy chosen
- Execution: SQL generated, tables used, row count, duration
- Output: insight generated, charts recommended, evidence token
- Governance: policies applied, RBAC filters, PII masking

This enables:
- Full audit trail for compliance
- Reproducibility (re-run any past query with identical context)
- Root-cause analysis when answers are wrong
- Cost attribution per query
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass
class ExecutionLineage:
    """Complete provenance record for a single query execution."""

    # Identity
    query_id: str = ""
    trace_id: str = ""
    timestamp: str = ""

    # Input
    question: str = ""
    session_id: str = ""
    user_id: str = ""
    org_id: str = ""
    role: str = ""
    template: str = ""

    # Classification
    request_intent: str = ""
    intent_confidence: float = 0.0
    intent_method: str = ""  # "regex" | "llm" | "hybrid"

    # Planning
    planner_intent: str = ""
    planner_strategy: str = ""  # "deterministic" | "llm"
    planner_complexity: str = ""
    planner_kpis: list[str] = field(default_factory=list)

    # SQL Generation
    sql: str = ""
    sql_method: str = ""  # "deterministic_template" | "llm_generated" | "cached"
    tables_used: list[str] = field(default_factory=list)
    correction_attempts: int = 0

    # Execution
    row_count: int = 0
    execution_ms: int = 0
    cache_hit: bool = False

    # Governance
    rbac_filters: list[str] = field(default_factory=list)
    policies_applied: list[str] = field(default_factory=list)
    pii_masked: bool = False
    columns_masked: list[str] = field(default_factory=list)

    # Output
    insight_generated: bool = False
    charts_generated: int = 0
    response_type: str = ""  # "analytics" | "rag" | "hybrid" | "direct"
    evidence_token: str = ""

    # Cost
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    llm_calls: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v or v == 0}


def build_lineage(
    *,
    query_id: str,
    trace_id: str = "",
    question: str = "",
    access_context: dict[str, Any] | None = None,
    request_intent: Any = None,
    planner: Any = None,
    sql: str = "",
    tables_used: list[str] | None = None,
    row_count: int = 0,
    execution_ms: int = 0,
    cache_hit: bool = False,
    rbac_filters: list[str] | None = None,
    evidence_token: str = "",
    response_type: str = "",
    observability: dict[str, Any] | None = None,
) -> ExecutionLineage:
    """Build a lineage record from pipeline execution artifacts."""
    ctx = access_context or {}
    obs = observability or {}

    lineage = ExecutionLineage(
        query_id=query_id,
        trace_id=trace_id,
        timestamp=datetime.now(timezone.utc).isoformat(),
        question=question,
        user_id=str(ctx.get("user_id", "")),
        org_id=str(ctx.get("org_id", "")),
        role=str(ctx.get("role", "")),
        template=str(ctx.get("template", "")),
        sql=sql,
        tables_used=tables_used or [],
        row_count=row_count,
        execution_ms=execution_ms,
        cache_hit=cache_hit,
        rbac_filters=rbac_filters or [],
        evidence_token=evidence_token,
        response_type=response_type,
    )

    # Enrich from request_intent
    if request_intent:
        lineage.request_intent = str(getattr(request_intent, "request_intent", ""))
        lineage.intent_confidence = float(getattr(request_intent, "confidence", 0.0))
        reason = str(getattr(request_intent, "reason", ""))
        lineage.intent_method = "llm" if reason.startswith("llm:") else "regex"

    # Enrich from planner
    if planner and isinstance(planner, dict):
        lineage.planner_intent = str(planner.get("intent", ""))
        lineage.planner_strategy = str(planner.get("strategy", ""))
        lineage.planner_complexity = str(planner.get("complexity", ""))
        lineage.planner_kpis = list(planner.get("kpis", []))

    # Enrich from observability
    if obs:
        stages = obs.get("stages", {})
        for stage_data in stages.values() if isinstance(stages, dict) else []:
            if isinstance(stage_data, dict):
                lineage.total_tokens += int(stage_data.get("total_tokens", 0))
                lineage.estimated_cost_usd += float(stage_data.get("estimated_cost_usd", 0.0))
                lineage.llm_calls += int(stage_data.get("llm_calls", 0))

    return lineage
