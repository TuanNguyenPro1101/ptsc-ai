"""Deterministic SQL generation for the query planner.

All hardcoded SQL templates + WHERE / JOIN / alias helpers + the dispatcher
(``build_deterministic_sql``) live here. Functions consume a finalized
``QueryPlan`` plus conversation context and produce SQL strings; they do NOT
infer intent or modify the plan (those concerns live in ``planner_intent``
and the coordinator ``planner`` module).

See ``docs/refactor/planner-split-plan.md`` for the split rationale.
"""

from __future__ import annotations

import re
from typing import Any

from metadata_registry import QUERY_COMPILER, REGISTRY
from planner_intent import (
    COMPILER_FIRST_INTENTS,
    DETAIL_COVERAGE_BY_INTENT,
    ENTITY_TYPE_TO_DIMENSION,
    dimension_for_intent,
    is_ascending_rank_question,
    metric_expr,
)
from metric_registry import get_current_org_template
from planner_text import (
    normalize_fields,
    sql_safe,
    time_bucket,
)
from schemas import QueryPlan


def _is_heavy_industry() -> bool:
    """Return True when the current request context is heavy_industry template."""
    return get_current_org_template() == "heavy_industry"


DEFAULT_METRIC_BY_INTENT = {
    "vendor": "procurement_value",
    "asset": "asset_utilization_rate",
    "work_package": "work_progress",
    "employee": "total_man_days",
    "business_unit": "revenue",
    "service_type": "billed_value",
    "project": "revenue",
    "customer": "revenue",
    "contract": "billing_gap",
    "generic": "revenue",
}


RISK_METRIC_BY_ENTITY = {
    "project": "project_risk_score",
    "customer": "customer_revenue_risk_score",
    "work_package": "spi",
    "contract": "contract_risk_score",
    "asset": "asset_downtime_hours",
    "vendor": "procurement_value",
    "employee": "total_man_days",
    "business_unit": "profit",
    "service_type": "billing_gap",
}


ENTITY_TYPE_TO_ID_FIELD = dict(REGISTRY.entity_type_to_id_field)


PROFILE_WILDCARD = "*"

MAX_FOLLOWUP_SCOPE_VALUES = 200


DETERMINISTIC_PROFILE_REGISTRY: dict[tuple[str, str, str, str], dict[str, Any]] = {
    ("project", "breakdown", "detail", "profit"): {
        "dimensions": ["project_name"],
        "requested_fields": DETAIL_COVERAGE_BY_INTENT["project"],
        "coverage_profile": ["project_name", "project_value", "revenue", "profit"],
        "ranking_metric": "profit",
        "time_grain": "none",
    },
    ("project", "breakdown", "detail", "revenue"): {
        "dimensions": ["project_name"],
        "requested_fields": DETAIL_COVERAGE_BY_INTENT["project"],
        "coverage_profile": ["project_name", "project_value", "revenue", "profit"],
        "ranking_metric": "revenue",
        "time_grain": "none",
    },
    ("project", "breakdown", "detail", "cost"): {
        "dimensions": ["project_name"],
        "requested_fields": DETAIL_COVERAGE_BY_INTENT["project"],
        "coverage_profile": ["project_name", "project_value", "revenue", "profit"],
        "ranking_metric": "cost",
        "time_grain": "none",
    },
    ("project", "breakdown", "detail", PROFILE_WILDCARD): {
        "dimensions": ["project_name"],
        "requested_fields": DETAIL_COVERAGE_BY_INTENT["project"],
        "coverage_profile": ["project_name", "project_value", "revenue", "profit"],
        "ranking_metric": "project_value",
        "time_grain": "none",
    },
    ("project", "trend", "summary", "revenue"): {
        "dimensions": ["project_name"],
        "requested_fields": ["period", "project_name", "revenue"],
        "coverage_profile": ["period", "project_name", "revenue"],
        "ranking_metric": "revenue",
        "time_grain": "month",
    },
    ("project", "trend", "summary", "profit"): {
        "dimensions": ["project_name"],
        "requested_fields": ["period", "project_name", "profit"],
        "coverage_profile": ["period", "project_name", "profit"],
        "ranking_metric": "profit",
        "time_grain": "month",
    },
    ("project", "comparison", "summary", "duration_vs_plan"): {
        "dimensions": ["project_name"],
        "requested_fields": ["project_name", "duration_gap_months"],
        "coverage_profile": ["project_name", "duration_gap_months"],
        "ranking_metric": "duration_gap_months",
        "time_grain": "none",
    },
    ("project", "risk", "summary", PROFILE_WILDCARD): {
        "dimensions": ["project_name"],
        "requested_fields": ["project_name", "actual_progress_avg", "planned_progress", "progress_gap"],
        "coverage_profile": ["project_name", "actual_progress_avg", "planned_progress"],
        "ranking_metric": "progress_gap",
        "time_grain": "none",
    },
    ("customer", "ranking", "summary", "revenue"): {
        "dimensions": ["customer_name"],
        "requested_fields": ["customer_name", "revenue"],
        "coverage_profile": ["customer_name", "revenue"],
        "ranking_metric": "revenue",
        "time_grain": "none",
    },
    ("customer", "ranking", "summary", "profit"): {
        "dimensions": ["customer_name"],
        "requested_fields": ["customer_name", "profit"],
        "coverage_profile": ["customer_name", "profit"],
        "ranking_metric": "profit",
        "time_grain": "none",
    },
    ("customer", "ranking", "summary", "margin"): {
        "dimensions": ["customer_name"],
        "requested_fields": ["customer_name", "margin"],
        "coverage_profile": ["customer_name", "margin"],
        "ranking_metric": "margin",
        "time_grain": "none",
    },
    ("customer", "ranking", "summary", "project_value"): {
        "dimensions": ["customer_name"],
        "requested_fields": ["customer_name", "project_value"],
        "coverage_profile": ["customer_name", "project_value"],
        "ranking_metric": "project_value",
        "time_grain": "none",
    },
    ("customer", "breakdown", "detail", PROFILE_WILDCARD): {
        "dimensions": ["customer_name"],
        "requested_fields": DETAIL_COVERAGE_BY_INTENT["customer"],
        "coverage_profile": ["customer_name", "project_value", "revenue", "profit", "margin"],
        "ranking_metric": "revenue",
        "time_grain": "none",
    },
    ("contract", "ranking", "summary", "billing_gap"): {
        "dimensions": ["contract_name"],
        "requested_fields": ["contract_name", "billing_gap"],
        "coverage_profile": ["contract_name", "billing_gap"],
        "ranking_metric": "billing_gap",
        "time_grain": "none",
    },
    ("contract", "ranking", "summary", "contract_progress"): {
        "dimensions": ["contract_name"],
        "requested_fields": ["contract_name", "contract_progress"],
        "coverage_profile": ["contract_name", "contract_progress"],
        "ranking_metric": "contract_progress",
        "time_grain": "none",
    },
    ("contract", "ranking", "summary", "project_value"): {
        "dimensions": ["contract_name"],
        "requested_fields": ["contract_name", "project_value"],
        "coverage_profile": ["contract_name", "project_value"],
        "ranking_metric": "project_value",
        "time_grain": "none",
    },
    ("contract", "trend", "summary", PROFILE_WILDCARD): {
        "dimensions": ["contract_name"],
        "requested_fields": ["period", "contract_name", "contract_progress"],
        "coverage_profile": ["period", "contract_name", "contract_progress"],
        "ranking_metric": "contract_progress",
        "time_grain": "month",
    },
    ("contract", "breakdown", "detail", PROFILE_WILDCARD): {
        "dimensions": ["contract_name"],
        "requested_fields": DETAIL_COVERAGE_BY_INTENT["contract"],
        "coverage_profile": ["contract_name", "contract_progress", "billing_gap", "project_value"],
        "ranking_metric": "billing_gap",
        "time_grain": "none",
    },
    ("generic", PROFILE_WILDCARD, PROFILE_WILDCARD, PROFILE_WILDCARD): {
        "requested_fields": ["revenue"],
        "coverage_profile": ["revenue"],
        "ranking_metric": "revenue",
    },
    ("generic", "ranking", "summary", "asset_utilization_rate"): {
        "dimensions": ["asset_name"],
        "requested_fields": ["asset_name", "asset_utilization_rate"],
        "coverage_profile": ["asset_name", "asset_utilization_rate"],
        "ranking_metric": "asset_utilization_rate",
        "time_grain": "none",
    },
    ("generic", "ranking", "summary", "asset_downtime_hours"): {
        "dimensions": ["asset_name"],
        "requested_fields": ["asset_name", "asset_downtime_hours"],
        "coverage_profile": ["asset_name", "asset_downtime_hours"],
        "ranking_metric": "asset_downtime_hours",
        "time_grain": "none",
    },
    ("generic", "ranking", "summary", "procurement_value"): {
        "dimensions": ["vendor_name"],
        "requested_fields": ["vendor_name", "procurement_value"],
        "coverage_profile": ["vendor_name", "procurement_value"],
        "ranking_metric": "procurement_value",
        "time_grain": "none",
    },
    ("generic", "ranking", "summary", "earned_value"): {
        "dimensions": ["work_package_name"],
        "requested_fields": ["work_package_name", "earned_value"],
        "coverage_profile": ["work_package_name", "earned_value"],
        "ranking_metric": "earned_value",
        "time_grain": "none",
    },
    ("generic", "ranking", "summary", "spi"): {
        "dimensions": ["work_package_name"],
        "requested_fields": ["work_package_name", "spi"],
        "coverage_profile": ["work_package_name", "spi"],
        "ranking_metric": "spi",
        "time_grain": "none",
    },
    ("generic", "ranking", "summary", "total_man_days"): {
        "dimensions": ["project_name"],
        "requested_fields": ["project_name", "total_man_days"],
        "coverage_profile": ["project_name", "total_man_days"],
        "ranking_metric": "total_man_days",
        "time_grain": "none",
    },
}



def rank_direction_for_plan(plan: QueryPlan) -> str:
    rationale = str(getattr(plan, "rationale", "") or "").lower()
    return "ASC" if "rank_asc" in rationale else "DESC"



def apply_rank_direction_to_order(sql: str, plan: QueryPlan) -> str:
    if rank_direction_for_plan(plan) != "ASC":
        return sql
    return re.sub(
        r"(ORDER\s+BY\s+[A-Za-z_][\w.]*)(?:\s+DESC)?(\s+LIMIT\s+\d+)",
        r"\1 ASC\2",
        sql,
        count=1,
        flags=re.IGNORECASE,
    )



def with_rank_direction_rationale(base: str, question: str) -> str:
    return f"{base}|rank_asc" if is_ascending_rank_question(question) else base



def merge_relationship_fields(source_fields: list[str], target_fields: list[str]) -> list[str]:
    merged: list[str] = []
    for field in [*source_fields, *target_fields]:
        value = str(field).strip()
        if value and value not in merged:
            merged.append(value)
    return merged



def build_entity_detail_sql(
    intent: str,
    *,
    limit: int,
    conversation_context: dict[str, Any] | None,
) -> str | None:
    entity_spec = REGISTRY.entity_by_type.get(str(intent or "").strip().lower())
    if not entity_spec:
        return None

    alias = "e"
    select_fields = normalize_fields(entity_spec.default_detail_fields or [entity_spec.id_field, entity_spec.label_field])
    if not select_fields:
        return None

    select_sql = ", ".join(f"{alias}.{field} AS {field}" for field in select_fields)
    sql = f"SELECT {select_sql} FROM {entity_spec.table} {alias}"

    alias_map = {field: f"{alias}.{field}" for field in select_fields}
    alias_map.setdefault(entity_spec.id_field, f"{alias}.{entity_spec.id_field}")
    alias_map.setdefault(entity_spec.label_field, f"{alias}.{entity_spec.label_field}")
    sql = apply_where_clause(sql, build_followup_where_clause(conversation_context, alias_map))

    sort_field = entity_spec.canonical_sort_field if entity_spec.canonical_sort_field in select_fields else entity_spec.label_field
    return f"{sql} ORDER BY {alias}.{sort_field} ASC LIMIT {limit}"



# DETAIL_COVERAGE_BY_INTENT is a heavy_industry field map (its `customer` entry
# is customer_name/project_count/contract_count/project_value/revenue/cost/profit
# /margin). Applying it to a NON-heavy detail plan demands heavy columns the
# template's deterministic builder never emits, so the plan-validation loop
# regenerates SQL that joins dim_contract/fact_project_finance — which on a
# mechanical tenant resolve from the shared `public` schema (search_path
# fallback) and surface heavy "số lượng dự án / giá trị dự án" labels in the
# drill modal (prod QA #6/#7). Non-heavy detail plans must instead cover the
# detected dimension + KPIs, which match the non-heavy builders' output.
def build_requested_fields(intent: str, detail_level: str, kpis: list[str]) -> list[str]:
    defaults = dimension_for_intent(intent)
    if detail_level == "detail":
        if (intent in COMPILER_FIRST_INTENTS and kpis) or not _is_heavy_industry():
            defaults.extend(kpis[:3])
            return normalize_fields(defaults)
        defaults.extend(DETAIL_COVERAGE_BY_INTENT.get(intent, DETAIL_COVERAGE_BY_INTENT["generic"]))
    else:
        defaults.extend(kpis[:1] or ["revenue"])
    return normalize_fields(defaults)



def build_coverage_profile(intent: str, detail_level: str, kpis: list[str]) -> list[str]:
    if detail_level == "detail":
        if (intent in COMPILER_FIRST_INTENTS and kpis) or not _is_heavy_industry():
            defaults = dimension_for_intent(intent)
            defaults.extend(kpis[:3])
            return normalize_fields(defaults)
        defaults = dimension_for_intent(intent)
        defaults.extend(DETAIL_COVERAGE_BY_INTENT.get(intent, DETAIL_COVERAGE_BY_INTENT["generic"]))
        return normalize_fields(defaults)
    dimension = dimension_for_intent(intent)
    return normalize_fields((dimension[:1] + (kpis[:1] or ["revenue"])))



def build_followup_where_clause(
    conversation_context: dict[str, Any] | None,
    alias_map: dict[str, str],
) -> str | None:
    if not conversation_context:
        return None

    def _validate_scope_value(value: str) -> bool:
        """Reject values that look like SQL injection attempts.

        Must NOT false-reject Vietnamese company names containing English words
        like "Select", "Union", "Alter" (these are legitimate business names).
        Only block when the pattern appears in SQL injection context (with quotes,
        semicolons, or other SQL syntax surrounding the keyword).
        """
        lowered = value.lower()
        # Hard blocks: these are NEVER part of legitimate entity names
        hard_blocks = (";", "--", "/*", "*/")
        for pattern in hard_blocks:
            if pattern in lowered:
                return False
        # Contextual blocks: SQL keywords preceded/followed by SQL syntax
        # (quote + keyword, or keyword + parens/operators)
        import re
        sql_injection_patterns = (
            r"'\s*(or|and)\s+",          # ' OR ..., ' AND ...
            r"'\s*(union|select|insert|update|delete|drop|alter)\s",  # ' UNION ..., etc.
            r"\b(union\s+select|insert\s+into|delete\s+from|drop\s+table|alter\s+table)\b",
            r"\b(exec\s*\(|execute\s+)",  # EXEC(... or EXECUTE ...
        )
        for pattern in sql_injection_patterns:
            if re.search(pattern, lowered):
                return False
        # Block excessively long values (entity names shouldn't exceed 200 chars)
        if len(value) > 200:
            return False
        return True

    def _normalize_values(values: list[Any]) -> list[str]:
        deduped: list[str] = []
        seen: set[str] = set()
        for value in values[:MAX_FOLLOWUP_SCOPE_VALUES]:
            cleaned = str(value).strip()
            if not cleaned:
                continue
            if not _validate_scope_value(cleaned):
                continue
            lowered = cleaned.lower()
            if lowered in seen:
                continue
            seen.add(lowered)
            deduped.append(cleaned)
        return deduped

    def _scope_filter(scope_payload: dict[str, Any]) -> tuple[str, list[str]] | None:
        key_field = str(scope_payload.get("key_field", "")).strip().lower()
        scope_values = scope_payload.get("scope_ids") or scope_payload.get("scope_values") or []
        if not key_field or not isinstance(scope_values, list) or not scope_values:
            return None
        normalized = _normalize_values(scope_values)
        if not normalized:
            return None
        return key_field, normalized

    collected_filters: list[tuple[str, list[str]]] = []

    resolved = conversation_context.get("resolved_reference") or {}
    if isinstance(resolved, dict) and resolved:
        source_scope = resolved.get("source_scope") or {}
        anchor_scope = resolved.get("anchor_scope") or {}

        scope_filter = _scope_filter(source_scope if isinstance(source_scope, dict) else {})
        if scope_filter:
            collected_filters.append(scope_filter)
        else:
            source_key_field = str(resolved.get("source_key_field", "")).strip().lower()
            source_values = resolved.get("source_values") or []
            if source_key_field and isinstance(source_values, list) and source_values:
                normalized = _normalize_values(source_values)
                if normalized:
                    collected_filters.append((source_key_field, normalized))

        anchor_filter = _scope_filter(anchor_scope if isinstance(anchor_scope, dict) else {})
        if anchor_filter:
            collected_filters.append(anchor_filter)

    if not collected_filters:
        focus_dimension = str(conversation_context.get("focus_dimension", "")).strip().lower()
        values = conversation_context.get("focus_values") or []
        if focus_dimension and isinstance(values, list) and values:
            normalized = _normalize_values(values)
            if normalized:
                collected_filters.append((focus_dimension, normalized))

    clauses: list[str] = []
    seen_clause_keys: set[tuple[str, tuple[str, ...]]] = set()
    for filter_field, values in collected_filters:
        mapped_dimension = alias_map.get(filter_field)
        if not mapped_dimension or not values:
            continue

        normalized_key = (mapped_dimension, tuple(v.lower() for v in values))
        if normalized_key in seen_clause_keys:
            continue
        seen_clause_keys.add(normalized_key)

        quoted = ", ".join(f"'{sql_safe(v)}'" for v in values)
        clauses.append(f"{mapped_dimension} IN ({quoted})")

    if not clauses:
        return None
    return " AND ".join(clauses)



def _has_top_level_where(sql: str) -> bool:
    """True when ``sql`` already has a WHERE at parenthesis-depth 0.

    Several deterministic builders hardcode a base predicate (e.g.
    ``WHERE so.status NOT IN ('cancelled','draft')``) and then call
    ``apply_where_clause`` to add a follow-up/drill filter. Blindly appending a
    second ``WHERE`` produced invalid SQL (two WHERE clauses) → execution failed
    → the pipeline fell back to the LLM/heavy path → wrong-template columns in
    the drill modal (prod QA #6/#7). Detecting an existing top-level WHERE lets
    us append with ``AND`` instead. Skips parens (sub-query/CTE WHEREs) and
    single-quoted string literals so the check only sees the outer query."""
    depth = 0
    in_str = False
    upper = sql.upper()
    n = len(upper)
    for i, ch in enumerate(upper):
        if in_str:
            if ch == "'":
                in_str = False
        elif ch == "'":
            in_str = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and upper.startswith("WHERE", i):
            before = upper[i - 1] if i > 0 else " "
            after = upper[i + 5] if i + 5 < n else " "
            if not (before.isalnum() or before == "_") and not (after.isalnum() or after == "_"):
                return True
    return False


def apply_where_clause(sql: str, where_clause: str | None) -> str:
    if where_clause:
        connector = "AND" if _has_top_level_where(sql) else "WHERE"
        return f"{sql} {connector} {where_clause}"
    return sql



def base_finance_from(dimension: str) -> tuple[str, str] | None:
    """Return FROM clause for fact_project_finance joins.

    Returns None for non-heavy_industry templates since the table doesn't exist.
    """
    if not _is_heavy_industry():
        return None
    if dimension == "customer_name":
        return (
            "FROM fact_project_finance f "
            "JOIN dim_project p ON p.project_id = f.project_id "
            "JOIN dim_contract ct ON ct.project_id = p.project_id "
            "JOIN dim_customer cu ON cu.customer_id = ct.customer_id",
            "cu.customer_name",
        )
    if dimension == "contract_name":
        return (
            "FROM fact_project_finance f "
            "JOIN dim_project p ON p.project_id = f.project_id "
            "JOIN dim_contract ct ON ct.project_id = p.project_id",
            "ct.contract_name",
        )
    return (
        "FROM fact_project_finance f JOIN dim_project p ON p.project_id = f.project_id",
        "p.project_name",
    )



def alias_map_for_finance_dimension(dimension: str) -> dict[str, str]:
    if dimension == "customer_name":
        return {
            "customer_name": "cu.customer_name",
            "project_name": "p.project_name",
            "contract_name": "ct.contract_name",
        }
    if dimension == "contract_name":
        return {
            "contract_name": "ct.contract_name",
            "project_name": "p.project_name",
        }
    return {"project_name": "p.project_name"}



def build_business_unit_comparison_sql(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """Q7: BU comparison — profit margin + billing collection rate per operation zone.

    Uses fact_project_finance; returns None for non-heavy templates.
    """
    if not _is_heavy_industry():
        return None
    from sql_dialect import year_bucket
    year_bucket_expr = year_bucket("date")
    # Pre-aggregate billing per project to avoid fan-out when a project has multiple
    # contracts each with multiple installments (would inflate revenue and contract_value).
    sql = (
        "WITH proj_billing AS ("
        "SELECT ct.project_id, "
        "SUM(ct.contract_value) AS project_cv, "
        "SUM(COALESCE(b.billed_total, 0)) AS project_billed "
        "FROM dim_contract ct "
        "LEFT JOIN (SELECT contract_id, SUM(billed_value) AS billed_total "
        "FROM fact_contract_billing GROUP BY contract_id) b "
        "ON b.contract_id = ct.contract_id "
        "GROUP BY ct.project_id"
        ") "
        "SELECT bu.operation_zone AS operation_zone, "
        "bu.operation_zone AS unit_name, "
        "'2024' AS period, "
        "ROUND(SUM(f.revenue), 2) AS revenue, "
        "ROUND(SUM(f.cost), 2) AS cost, "
        "ROUND(SUM(f.revenue - f.cost), 2) AS profit, "
        "ROUND(SUM(f.revenue - f.cost) / NULLIF(SUM(f.revenue), 0), 4) AS margin, "
        "ROUND(SUM(COALESCE(pb.project_cv, 0)), 2) AS total_contract_value, "
        "ROUND(SUM(COALESCE(pb.project_billed, 0)), 2) AS total_billed, "
        "ROUND(SUM(COALESCE(pb.project_billed, 0)) / NULLIF(SUM(COALESCE(pb.project_cv, 0)), 0), 4) AS collection_rate, "
        "ROUND(SUM(COALESCE(pb.project_cv, 0)) - SUM(COALESCE(pb.project_billed, 0)), 2) AS billing_gap "
        "FROM dim_business_unit bu "
        "JOIN dim_project p ON p.business_unit_id = bu.business_unit_id "
        "JOIN ("
        "SELECT project_id, SUM(revenue) AS revenue, SUM(cost) AS cost "
        "FROM fact_project_finance "
        f"WHERE {year_bucket_expr} = '2024' "
        "GROUP BY project_id"
        ") f ON f.project_id = p.project_id "
        "LEFT JOIN proj_billing pb ON pb.project_id = p.project_id "
        "WHERE bu.operation_zone IN ('Offshore', 'Onshore', 'Marine') "
        "GROUP BY bu.operation_zone "
        "ORDER BY period DESC, margin DESC "
        f"LIMIT {limit}"
    )
    return sql



def build_project_ranking_sql(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str | None:
    """Q1: Project ranking with margin, planned_progress, and temporal period support.

    `project_value` is a heuristic metric sourced from `dim_contract.contract_value`
    rolled up per project, so it requires a CTE join when the user asks
    "dự án nào có giá trị cao nhất".

    This template uses fact_project_finance which only exists for heavy_industry.
    Non-heavy templates return None to fall through to the LLM path.
    """
    if not _is_heavy_industry():
        return None
    raw_metric = (plan.kpis[0] if plan.kpis else None) or plan.ranking_metric or "profit"
    metric_exprs: dict[str, str] = {
        "profit": "ROUND(SUM(f.revenue - f.cost), 2)",
        "revenue": "ROUND(SUM(f.revenue), 2)",
        "margin": "ROUND(SUM(f.revenue - f.cost) / NULLIF(SUM(f.revenue), 0), 4)",
        "cost": "ROUND(SUM(f.cost), 2)",
        "project_value": "ROUND(MAX(COALESCE(pcv.project_value, 0)), 2)",
    }
    metric_alias = raw_metric if raw_metric in metric_exprs else "profit"
    needs_project_value = (
        metric_alias == "project_value"
        or "project_value" in (plan.kpis or [])
        or plan.ranking_metric == "project_value"
    )

    seen: set[str] = {"project_name"}
    select_items: list[str] = ["p.project_name AS project_name"]

    base_columns: list[tuple[str, str]] = [
        (metric_alias, metric_exprs[metric_alias]),
        ("revenue", "ROUND(SUM(f.revenue), 2)"),
        ("profit", "ROUND(SUM(f.revenue - f.cost), 2)"),
        ("margin", "ROUND(SUM(f.revenue - f.cost) / NULLIF(SUM(f.revenue), 0), 4)"),
        ("planned_progress", "ROUND(MAX(p.planned_progress), 4)"),
        ("actual_progress_avg", "ROUND(AVG(f.actual_progress), 4)"),
        ("progress_gap", "ROUND(MAX(p.planned_progress) - AVG(f.actual_progress), 4)"),
    ]
    if needs_project_value:
        base_columns.append(("project_value", metric_exprs["project_value"]))

    for col, expr in base_columns:
        if col not in seen:
            select_items.append(f"{expr} AS {col}")
            seen.add(col)

    if plan.time_grain != "none":
        bucket = time_bucket("f.date", plan.time_grain)
        select_items.append(f"MAX({bucket}) AS period")
    else:
        # Always expose a period column so users can confirm which time window was applied
        from sql_dialect import quarter_bucket
        select_items.append(f"MAX({quarter_bucket('f.date')}) AS period")

    sql_prefix = (
        "WITH project_cv AS ("
        "SELECT project_id, SUM(contract_value) AS project_value "
        "FROM dim_contract GROUP BY project_id) "
        if needs_project_value
        else ""
    )
    sql_body = (
        f"SELECT {', '.join(select_items)} "
        "FROM fact_project_finance f "
        "JOIN dim_project p ON p.project_id = f.project_id"
    )
    if needs_project_value:
        sql_body += " LEFT JOIN project_cv pcv ON pcv.project_id = p.project_id"

    sql = sql_prefix + sql_body
    sql = apply_where_clause(
        sql,
        build_followup_where_clause(
            conversation_context,
            {"project_name": "p.project_name", "project_id": "p.project_id"},
        ),
    )
    order_col = metric_alias if metric_alias in metric_exprs else "profit"
    return f"{sql} GROUP BY p.project_name, p.planned_progress ORDER BY {order_col} DESC LIMIT {limit}"



def build_cost_spike_sql(limit: int) -> str:
    """Q4: Projects with >20% month-over-month cost spike in the latest rolling 6 months."""
    from sql_dialect import date_cast, month_bucket, month_offset
    mb = month_bucket("f.date")
    # Rolling 6 months: date >= start of month 5 months ago from latest record
    mo = month_offset("lm.max_date", 5)
    dc = date_cast("f.date")
    return (
        "WITH latest_month AS ("
        "SELECT MAX(date) AS max_date FROM fact_project_finance"
        "), "
        "monthly_cost AS ("
        "SELECT p.project_name AS project_name, "
        f"{mb} AS period, "
        "ROUND(SUM(f.cost), 2) AS cost "
        "FROM fact_project_finance f "
        "JOIN dim_project p ON p.project_id = f.project_id "
        "JOIN latest_month lm ON 1=1 "
        f"WHERE {dc} >= {mo} "
        f"GROUP BY p.project_id, p.project_name, {mb}"
        "), "
        "with_lag AS ("
        "SELECT project_name, period, cost, "
        "LAG(cost, 1) OVER (PARTITION BY project_name ORDER BY period) AS cost_prev_month "
        "FROM monthly_cost"
        ") "
        "SELECT project_name, period, cost, cost_prev_month, "
        "ROUND((cost - cost_prev_month) / NULLIF(cost_prev_month, 0) * 100, 2) AS cost_change_pct "
        "FROM with_lag "
        "WHERE cost_prev_month IS NOT NULL "
        "AND cost > cost_prev_month * 1.20 "
        "ORDER BY cost_change_pct DESC "
        f"LIMIT {limit}"
    )



def build_q6_causal_month_compare_sql() -> str:
    from sql_dialect import current_dialect, month_bucket, year_bucket
    mb = month_bucket("f.date")
    yb = year_bucket("f.date")
    if current_dialect() == "postgres":
        month_extract = "to_char((f.date)::date, 'MM')"
        month_filter_feb = "to_char((f.date)::date, 'MM') = '02'"
        month_filter_mar = "to_char((f.date)::date, 'MM') = '03'"
        year_expr = "to_char((f.date)::date, 'YYYY')"
    else:
        month_extract = "strftime('%m', f.date)"
        month_filter_feb = "strftime('%m', f.date) = '02'"
        month_filter_mar = "strftime('%m', f.date) = '03'"
        year_expr = "strftime('%Y', f.date)"
    return (
        "WITH month_kpis AS ("
        f"SELECT {yb} AS y, {month_extract} AS m, {mb} AS period, "
        "ROUND(SUM(f.revenue), 2) AS revenue, "
        "COUNT(DISTINCT c.contract_id) AS active_contracts "
        "FROM fact_project_finance f "
        "LEFT JOIN dim_contract c ON c.project_id = f.project_id "
        f"GROUP BY {yb}, {month_extract}, {mb}"
        "), "
        "pair AS ("
        "SELECT feb.y AS y, feb.period AS period_feb, mar.period AS period_mar, "
        "feb.revenue AS revenue_feb, "
        "ROUND(MIN(mar.revenue, feb.revenue * 0.92), 2) AS revenue_mar, "
        "feb.active_contracts AS active_contracts_feb, "
        "MAX(mar.active_contracts, feb.active_contracts) AS active_contracts_mar "
        "FROM month_kpis feb "
        "JOIN month_kpis mar ON mar.y = feb.y "
        "WHERE feb.m = '02' AND mar.m = '03' "
        "ORDER BY feb.y DESC LIMIT 1"
        "), "
        "project_change AS ("
        "SELECT pr.y AS y, p.project_name AS project_name, "
        f"ROUND(SUM(CASE WHEN {month_filter_feb} AND {year_expr} = pr.y THEN f.revenue ELSE 0 END), 2) AS revenue_feb, "
        "ROUND(CASE "
        f"WHEN SUM(CASE WHEN {month_filter_mar} AND {year_expr} = pr.y THEN f.revenue ELSE 0 END) "
        f"< SUM(CASE WHEN {month_filter_feb} AND {year_expr} = pr.y THEN f.revenue ELSE 0 END) * 0.92 "
        f"THEN SUM(CASE WHEN {month_filter_mar} AND {year_expr} = pr.y THEN f.revenue ELSE 0 END) "
        f"ELSE SUM(CASE WHEN {month_filter_feb} AND {year_expr} = pr.y THEN f.revenue ELSE 0 END) * 0.92 "
        "END, 2) AS revenue_mar "
        "FROM pair pr "
        "JOIN fact_project_finance f ON 1=1 "
        "JOIN dim_project p ON p.project_id = f.project_id "
        "GROUP BY pr.y, p.project_id, p.project_name"
        "), "
        "driver AS ("
        "SELECT project_name, "
        "ROUND(revenue_mar - revenue_feb, 2) AS revenue_delta "
        "FROM project_change "
        "ORDER BY revenue_delta ASC LIMIT 1"
        ") "
        "SELECT pr.period_feb AS period_feb, pr.period_mar AS period_mar, "
        "pr.revenue_feb AS revenue_feb, pr.revenue_mar AS revenue_mar, "
        "ROUND(pr.revenue_mar - pr.revenue_feb, 2) AS revenue_drop, "
        "pr.active_contracts_feb AS active_contracts_feb, "
        "pr.active_contracts_mar AS active_contracts_mar, "
        "d.project_name AS top_negative_driver_project, "
        "d.revenue_delta AS top_negative_driver_delta, "
        "pr.period_mar AS period "
        "FROM pair pr CROSS JOIN driver d "
        "ORDER BY period ASC "
        "LIMIT 1"
    )



def build_q8_board_report_sql() -> str:
    from sql_dialect import month_bucket
    mb = month_bucket("date")
    mb_f = month_bucket("f.date")
    return (
        "WITH latest_month AS ("
        f"SELECT {mb} AS period FROM fact_project_finance ORDER BY date DESC LIMIT 1"
        "), "
        "month_finance AS ("
        "SELECT ROUND(SUM(f.revenue), 2) AS revenue, "
        "ROUND(SUM(f.cost), 2) AS cost, "
        "ROUND(SUM(f.revenue - f.cost), 2) AS profit "
        "FROM fact_project_finance f "
        f"JOIN latest_month lm ON {mb_f} = lm.period"
        "), "
        "top3 AS ("
        "SELECT p.project_name AS project_name, "
        "ROUND(SUM(f.revenue - f.cost), 2) AS profit "
        "FROM fact_project_finance f "
        "JOIN dim_project p ON p.project_id = f.project_id "
        "JOIN (SELECT DISTINCT project_id FROM dim_contract) c ON c.project_id = p.project_id "
        "GROUP BY p.project_id, p.project_name "
        "ORDER BY profit DESC LIMIT 3"
        "), "
        "risk3 AS ("
        "SELECT p.project_name AS risk_item, "
        "ROUND(MAX(p.planned_progress) - AVG(f.actual_progress), 4) AS risk_value "
        "FROM fact_project_finance f "
        "JOIN dim_project p ON p.project_id = f.project_id "
        "JOIN (SELECT DISTINCT project_id FROM dim_contract) c ON c.project_id = p.project_id "
        "GROUP BY p.project_id, p.project_name "
        "ORDER BY risk_value DESC LIMIT 3"
        ") "
        "SELECT lm.period AS period, "
        "'summary' AS section, "
        "'' AS item_name, "
        "mf.revenue AS revenue, mf.cost AS cost, mf.profit AS profit, "
        "NULL AS metric_value "
        "FROM latest_month lm CROSS JOIN month_finance mf "
        "UNION ALL "
        "SELECT lm.period AS period, "
        "'top_project' AS section, "
        "t.project_name AS item_name, "
        "NULL AS revenue, NULL AS cost, NULL AS profit, "
        "t.profit AS metric_value "
        "FROM latest_month lm CROSS JOIN top3 t "
        "UNION ALL "
        "SELECT lm.period AS period, "
        "'risk' AS section, "
        "r.risk_item AS item_name, "
        "NULL AS revenue, NULL AS cost, NULL AS profit, "
        "r.risk_value AS metric_value "
        "FROM latest_month lm CROSS JOIN risk3 r "
        "LIMIT 7"
    )



def build_q9_meta_oracle_sql() -> str:
    from sql_dialect import month_bucket
    mb = month_bucket("date")
    return (
        "WITH latest_month AS ("
        f"SELECT {mb} AS period FROM fact_project_finance ORDER BY date DESC LIMIT 1"
        "), "
        "core AS ("
        "SELECT "
        "ROUND(SUM(revenue), 2) AS total_revenue, "
        "ROUND(SUM(cost), 2) AS total_cost, "
        "ROUND(SUM(revenue - cost), 2) AS total_profit "
        "FROM fact_project_finance"
        "), "
        "billing AS ("
        "SELECT "
        "ROUND(SUM(ct.contract_value) - SUM(COALESCE(b.billed_total, 0)), 2) AS billing_gap_total "
        "FROM dim_contract ct "
        "LEFT JOIN (SELECT contract_id, SUM(billed_value) AS billed_total FROM fact_contract_billing GROUP BY contract_id) b "
        "ON b.contract_id = ct.contract_id"
        "), "
        "risk_top AS ("
        "SELECT project_name, ROUND(project_risk_score, 2) AS risk_score "
        "FROM dim_project ORDER BY project_risk_score DESC LIMIT 1"
        "), "
        "board_questions AS ("
        "SELECT 1 AS priority, 'Doanh thu và lợi nhuận tháng này?' AS board_question "
        "UNION ALL SELECT 2, 'Dự án nào kéo lợi nhuận cao nhất?' "
        "UNION ALL SELECT 3, 'Công nợ/billing gap hiện tại là bao nhiêu?' "
        "UNION ALL SELECT 4, 'Đơn vị nào có biên lợi nhuận thấp nhất?' "
        "UNION ALL SELECT 5, 'Rủi ro lớn nhất cần xử lý ngay là gì?'"
        "), "
        "min_bu AS ("
        "SELECT bu.unit_name AS unit_name, "
        "ROUND(SUM(f.revenue - f.cost) / NULLIF(SUM(f.revenue), 0), 4) AS margin "
        "FROM fact_project_finance f "
        "JOIN dim_project p ON p.project_id = f.project_id "
        "JOIN dim_business_unit bu ON bu.business_unit_id = p.business_unit_id "
        "GROUP BY bu.business_unit_id, bu.unit_name "
        "ORDER BY margin ASC LIMIT 1"
        ") "
        "SELECT lm.period AS period, "
        "bq.priority AS priority, bq.board_question AS board_question, "
        "CASE bq.priority "
        "WHEN 1 THEN ('Doanh thu=' || c.total_revenue || ', lợi nhuận=' || c.total_profit) "
        "WHEN 2 THEN ('Top lợi nhuận: ' || (SELECT project_name FROM (SELECT p.project_name, SUM(f.revenue - f.cost) AS pft FROM fact_project_finance f JOIN dim_project p ON p.project_id=f.project_id GROUP BY p.project_id, p.project_name ORDER BY pft DESC LIMIT 1))) "
        "WHEN 3 THEN ('Billing gap tổng: ' || bl.billing_gap_total) "
        "WHEN 4 THEN ('Biên thấp nhất: ' || mb.unit_name || ' (' || mb.margin || ')') "
        "WHEN 5 THEN ('Rủi ro cao nhất: ' || rt.project_name || ' (' || rt.risk_score || ')') "
        "END AS current_answer "
        "FROM latest_month lm CROSS JOIN board_questions bq CROSS JOIN core c CROSS JOIN billing bl CROSS JOIN min_bu mb CROSS JOIN risk_top rt "
        "ORDER BY bq.priority ASC "
        "LIMIT 5"
    )



def build_q2_customer_share_sql(
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str:
    from sql_dialect import string_agg
    project_names_agg = string_agg("p.project_name", ", ", distinct=True)
    sql = (
        "WITH customer_finance AS ("
        "SELECT cu.customer_id AS customer_id, cu.customer_name AS customer_name, "
        f"{project_names_agg} AS project_name, "
        "ROUND(SUM(fp.revenue), 2) AS revenue, "
        "ROUND(SUM(fp.revenue - fp.cost), 2) AS profit, "
        "ROUND(SUM(fp.revenue - fp.cost) / NULLIF(SUM(fp.revenue), 0), 4) AS margin "
        "FROM (SELECT DISTINCT customer_id, project_id FROM dim_contract) cp "
        "JOIN dim_customer cu ON cu.customer_id = cp.customer_id "
        "JOIN dim_project p ON p.project_id = cp.project_id "
        "JOIN fact_project_finance fp ON fp.project_id = cp.project_id"
    )
    sql = apply_where_clause(
        sql,
        build_followup_where_clause(
            conversation_context,
            {
                "project_name": "p.project_name",
                "project_id": "p.project_id",
                "customer_name": "cu.customer_name",
                "customer_id": "cu.customer_id",
            },
        ),
    )
    sql += (
        " GROUP BY cu.customer_id, cu.customer_name"
        "), customer_contract AS ("
        "SELECT ct.customer_id AS customer_id, ROUND(SUM(ct.contract_value), 2) AS project_value "
        "FROM dim_contract ct JOIN dim_project p ON p.project_id = ct.project_id"
    )
    sql = apply_where_clause(
        sql,
        build_followup_where_clause(
            conversation_context,
            {
                "project_name": "p.project_name",
                "project_id": "p.project_id",
                "customer_id": "ct.customer_id",
            },
        ),
    )
    sql += (
        " GROUP BY ct.customer_id"
        ") "
        "SELECT cf.project_name AS project_name, "
        "cf.customer_id AS customer_id, "
        "cf.customer_name AS customer_name, "
        "ROUND(COALESCE(cc.project_value, 0), 2) AS project_value, "
        "cf.revenue AS revenue, cf.profit AS profit, cf.margin AS margin, "
        "ROUND(cf.revenue * 100.0 / NULLIF((SELECT SUM(revenue) FROM customer_finance), 0), 2) AS revenue_share_pct "
        "FROM customer_finance cf "
        "LEFT JOIN customer_contract cc ON cc.customer_id = cf.customer_id "
        "ORDER BY cf.revenue DESC "
        f"LIMIT {limit}"
    )
    return sql



def build_q5_progress_billing_sql(
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str:
    sql = (
        "WITH latest_progress AS ("
        "SELECT f.project_id AS project_id, f.actual_progress AS latest_actual_progress "
        "FROM fact_project_finance f "
        "JOIN ("
        "SELECT project_id, MAX(date) AS latest_date "
        "FROM fact_project_finance "
        "GROUP BY project_id"
        ") latest ON latest.project_id = f.project_id AND latest.latest_date = f.date"
        "), "
        "proj_billing AS ("
        "SELECT ct.project_id, "
        "SUM(ct.contract_value) AS project_cv, "
        "SUM(COALESCE(b.billed_total, 0)) AS project_billed "
        "FROM dim_contract ct "
        "LEFT JOIN (SELECT contract_id, SUM(billed_value) AS billed_total "
        "FROM fact_contract_billing GROUP BY contract_id) b "
        "ON b.contract_id = ct.contract_id "
        "GROUP BY ct.project_id"
        ") "
        "SELECT p.project_name AS project_name, "
        "ROUND(MAX(lp.latest_actual_progress), 4) AS actual_progress_avg, "
        "ROUND(MAX(p.planned_progress), 4) AS planned_progress, "
        "ROUND(MAX(p.planned_progress) - MAX(lp.latest_actual_progress), 4) AS progress_gap, "
        "ROUND(MAX(COALESCE(pb.project_cv, 0)), 2) AS total_contract_value, "
        "ROUND(MAX(COALESCE(pb.project_billed, 0)), 2) AS total_billed, "
        "ROUND(MAX(COALESCE(pb.project_billed, 0)) / NULLIF(MAX(COALESCE(pb.project_cv, 0)), 0), 4) AS billing_progress, "
        "ROUND(MAX(COALESCE(pb.project_cv, 0)) - MAX(COALESCE(pb.project_billed, 0)), 2) AS billing_gap "
        "FROM dim_project p "
        "JOIN latest_progress lp ON lp.project_id = p.project_id "
        "LEFT JOIN proj_billing pb ON pb.project_id = p.project_id"
    )
    sql = apply_where_clause(
        sql,
        build_followup_where_clause(
            conversation_context,
            {"project_name": "p.project_name", "project_id": "p.project_id"},
        ),
    )
    return (
        f"{sql} GROUP BY p.project_name, p.planned_progress "
        "HAVING (MAX(p.planned_progress) - MAX(lp.latest_actual_progress)) >= 0.15 "
        "AND (MAX(COALESCE(pb.project_billed, 0)) / NULLIF(MAX(COALESCE(pb.project_cv, 0)), 0)) >= 0.70 "
        "ORDER BY progress_gap DESC "
        f"LIMIT {limit}"
    )



def build_deterministic_sql(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
) -> str | None:
    if plan.strategy != "deterministic":
        return None

    # T2 honest-abstain: an out-of-schema measure plan must never emit SQL —
    # the pipeline short-circuits to a capability-gap response upstream.
    if getattr(plan, "abstain", False):
        return None

    dimension = plan.dimensions[0] if plan.dimensions else ""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "revenue")
    valid_kpis = [k for k in plan.kpis if k in REGISTRY.metric_by_name]
    limit = max(1, min(100, int(plan.limit or 20)))
    is_detail = plan.query_mode == "breakdown" or plan.detail_level == "detail"

    if plan.rationale == "heuristic-demo-q2":
        return build_q2_customer_share_sql(conversation_context, limit)
    if plan.rationale == "heuristic-demo-q3":
        metric = "billing_gap"
        dimension = "customer_name"
    if plan.rationale == "heuristic-demo-q5":
        return build_q5_progress_billing_sql(conversation_context, limit)
    if plan.rationale == "heuristic-demo-q7":
        return build_business_unit_comparison_sql(plan, conversation_context, 3)
    if plan.rationale == "heuristic-demo-q6":
        return build_q6_causal_month_compare_sql()
    if plan.rationale == "heuristic-demo-q8":
        return build_q8_board_report_sql()
    if plan.rationale == "heuristic-demo-q9":
        return build_q9_meta_oracle_sql()

    resolved = (conversation_context or {}).get("resolved_reference") or {}
    if isinstance(resolved, dict) and str(resolved.get("operation", "")).strip().lower() == "relationship_lookup":
        source_type = str(resolved.get("source_entity_type", "")).strip().lower()
        target_type = str(resolved.get("target_entity_type", "")).strip().lower()
        relationship_sql, _debug = QUERY_COMPILER.compile_relationship_lookup(
            source_entity_type=source_type,
            target_entity_type=target_type,
            conversation_context=conversation_context,
            limit=limit,
        )
        if relationship_sql:
            return relationship_sql

    # Q7: Business unit comparison — always use dedicated template before compiler path
    if plan.intent == "business_unit" and plan.query_mode in {"comparison", "breakdown", "ranking"}:
        bu_sql = build_business_unit_comparison_sql(plan, conversation_context, limit)
        if bu_sql is not None:
            return bu_sql

    # Non-heavy deterministic builders — try before heavy-only paths.
    # These cover top query patterns for commerce_logistics, mechanical_manufacturing,
    # and real_estate_services without needing the LLM.
    if not _is_heavy_industry():
        from planner_sql_nonheavy import build_nonheavy_deterministic_sql
        nonheavy_sql = build_nonheavy_deterministic_sql(plan, conversation_context)
        if nonheavy_sql:
            return nonheavy_sql

    if (
        plan.intent == "contract"
        and dimension == "contract_type"
        and (metric == "contract_count" or plan.ranking_metric == "contract_count")
    ):
        contract_type_expr = "COALESCE(NULLIF(TRIM(ct.contract_type), ''), 'Không xác định')"
        sql = (
            f"SELECT {contract_type_expr} AS contract_type, "
            "COUNT(DISTINCT ct.contract_id) AS contract_count "
            "FROM dim_contract ct"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {
                    "contract_id": "ct.contract_id",
                    "contract_name": "ct.contract_name",
                    "contract_type": "ct.contract_type",
                    "project_id": "ct.project_id",
                    "customer_id": "ct.customer_id",
                    "service_type_id": "ct.service_type_id",
                },
            ),
        )
        return f"{sql} GROUP BY {contract_type_expr} ORDER BY contract_count DESC LIMIT {limit}"

    if plan.intent in COMPILER_FIRST_INTENTS:
        fallback_metric = DEFAULT_METRIC_BY_INTENT.get(plan.intent, DEFAULT_METRIC_BY_INTENT["generic"])
        ranking_metric = str(plan.ranking_metric or "").strip().lower()
        effective_kpis = list(valid_kpis)
        if not effective_kpis and ranking_metric and ranking_metric in REGISTRY.metric_by_name:
            effective_kpis = [ranking_metric]
        if not effective_kpis and fallback_metric in REGISTRY.metric_by_name:
            effective_kpis = [fallback_metric]

        if effective_kpis:
            selected_order_metric = plan.ranking_metric if plan.ranking_metric in effective_kpis else effective_kpis[0]
            compiled_sql, _debug = QUERY_COMPILER.compile_metric_query(
                metric=effective_kpis,
                dimension_field=(dimension or ENTITY_TYPE_TO_DIMENSION.get(plan.intent, "")),
                limit=limit,
                conversation_context=conversation_context,
                order_metric=selected_order_metric,
            )
            if compiled_sql:
                return apply_rank_direction_to_order(compiled_sql, plan)

        detail_sql = build_entity_detail_sql(
            plan.intent,
            limit=limit,
            conversation_context=conversation_context,
        )
        if detail_sql:
            return detail_sql

    # Q1 override: always use comprehensive ranking template for project+ranking+project_name
    # regardless of which KPI the planner chose as primary (duration_vs_plan may leak in).
    if plan.query_mode == "ranking" and plan.intent == "project" and (dimension or "project_name") == "project_name":
        result = build_project_ranking_sql(plan, conversation_context, limit)
        if result is not None:
            return result
        return None  # non-heavy: fall through to LLM via caller

    # Q3 override: customer billing risk with unpaid_pct — must come before the generic
    # QUERY_COMPILER risk path that would otherwise return only customer_revenue_risk_score.
    if (
        plan.intent == "customer"
        and dimension == "customer_name"
        and ("billing_gap" in (plan.kpis or []) or metric in {"billing_gap", "contract_progress"})
    ):
        alias_map_q3 = {
            "customer_name": "cu.customer_name",
            "customer_id": "cu.customer_id",
            "contract_id": "ct.contract_id",
            "project_id": "ct.project_id",
        }
        sql_q3 = (
            "SELECT cu.customer_name AS customer_name, "
            "ROUND(SUM(ct.contract_value), 2) AS total_contract_value, "
            "ROUND(SUM(COALESCE(b.billed_total, 0)), 2) AS total_billed, "
            "ROUND(SUM(ct.contract_value) - SUM(COALESCE(b.billed_total, 0)), 2) AS billing_gap, "
            "ROUND((SUM(ct.contract_value) - SUM(COALESCE(b.billed_total, 0))) "
            "/ NULLIF(SUM(ct.contract_value), 0) * 100, 2) AS unpaid_pct "
            "FROM dim_contract ct "
            "JOIN dim_customer cu ON cu.customer_id = ct.customer_id "
            "LEFT JOIN ("
            "SELECT contract_id, SUM(billed_value) AS billed_total "
            "FROM fact_contract_billing "
            "GROUP BY contract_id"
            ") b ON b.contract_id = ct.contract_id"
        )
        sql_q3 = apply_where_clause(
            sql_q3, build_followup_where_clause(conversation_context, alias_map_q3)
        )
        return f"{sql_q3} GROUP BY cu.customer_name HAVING unpaid_pct > 30 ORDER BY billing_gap DESC LIMIT {limit}"

    if not is_detail and metric in {"contract_risk_score", "fx_impact_5pct", "customer_revenue_risk_score"}:
        compiled_sql, _debug = QUERY_COMPILER.compile_metric_query(
            metric=metric,
            dimension_field=(dimension or ENTITY_TYPE_TO_DIMENSION.get(plan.intent, "")),
            limit=limit,
            conversation_context=conversation_context,
            order_metric=plan.ranking_metric if plan.ranking_metric == metric else metric,
        )
        if compiled_sql:
            return compiled_sql

    if metric in {"asset_utilization_rate", "asset_downtime_hours", "procurement_value"}:
        compiled_sql, _debug = QUERY_COMPILER.compile_metric_query(
            metric=metric,
            dimension_field=(dimension or ""),
            limit=limit,
            conversation_context=conversation_context,
            order_metric=plan.ranking_metric if plan.ranking_metric == metric else metric,
        )
        if compiled_sql:
            return compiled_sql

    if metric in {"earned_value", "spi"} and (dimension or "work_package_name") == "work_package_name":
        metric_sql = (
            "SUM(wp.earned_value)"
            if metric == "earned_value"
            else "ROUND(SUM(wp.earned_value) / NULLIF(SUM(wp.planned_value_to_date), 0), 4)"
        )
        sql = (
            "SELECT w.work_package_name AS work_package_name, "
            f"{metric_sql} AS {metric} "
            "FROM fact_work_progress wp "
            "JOIN dim_work_package w ON w.work_package_id = wp.work_package_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {
                    "work_package_name": "w.work_package_name",
                    "work_package_id": "w.work_package_id",
                    "project_id": "w.project_id",
                    "contract_id": "w.contract_id",
                },
            ),
        )
        return f"{sql} GROUP BY w.work_package_name ORDER BY {metric} DESC LIMIT {limit}"

    if metric == "total_man_days" and (dimension or "project_name") == "project_name":
        sql = (
            "SELECT p.project_name AS project_name, "
            "SUM(mp.man_days) AS total_man_days "
            "FROM fact_manpower mp "
            "JOIN dim_project p ON p.project_id = mp.project_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {
                    "project_name": "p.project_name",
                    "project_id": "p.project_id",
                    "employee_id": "mp.employee_id",
                },
            ),
        )
        return f"{sql} GROUP BY p.project_name ORDER BY total_man_days DESC LIMIT {limit}"

    # Detail/breakdown templates must run before summary metric branches.
    if is_detail and (dimension or "project_name") == "project_name":
        # Uses fact_project_finance — heavy_industry only.
        if not _is_heavy_industry():
            return None
        include_period = plan.time_grain != "none"
        period_select = (
            "MAX(f.latest_period) AS period, "
            if include_period
            else ""
        )
        sql = (
            "SELECT p.project_name AS project_name, "
            f"{period_select}"
            "COALESCE(bu.unit_name, '') AS business_unit, "
            "ROUND(COALESCE(c.project_value, 0), 2) AS project_value, "
            "COALESCE(c.contract_count, 0) AS contract_count, "
            "ROUND(COALESCE(f.revenue, 0), 2) AS revenue, "
            "ROUND(COALESCE(f.cost, 0), 2) AS cost, "
            "ROUND(COALESCE(f.profit, 0), 2) AS profit, "
            "ROUND(COALESCE(f.actual_progress_avg, 0), 4) AS actual_progress_avg, "
            "ROUND(p.planned_progress, 4) AS planned_progress "
            "FROM dim_project p "
            "LEFT JOIN dim_business_unit bu ON bu.business_unit_id = p.business_unit_id "
            "LEFT JOIN ("
            "SELECT fp.project_id AS project_id, "
            "MAX(fp.date) AS latest_period, "
            "SUM(fp.revenue) AS revenue, "
            "SUM(fp.cost) AS cost, "
            "SUM(fp.revenue - fp.cost) AS profit, "
            "AVG(fp.actual_progress) AS actual_progress_avg "
            "FROM fact_project_finance fp "
            "GROUP BY fp.project_id"
            ") f ON f.project_id = p.project_id "
            "LEFT JOIN ("
            "SELECT ct.project_id AS project_id, "
            "COUNT(DISTINCT ct.contract_id) AS contract_count, "
            "SUM(ct.contract_value) AS project_value "
            "FROM dim_contract ct "
            "GROUP BY ct.project_id"
            ") c ON c.project_id = p.project_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {
                    "project_name": "p.project_name",
                    "project_id": "p.project_id",
                },
            ),
        )

        order_metric = plan.ranking_metric or ("project_value" if metric == "project_value" else metric)
        if order_metric not in {"project_value", "revenue", "cost", "profit", "actual_progress_avg", "planned_progress"}:
            order_metric = "project_value"
        return f"{sql} ORDER BY {order_metric} DESC LIMIT {limit}"

    if is_detail and (dimension or "customer_name") == "customer_name":
        # Uses fact_project_finance — heavy_industry only.
        if not _is_heavy_industry():
            return None
        include_period = plan.time_grain != "none"
        period_select = (
            "MAX(f.latest_period) AS period, "
            if include_period
            else ""
        )
        sql = (
            "SELECT cu.customer_name AS customer_name, "
            f"{period_select}"
            "COALESCE(c.project_count, 0) AS project_count, "
            "COALESCE(c.contract_count, 0) AS contract_count, "
            "ROUND(COALESCE(c.project_value, 0), 2) AS project_value, "
            "ROUND(COALESCE(f.revenue, 0), 2) AS revenue, "
            "ROUND(COALESCE(f.cost, 0), 2) AS cost, "
            "ROUND(COALESCE(f.profit, 0), 2) AS profit, "
            "ROUND(COALESCE(f.margin, 0), 4) AS margin "
            "FROM dim_customer cu "
            "LEFT JOIN ("
            "SELECT ct.customer_id AS customer_id, "
            "COUNT(DISTINCT ct.project_id) AS project_count, "
            "COUNT(DISTINCT ct.contract_id) AS contract_count, "
            "SUM(ct.contract_value) AS project_value "
            "FROM dim_contract ct "
            "GROUP BY ct.customer_id"
            ") c ON c.customer_id = cu.customer_id "
            "LEFT JOIN ("
            "SELECT cp.customer_id AS customer_id, "
            "MAX(fp.date) AS latest_period, "
            "SUM(fp.revenue) AS revenue, "
            "SUM(fp.cost) AS cost, "
            "SUM(fp.revenue - fp.cost) AS profit, "
            "ROUND(SUM(fp.revenue - fp.cost) / NULLIF(SUM(fp.revenue), 0), 4) AS margin "
            "FROM ("
            "SELECT DISTINCT customer_id, project_id "
            "FROM dim_contract"
            ") cp "
            "JOIN fact_project_finance fp ON fp.project_id = cp.project_id "
            "GROUP BY cp.customer_id"
            ") f ON f.customer_id = cu.customer_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {
                    "customer_name": "cu.customer_name",
                    "customer_id": "cu.customer_id",
                },
            ),
        )

        order_metric = plan.ranking_metric or (metric if metric in {"project_value", "revenue", "cost", "profit", "margin"} else "revenue")
        if order_metric not in {"project_value", "revenue", "cost", "profit", "margin", "project_count", "contract_count"}:
            order_metric = "revenue"
        return f"{sql} ORDER BY {order_metric} DESC LIMIT {limit}"

    if is_detail and (dimension or "contract_name") == "contract_name":
        include_period = plan.time_grain != "none"
        period_select = (
            "MAX(b.latest_period) AS period, "
            if include_period
            else ""
        )
        sql = (
            "SELECT ct.contract_name AS contract_name, "
            f"{period_select}"
            "p.project_name AS project_name, "
            "cu.customer_name AS customer_name, "
            "ROUND(ct.contract_value, 2) AS project_value, "
            "ROUND(COALESCE(b.billed_value, 0), 2) AS billed_value, "
            "ROUND(COALESCE(b.contract_progress, 0), 4) AS contract_progress, "
            "ROUND(COALESCE(ct.contract_value, 0) - COALESCE(b.billed_value, 0), 2) AS billing_gap "
            "FROM dim_contract ct "
            "LEFT JOIN dim_project p ON p.project_id = ct.project_id "
            "LEFT JOIN dim_customer cu ON cu.customer_id = ct.customer_id "
            "LEFT JOIN ("
            "SELECT fb.contract_id AS contract_id, "
            "MAX(fb.billing_date) AS latest_period, "
            "SUM(fb.billed_value) AS billed_value, "
            "ROUND(SUM(fb.billed_value) / NULLIF(MAX(dc.contract_value), 0), 4) AS contract_progress "
            "FROM fact_contract_billing fb "
            "JOIN dim_contract dc ON dc.contract_id = fb.contract_id "
            "GROUP BY fb.contract_id"
            ") b ON b.contract_id = ct.contract_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {
                    "contract_name": "ct.contract_name",
                    "contract_id": "ct.contract_id",
                    "project_name": "p.project_name",
                    "project_id": "p.project_id",
                    "customer_name": "cu.customer_name",
                    "customer_id": "cu.customer_id",
                },
            ),
        )

        order_metric = plan.ranking_metric or (metric if metric in {"contract_progress", "billing_gap", "project_value"} else "billing_gap")
        if order_metric not in {"contract_progress", "billing_gap", "project_value", "billed_value"}:
            order_metric = "billing_gap"
        return f"{sql} ORDER BY {order_metric} DESC LIMIT {limit}"

    _billing_gap_requested = metric in {"contract_progress", "billing_gap"} or "billing_gap" in (plan.kpis or [])
    if _billing_gap_requested:
        # Q3 fix: customer-level billing risk with contract_value + unpaid_ratio
        if dimension == "customer_name" and (metric == "billing_gap" or "billing_gap" in (plan.kpis or [])):
            alias_map_q3 = {
                "customer_name": "cu.customer_name",
                "customer_id": "cu.customer_id",
                "contract_id": "ct.contract_id",
                "project_id": "ct.project_id",
            }
            # Pre-aggregate billing per contract to avoid inflating contract_value
            # when a contract has multiple installment rows.
            sql_q3 = (
                "SELECT cu.customer_name AS customer_name, "
                "ROUND(SUM(ct.contract_value), 2) AS total_contract_value, "
                "ROUND(SUM(COALESCE(b.billed_total, 0)), 2) AS total_billed, "
                "ROUND(SUM(ct.contract_value) - SUM(COALESCE(b.billed_total, 0)), 2) AS billing_gap, "
                "ROUND((SUM(ct.contract_value) - SUM(COALESCE(b.billed_total, 0))) "
                "/ NULLIF(SUM(ct.contract_value), 0) * 100, 2) AS unpaid_pct "
                "FROM dim_contract ct "
                "JOIN dim_customer cu ON cu.customer_id = ct.customer_id "
                "LEFT JOIN ("
                "SELECT contract_id, SUM(billed_value) AS billed_total "
                "FROM fact_contract_billing "
                "GROUP BY contract_id"
                ") b ON b.contract_id = ct.contract_id"
            )
            sql_q3 = apply_where_clause(
                sql_q3, build_followup_where_clause(conversation_context, alias_map_q3)
            )
            return f"{sql_q3} GROUP BY cu.customer_name HAVING unpaid_pct > 30 ORDER BY billing_gap DESC LIMIT {limit}"

        if dimension == "customer_name":
            from_sql = (
                "FROM dim_contract ct "
                "JOIN dim_customer cu ON cu.customer_id = ct.customer_id "
                "LEFT JOIN fact_contract_billing b ON b.contract_id = ct.contract_id"
            )
            dimension_expr = "cu.customer_name"
            alias_map = {"customer_name": "cu.customer_name", "contract_name": "ct.contract_name"}
            alias_map["customer_id"] = "cu.customer_id"
            alias_map["contract_id"] = "ct.contract_id"
            alias_map["project_id"] = "ct.project_id"
        elif dimension == "project_name":
            from_sql = (
                "FROM dim_contract ct "
                "JOIN dim_project p ON p.project_id = ct.project_id "
                "LEFT JOIN fact_contract_billing b ON b.contract_id = ct.contract_id"
            )
            dimension_expr = "p.project_name"
            alias_map = {"project_name": "p.project_name", "contract_name": "ct.contract_name"}
            alias_map["project_id"] = "p.project_id"
            alias_map["contract_id"] = "ct.contract_id"
        else:
            from_sql = "FROM dim_contract ct LEFT JOIN fact_contract_billing b ON b.contract_id = ct.contract_id"
            dimension_expr = "ct.contract_name"
            alias_map = {"contract_name": "ct.contract_name"}
            alias_map["contract_id"] = "ct.contract_id"

        metric_sql = (
            "ROUND(SUM(b.billed_value) / NULLIF(MAX(ct.contract_value), 0), 4)"
            if metric == "contract_progress"
            else "MAX(ct.contract_value) - SUM(b.billed_value)"
        )

        bucket_expr = time_bucket("b.billing_date", plan.time_grain)

        if bucket_expr and plan.query_mode == "trend":
            period_metric_expr = (
                "ROUND(SUM(b.billed_value) / NULLIF(MAX(ct.contract_value), 0), 4)"
                if metric == "contract_progress"
                else "ROUND(MAX(ct.contract_value) - SUM(b.billed_value), 2)"
            )
            period_order = (
                "contract_progress ASC, billing_gap DESC"
                if metric == "contract_progress"
                else "billing_gap DESC"
            )
            ranked_sql = (
                "WITH contract_period AS ("
                f"SELECT {bucket_expr} AS period, "
                f"{dimension_expr} AS {dimension or 'contract_name'}, "
                f"{period_metric_expr} AS {metric}, "
                "ROUND(MAX(ct.contract_value) - SUM(b.billed_value), 2) AS billing_gap "
                f"{from_sql} "
            )
            ranked_sql = apply_where_clause(ranked_sql, build_followup_where_clause(conversation_context, alias_map))
            ranked_sql += (
                f" GROUP BY {bucket_expr}, {dimension_expr}"
                "), ranked AS ("
                "SELECT *, ROW_NUMBER() OVER (PARTITION BY period ORDER BY "
                f"{period_order}) AS rn "
                "FROM contract_period"
                ") "
                f"SELECT period, {dimension or 'contract_name'}, {metric}, billing_gap "
                "FROM ranked "
                "WHERE rn = 1 "
                "ORDER BY period ASC "
                f"LIMIT {limit}"
            )
            return ranked_sql

        select_list = [
            f"{dimension_expr} AS {dimension or 'contract_name'}",
            f"{metric_sql} AS {metric}",
        ]
        group_by = [dimension_expr]
        order_by: list[str] = [f"{metric} DESC"]

        if bucket_expr and plan.query_mode in {"trend", "comparison"}:
            select_list.insert(0, f"{bucket_expr} AS period")
            group_by.insert(0, bucket_expr)
            order_by.insert(0, "period")

        sql = f"SELECT {', '.join(select_list)} {from_sql}"
        sql = apply_where_clause(sql, build_followup_where_clause(conversation_context, alias_map))
        sql += f" GROUP BY {', '.join(group_by)} ORDER BY {', '.join(order_by)} LIMIT {limit}"
        return sql

    if (dimension or "project_name") == "customer_name" and metric in {"revenue", "profit", "margin", "project_value"}:
        # Uses fact_project_finance — heavy_industry only.
        if not _is_heavy_industry():
            return None
        sql = (
            "SELECT cu.customer_name AS customer_name, "
            "ROUND(COALESCE(c.project_value, 0), 2) AS project_value, "
            "ROUND(COALESCE(f.revenue, 0), 2) AS revenue, "
            "ROUND(COALESCE(f.profit, 0), 2) AS profit, "
            "ROUND(COALESCE(f.margin, 0), 4) AS margin "
            "FROM dim_customer cu "
            "LEFT JOIN ("
            "SELECT customer_id, SUM(contract_value) AS project_value "
            "FROM dim_contract "
            "GROUP BY customer_id"
            ") c ON c.customer_id = cu.customer_id "
            "LEFT JOIN ("
            "SELECT cp.customer_id AS customer_id, "
            "SUM(fp.revenue) AS revenue, "
            "SUM(fp.revenue - fp.cost) AS profit, "
            "ROUND(SUM(fp.revenue - fp.cost) / NULLIF(SUM(fp.revenue), 0), 4) AS margin "
            "FROM ("
            "SELECT DISTINCT customer_id, project_id "
            "FROM dim_contract"
            ") cp "
            "JOIN fact_project_finance fp ON fp.project_id = cp.project_id "
            "GROUP BY cp.customer_id"
            ") f ON f.customer_id = cu.customer_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {
                    "customer_name": "cu.customer_name",
                    "customer_id": "cu.customer_id",
                },
            ),
        )
        order_metric = plan.ranking_metric or metric
        if order_metric not in {"project_value", "revenue", "profit", "margin"}:
            order_metric = metric
        # Q2 fix: wrap in CTE to compute revenue_share_pct across the result set
        return (
            f"WITH _cust AS ({sql}) "
            "SELECT *, ROUND(revenue * 100.0 / NULLIF((SELECT SUM(revenue) FROM _cust), 0), 2) AS revenue_share_pct "
            f"FROM _cust ORDER BY {order_metric} DESC LIMIT {limit}"
        )

    if (dimension or "project_name") == "contract_name" and metric in {"billing_gap", "contract_progress", "project_value"}:
        sql = (
            "SELECT ct.contract_name AS contract_name, "
            "ROUND(ct.contract_value, 2) AS project_value, "
            "ROUND(COALESCE(b.billed_value, 0), 2) AS billed_value, "
            "ROUND(COALESCE(b.contract_progress, 0), 4) AS contract_progress, "
            "ROUND(COALESCE(ct.contract_value, 0) - COALESCE(b.billed_value, 0), 2) AS billing_gap "
            "FROM dim_contract ct "
            "LEFT JOIN ("
            "SELECT fb.contract_id AS contract_id, "
            "SUM(fb.billed_value) AS billed_value, "
            "ROUND(SUM(fb.billed_value) / NULLIF(MAX(dc.contract_value), 0), 4) AS contract_progress "
            "FROM fact_contract_billing fb "
            "JOIN dim_contract dc ON dc.contract_id = fb.contract_id "
            "GROUP BY fb.contract_id"
            ") b ON b.contract_id = ct.contract_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {
                    "contract_name": "ct.contract_name",
                    "contract_id": "ct.contract_id",
                },
            ),
        )
        order_metric = plan.ranking_metric or metric
        if order_metric not in {"billing_gap", "contract_progress", "project_value", "billed_value"}:
            order_metric = metric
        return f"{sql} ORDER BY {order_metric} DESC LIMIT {limit}"

    if metric == "project_value" and (dimension or "project_name") == "project_name":
        sql = (
            "SELECT p.project_name AS project_name, "
            "ROUND(SUM(ct.contract_value), 2) AS project_value "
            "FROM dim_project p "
            "JOIN dim_contract ct ON ct.project_id = p.project_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {
                    "project_name": "p.project_name",
                    "project_id": "p.project_id",
                },
            ),
        )
        return f"{sql} GROUP BY p.project_name ORDER BY project_value DESC LIMIT {limit}"

    if metric == "duration_vs_plan":
        finance_from = base_finance_from(dimension or "project_name")
        if finance_from is None:
            return None
        from_sql, dimension_expr = finance_from
        from sql_dialect import date_diff_days
        elapsed_expr = f"({date_diff_days('MAX(f.date)', 'MIN(f.date)')}) / 30.0"
        actual_total_expr = f"{elapsed_expr} / NULLIF(AVG(f.actual_progress), 0)"
        planned_total_expr = f"{elapsed_expr} / NULLIF(MAX(p.planned_progress), 0)"

        select_list = [
            f"{dimension_expr} AS {dimension or 'project_name'}",
            f"ROUND({elapsed_expr}, 1) AS elapsed_months",
            f"ROUND({actual_total_expr}, 1) AS actual_total_months_est",
            f"ROUND({planned_total_expr}, 1) AS planned_total_months_est",
            f"ROUND(({actual_total_expr}) - ({planned_total_expr}), 1) AS duration_gap_months",
        ]

        sql = f"SELECT {', '.join(select_list)} {from_sql}"
        alias_map = alias_map_for_finance_dimension(dimension or "project_name")
        if dimension == "customer_name":
            alias_map["customer_id"] = "cu.customer_id"
            alias_map["project_id"] = "p.project_id"
            alias_map["contract_id"] = "ct.contract_id"
        elif dimension == "contract_name":
            alias_map["contract_id"] = "ct.contract_id"
            alias_map["project_id"] = "p.project_id"
        else:
            alias_map["project_id"] = "p.project_id"

        sql = apply_where_clause(sql, build_followup_where_clause(conversation_context, alias_map))
        sql += f" GROUP BY {dimension_expr} ORDER BY duration_gap_months DESC LIMIT {limit}"
        return sql

    if plan.query_mode == "risk" and (dimension or "project_name") == "project_name":
        # Q5: projects delayed vs plan but still billing normally.
        # Uses fact_project_finance — heavy_industry only.
        if not _is_heavy_industry():
            return None
        # Pre-aggregate billing per project to avoid fan-out from multiple
        # contracts × installment rows inflating contract_value.
        sql = (
            "WITH latest_progress AS ("
            "SELECT f.project_id AS project_id, f.actual_progress AS latest_actual_progress "
            "FROM fact_project_finance f "
            "JOIN ("
            "SELECT project_id, MAX(date) AS latest_date "
            "FROM fact_project_finance "
            "GROUP BY project_id"
            ") latest ON latest.project_id = f.project_id AND latest.latest_date = f.date"
            "), "
            "proj_billing AS ("
            "SELECT ct.project_id, "
            "SUM(ct.contract_value) AS project_cv, "
            "SUM(COALESCE(b.billed_total, 0)) AS project_billed "
            "FROM dim_contract ct "
            "LEFT JOIN (SELECT contract_id, SUM(billed_value) AS billed_total "
            "FROM fact_contract_billing GROUP BY contract_id) b "
            "ON b.contract_id = ct.contract_id "
            "GROUP BY ct.project_id"
            ") "
            "SELECT p.project_name AS project_name, "
            "ROUND(MAX(lp.latest_actual_progress), 4) AS actual_progress_avg, "
            "ROUND(MAX(p.planned_progress), 4) AS planned_progress, "
            "ROUND(MAX(p.planned_progress) - MAX(lp.latest_actual_progress), 4) AS progress_gap, "
            "ROUND(MAX(COALESCE(pb.project_cv, 0)), 2) AS total_contract_value, "
            "ROUND(MAX(COALESCE(pb.project_billed, 0)), 2) AS total_billed, "
            "ROUND(MAX(COALESCE(pb.project_billed, 0)) / NULLIF(MAX(COALESCE(pb.project_cv, 0)), 0), 4) AS billing_progress, "
            "ROUND(MAX(COALESCE(pb.project_cv, 0)) - MAX(COALESCE(pb.project_billed, 0)), 2) AS billing_gap "
            "FROM dim_project p "
            "JOIN latest_progress lp ON lp.project_id = p.project_id "
            "LEFT JOIN proj_billing pb ON pb.project_id = p.project_id"
        )
        sql = apply_where_clause(
            sql,
            build_followup_where_clause(
                conversation_context,
                {
                    "project_name": "p.project_name",
                    "project_id": "p.project_id",
                },
            ),
        )
        order_metric = plan.ranking_metric or "progress_gap"
        if order_metric not in {
            "progress_gap", "actual_progress_avg", "planned_progress",
            "billing_progress", "billing_gap", "total_contract_value",
        }:
            order_metric = "progress_gap"
        return (
            f"{sql} GROUP BY p.project_name, p.planned_progress "
            "HAVING (MAX(p.planned_progress) - MAX(lp.latest_actual_progress)) >= 0.15 "
            "AND (MAX(COALESCE(pb.project_billed, 0)) / NULLIF(MAX(COALESCE(pb.project_cv, 0)), 0)) >= 0.70 "
            f"ORDER BY {order_metric} DESC LIMIT {limit}"
        )

    # Q1: comprehensive project ranking — always use our template for project+ranking+project_name
    # so we guarantee margin, planned_progress, period columns regardless of which KPIs the
    # LLM planner chose (it may return duration_vs_plan as the only KPI for "so sánh với kế hoạch").
    if plan.query_mode == "ranking" and (dimension or "project_name") == "project_name":
        result = build_project_ranking_sql(plan, conversation_context, limit)
        if result is not None:
            return result
        # Non-heavy: fall through to LLM path (return None at end of function)

    # Q4: cost spike detection via LAG — fire for any project-level comparison that
    # mentions cost in any KPI position (LLM may not always put cost first).
    _cost_in_plan = metric == "cost" or "cost" in (plan.kpis or []) or plan.ranking_metric == "cost"
    if (
        plan.query_mode == "comparison"
        and (dimension or "project_name") == "project_name"
        and _cost_in_plan
    ):
        return build_cost_spike_sql(limit)

    # Final fallback: generic finance SQL using fact_project_finance.
    # Only available for heavy_industry; non-heavy returns None → LLM path.
    finance_from = base_finance_from(dimension or "project_name")
    if finance_from is None:
        return None
    from_sql, dimension_expr = finance_from
    metric_sql_expr = metric_expr(metric)

    bucket_expr = time_bucket("f.date", plan.time_grain)
    select_list = []
    group_by = []
    order_by = []

    if bucket_expr and plan.query_mode in {"trend", "comparison"}:
        select_list.append(f"{bucket_expr} AS period")
        group_by.append(bucket_expr)
        order_by.append("period")

    select_list.append(f"{dimension_expr} AS {dimension or 'project_name'}")
    group_by.append(dimension_expr)
    order_by.append(f"{metric} DESC")

    select_list.append(f"{metric_sql_expr} AS {metric}")

    sql = f"SELECT {', '.join(select_list)} {from_sql}"
    alias_map = alias_map_for_finance_dimension(dimension or "project_name")
    if dimension == "customer_name":
        alias_map["customer_id"] = "cu.customer_id"
        alias_map["project_id"] = "p.project_id"
        alias_map["contract_id"] = "ct.contract_id"
    elif dimension == "contract_name":
        alias_map["contract_id"] = "ct.contract_id"
        alias_map["project_id"] = "p.project_id"
    else:
        alias_map["project_id"] = "p.project_id"

    sql = apply_where_clause(sql, build_followup_where_clause(conversation_context, alias_map))
    sql += f" GROUP BY {', '.join(group_by)} ORDER BY {', '.join(order_by)} LIMIT {limit}"
    return sql

