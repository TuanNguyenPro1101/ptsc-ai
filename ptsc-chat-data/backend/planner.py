import json
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from config import settings
from llm import generate_structured_output
from metadata_registry import REGISTRY
from metric_registry import get_current_org_template
from planner_intent import (
    COMPILER_FIRST_INTENTS,
    ENTITY_TYPE_TO_DIMENSION,
    HARD_PATTERN,
    INTENT_PATTERN,
    KPI_KEYWORDS,
    LEGACY_KPI_TEMPLATE_MAP,
    SUPPORTED_INTENTS,
    _supported_intents_for_template,
    TEMPLATE_KPI_KEYWORDS,
    default_kpi_for_intent,
    detect_detail_level,
    detect_intent,
    detect_kpis,
    detect_limit,
    detect_mode,
    detect_time_grain,
    detect_unsupported_measure,
    dimension_for_intent,
    get_allowed_metrics,
    is_contract_type_count_question,
    is_demo_q1_top_profit,
    is_demo_q2_customer_share,
    is_demo_q3_customer_unpaid,
    is_demo_q4_cost_spike,
    is_demo_q5_progress_billing_mismatch,
    is_demo_q6_causal,
    is_demo_q7_bu_compare,
    is_demo_q8_board_report,
    is_demo_q9_meta_oracle,
    is_refinement_candidate,
    is_refinement_only_followup,
    is_temporal_refinement_candidate,
    should_use_demo_script_plan,
)
from planner_sql import (  # noqa: F401 (re-exports for backward compat: sql_engine + tests import from planner)
    DEFAULT_METRIC_BY_INTENT,
    DETERMINISTIC_PROFILE_REGISTRY,
    ENTITY_TYPE_TO_ID_FIELD,
    MAX_FOLLOWUP_SCOPE_VALUES,
    PROFILE_WILDCARD,
    RISK_METRIC_BY_ENTITY,
    alias_map_for_finance_dimension,
    apply_rank_direction_to_order,
    apply_where_clause,
    base_finance_from,
    build_business_unit_comparison_sql,
    build_cost_spike_sql,
    build_coverage_profile,
    build_deterministic_sql,
    build_entity_detail_sql,
    build_followup_where_clause,
    build_project_ranking_sql,
    build_q2_customer_share_sql,
    build_q5_progress_billing_sql,
    build_q6_causal_month_compare_sql,
    build_q8_board_report_sql,
    build_q9_meta_oracle_sql,
    build_requested_fields,
    merge_relationship_fields,
    rank_direction_for_plan,
    with_rank_direction_rationale,
)
from planner_text import (
    match_text,
    normalize_compact,
    normalize_fields,
    normalize_text,
)
from schemas import QueryPlan


from prompts.planner import PLANNER_PROMPT_VERSION, PLANNER_SYSTEM_PROMPT  # noqa: F401

VALID_DIMENSIONS = set(REGISTRY.dimension_to_entity_type.keys())
# Non-heavy template dimensions not in REGISTRY (which is heavy-only).
# These are the dimension fields that non-heavy deterministic builders key on.
_NONHEAVY_DIMENSIONS = {
    # commerce_logistics
    "product_name", "channel", "customer_name", "driver_name", "route_name", "warehouse_name",
    # mechanical_manufacturing
    "machine_name", "production_line", "shift",
    # real_estate_services
    "property_name", "agent_name",
    # pmo_task_tracking
    "lead_department", "task_group_name", "task_type_name", "unit_type",
}
VALID_DIMENSIONS = VALID_DIMENSIONS | _NONHEAVY_DIMENSIONS


_PMO_LLM_DIMENSIONS = ("lead_department", "task_group_name", "task_type_name", "unit_type")


def _pmo_llm_catalog() -> tuple[list[str], list[str]]:
    """Return only dimensions and KPIs that exist in the PMO template.

    The shared planner catalog is a union across templates, including the
    heavy-industry fields. A PMO question that reaches the LLM must not be
    offered those names as valid choices (brief 16, N6/N8).
    """
    from metric_registry import load_template_metric_records

    kpis = sorted({str(record.get("name")) for record in load_template_metric_records("pmo_task_tracking") if record.get("name")})
    return list(_PMO_LLM_DIMENSIONS), kpis


def _pmo_restrict_plan(plan: QueryPlan) -> QueryPlan:
    """Remove any heavy-template fields from an LLM-produced PMO plan."""
    from semantic import _parse_schema_columns, load_template_schema_ddl

    dimensions, kpis = _pmo_llm_catalog()
    columns = set().union(*_parse_schema_columns(load_template_schema_ddl("pmo_task_tracking")).values())
    allowed_fields = columns | set(kpis)
    keep_kpis = [kpi for kpi in plan.kpis if kpi in kpis] or ["total_tasks"]
    # The generic LIMIT default is 20, tuned for an open-ended "top khách hàng".
    # PMO dimensions are small and closed (27 ban / 25 nhóm / 3 loại), so a 20
    # there quietly drops seven real departments off the answer — the same reason
    # _pmo_breakdown_limit raises it on the deterministic path.
    keep_dimensions = [dim for dim in plan.dimensions if dim in dimensions]
    limit = plan.limit
    if keep_dimensions and limit == 20:
        limit = 50
    return plan.model_copy(update={
        "intent": "generic",
        "limit": limit,
        "dimensions": keep_dimensions,
        "kpis": keep_kpis,
        "ranking_metric": plan.ranking_metric if plan.ranking_metric in kpis else keep_kpis[0],
        "requested_fields": [field for field in plan.requested_fields if field in allowed_fields],
        "coverage_profile": [field for field in plan.coverage_profile if field in allowed_fields],
    })


# Heuristic KPIs (`duration_vs_plan`, `project_value`) live outside the metric
# registry — they are realized by special-case deterministic SQL builders
# rather than the metric compiler. Union them in so `_sanitize_plan` does not
# strip them out after `_detect_kpis` matched them.
def _resolve_deterministic_profile(intent: str, query_mode: str, detail_level: str, primary_kpi: str) -> dict[str, Any] | None:
    candidates = [
        (intent, query_mode, detail_level, primary_kpi),
        (intent, query_mode, detail_level, PROFILE_WILDCARD),
        (intent, query_mode, PROFILE_WILDCARD, primary_kpi),
        (intent, query_mode, PROFILE_WILDCARD, PROFILE_WILDCARD),
        (intent, PROFILE_WILDCARD, detail_level, primary_kpi),
        (intent, PROFILE_WILDCARD, detail_level, PROFILE_WILDCARD),
        (intent, PROFILE_WILDCARD, PROFILE_WILDCARD, primary_kpi),
        (intent, PROFILE_WILDCARD, PROFILE_WILDCARD, PROFILE_WILDCARD),
        ("generic", query_mode, detail_level, primary_kpi),
        ("generic", query_mode, detail_level, PROFILE_WILDCARD),
        ("generic", PROFILE_WILDCARD, PROFILE_WILDCARD, PROFILE_WILDCARD),
    ]

    for key in candidates:
        profile = DETERMINISTIC_PROFILE_REGISTRY.get(key)
        if profile:
            payload = dict(profile)
            payload["_profile_intent"] = key[0]
            return payload
    return None


def _sanitize_plan(plan: QueryPlan) -> QueryPlan:
    dimensions = [d for d in plan.dimensions if d in VALID_DIMENSIONS]
    kpis = [k for k in plan.kpis if k in get_allowed_metrics()]
    rationale_text = str(plan.rationale or "").strip().lower()
    preserve_explicit_profile = (
        rationale_text.startswith("heuristic-demo-")
        or "contract_type_count" in rationale_text
        # pmo_task_tracking hand-built plans: dimensions/kpis/strategy are already
        # resolved by _pmo_heuristic_plan from the question text and the SQL is
        # emitted by a deterministic builder keyed on the pmo_shape= rationale
        # tags. Keep them verbatim (no template KPI keywords registered → the
        # non-heavy strategy gate below would otherwise flip strategy to "llm").
        or "pmo_shape=" in rationale_text
    )

    # Heavy-only heuristic KPIs: these are realized by deterministic builders
    # that depend on fact_project_finance / dim_project columns only present in
    # heavy_industry. Strip them for non-heavy templates so the plan falls
    # through to the template-aware LLM path.
    _HEAVY_ONLY_HEURISTIC_KPIS = {"project_value", "duration_vs_plan"}
    if get_current_org_template() != "heavy_industry" and not preserve_explicit_profile:
        kpis = [k for k in kpis if k not in _HEAVY_ONLY_HEURISTIC_KPIS]

    # F5 (dev brief 2026-07-11, "heavy-first instance H"): SUPPORTED_INTENTS is the
    # GLOBAL heavy-industry entity set — validating against it lets a heavy-only intent
    # (e.g. "asset") survive _sanitize_plan for a non-heavy template if it ever entered
    # plan.intent via conversation-context carry-forward (the follow-up inheritance
    # helpers copy previous_plan.intent without re-validating it). Gate against the
    # current template's actually-supported intents instead, matching detect_intent's
    # own gate, so a stale/carried heavy intent resets to "generic" here too.
    intent = (
        plan.intent
        if plan.intent in _supported_intents_for_template(get_current_org_template())
        else "generic"
    )
    query_mode = plan.query_mode if plan.query_mode in {"ranking", "comparison", "trend", "risk", "breakdown", "generic"} else "generic"
    strategy = plan.strategy if plan.strategy in {"deterministic", "llm"} else "llm"
    complexity = plan.complexity if plan.complexity in {"low", "medium", "hard"} else "medium"
    time_grain = plan.time_grain if plan.time_grain in {"day", "month", "quarter", "year", "none"} else "none"
    detail_level = plan.detail_level if plan.detail_level in {"summary", "detail"} else "summary"
    if query_mode == "breakdown":
        detail_level = "detail"

    if not dimensions:
        dimensions = dimension_for_intent(intent)
    if not kpis and intent not in COMPILER_FIRST_INTENTS:
        kpis = [default_kpi_for_intent(intent)]

    fallback_metric = default_kpi_for_intent(intent)
    ranking_metric = str(plan.ranking_metric or (kpis[0] if kpis else fallback_metric)).strip() or fallback_metric
    # Keep ordering metric aligned with selected KPI for comparison/trend queries
    # so validation does not force unnecessary SQL regeneration.
    if query_mode in {"comparison", "trend"} and kpis and ranking_metric not in kpis:
        ranking_metric = kpis[0]

    requested_fields = normalize_fields(plan.requested_fields)
    if not requested_fields:
        requested_fields = build_requested_fields(intent, detail_level, kpis)

    coverage_profile = normalize_fields(plan.coverage_profile)
    if not coverage_profile:
        coverage_profile = build_coverage_profile(intent, detail_level, kpis)

    if get_current_org_template() != "heavy_industry" and not preserve_explicit_profile:
        # Non-heavy: keep deterministic only if KPIs/dimensions match a builder pattern.
        # If no KPI detected or KPI is a heavy-only legacy, fall to LLM.
        from planner_intent import TEMPLATE_KPI_KEYWORDS
        _current_template = get_current_org_template()
        _known_template_kpis = {name for name, _ in TEMPLATE_KPI_KEYWORDS.get(_current_template, [])}
        # Consider ranking_metric too: some patterns (e.g. "downtime theo nguyên
        # nhân") carry the template metric in ranking_metric with empty kpis.
        _candidate_metrics = [*kpis, ranking_metric] if ranking_metric else list(kpis)
        _has_template_kpi = any(m in _known_template_kpis for m in _candidate_metrics)
        # A detected non-heavy dimension (product/channel/customer/machine/agent…)
        # is a strong "this is a template question" signal. Keep deterministic-first
        # in that case too — build_deterministic_sql tries a non-heavy builder and
        # safely returns None (→ LLM) when no builder matches.
        _has_nonheavy_dim = any(d in _NONHEAVY_DIMENSIONS for d in dimensions)
        if not (_has_template_kpi or _has_nonheavy_dim):
            strategy = "llm"

    # The deterministic-profile registry is heavy_industry-oriented (it maps
    # heavy intents → ranking_metric/dimensions/fields). Applying it to non-heavy
    # plans clobbers detected template KPIs (e.g. ranking_metric oee → "revenue")
    # because non-heavy questions collapse to intent="generic". Gate it to heavy;
    # non-heavy keeps its detected dimensions/kpis/ranking_metric for the builders.
    if strategy == "deterministic" and get_current_org_template() == "heavy_industry":
        profile_metric = kpis[0] if kpis else fallback_metric
        profile = _resolve_deterministic_profile(intent, query_mode, detail_level, profile_metric)
        if profile:
            profile_intent = str(profile.get("_profile_intent", "")).strip().lower()
            profile_dimensions = normalize_fields(profile.get("dimensions", []))
            should_apply_profile_dimensions = not (
                intent in COMPILER_FIRST_INTENTS and bool(kpis)
            ) and (profile_intent == intent)
            if profile_dimensions and should_apply_profile_dimensions and not preserve_explicit_profile:
                dimensions = profile_dimensions

            profile_requested = normalize_fields(profile.get("requested_fields", []))
            should_apply_profile_fields = not (
                intent in COMPILER_FIRST_INTENTS and bool(kpis)
            ) and (profile_intent == intent or intent == "generic")
            if profile_requested and should_apply_profile_fields and not preserve_explicit_profile:
                requested_fields = profile_requested

            profile_coverage = normalize_fields(profile.get("coverage_profile", []))
            if profile_coverage and should_apply_profile_fields and not preserve_explicit_profile:
                coverage_profile = profile_coverage

            profile_metric = str(profile.get("ranking_metric", "")).strip()
            if profile_metric and not preserve_explicit_profile and (profile_intent == intent or intent == "generic"):
                ranking_metric = profile_metric

            profile_grain = str(profile.get("time_grain", "")).strip().lower()
            if profile_grain in {"month", "quarter", "year", "none"} and (profile_intent == intent or intent == "generic"):
                if time_grain == "none" or query_mode in {"trend", "comparison"}:
                    time_grain = profile_grain

    if query_mode in {"comparison", "trend"} and kpis and ranking_metric not in kpis:
        ranking_metric = kpis[0]

    # Schema-new intents should default to deterministic routing to avoid drifting into legacy finance SQL.
    if intent in COMPILER_FIRST_INTENTS and complexity != "hard":
        strategy = "deterministic"
        if detail_level == "detail":
            query_mode = "breakdown"

    limit = max(1, min(100, int(plan.limit or 20)))

    return QueryPlan(
        intent=intent,
        query_mode=query_mode,
        strategy=strategy,
        complexity=complexity,
        detail_level=detail_level,
        dimensions=dimensions,
        kpis=kpis[:3],
        ranking_metric=ranking_metric,
        requested_fields=requested_fields,
        coverage_profile=coverage_profile,
        time_grain=time_grain,
        limit=limit,
        hard_reasoning=bool(plan.hard_reasoning or complexity == "hard"),
        rationale=plan.rationale or "",
        abstain=bool(getattr(plan, "abstain", False)),
        abstain_reason=str(getattr(plan, "abstain_reason", "") or ""),
    )


def _merge_kpis_with_fallback(planned: QueryPlan, fallback: QueryPlan) -> QueryPlan:
    fallback_kpis = [k for k in (fallback.kpis or []) if k in get_allowed_metrics()]
    if not fallback_kpis:
        return planned

    merged = planned.model_copy(deep=True)
    merged_kpis = [k for k in (merged.kpis or []) if k in get_allowed_metrics()]
    for kpi in fallback_kpis:
        if kpi not in merged_kpis:
            merged_kpis.append(kpi)
    merged.kpis = merged_kpis[:3]

    return merged


def _apply_resolved_reference_to_fallback(
    fallback: QueryPlan,
    conversation_context: dict[str, Any] | None,
) -> QueryPlan:
    if not conversation_context:
        return fallback

    resolved = conversation_context.get("resolved_reference") or {}
    if not isinstance(resolved, dict) or not resolved:
        return fallback

    target_entity_type = str(resolved.get("target_entity_type", "")).strip().lower()
    source_entity_type = str(resolved.get("source_entity_type", "")).strip().lower()
    operation = str(resolved.get("operation", "")).strip().lower()
    detail_level = str(resolved.get("detail_level", "")).strip().lower() or fallback.detail_level

    target_dimension = ENTITY_TYPE_TO_DIMENSION.get(target_entity_type)
    source_dimension = ENTITY_TYPE_TO_DIMENSION.get(source_entity_type)
    if not target_dimension:
        return fallback

    updated = fallback.model_copy(deep=True)
    updated.intent = target_entity_type if target_entity_type in SUPPORTED_INTENTS else fallback.intent
    updated.dimensions = [target_dimension]
    updated.detail_level = "detail" if detail_level == "detail" else "summary"

    if operation == "relationship_lookup" and source_dimension:
        updated.query_mode = "comparison"
        updated.strategy = "deterministic"
        requested = merge_relationship_fields([source_dimension], [target_dimension])
        updated.requested_fields = requested
        updated.coverage_profile = requested
        if not updated.ranking_metric:
            updated.ranking_metric = updated.kpis[0] if updated.kpis else "revenue"

    return _sanitize_plan(updated)


def _pmo_self_resolved(plan: QueryPlan) -> bool:
    """True when the PMO question resolved its own shape, dimension and filters.

    The generic refinement / metric-inheritance follow-ups carry no PMO
    vocabulary: they graft the previous turn's dimension over the one this
    question named and drop its filters with it. Observed in a live session —
    "Top 5 ban có nhiều nhiệm vụ quá hạn nhất?" asked right after a khối
    comparison came back as a khối breakdown with no overdue filter at all,
    because "top 5" matches the shared refinement marker. Bare-entity plans are
    excluded on purpose: those defer to _apply_pmo_context_followup_to_fallback.
    """
    if get_current_org_template() != "pmo_task_tracking":
        return False
    rationale = str(plan.rationale or "")
    return "pmo_shape=" in rationale and "pmo-bare-entity" not in rationale


def _apply_refinement_followup_to_fallback(
    question: str,
    fallback: QueryPlan,
    conversation_context: dict[str, Any] | None,
) -> QueryPlan:
    if _pmo_self_resolved(fallback):
        return fallback
    if not conversation_context or not is_refinement_candidate(question):
        return fallback

    previous_plan_payload = (conversation_context.get("previous_planner") or {}) if isinstance(conversation_context, dict) else {}
    if not isinstance(previous_plan_payload, dict) or not previous_plan_payload:
        return fallback

    try:
        previous_plan = QueryPlan.model_validate(previous_plan_payload)
    except Exception:
        return fallback

    if not is_refinement_only_followup(question, previous_plan=previous_plan):
        return fallback

    updated = previous_plan.model_copy(deep=True)
    # Keep previous semantic intent/profile, but apply lightweight refinement changes only.
    updated.limit = fallback.limit

    if is_temporal_refinement_candidate(question):
        detected_grain = detect_time_grain(question)
        if detected_grain != "none":
            updated.time_grain = detected_grain

        previous_columns = []
        if isinstance(conversation_context, dict):
            raw_previous_columns = conversation_context.get("previous_columns") or []
            if isinstance(raw_previous_columns, list):
                previous_columns = [str(col).strip() for col in raw_previous_columns if str(col).strip()]

        if previous_columns:
            requested = normalize_fields([*previous_columns, "period"])
            updated.requested_fields = requested
            updated.coverage_profile = requested

        inherited_metric = str(updated.ranking_metric or (updated.kpis[0] if updated.kpis else "")).strip().lower()
        if get_current_org_template() == "mechanical_manufacturing" and inherited_metric in {
            "oee",
            "defect_rate",
            "sales_revenue",
            "otd_pct",
            "late_order_rate",
            "order_lead_time_days",
            "downtime_hours_by_reason",
        }:
            updated.query_mode = "trend"
            updated.strategy = "deterministic"
        else:
            # Temporal refinement should preserve previous shape, so prefer LLM over generic deterministic templates.
            updated.strategy = "llm"

    updated.rationale = f"{previous_plan.rationale}|refinement-followup" if previous_plan.rationale else "refinement-followup"

    return _sanitize_plan(updated)


def _apply_metric_followup_to_fallback(
    question: str,
    fallback: QueryPlan,
    conversation_context: dict[str, Any] | None,
) -> QueryPlan:
    if _pmo_self_resolved(fallback):
        return fallback
    if not conversation_context:
        return fallback

    search_text = match_text(question)
    mentioned_kpis = [
        kpi_name for kpi_name, pattern in KPI_KEYWORDS.items() if pattern.search(search_text)
    ]
    # NOTE (instance E, deferred): KPI_KEYWORDS is heavy_industry-scoped, so this
    # metric-followup graft does not fire for pilot KPIs. Naively unioning
    # TEMPLATE_KPI_KEYWORDS here is unsafe — it (a) collides with the round-4
    # topic-switch gate (a disjoint follow-up like "OEE theo ngày…" must plan
    # FRESH, not graft onto the previous customer scope) and (b) would graft a
    # machine metric (OEE) onto a customer dimension, which is nonsensical. Doing
    # it correctly needs a metric→compatible-dimension map; until then the
    # disjoint case is already handled correctly by conversation_context's
    # _is_kpi_topic_switch (fresh plan). See docs/audit/heavy-first-tier1-fixes-2026-06-15.md.
    if not mentioned_kpis:
        return fallback

    explicit_intents = {
        intent for intent, pattern in INTENT_PATTERN.items() if pattern.search(search_text)
    }
    if explicit_intents:
        return fallback

    metric_followup = re.search(
        r"\b(con|còn|xet|xét|theo|ve|về|thi sao|thì sao)\b",
        search_text,
        flags=re.IGNORECASE,
    )
    if not metric_followup:
        return fallback

    previous_plan_payload = conversation_context.get("previous_planner") if isinstance(conversation_context, dict) else {}
    if not isinstance(previous_plan_payload, dict) or not previous_plan_payload:
        return fallback

    try:
        previous_plan = QueryPlan.model_validate(previous_plan_payload)
    except Exception:
        return fallback

    if previous_plan.intent not in SUPPORTED_INTENTS or previous_plan.intent == "generic":
        return fallback

    updated = previous_plan.model_copy(deep=True)
    primary_metric = mentioned_kpis[0]
    updated.kpis = mentioned_kpis[:3]
    updated.ranking_metric = primary_metric
    updated.query_mode = "ranking" if previous_plan.query_mode in {"ranking", "generic"} else previous_plan.query_mode
    updated.strategy = "deterministic"
    dimension = ENTITY_TYPE_TO_DIMENSION.get(previous_plan.intent)
    if dimension:
        updated.dimensions = [dimension]
        requested = normalize_fields([dimension, primary_metric, *mentioned_kpis])
        updated.requested_fields = requested
        updated.coverage_profile = requested
    updated.rationale = f"{previous_plan.rationale}|metric-followup" if previous_plan.rationale else "metric-followup"
    return _sanitize_plan(updated)


def _apply_context_metric_inheritance_to_fallback(
    question: str,
    fallback: QueryPlan,
    conversation_context: dict[str, Any] | None,
) -> QueryPlan:
    if _pmo_self_resolved(fallback):
        return fallback
    if not isinstance(conversation_context, dict):
        return fallback

    previous_plan_payload = conversation_context.get("previous_planner") or {}
    if not isinstance(previous_plan_payload, dict) or not previous_plan_payload:
        return fallback

    try:
        previous_plan = QueryPlan.model_validate(previous_plan_payload)
    except Exception:
        return fallback

    search_text = match_text(question)
    mentioned_kpis = {
        kpi_name for kpi_name, pattern in KPI_KEYWORDS.items() if pattern.search(search_text)
    }
    for kpi_name, pattern in TEMPLATE_KPI_KEYWORDS.get(get_current_org_template(), []):
        if pattern.search(search_text):
            mentioned_kpis.add(kpi_name)
    if mentioned_kpis:
        return fallback

    explicit_intents = {
        intent for intent, pattern in INTENT_PATTERN.items() if pattern.search(search_text)
        if intent in SUPPORTED_INTENTS
    }
    if explicit_intents and previous_plan.intent not in explicit_intents:
        return fallback

    if fallback.dimensions and previous_plan.dimensions and set(fallback.dimensions) != set(previous_plan.dimensions):
        return fallback

    detected_grain = detect_time_grain(question)
    relative_window = _extract_relative_time_window(question)
    if (
        not is_refinement_candidate(question)
        and detected_grain == "none"
        and relative_window is None
        and fallback.query_mode not in {"ranking", "breakdown"}
    ):
        return fallback

    inherited_metric = str(previous_plan.ranking_metric or (previous_plan.kpis[0] if previous_plan.kpis else "")).strip()
    if not inherited_metric:
        return fallback

    updated = fallback.model_copy(deep=True)
    updated.kpis = list(previous_plan.kpis or [inherited_metric])
    updated.ranking_metric = inherited_metric
    updated.intent = previous_plan.intent
    if not updated.dimensions:
        updated.dimensions = list(previous_plan.dimensions or [])

    if detected_grain != "none":
        updated.time_grain = detected_grain
        if fallback.query_mode not in {"ranking", "risk"}:
            updated.query_mode = "trend"
    elif updated.query_mode == "generic":
        updated.query_mode = previous_plan.query_mode

    requested = normalize_fields(
        [
            *(updated.requested_fields or []),
            *updated.kpis,
            *updated.dimensions,
            *([] if detected_grain == "none" else ["period"]),
        ]
    )
    if requested:
        updated.requested_fields = requested
        updated.coverage_profile = requested

    if get_current_org_template() == "mechanical_manufacturing" and inherited_metric.lower() in {
        "oee",
        "defect_rate",
        "sales_revenue",
        "otd_pct",
        "late_order_rate",
        "order_lead_time_days",
        "downtime_hours_by_reason",
    }:
        updated.strategy = "deterministic"

    base_rationale = fallback.rationale or previous_plan.rationale or "heuristic-planner"
    updated.rationale = f"{base_rationale}|implicit-metric-followup"
    if relative_window is not None:
        updated.rationale = f"{updated.rationale}|relative_window={relative_window[1]}_{relative_window[0]}"
    return _sanitize_plan(updated)


def _detect_nonheavy_dimensions(question: str, template: str) -> list[str]:
    """Detect dimension fields for non-heavy templates from Vietnamese keywords.

    Returns a list with the detected dimension (e.g., ['product_name']) or []
    if no match. Used to populate QueryPlan.dimensions for non-heavy so that
    build_nonheavy_deterministic_sql can match the dimension.
    """
    from planner_text import normalize_text
    text = normalize_text(question)

    if template == "commerce_logistics":
        if re.search(r"(san\s*pham|sku|product|sp\b)", text):
            return ["product_name"]
        if re.search(r"(kenh|channel|online|offline|marketplace)", text):
            return ["channel"]
        if re.search(r"(tai\s*xe|driver)", text):
            return ["driver_name"]
        if re.search(r"(tuyen|route|lo\s*trinh)", text):
            return ["route_name"]
        if re.search(r"(khach\s*hang|customer|kh\b)", text):
            return ["customer_name"]
        if re.search(r"(kho|warehouse)", text):
            return ["warehouse_name"]
    elif template == "mechanical_manufacturing":
        if re.search(r"(may|machine|cnc|thiet\s*bi)", text):
            return ["machine_name"]
        if re.search(r"(khach\s*hang|customer|kh\b)", text):
            return ["customer_name"]
        if re.search(r"(kenh|channel|direct|distributor|oem|export)", text):
            return ["channel"]
        # B3 — production line
        if re.search(r"(dong\s*san\s*xuat|production\s*line|day\s*chuyen|line\b)", text):
            return ["production_line"]
        # B4 — shift
        if re.search(r"(\bca\b|shift|ngay\s*dem|overtime|ca\s*lam|ca\s*dem|ca\s*ngay)", text):
            return ["shift"]
        if re.search(r"(san\s*pham|product|sku)", text):
            return ["product_name"]
    elif template == "real_estate_services":
        if re.search(r"(bat\s*dong\s*san|property|du\s*an|can\s*ho|bds)", text):
            return ["property_name"]
        if re.search(r"(moi\s*gioi|agent|nhan\s*vien\s*kinh\s*doanh|nvkd)", text):
            return ["agent_name"]

    return []


def _is_mechanical_total_revenue_question(question: str) -> bool:
    text = match_text(question)
    has_revenue = re.search(
        r"(doanh\s*thu|revenue|sales|gia\s*tri\s*don\s*hang|giá\s*trị\s*đơn\s*hàng|order\s*value)",
        text,
        flags=re.IGNORECASE,
    )
    has_entity = re.search(
        r"(san\s*pham|sản\s*phẩm|sku|khach\s*hang|khách\s*hàng|may|máy|machine|kenh|kênh|line|day\s*chuyen|dây\s*chuyền)",
        text,
        flags=re.IGNORECASE,
    )
    # F1 (dev brief 2026-07-11): a dimensionless revenue question ("Doanh thu tháng
    # này") is a total/by-channel ask even without the word "tổng" — requiring it
    # made this fall through to the product-breakdown builder below (dims=[] and
    # dims=["product_name"] produced byte-identical SQL, looking like a stale
    # cache). No entity keyword mentioned + a revenue keyword IS the total signal.
    return bool(has_revenue and not has_entity)


def _extract_explicit_month(question: str) -> str | None:
    text = match_text(question)
    # month + 4-digit year. QA re-test 2026-07-12: accept a PLAIN SPACE between the
    # month and year ("tháng 5 2026"), not only "/" or "năm"/"year" — plain space is
    # the most common phrasing and previously fell through to a no-filter (or
    # LLM-mis-parsed) query.
    match = re.search(
        r"(?:thang|tháng|month)\s*(\d{1,2})\s*(?:/|-|nam|năm|year)?\s*((?:19|20)\d{2})",
        text,
        flags=re.IGNORECASE,
    )
    if match:
        month = int(match.group(1))
        if month < 1 or month > 12:
            return None
        return f"{match.group(2)}-{month:02d}"
    # F1 (dev brief 2026-07-11): "tháng này"/"tháng nay" (this month) is an implicit
    # reference to the current calendar month — resolve it to an explicit YYYY-MM the
    # same way a stated "tháng 5/2026" would be, so the dimensionless-revenue builder
    # actually filters by period instead of running over all-time data with no filter
    # and no honesty notice. Downstream, run_pipeline's #7 current-period-empty→
    # latest-period fallback (sql_engine._is_current_period_question) still applies
    # when this bounded query returns 0 rows on freshly-imported historical data.
    if re.search(r"\b(?:thang|tháng)\s+(?:nay|này)\b", text, flags=re.IGNORECASE):
        return date.today().strftime("%Y-%m")
    # QA re-test 2026-07-12: a bare "tháng N" with NO year ("OEE tháng 5") must still
    # resolve to a concrete period (current year, month N), not fall through to an
    # all-time query on the deterministic path or a wrong-year period on the LLM path
    # ("OEE tháng 5" returned empty while "tháng 5 2026" worked). If the resolved
    # month has no data, run_pipeline's #7 fallback surfaces the latest period.
    bare = re.search(r"(?:thang|tháng)\s*(\d{1,2})\b", text, flags=re.IGNORECASE)
    if bare:
        month = int(bare.group(1))
        if 1 <= month <= 12:
            return f"{date.today().year}-{month:02d}"
    return None


def _extract_relative_time_window(question: str) -> tuple[str, int] | None:
    text = match_text(question)
    month_match = re.search(
        r"\b(\d{1,2})\s*(?:thang|tháng|months?)\s*(?:gan\s*day|gần\s*đây|gần\s*nhất|gan\s*nhat|qua|trở\s*lại|tro\s*lai)\b",
        text,
        flags=re.IGNORECASE,
    )
    if month_match:
        return ("month", max(1, int(month_match.group(1))))

    day_match = re.search(
        r"\b(\d{1,3})\s*(?:ngay|ngày|days?)\s*(?:gan\s*day|gần\s*đây|gần\s*nhất|gan\s*nhat|qua|trở\s*lại|tro\s*lai)\b",
        text,
        flags=re.IGNORECASE,
    )
    if day_match:
        return ("day", max(1, int(day_match.group(1))))

    return None


# ---------------------------------------------------------------------------
# pmo_task_tracking — deterministic heuristic plan
# ---------------------------------------------------------------------------

# Lead-department display names present in the OBT fact table. Turn a "... của
# <ban>" mention into an exact lead_department filter. _pmo_match_entity picks the
# longest accent-stripped match so "Công ty mẹ PTSC" beats a bare "PTSC".
_PMO_DEPARTMENTS: tuple[str, ...] = (
    "Ban Công nghiệp", "Ban Tài chính Kế toán", "Ban Quản trị Nguồn nhân lực",
    "PTSC Quảng Ngãi", "Ban Thương mại", "Ban Kế hoạch Đầu tư", "PTSC Supply Base",
    "Ban Nghiên cứu Phát triển và Chuyển đổi số", "PTSC Miền Trung", "Petro Hotel",
    "PTSC Thanh Hóa", "PTSC Marine", "PTSC GS", "Ban Kỹ thuật Sản xuất", "PTSC MC",
    "PTSC Đình Vũ", "Ban An Toàn Chất lượng", "PV Shipyard", "PTSC Sao Mai",
    "Phòng Văn phòng", "PTSC Long Phú", "Ban Pháp chế", "Công ty mẹ PTSC",
    "PTSC Phú Mỹ", "PV Security", "POS", "PPS",
)

# PTSC's own mã ban chức năng, as the Ban write them in a giao-ban question
# ("Ban KTSX có bao nhiêu nhiệm vụ", "nhiệm vụ của VP"). Keyed by the display name
# in the fact table, so a code, a spoken short name and the full name all resolve
# to the SAME filter. Two entries reconcile a spelling the table and the org chart
# disagree on: the table stores "Phòng Văn phòng" (the unit is called Văn phòng)
# and "Ban An Toàn Chất lượng" (written "Ban AT Chất lượng"). Codes whose unit
# never leads a task (BTGĐ / HĐQT / TK) are deliberately absent — an alias that
# resolves to nothing would filter an answer down to zero without saying why.
_PMO_DEPARTMENT_ALIASES: dict[str, tuple[str, ...]] = {
    "Ban An Toàn Chất lượng": ("atcl", "ban at chat luong", "at chat luong"),
    "Ban Công nghiệp": ("cn",),
    "Ban Kế hoạch Đầu tư": ("khdt",),
    "Ban Kỹ thuật Sản xuất": ("ktsx",),
    "Ban Nghiên cứu Phát triển và Chuyển đổi số": ("ncpt",),
    "Ban Pháp chế": ("pc",),
    "Ban Quản trị Nguồn nhân lực": ("qtnl",),
    "Ban Thương mại": ("tm",),
    "Ban Tài chính Kế toán": ("tckt",),
    "Phòng Văn phòng": ("vp", "van phong"),
    "PTSC Long Phú": ("longphu", "long phu"),
    "PTSC Supply Base": ("psb", "supply base"),
    "PTSC GS": ("gs",),
    "PTSC Miền Trung": ("mientrung", "mien trung"),
    "PV Shipyard": ("shipyard",),
    "PTSC Phú Mỹ": ("phumy", "phu my"),
    "PTSC Đình Vũ": ("dinhvu", "dinh vu"),
    "PTSC Quảng Ngãi": ("quangngai", "quang ngai"),
    "PTSC Thanh Hóa": ("thanhhoa", "thanh hoa"),
    "PTSC Sao Mai": ("pvsb", "sao mai"),
    "PV Security": ("security",),
    "Petro Hotel": ("petrohotel",),
    "PTSC MC": ("mc",),
    "PTSC Marine": ("marine",),
    "Công ty mẹ PTSC": ("tct",),
}

# Mã danh mục ("bảng master") the Ban publish alongside the report: the task
# table stores task_group_code / task_type_code, so these are the codes actually
# present in the data, not a separate sheet. Departments have no code column —
# their codes live in _PMO_DEPARTMENT_ALIASES above.
_PMO_TASK_GROUP_CODES: dict[str, str] = {
    "ATSKMT": "An toàn sức khỏe môi trường", "BH": "Bảo hiểm", "BL": "Bảo lãnh",
    "CĐS": "Chuyển đổi số", "CL": "Chiến lược", "CNTT": "Công nghệ thông tin",
    "ĐT": "Đào tạo", "ĐTu": "Đầu tư", "K": "Khác", "KTPL": "Khen thưởng phúc lợi",
    "MA": "M&A", "NS": "Nhân sự", "PL": "Pháp lý", "PTKD": "Phát triển kinh doanh",
    "QLDA": "Quản lý dự án", "QTRR": "Quản trị rủi ro", "R&D": "R&D",
    "SKCT": "Sáng kiến cải tiến", "SXKD": "Sản xuất kinh doanh", "TC": "Tài chính",
    "TCT": "Tái cấu trúc", "TH": "Thương hiệu", "TT": "Truyền thông", "TV": "Tăng vốn",
    "VBQPNB": "Văn bản quy phạm nội bộ", "ASXH": "An sinh Xã hội",
}
_PMO_TASK_TYPE_CODES: dict[str, str] = {"TX": "Thường xuyên", "TT": "Trọng tâm", "C": "Chung"}

# The four catalogue dimensions a "danh mục" question can ask about, each with the
# phrases that name it. Order matters: the more specific phrase wins, so "nhóm
# công việc" is tested before the bare "ban".
_PMO_CATALOG_DIMS: tuple[tuple[str, str], ...] = (
    ("task_group_name", r"nhom cong viec|nhom nhiem vu|ma nhom|nhom viec"),
    ("task_type_name", r"loai nhiem vu|loai cong viec|ma loai"),
    ("task_status", r"tinh trang (?:cong viec|nhiem vu)|trang thai (?:cong viec|nhiem vu)|"
                    r"tinh trang|trang thai"),
    ("lead_department", r"ma ban(?: chuc nang)?|ban chuc nang|ban chu tri|don vi|\bban\b"),
)
_PMO_CATALOG_CUE = re.compile(
    r"danh muc|danh sach|liet ke|co nhung|co cac|gom nhung|gom cac|bao gom|"
    r"(?:cac|nhung) ma\b|co bao nhieu loai|co may loai"
)
# "ATCL là ban nào?", "SXKD nghĩa là gì?", "TT viết tắt của gì?" — the reader is
# asking WHAT A CODE MEANS, not for a breakdown across every group.
_PMO_IDENTIFY_CUE = re.compile(
    r"\bla (?:ma |ten |viet tat )?[a-z ]{0,24}?(?:gi|nao)\b|nghia la|viet tat|ten day du|"
    r"\bung voi\b|tuong ung (?:voi|la)"
)


_PMO_TASK_GROUPS: tuple[str, ...] = (
    "Sản xuất kinh doanh", "Phát triển kinh doanh", "Đầu tư", "Tài chính",
    "Tái cấu trúc", "Nhân sự", "Chuyển đổi số", "Pháp lý",
    "Văn bản quy phạm nội bộ", "An toàn sức khỏe môi trường", "Chưa phân loại",
    "Chiến lược", "Công nghệ thông tin", "Tăng vốn", "Thương hiệu", "Đào tạo",
    "Sáng kiến cải tiến", "Khen thưởng phúc lợi", "Truyền thông", "Bảo hiểm",
    "Quản trị rủi ro",
)

_PMO_PROGRESS_STALLED = re.compile(
    r"chua co tien trien|khong co tien trien|chua tien trien|khong tien trien"
)

# PMO snapshot limits (decision D2). A question naming a measure the PMO table does
# not have (and no task noun) is out of scope; deadline / duration questions need
# normalized due dates (P1); cross-period questions need >1 reporting snapshot.
# Answering any of these from the task table produced confident wrong answers
# (golden F3/F5/F12/F13: "Doanh thu PTSC Marine" → "17 nhiệm vụ").
_PMO_TASK_NOUN = re.compile(r"nhiem vu|cong viec|\bviec\b|hang muc|\btask")
_PMO_FOREIGN_MEASURE = re.compile(
    r"doanh thu|loi nhuan|chi phi|gia tri hop dong|ngan sach|dong tien|\boee\b|san luong|ton kho|cong no"
)
_PMO_DEADLINE_ASK = re.compile(r"han chot|truoc ngay|bao lau")
_PMO_TREND_ASK = re.compile(
    r"so voi (thang|ky|quy|nam|lan) (truoc|gan nhat)|xu huong|tang hay giam|tang giam|bien dong|qua cac (ky|thang|quy)"
)

# "Tình hình thực hiện nhiệm vụ đến nay thế nào?" is the first question every
# board member asks. Without a shape of its own it fell to the LLM planner, which
# picked a different breakdown on every run and once wrote a total that does not
# exist ("tổng khối lượng 326 nhiệm vụ"; the total is 389).
_PMO_OVERVIEW_ASK = re.compile(
    r"tong quan|tinh hinh|hien trang|tong the|danh gia chung|buc tranh"
)

_PMO_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "1": 1, "2": 2, "3": 3, "4": 4}
_PMO_TASK_CODE = re.compile(r"(?<![\d-])(20\d{2}-\d{3})(-\d{2})?(?![\d-])")

_PMO_RATIO_TERMS: tuple[tuple[str, str], ...] = (
    ("no_reason", r"chua (?:co )?giai trinh(?: ly do)?|chua co ly do|khong (?:co )?(?:giai trinh|ly do)"),
    ("explained", r"(?:da )?(?:co )?giai trinh(?: ly do)?|da co ly do"),
    ("no_status", r"chua (?:duoc )?cap nhat trang thai|chua co trang thai"),
    # "Cập nhật tiến độ" is how the board says "đã báo cáo kết quả": the snapshot's
    # progress_status column is empty on 381 of 389 tasks, so the only recorded
    # act of updating is task_result. Answering the wrong column would be worse
    # than answering this one.
    ("reported", r"(?:da )?(?:bao cao|cap nhat) (?:ket qua|tien do)|da co ket qua|da bao cao"),
    ("overdue", r"qua han|tre han"),
    ("focus", r"trong tam"),
    ("routine", r"thuong xuyen"),
    ("not_done", r"chua hoan thanh|chua xong|chua ket thuc"),
    ("done", r"hoan thanh"),
    ("stalled", r"chua (?:co )?tien trien|khong (?:co )?tien trien"),
)
_PMO_RATIO_POPULATION = re.compile(
    r"(?:trong|tren tong so|tren) (?:so |tong so |cac |nhung )*(?:nhiem vu|hang muc)(?P<pop>[^,?.]*)"
)
_PMO_RATIO_NOUN = re.compile(r"nhiem vu|hang muc")


def _pmo_ratio_terms(text: str, offset: int = 0) -> list[tuple[int, str]]:
    found: list[tuple[int, int, str]] = []
    for key, pattern in _PMO_RATIO_TERMS:
        for match in re.finditer(pattern, text):
            if not any(start <= match.start() < end for start, end, _ in found):
                found.append((match.start(), match.end(), key))
    return [(start + offset, key) for start, _, key in sorted(found)]


def pmo_ratio_roles(ntext: str) -> tuple[str | None, list[str]]:
    """Return the numerator condition and explicit population conditions."""
    # "tỉ lệ" and "tỷ lệ" are both standard Vietnamese and normalize to different
    # ASCII (ti / ty), so matching only one spelling silently downgraded half the
    # ratio questions to a plain count of the numerator.
    anchor = re.search(r"t[yi] le|t[yi] trong|phan tram|%", ntext)
    if not anchor:
        return None, []
    population_match = _PMO_RATIO_POPULATION.search(ntext)
    if population_match:
        population = [key for _, key in _pmo_ratio_terms(population_match.group("pop"))]
        rest = (
            ntext[:population_match.start()]
            + " " * (population_match.end() - population_match.start())
            + ntext[population_match.end():]
        )
        others = [key for _, key in _pmo_ratio_terms(rest)]
        return (others[-1] if others else None), population
    noun = _PMO_RATIO_NOUN.search(ntext, anchor.end())
    terms = _pmo_ratio_terms(ntext[anchor.end():], anchor.end())
    if noun is None:
        keys = [key for _, key in terms]
        return (keys[0] if keys else None), keys[1:]
    before = [key for position, key in terms if position < noun.start()]
    after = [key for position, key in terms if position >= noun.start()]
    if before:
        return before[0], after
    return (after[-1] if after else None), after[:-1]


@dataclass
class _PmoP1Parse:
    ntext: str
    tags: list[str] = field(default_factory=list)
    dim: str = ""
    lookup: bool = False


def _pmo_consume(p: _PmoP1Parse, pattern: str) -> re.Match[str] | None:
    match = re.search(pattern, p.ntext)
    if match:
        p.ntext = p.ntext[:match.start()] + " _ " + p.ntext[match.end():]
    return match


def _pmo_p1_parse(ntext: str) -> _PmoP1Parse:
    """Parse P1 filters before P0 detectors and consume matched spans."""
    p = _PmoP1Parse(ntext=ntext)

    match = _PMO_TASK_CODE.search(p.ntext)
    if match:
        p.tags.append(
            f"pmo_subcode={match.group(1)}{match.group(2)}"
            if match.group(2) else f"pmo_code={match.group(1)}"
        )
        p.lookup = True
        p.ntext = p.ntext[:match.start()] + " _ " + p.ntext[match.end():]

    # Deadlines (D8/D9) are consumed before P0 overdue detectors.
    if _pmo_consume(p, r"(?:da )?qua (?:moc )?han nhung (?:bao cao )?chua (?:ghi|danh dau|bao) (?:la )?qua han"):
        p.tags.append("pmo_due_unmarked=1")
    match = _pmo_consume(p, r"qua han (?:tren|hon|qua|tu|it nhat) (\d+) (thang|ngay)")
    if match:
        p.tags += ["pmo_overdue=1", f"pmo_overdue_days={int(match.group(1)) * (30 if match.group(2) == 'thang' else 1)}"]
    if _pmo_consume(p, r"qua han lau nhat|qua han (?:cu|som) nhat|tre han lau nhat"):
        p.tags += ["pmo_overdue=1", "pmo_overdue_oldest=1"]
    if _pmo_consume(p, r"qua han bao lau"):
        p.tags += ["pmo_overdue=1", "pmo_sort=days_overdue"]
    match = _pmo_consume(
        p,
        r"sap (?:den|het) han(?: trong (\d+) ngay(?: toi|sap toi)?)?"
        r"|(?:den|het) han trong (\d+) ngay (?:toi|sap toi)",
    )
    if match:
        p.tags.append(f"pmo_due_within={int(match.group(1) or match.group(2) or 30)}")
    match = _pmo_consume(
        p,
        r"(?:den han|het han|co han|han)(?: trong| vao)? (?:quy|q) ?(iv|iii|ii|i|[1-4]) ?/ ?(\d{4})",
    )
    if match:
        p.tags.append(f"pmo_due_q={match.group(2)}-Q{_PMO_ROMAN[match.group(1)]}")
    match = _pmo_consume(
        p,
        r"(?:den han|het han|co han|han)(?: trong| vao)? thang (\d{1,2}) ?/ ?(\d{4})",
    )
    if match:
        p.tags.append(f"pmo_due_m={match.group(2)}-{int(match.group(1)):02d}")
    if _pmo_consume(p, r"khong co (?:moc )?(?:thoi )?han(?: cu the)?|khong co deadline|chua co (?:moc )?han(?: cu the)?"):
        p.tags.append("pmo_due_none=1")

    # Carry-over — Khung báo cáo giao ban M / PS / C-mm/yyyy codes.
    if _pmo_consume(
        p,
        r"moi (?:duoc )?(?:giao|neu|phat sinh)(?: ra)?(?: tai| trong)? (?:cuoc hop|ky hop|giaoban)"
        r"(?: giaoban)?(?: ky nay| lan nay| nay)?",
    ):
        p.tags.append("pmo_origin=M")
    if _pmo_consume(p, r"phat sinh (?:them )?tu (?:cuoc hop|ky hop|giaoban)(?: giaoban)? (?:lien )?truoc"):
        p.tags.append("pmo_origin=PS")
    if _pmo_consume(p, r"ton dong (?:qua nhieu ky(?: giaoban)?|lau) nhat|ton (?:lau|nhieu ky) nhat|treo lau nhat"):
        p.tags.append("pmo_origin=oldest")
    match = _pmo_consume(
        p,
        r"ton dong tu (?:cac )?(?:ky )?(?:giaoban )?(?:nam )?(\d{4}) (?:tro ve truoc|tro ve)"
        r"|ton dong (?:tu )?truoc nam (\d{4})",
    )
    if match:
        p.tags.append(f"pmo_origin_to={int(match.group(1)) if match.group(1) else int(match.group(2)) - 1}-12")
    match = _pmo_consume(p, r"(?:tu|co tu) (?:ky |cuoc hop )?(?:giaoban )?thang (\d{1,2}) ?/ ?(\d{4})")
    if match:
        p.tags.append(f"pmo_origin_at={match.group(2)}-{int(match.group(1)):02d}")

    # Explanation and missing-status filters.
    if _pmo_consume(p, r"chua (?:co )?giai trinh(?: ly do)?|chua co ly do|khong (?:co )?(?:giai trinh|ly do)"):
        p.tags += ["pmo_reason=missing", "pmo_overdue=1"]
    elif _pmo_consume(p, r"(?:da )?(?:co )?giai trinh(?: ly do)?|da co ly do"):
        p.tags.append("pmo_reason=present")
    if _pmo_consume(p, r"chua (?:duoc )?cap nhat trang thai|chua co trang thai|khong co trang thai"):
        p.tags.append("pmo_status=no_status")

    # Cơ quan Tổng công ty vs đơn vị thành viên.
    hq = _pmo_consume(p, r"(?:khoi )?co quan (?:tong cong ty|tct)|khoi co quan|cac ban (?:chuyen mon|tham muu|co quan)")
    member = _pmo_consume(p, r"don vi thanh vien(\s+nao)?|khoi don vi")
    if (hq and member) or _pmo_consume(p, r"theo khoi|tung khoi|moi khoi"):
        p.dim = "unit_type"
    elif hq:
        p.tags.append("pmo_org=hq")
    elif member:
        p.tags.append("pmo_org=member")
        if member.group(1):
            p.dim = "lead_department"

    seen: set[str] = set()
    p.tags = [tag for tag in p.tags if not (tag in seen or seen.add(tag))]
    return p


def _pmo_abstain_reason(ntext: str) -> str | None:
    if _PMO_FOREIGN_MEASURE.search(ntext) and not _PMO_TASK_NOUN.search(ntext):
        return "pmo_foreign_measure"
    # "chưa có tiến triển so với kỳ trước" is a progress_status VALUE, not a trend ask.
    if _PMO_TREND_ASK.search(ntext) and not _PMO_PROGRESS_STALLED.search(ntext):
        return "pmo_single_snapshot"
    if _PMO_DEADLINE_ASK.search(ntext):
        return "pmo_deadline"
    return None


def _pmo_match_entity(ntext: str, candidates: tuple[str, ...]) -> str | None:
    """Exact display name whose accent-stripped form appears in ntext (longest
    wins). ntext must already be normalize_text()-ed."""
    hits = _pmo_match_entities(ntext, candidates)
    return hits[0] if hits else None


def _pmo_entity_key_variants(name: str) -> list[str]:
    """Normalized keys a mention of `name` might appear as — the name itself, the
    "Phòng"/"Ban" colloquial swap, and the unit's mã ban chức năng. "Phòng" is the
    everyday colloquial synonym for "Ban" in Vietnamese office structure
    ("phòng kế hoạch đầu tư" for "Ban Kế hoạch Đầu tư") — without this alias the
    department goes unmatched and a same-worded task GROUP (e.g. "Đầu tư") wins
    as a false-positive substring instead."""
    key = normalize_text(name)
    variants = [key]
    if key.startswith("ban "):
        variants.append("phong " + key[len("ban "):])
    variants.extend(_PMO_DEPARTMENT_ALIASES.get(name, ()))
    return variants


def _pmo_match_entities(ntext: str, candidates: tuple[str, ...]) -> list[str]:
    """All display names whose accent-stripped form appears in ntext, longest
    first, with a name that is merely a substring of a longer match dropped."""
    hits = [
        name for name in candidates
        if len(normalize_text(name)) >= 3
        and any(
            re.search(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])", ntext)
            for key in _pmo_entity_key_variants(name)
        )
    ]
    hits.sort(key=lambda n: len(normalize_text(n)), reverse=True)
    kept: list[str] = []
    for name in hits:
        nk = normalize_text(name)
        if not any(nk != normalize_text(k) and nk in normalize_text(k) for k in kept):
            kept.append(name)
    return kept


def _pmo_catalog_dim_hint(ntext: str) -> tuple[str, int, int] | None:
    """The catalogue dimension the question names, with the span of the phrase."""
    for dim, pattern in _PMO_CATALOG_DIMS:
        match = re.search(pattern, ntext)
        if match:
            return dim, match.start(), match.end()
    return None


# Codes whose letters are also ordinary Vietnamese words once diacritics are
# stripped ("mã" → ma). They only win when the question names no other code.
_PMO_WORD_LIKE_CODES = {"ma", "tc", "k"}


def _pmo_code_target(ntext: str, dim_hint: str | None) -> tuple[str, str, str] | None:
    """Resolve a mã danh mục written in the question to (dim, filter tag, code).

    The same code can mean two things — TT is both a loại nhiệm vụ (Trọng tâm)
    and a nhóm công việc (Truyền thông), TCT is both a đơn vị (Công ty mẹ PTSC)
    and a nhóm (Tái cấu trúc) — so the dimension the question names decides, and
    only when it names none do we fall back to a fixed order.
    """
    def _present(code: str) -> bool:
        key = normalize_text(code)
        if key in _PMO_WORD_LIKE_CODES and re.search(rf"(?<![a-z0-9]){key}(?![a-z0-9])", ntext):
            # "mã SXKD là nhóm gì" contains the word "mã", which strips to the
            # same letters as the M&A code — and matched it, answering about M&A.
            # A code that is also an everyday word only counts when the question
            # names no other code.
            return not _other_code_present(key)
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])", ntext))

    def _other_code_present(key: str) -> bool:
        codes = {
            *(alias for aliases in _PMO_DEPARTMENT_ALIASES.values() for alias in aliases),
            *_PMO_TASK_GROUP_CODES,
            *_PMO_TASK_TYPE_CODES,
        }
        return any(
            normalize_text(code) != key
            and re.search(rf"(?<![a-z0-9]){re.escape(normalize_text(code))}(?![a-z0-9])", ntext)
            for code in codes
        )

    candidates: list[tuple[str, str, str]] = []
    for department, aliases in _PMO_DEPARTMENT_ALIASES.items():
        matched = next((alias for alias in aliases if _present(alias)), "")
        if matched:
            candidates.append(("lead_department", f"pmo_dept={department}", matched.upper()))
            break
    # Loại nhiệm vụ before nhóm công việc: TT is both Trọng tâm and Truyền thông,
    # and on this report the loại is what "TT" means to a reader nine times out of
    # ten. Naming the dimension ("TT là nhóm công việc gì") still wins.
    for code in _PMO_TASK_TYPE_CODES:
        if _present(code):
            candidates.append(("task_type_name", f"pmo_type={code}", code))
            break
    for code, group in _PMO_TASK_GROUP_CODES.items():
        if _present(code):
            candidates.append(("task_group_name", f"pmo_group={group}", code))
            break
    if not candidates:
        return None
    if dim_hint:
        for dim, tag, code in candidates:
            if dim == dim_hint:
                return dim, tag, code
    return candidates[0]


_PMO_CODE_DIM_NOUNS = {
    "lead_department": "ban",
    "task_group_name": "nhóm công việc",
    "task_type_name": "loại nhiệm vụ",
}


def _pmo_code_alternate(code: str, chosen_dim: str) -> str:
    """The OTHER catalogue the same code belongs to, as "<noun>:<name>".

    TT is Trọng tâm (loại) and Truyền thông (nhóm); TCT is Công ty mẹ PTSC (đơn
    vị) and Tái cấu trúc (nhóm). Answering one reading silently leaves the reader
    to wonder about the other, so the answer names it.
    """
    key = normalize_text(code)
    for dim, name in (
        ("lead_department", next((dept for dept, aliases in _PMO_DEPARTMENT_ALIASES.items()
                                  if any(normalize_text(alias) == key for alias in aliases)), "")),
        ("task_group_name", next((group for group_code, group in _PMO_TASK_GROUP_CODES.items()
                                  if normalize_text(group_code) == key), "")),
        ("task_type_name", _PMO_TASK_TYPE_CODES.get(code.upper(), "")),
    ):
        if name and dim != chosen_dim:
            return f"{_PMO_CODE_DIM_NOUNS[dim]}:{name}"
    return ""


_PMO_ENTITY_FILTER_TAGS = ("pmo_dept=", "pmo_depts=", "pmo_group=", "pmo_type=")


def _pmo_catalog_request(ntext: str, tags: list[str]) -> tuple[str, list[str]] | None:
    """(dimension, tags) for a master-data question, or None.

    Two shapes of question land here. "ATCL là ban nào?" asks what one code
    means — answered by that one catalogue row. "Có những nhóm công việc nào?"
    asks for the catalogue itself. Neither is a breakdown of tasks, which is what
    the planner used to build: the old answer to "ATCL là ban nào" was a ranking
    of all 27 departments with the named one silently dropped.
    """
    hint = _pmo_catalog_dim_hint(ntext)
    dim_hint = hint[0] if hint else None

    if _PMO_IDENTIFY_CUE.search(ntext):
        target = _pmo_code_target(ntext, dim_hint)
        if target:
            dim, entity_tag, code = target
            # Drop any other entity filter the generic matcher already added: a
            # code that also names another dimension would AND two filters and
            # answer with an empty catalogue.
            kept = [tag for tag in tags if not tag.startswith(_PMO_ENTITY_FILTER_TAGS)]
            resolved = [*kept, entity_tag, f"pmo_catalog_code={code}"]
            alternate = _pmo_code_alternate(code, dim)
            if alternate:
                resolved.append(f"pmo_catalog_alt={alternate}")
            return dim, resolved

    if not hint or not _PMO_CATALOG_CUE.search(ntext):
        return None
    dim, start, end = hint
    # "Liệt kê nhiệm vụ của Ban Thương mại" also contains a catalogue cue and the
    # word "ban". What separates it is that it still asks about TASKS once the
    # dimension phrase is removed.
    remainder = f"{ntext[:start]} {ntext[end:]}"
    if _PMO_TASK_NOUN.search(remainder):
        return None
    if any(tag.startswith(_PMO_ENTITY_FILTER_TAGS) for tag in tags):
        return None
    return dim, list(tags)


def pmo_catalog_question(ntext: str) -> bool:
    """True when the text asks about the PMO master data (a code or a catalogue).

    Exposed for the request-intent layer, whose "short ASCII question" heuristic
    otherwise treats "mã TT là gì" as chit-chat.
    """
    return _pmo_catalog_request(ntext, []) is not None


def _pmo_heuristic_plan(question: str) -> QueryPlan | None:
    """Deterministic plan for common pmo_task_tracking questions. Returns None for
    anything that isn't a recognisably simple count / ranking / ratio / list ask,
    so open-ended questions still reach the template-aware LLM path."""
    ntext = normalize_text(question)
    # "giao ban" (the review meeting) is PMO's most common word and contains the token
    # "ban" (department). The bare "o ban" dim alternative matched inside "gia-o ban",
    # set dim=lead_department and DROPPED the named department's filter (golden F1/F2).
    # Collapse the meeting noun to one token before any dimension/entity matching.
    ntext = re.sub(r"\bgiao ban\b", "giaoban", ntext)
    ratio_text = ntext
    p1 = _pmo_p1_parse(ntext)
    ntext = p1.ntext
    abstain_reason = _pmo_abstain_reason(ntext)
    if abstain_reason:
        return QueryPlan(
            intent="generic",
            query_mode="generic",
            strategy="deterministic",
            complexity="low",
            detail_level="summary",
            abstain=True,
            abstain_reason=abstain_reason,
            rationale=f"heuristic-planner|pmo-abstain:{abstain_reason}",
        )

    dim = ""
    if re.search(
        r"theo ban|moi ban|tung ban|cac ban|ban chu tri|ban nao|nhung ban|thuoc ban|\bo ban\b|"
        r"theo don vi|theo phong ban|moi don vi|tung don vi|don vi nao|"
        r"moi phong|tung phong|phong nao|nhung phong|"
        r"top\s*\d+\s*(ban|don vi|phong)|(ban|don vi|phong)\s+(nao\s+)?(co\s+)?(nhieu|it)\s*(nhiem vu\s*)?nhat", ntext):
        dim = "lead_department"
    elif re.search(
        r"theo nhom|nhom cong viec|theo linh vuc|moi nhom|tung nhom|nhom nao|co cau danh muc|"
        r"top\s*\d+\s*nhom|nhom\s+(cong viec\s+)?(nao\s+)?(co\s+)?(nhieu|it)\s*(nhiem vu\s*)?nhat", ntext):
        dim = "task_group_name"
    elif re.search(r"theo loai|loai nhiem vu|moi loai|tung loai|loai nao", ntext) or (
        re.search(r"trong tam", ntext) and re.search(r"thuong xuyen", ntext)
    ):
        dim = "task_type_name"
    if p1.dim:
        dim = p1.dim

    tags: list[str] = list(p1.tags)
    # Ban KHĐT counts two different things (sheet "Metrics list-NVTT"): "nhiệm vụ"
    # = one task_code, "nhiệm vụ thành phần" = one subtask row. Default to the task;
    # only an explicit component noun switches to the subtask grain.
    if re.search(r"thanh phan|hang muc|nhiem vu con|subtask", ntext):
        tags.append("pmo_unit=subtask")
    depts = _pmo_match_entities(ntext, _PMO_DEPARTMENTS)
    groups = _pmo_match_entities(ntext, _PMO_TASK_GROUPS)
    # A group name that only appears as a substring of an already-matched department
    # name (e.g. "Tài chính" inside "Ban Tài chính Kế toán", "Đầu tư" inside "Ban Kế
    # hoạch Đầu tư") is not a separate mention — drop it, else a plain "của Ban Tài
    # chính Kế toán" picks up a spurious task_group_name filter that silently narrows
    # (or, on a department whose name shares no words with its own tasks' groups,
    # zeroes out) the result without the customer ever seeing why.
    if depts:
        _dept_norms = [normalize_text(d) for d in depts]
        groups = [g for g in groups if not any(normalize_text(g) in dn for dn in _dept_norms)]
    # "Nhóm công việc Đầu tư …" / "Ban chủ trì Ban Công nghiệp …" name ONE entity of
    # that dimension — it's a filter, not a breakdown. Only a plural/interrogative cue
    # ("mỗi/từng/các/những/theo … / … nào") keeps the breakdown (golden F9).
    _PLURAL_CUE = (
        r"\b(moi|tung|cac|nhung|theo)\s+(ban|don vi|phong|nhom)|"
        r"\b(ban|don vi|phong|nhom)(\s+cong viec)?\s+nao\b|co cau|xep hang"
    )
    if dim == "task_group_name" and len(groups) == 1 and not re.search(_PLURAL_CUE, ntext):
        dim = ""
    if dim == "lead_department" and len(depts) == 1 and not re.search(_PLURAL_CUE, ntext):
        dim = ""
    # 2+ named departments → a comparison across exactly those departments.
    if len(depts) >= 2:
        # "~"-joined (rationale is "|"-delimited; names never contain "~").
        tags.append("pmo_depts=" + "~".join(depts))
        dim = "lead_department"
    elif depts and dim != "lead_department":
        tags.append(f"pmo_dept={depts[0]}")
    if groups and dim != "task_group_name":
        tags.append(f"pmo_group={groups[0]}")

    if dim != "task_type_name":
        if re.search(r"trong tam", ntext):
            tags.append("pmo_type=TT")
        elif re.search(r"thuong xuyen", ntext):
            tags.append("pmo_type=TX")

    # Bare "trễ" / "chậm" (no qualifier) is the everyday colloquial way to ask
    # "which department is most behind" — map it to the data-rich is_overdue flag
    # rather than task_status (whose 'chậm tiến độ' value has zero rows in this
    # dataset, so treating it as a status filter would silently return nothing).
    # "chậm tiến độ" spelled out still means the status; "chăm sóc" is not this.
    if re.search(r"qua han|tre han|qua moc|overdue|\btre\b|\bcham\b(?! tien do| soc)", ntext):
        tags.append("pmo_overdue=1")

    if re.search(r"dung tien do|bam tien do|dung han tien do", ntext):
        tags.append("pmo_status=on_track")
    elif re.search(r"cham tien do|tre tien do", ntext):
        tags.append("pmo_status=behind")
    elif re.search(r"chua hoan thanh|chua xong|chua ket thuc", ntext):
        # Must be tested BEFORE the plain "hoàn thành" branch: dropping the "chưa"
        # turns "bao nhiêu nhiệm vụ trọng tâm chưa hoàn thành" into its opposite
        # and answers 0 — a number the reader has no way to spot as wrong.
        tags.append("pmo_status=not_done")
    elif re.search(r"hoan thanh", ntext):
        tags.append("pmo_status=done")
    elif re.search(r"chua thuc hien|chua trien khai|chua lam|chua bat dau", ntext):
        tags.append("pmo_status=not_started")
    elif re.search(r"vuong mac|can ho tro", ntext):
        tags.append("pmo_status=blocked")

    if _PMO_PROGRESS_STALLED.search(ntext):
        tags.append("pmo_progress=stalled")
    # Self-report (task_status) vs review board (task_force_status) — the comparison
    # the schema comment calls out. Keeps any "đúng tiến độ" status tag: that is the
    # self-report side of the comparison.
    if re.search(
        r"(to cong tac|\btct\b).{0,40}\b(khac|lech|khong khop|mau thuan)\b"
        r"|tu (danh gia|bao cao)\b.{0,60}\b(khac|lech|khong khop)\b",
        ntext,
    ):
        tags.append("pmo_mismatch=1")

    # "Chưa báo cáo kết quả" is a row filter, not a column to show: the old
    # behaviour tagged it the same as "đã báo cáo kết quả" and counted all 389
    # tasks for a question about the 245 that have reported nothing.
    if re.search(r"(?:chua|khong) (?:bao cao|cap nhat|co) (?:duoc )?(?:ket qua|tien do)", ntext):
        tags.append("pmo_reported=0")
    elif re.search(r"da (?:bao cao|cap nhat) (?:ket qua|tien do)|da co ket qua", ntext):
        tags.append("pmo_reported=1")

    # Which free-text columns the answer must show (Khung báo cáo giao ban fields).
    # "cho ý kiến" alone ("… cần lãnh đạo cho ý kiến") is NOT a Tổ công tác comment ask.
    content: list[str] = []
    if re.search(r"ket qua", ntext):
        content.append("result")
    if re.search(r"vi sao|tai sao|nguyen nhan|ly do", ntext):
        content.append("reason")
    if re.search(r"y kien|nhan xet|gop y", ntext) and re.search(r"to cong tac|\btct\b", ntext):
        content.append("comments")
    if re.search(r"kien nghi|de xuat|de nghi", ntext):
        content.append("recommendation")
    if re.search(r"ke hoach tiep theo|ke hoach tiep|buoc tiep theo", ntext):
        content.append("plan")
    # Content asked for BY NAME also narrows the rows ("nhiệm vụ nào có kiến nghị").
    # The lookup default below only picks COLUMNS TO SHOW for a code the user named;
    # applying it as a row filter would answer "không tìm thấy" for the 98% of tasks
    # that carry no Tổ công tác comment.
    if content:
        tags.append("pmo_content_filter=1")
    elif p1.lookup:
        content = ["result", "plan", "reason", "comments", "recommendation"]
    if content:
        tags.append("pmo_content=" + "~".join(content))

    # "ít nhất" as adjacent words covers "ban nào ít nhất" but not the equally
    # natural "đơn vị nào có ÍT NHIỆM VỤ NHẤT" (fewest TASKS) — the measured noun
    # sits between "ít" and "nhất". Allow up to 3 words in between.
    order = "asc" if re.search(
        r"it nhat|thap nhat|tu it den nhieu|thap den cao|\bit\b(?:\s+\S+){0,5}\s+nhat\b", ntext
    ) else "desc"

    # "chi tiết" is deliberately bare (not "chi tiết các") — "chi tiết từng nhiệm vụ
    # của X" is the single most common daily drill-down follow-up after a ranking
    # answer, and it must not fall to the LLM planner: the LLM SQL prompt regularly
    # confuses a lead_department name for a task_group_name filter on this shape
    # (WHERE task_group_name = '<a department name>' → always 0 rows).
    #
    # is_list_strong: unambiguous "give me a list" words — always win.
    # is_list_weak: the "nhiệm vụ nào"/"việc nào" ("which tasks") interrogative —
    # ambiguous, because Vietnamese naturally embeds "X nào" as a suffix on ANY
    # dimension noun too ("loại nhiệm vụ NÀO", "nhóm công VIỆC NÀO", "ban NÀO chủ
    # trì..."). Two starter-question regressions found in QA from this: "Nhóm
    # công việc nào có nhiều nhiệm vụ nhất?" and "Loại nhiệm vụ nào chiếm tỷ lệ
    # cao nhất?" both matched the weak pattern as a *list* request and lost their
    # (correctly-detected) count_by_dim/ratio_by_dim breakdown. Fix: the weak
    # pattern only wins when no dimension was independently detected — whichever
    # a bare "$dim đã detect" question already resolved to a breakdown, that
    # takes priority over the ambiguous "…nào" phrasing.
    is_list_strong = bool(re.search(
        r"liet ke|danh sach|chi tiet|cho toi xem|cho xem|xem cac nhiem vu|xem nhiem vu|"
        r"gom nhung gi|gom gi|bao gom|gom co|cu the gom|"
        r"gom cac|ke ten|neu ten|neu ro|cu the la gi|cu the nhu the nao", ntext))
    is_list_weak = bool(re.search(r"nhung nhiem vu nao|nhiem vu nao|viec nao", ntext))
    is_list = is_list_strong or (is_list_weak and not dim)
    # A bare "tỷ lệ/chiếm tỷ lệ cao nhất" with NEITHER the "trọng tâm" NOR the
    # "báo cáo/cập nhật kết quả" anchor isn't asking for either of the two named
    # PMO ratio metrics — it's the generic "which has the biggest share" framing,
    # which a count_by_dim breakdown already answers (its narrative reports the
    # top result's % share). Without this gate, "Loại nhiệm vụ nào chiếm tỷ lệ
    # cao nhất?" defaulted to focus_task_ratio computed PER type-group, which is
    # tautologically 100% for the "Trọng tâm" group and 0% for the others.
    ratio_num, ratio_pop = pmo_ratio_roles(ratio_text)
    is_ratio = ratio_num is not None
    if is_ratio:
        tags.append(f"pmo_num={ratio_num}")
        if ratio_pop:
            tags.append("pmo_pop=" + "~".join(ratio_pop))
    is_count = bool(re.search(r"bao nhieu|so luong|tong so|co may|may nhiem vu", ntext))
    # "Có bao nhiêu BAN/NHÓM …" — the count target is a dimension → distinct count.
    distinct_dim = ""
    _dm = re.search(r"bao nhieu\s+(ban|don vi|phong ban|nhom cong viec|nhom|linh vuc|loai nhiem vu|loai)", ntext)
    if _dm:
        _tok = _dm.group(1)
        distinct_dim = (
            "task_group_name" if "nhom" in _tok or "linh vuc" in _tok
            else "task_type_name" if "loai" in _tok
            else "lead_department"
        )
    # "quá hạn nhiều nhất / ban nào / phân tích nguyên nhân" — a breakdown ask.
    wants_breakdown = bool(re.search(r"nhieu nhat|ban nao|don vi nao|nhom nao|o dau|tap trung|phan tich|nguyen nhan|xep hang", ntext))
    wants_summary = bool(re.search(r"tom tat|tinh hinh|tong quan", ntext)) and bool(depts or groups)

    metric = "total_subtasks"
    ratio_metric = {
        "focus": "focus_task_ratio",
        "routine": "routine_task_ratio",
        "overdue": "overdue_ratio",
        "explained": "explained_ratio",
        "no_reason": "unexplained_ratio",
        "reported": "reported_task_ratio",
        "no_status": "no_status_ratio",
        "done": "done_ratio",
        "stalled": "stalled_ratio",
    }.get(ratio_num or "", "focus_task_ratio")
    bare_entity_default = False
    catalog = _pmo_catalog_request(ntext, tags)
    if catalog:
        dim, tags = catalog
        shape = "catalog"
    elif p1.lookup and not (is_count or is_ratio):
        shape = "detail"
    elif is_list or (content and not (is_count or is_ratio)):
        shape = "detail"
    elif wants_summary and not (is_count or is_ratio or dim):
        shape = "entity_summary"
        dim = "lead_department" if depts else "task_group_name"
    elif _PMO_OVERVIEW_ASK.search(ntext) and not (is_count or is_ratio or dim or depts or groups):
        shape = "overview"
    elif distinct_dim and not dim:
        shape = "distinct_count"
        dim = distinct_dim
    elif is_ratio and dim:
        shape = "ratio_by_dim"
        metric = ratio_metric
    elif is_ratio:
        shape = "ratio"
        metric = ratio_metric
    elif dim:
        shape = "count_by_dim"
    elif is_count:
        shape = "scalar_count"
    elif ("pmo_overdue=1" in tags or "pmo_status=behind" in tags) and wants_breakdown:
        shape = "count_by_dim"
        dim = "lead_department"
    elif depts or groups:
        # A bare "PTSC Quảng Ngãi?" / "vậy còn Ban X thì sao?" — no measure word of
        # its own. Default to showing that entity's task list rather than falling
        # through to the LLM planner, which (observed in QA) loses the topic
        # entirely and invents a `revenue`/`doanh thu` metric for a plain
        # department mention. Tagged so a richer conversation-context follow-up
        # (which can recover e.g. the previous turn's "quá hạn" filter) still gets
        # first refusal in _apply_pmo_context_followup_to_fallback.
        shape = "detail"
        bare_entity_default = True
    else:
        return None

    seen_tags: set[str] = set()
    tags = [tag for tag in tags if not (tag in seen_tags or seen_tags.add(tag))]
    return _pmo_build_plan(
        tags, shape=shape, dim=dim, metric=metric, question=question, order=order,
        rationale_suffix="pmo-bare-entity" if bare_entity_default else "",
    )


# pmo_task_tracking shapes that name exactly one entity (department/group) and
# therefore support a bare-name follow-up ("vậy còn PTSC Quảng Ngãi thì sao?")
# swapping in a new entity while keeping everything else. count_by_dim /
# ratio_by_dim / distinct_count are themselves breakdowns across entities, so
# "what about X" doesn't apply to them the same way.
_PMO_ENTITY_SWAPPABLE_SHAPES = frozenset({"scalar_count", "detail", "ratio", "entity_summary"})

# Filters that survive a follow-up turn (the entity-swap case drops dept/group
# because it replaces them; the filter-refinement case keeps them).
_PMO_CARRIED_FILTER_KEYS = (
    "pmo_type", "pmo_overdue", "pmo_status", "pmo_metric", "pmo_num", "pmo_pop", "pmo_reason", "pmo_reported",
    "pmo_origin", "pmo_origin_to", "pmo_origin_at", "pmo_due_q", "pmo_due_m", "pmo_due_within",
    "pmo_overdue_days", "pmo_overdue_oldest", "pmo_due_unmarked", "pmo_due_none", "pmo_org", "pmo_unit",
)
_PMO_FILTER_FOLLOWUP_SHAPES = frozenset(
    {"scalar_count", "count_by_dim", "ratio", "ratio_by_dim", "detail", "entity_summary"}
)
# A follow-up that asks for the ROWS ("những nhiệm vụ quá hạn của ban này là
# gì?") must not inherit the previous turn's shape. Observed: after "Tổng hợp
# tình hình Ban Thương mại" (entity_summary) the follow-up kept entity_summary
# while the executed SQL was a detail SELECT, and the narrative answered "Không
# có chỉ số tổng hợp hợp lệ trong kết quả" over a perfectly good list of tasks.
_PMO_FOLLOWUP_LIST_PATTERN = re.compile(
    r"liet ke|danh sach|chi tiet|cho toi xem|cho xem|ke ten|neu ten|"
    r"nhung nhiem vu nao|nhiem vu nao|viec nao|gom nhung gi|gom gi|la gi"
)
# A bare condition named in a follow-up ("chỉ tính nhiệm vụ trọng tâm thôi").
_PMO_FOLLOWUP_CONDITIONS: tuple[tuple[str, str], ...] = (
    (r"trong tam", "pmo_type=TT"),
    (r"thuong xuyen", "pmo_type=TX"),
    (r"qua han|tre han", "pmo_overdue=1"),
    (r"chua cap nhat|chua co trang thai", "pmo_status=no_status"),
    (r"chua hoan thanh|chua xong|chua ket thuc", "pmo_status=not_done"),
    (r"hoan thanh", "pmo_status=done"),
    (r"chua co tien trien", "pmo_progress=stalled"),
    (r"chua giai trinh", "pmo_reason=missing"),
    (r"da giai trinh", "pmo_reason=present"),
)

# detect_limit's hardcoded fallback (used by every template) is 20 — right for a
# "top N customers" ranking over a large, open-ended entity set, wrong for "mỗi ban
# chủ trì có bao nhiêu nhiệm vụ" over PMO's small, closed dimension set (≤27
# departments / ≤25 groups / 3 types): silently truncating to 20 of 27 departments
# reads as ORCA only reporting on 20 of them, not as a deliberate top-20 view (QA
# feedback: "phải trả tất cả các ban/đơn vị chứ không giới hạn top 20").
_PMO_EXPLICIT_LIMIT_PATTERN = re.compile(
    r"top\s*\d+|\blay\s*\d+|\blimit\s*\d+|\d+\s*(ban|don vi|nhom|loai)\b", re.IGNORECASE)


def _pmo_breakdown_limit(question: str) -> int:
    """Limit for a count_by_dim/ratio_by_dim breakdown: the question's own explicit
    number ("top 5 ban…") is always honored; otherwise show the full dimension
    (dept/group/type cardinality is small and bounded) instead of an arbitrary
    top-20 that hides real departments from a "mỗi ban…" full-breakdown ask."""
    base = detect_limit(question)
    if base != 20 or _PMO_EXPLICIT_LIMIT_PATTERN.search(normalize_text(question)):
        return base
    return 50


# The dispatcher clamps every non-heavy LIMIT to 100 (build_nonheavy_deterministic_sql).
_PMO_DETAIL_MAX_ROWS = 100
_PMO_DETAIL_EXPLICIT_LIMIT = re.compile(
    r"top\s*\d+|\blay\s*\d+|\d+\s*(nhiem vu|viec|hang muc)\b"
)


def _pmo_detail_limit(question: str) -> int:
    """A filtered PMO list is small (one department ≤ 28 rows); show all of it unless
    the question asks for N. Truncation beyond 100 is disclosed by pmo_narrative."""
    if _PMO_DETAIL_EXPLICIT_LIMIT.search(normalize_text(question)):
        return detect_limit(question)
    return _PMO_DETAIL_MAX_ROWS


def _pmo_build_plan(
    tags: list[str],
    *,
    shape: str,
    dim: str,
    metric: str,
    question: str,
    order: str = "desc",
    rationale_suffix: str = "",
) -> QueryPlan:
    """Turn a resolved pmo_task_tracking shape + filter tags into a QueryPlan.
    Shared by _pmo_heuristic_plan (fresh questions) and
    _apply_pmo_context_followup_to_fallback (bare-entity follow-ups)."""
    full_tags = [f"pmo_shape={shape}", *tags]
    if dim:
        full_tags.append(f"pmo_dim={dim}")
    full_tags.append(f"pmo_order={order}")
    if shape in ("ratio", "ratio_by_dim"):
        full_tags.append(f"pmo_metric={metric}")
    rationale = "heuristic-planner|" + "|".join(full_tags)
    if rationale_suffix:
        rationale = f"{rationale}|{rationale_suffix}"

    if shape == "count_by_dim":
        query_mode, detail_level, complexity = "ranking", "summary", "medium"
        dimensions = [dim]
        requested = [dim, "so_luong_count"]
        kpis = ["tasks_by_group" if dim == "task_group_name" else "tasks_by_department"]
    elif shape == "ratio_by_dim":
        query_mode, detail_level, complexity = "ranking", "summary", "medium"
        dimensions = [dim]
        requested = [dim, metric, "so_luong_count"]
        kpis = [metric]
    elif shape == "entity_summary":
        query_mode, detail_level, complexity = "generic", "summary", "low"
        dimensions = [dim]
        requested = [
            dim,
            "so_luong_count",
            "so_nhiem_vu_qua_han_count",
            "so_nhiem_vu_qua_han_da_giai_trinh_count",
            "so_nhiem_vu_dung_tien_do_count",
            "so_nhiem_vu_chua_tien_trien_count",
            "so_nhiem_vu_chua_cap_nhat_count",
        ]
        kpis = ["total_tasks"]
    elif shape == "overview":
        query_mode, detail_level, complexity = "generic", "summary", "low"
        dimensions = []
        requested = [
            "so_luong_count",
            "so_nhiem_vu_qua_han_count",
            "so_nhiem_vu_qua_han_chua_giai_trinh_count",
            "so_nhiem_vu_da_bao_cao_ket_qua_count",
            "so_nhiem_vu_trong_tam_count",
            "so_nhiem_vu_dung_tien_do_count",
        ]
        kpis = ["total_tasks"]
    elif shape == "catalog":
        query_mode, detail_level, complexity = "generic", "summary", "low"
        dimensions = [dim]
        requested = ["ma_danh_muc", dim, "so_luong_count"]
        kpis = ["tasks_by_group" if dim == "task_group_name" else "tasks_by_department"]
    elif shape == "detail":
        query_mode, detail_level, complexity = "generic", "detail", "low"
        dimensions = []
        requested = ["subtask_code", "task_code", "subtask_name", "lead_department", "task_group_name",
                     "task_type_name", "task_status", "tinh_trang_han"]
        kpis = ["total_subtasks" if "pmo_unit=subtask" in tags else "total_tasks"]
    elif shape == "ratio":
        query_mode, detail_level, complexity = "generic", "summary", "low"
        dimensions = []
        requested = [metric, "so_luong_count"]
        kpis = [metric]
    elif shape == "distinct_count":
        query_mode, detail_level, complexity = "generic", "summary", "low"
        dimensions = []
        _alias = {"lead_department": "so_don_vi_count", "task_group_name": "so_nhom_count",
                  "task_type_name": "so_loai_count"}.get(dim, "so_don_vi_count")
        requested = [_alias]
        kpis = ["total_subtasks" if "pmo_unit=subtask" in tags else "total_tasks"]
    else:  # scalar_count
        query_mode, detail_level, complexity = "generic", "summary", "low"
        dimensions = []
        requested = ["so_luong_count"]
        kpis = ["total_subtasks" if "pmo_unit=subtask" in tags else "total_tasks"]

    effective_limit = (
        # A catalogue must list the whole dimension: showing 20 of 25 nhóm công
        # việc under a "có những … nào" question reads as the catalogue itself
        # being 20 entries long.
        _pmo_breakdown_limit(question) if shape in ("count_by_dim", "ratio_by_dim", "catalog")
        else _pmo_detail_limit(question) if shape == "detail"
        else detect_limit(question)
    )
    return QueryPlan(
        intent="generic",
        query_mode=query_mode,
        strategy="deterministic",
        complexity=complexity,
        detail_level=detail_level,
        dimensions=dimensions,
        kpis=kpis,
        ranking_metric=kpis[0],
        requested_fields=requested,
        coverage_profile=list(requested),
        time_grain="none",
        limit=effective_limit,
        hard_reasoning=False,
        rationale=rationale,
    )


def _pmo_tags_from_rationale(rationale: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in str(rationale or "").split("|"):
        if part.startswith("pmo_") and "=" in part:
            key, _, value = part.partition("=")
            out[key] = value
    return out


def _apply_pmo_context_followup_to_fallback(
    question: str,
    fallback: QueryPlan,
    conversation_context: dict[str, Any] | None,
) -> QueryPlan:
    """"Vậy còn PTSC Quảng Ngãi thì sao?" — a bare department/group name with no
    measure word of its own. _pmo_heuristic_plan already ran and found nothing
    (no count/ratio/list/dim keyword), which is exactly the signature of this
    follow-up shape: reuse the previous turn's PMO shape and filters, swapping
    in the newly-named entity. Without this, the question falls to the
    template-aware LLM planner, which loses the "quá hạn"/"trọng tâm" context
    entirely and (observed in QA) invents a `revenue`/`doanh thu` metric out of
    thin air for a plain department-only mention."""
    if get_current_org_template() != "pmo_task_tracking":
        return fallback
    _fallback_rationale = str(fallback.rationale or "")
    if "pmo_shape=" in _fallback_rationale and "pmo-bare-entity" not in _fallback_rationale:
        # Resolved via an explicit measure/list/ratio/dim keyword of its own —
        # trust it over conversation history. "pmo-bare-entity" plans (a lone
        # department/group name, no measure) still get first refusal here so a
        # richer context match (e.g. inheriting the previous "quá hạn" filter)
        # can improve on the generic default.
        return fallback
    if not isinstance(conversation_context, dict):
        return fallback
    previous_payload = conversation_context.get("previous_planner")
    if not isinstance(previous_payload, dict):
        return fallback
    previous_tags = _pmo_tags_from_rationale(str(previous_payload.get("rationale", "")))
    previous_shape = previous_tags.get("pmo_shape", "")
    if previous_shape not in _PMO_ENTITY_SWAPPABLE_SHAPES:
        return fallback

    ntext = normalize_text(question)
    new_depts = _pmo_match_entities(ntext, _PMO_DEPARTMENTS)
    new_groups = _pmo_match_entities(ntext, _PMO_TASK_GROUPS)
    if new_depts:
        _dept_norms = [normalize_text(d) for d in new_depts]
        new_groups = [g for g in new_groups if not any(normalize_text(g) in dn for dn in _dept_norms)]
    if not new_depts and not new_groups:
        return fallback  # no entity to swap in — leave the LLM path as-is

    carried_tags = [
        f"{key}={value}" for key, value in previous_tags.items()
        if key in _PMO_CARRIED_FILTER_KEYS
    ]
    if len(new_depts) >= 2:
        carried_tags.append("pmo_depts=" + "~".join(new_depts))
    elif new_depts:
        carried_tags.append(f"pmo_dept={new_depts[0]}")
    if new_groups:
        carried_tags.append(f"pmo_group={new_groups[0]}")

    return _pmo_build_plan(
        carried_tags,
        shape=previous_shape,
        dim="",
        metric=previous_tags.get("pmo_metric", "focus_task_ratio"),
        question=question,
        order=previous_tags.get("pmo_order", "desc"),
        rationale_suffix="pmo-context-followup",
    )


def _apply_pmo_filter_followup_to_fallback(
    question: str,
    fallback: QueryPlan,
    conversation_context: dict[str, Any] | None,
) -> QueryPlan:
    """"Chỉ tính nhiệm vụ trọng tâm thôi" — a bare CONDITION with no measure word
    and no entity of its own, so _pmo_heuristic_plan found no shape. Reuse the
    previous turn's shape AND dimension, adding the newly named condition.
    Without this the turn reaches the template-aware LLM planner, which (observed
    in the golden eval) answered a "mỗi nhóm có bao nhiêu nhiệm vụ" refinement
    with a focus RATIO plus two invented KPI columns, and the generic insight
    then narrated it with heavy filler ("đảo chiều", "phản ứng sớm")."""
    if get_current_org_template() != "pmo_task_tracking":
        return fallback
    if "pmo_shape=" in str(fallback.rationale or ""):
        return fallback
    if not isinstance(conversation_context, dict):
        return fallback
    previous_payload = conversation_context.get("previous_planner")
    if not isinstance(previous_payload, dict):
        return fallback
    previous_tags = _pmo_tags_from_rationale(str(previous_payload.get("rationale", "")))
    previous_shape = previous_tags.get("pmo_shape", "")
    if previous_shape not in _PMO_FILTER_FOLLOWUP_SHAPES:
        return fallback

    ntext = normalize_text(question)
    new_tags = [tag for pattern, tag in _PMO_FOLLOWUP_CONDITIONS if re.search(pattern, ntext)]
    if not new_tags:
        return fallback

    replaced = {tag.split("=", 1)[0] for tag in new_tags}
    carried = [
        f"{key}={value}" for key, value in previous_tags.items()
        if key in (*_PMO_CARRIED_FILTER_KEYS, "pmo_dept", "pmo_depts", "pmo_group", "pmo_progress")
        and key not in replaced
    ]
    asks_for_rows = bool(_PMO_FOLLOWUP_LIST_PATTERN.search(ntext))
    shape = "detail" if asks_for_rows else previous_shape
    return _pmo_build_plan(
        [*carried, *new_tags],
        shape=shape,
        dim="" if asks_for_rows else previous_tags.get("pmo_dim", ""),
        metric=previous_tags.get("pmo_metric", "focus_task_ratio"),
        question=question,
        order=previous_tags.get("pmo_order", "desc"),
        rationale_suffix="pmo-filter-followup",
    )


def heuristic_plan(question: str, primary_intent: str | None = None) -> QueryPlan:
    # T2 honest-abstain: out-of-schema measure (emissions/payroll/CSAT/safety) →
    # abstain instead of confidently answering an incidental dimension. Checked
    # first so it pre-empts dimension-keyword intent detection. None of the demo
    # script questions match these categories, so ordering is safe.
    _unsupported = detect_unsupported_measure(question)
    if _unsupported:
        return _sanitize_plan(
            QueryPlan(
                intent="generic",
                query_mode="generic",
                strategy="deterministic",
                complexity="low",
                detail_level="summary",
                abstain=True,
                abstain_reason=_unsupported,
                rationale=f"heuristic-planner|abstain:{_unsupported}",
            )
        )

    if get_current_org_template() == "pmo_task_tracking":
        _pmo_plan = _pmo_heuristic_plan(question)
        if _pmo_plan is not None:
            return _sanitize_plan(_pmo_plan)

    if should_use_demo_script_plan(question):
        if is_demo_q1_top_profit(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="project",
                    query_mode="ranking",
                    strategy="deterministic",
                    complexity="medium",
                    detail_level="summary",
                    dimensions=["project_name"],
                    kpis=["profit", "margin", "project_progress"],
                    ranking_metric="profit",
                    requested_fields=["project_name", "profit", "revenue", "margin", "planned_progress", "actual_progress_avg", "progress_gap", "period"],
                    coverage_profile=["project_name", "profit", "revenue", "margin", "planned_progress", "actual_progress_avg", "progress_gap", "period"],
                    time_grain="quarter",
                    limit=5,
                    hard_reasoning=False,
                    rationale="heuristic-demo-q1",
                )
            )

        if is_demo_q2_customer_share(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="customer",
                    query_mode="comparison",
                    strategy="deterministic",
                    complexity="hard",
                    detail_level="summary",
                    dimensions=["customer_name"],
                    kpis=["revenue", "profit", "margin", "project_value"],
                    ranking_metric="revenue",
                    requested_fields=["customer_name", "project_value", "revenue", "profit", "margin", "revenue_share_pct"],
                    coverage_profile=["customer_name", "project_value", "revenue", "profit", "margin", "revenue_share_pct"],
                    time_grain="none",
                    limit=20,
                    hard_reasoning=True,
                    rationale="heuristic-demo-q2",
                )
            )

        if is_demo_q3_customer_unpaid(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="customer",
                    query_mode="risk",
                    strategy="deterministic",
                    complexity="medium",
                    detail_level="summary",
                    dimensions=["customer_name"],
                    kpis=["billing_gap", "contract_progress"],
                    ranking_metric="billing_gap",
                    requested_fields=["customer_name", "total_contract_value", "total_billed", "billing_gap", "unpaid_pct"],
                    coverage_profile=["customer_name", "total_contract_value", "total_billed", "billing_gap", "unpaid_pct"],
                    time_grain="none",
                    limit=20,
                    hard_reasoning=False,
                    rationale="heuristic-demo-q3",
                )
            )

        if is_demo_q4_cost_spike(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="project",
                    query_mode="comparison",
                    strategy="deterministic",
                    complexity="medium",
                    detail_level="summary",
                    dimensions=["project_name"],
                    kpis=["cost"],
                    ranking_metric="cost",
                    requested_fields=["project_name", "period", "cost", "cost_prev_month", "cost_change_pct"],
                    coverage_profile=["project_name", "period", "cost", "cost_prev_month", "cost_change_pct"],
                    time_grain="month",
                    limit=20,
                    hard_reasoning=False,
                    rationale="heuristic-demo-q4",
                )
            )

        if is_demo_q5_progress_billing_mismatch(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="project",
                    query_mode="risk",
                    strategy="deterministic",
                    complexity="medium",
                    detail_level="summary",
                    dimensions=["project_name"],
                    kpis=["project_progress", "contract_progress", "billing_gap"],
                    ranking_metric="progress_gap",
                    requested_fields=["project_name", "actual_progress_avg", "planned_progress", "progress_gap", "total_contract_value", "total_billed", "billing_progress", "billing_gap"],
                    coverage_profile=["project_name", "actual_progress_avg", "planned_progress", "progress_gap", "total_contract_value", "total_billed", "billing_progress", "billing_gap"],
                    time_grain="none",
                    limit=20,
                    hard_reasoning=False,
                    rationale="heuristic-demo-q5",
                )
            )

        if is_demo_q6_causal(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="project",
                    query_mode="comparison",
                    strategy="deterministic",
                    complexity="hard",
                    detail_level="summary",
                    dimensions=["project_name"],
                    kpis=["revenue"],
                    ranking_metric="revenue",
                    requested_fields=[
                        "period_feb",
                        "period_mar",
                        "revenue_feb",
                        "revenue_mar",
                        "revenue_drop",
                        "active_contracts_feb",
                        "active_contracts_mar",
                        "top_negative_driver_project",
                        "top_negative_driver_delta",
                    ],
                    coverage_profile=[
                        "period_feb",
                        "period_mar",
                        "revenue_feb",
                        "revenue_mar",
                        "revenue_drop",
                        "active_contracts_feb",
                        "active_contracts_mar",
                        "top_negative_driver_project",
                        "top_negative_driver_delta",
                    ],
                    time_grain="month",
                    limit=1,
                    hard_reasoning=True,
                    rationale="heuristic-demo-q6",
                )
            )

        if is_demo_q8_board_report(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="project",
                    query_mode="breakdown",
                    strategy="deterministic",
                    complexity="medium",
                    detail_level="detail",
                    dimensions=["project_name"],
                    kpis=["profit", "revenue", "cost"],
                    ranking_metric="profit",
                    requested_fields=["period", "section", "item_name", "revenue", "cost", "profit", "metric_value"],
                    coverage_profile=["period", "section", "item_name", "revenue", "cost", "profit", "metric_value"],
                    time_grain="month",
                    limit=7,
                    hard_reasoning=False,
                    rationale="heuristic-demo-q8",
                )
            )

        if is_demo_q9_meta_oracle(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="generic",
                    query_mode="ranking",
                    strategy="deterministic",
                    complexity="medium",
                    detail_level="summary",
                    dimensions=[],
                    kpis=["revenue"],
                    ranking_metric="revenue",
                    requested_fields=["period", "priority", "board_question", "current_answer"],
                    coverage_profile=["period", "priority", "board_question", "current_answer"],
                    time_grain="month",
                    limit=5,
                    hard_reasoning=False,
                    rationale="heuristic-demo-q9",
                )
            )

        if is_demo_q7_bu_compare(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="business_unit",
                    query_mode="comparison",
                    strategy="deterministic",
                    complexity="medium",
                    detail_level="summary",
                    dimensions=["unit_name"],
                    kpis=["profit", "margin", "billing_gap"],
                    ranking_metric="margin",
                    requested_fields=["operation_zone", "unit_name", "revenue", "cost", "profit", "margin", "total_contract_value", "total_billed", "collection_rate", "billing_gap"],
                    coverage_profile=["operation_zone", "unit_name", "revenue", "cost", "profit", "margin", "total_contract_value", "total_billed", "collection_rate", "billing_gap"],
                    time_grain="year",
                    limit=3,
                    hard_reasoning=False,
                    rationale="heuristic-demo-q7",
                )
            )

    intent = detect_intent(question, primary_intent)
    query_mode = detect_mode(question)
    detail_level = detect_detail_level(question, query_mode)
    hard_reasoning = bool(HARD_PATTERN.search(match_text(question)))
    if should_use_demo_script_plan(question) and (is_demo_q6_causal(question) or is_demo_q8_board_report(question) or is_demo_q9_meta_oracle(question)):
        hard_reasoning = False
    kpis = detect_kpis(question, intent=intent)
    explicit_kpis = list(kpis)
    search_text = match_text(question)
    if (
        intent == "project"
        and query_mode == "ranking"
        and re.search(r"(profit|loi\s*nhuan|lợi\s*nhuận)", search_text, flags=re.IGNORECASE)
        and re.search(r"(top\s*\d+|cao\s*nhat|cao\s*nhất|xep\s*hang|xếp\s*hạng)", search_text, flags=re.IGNORECASE)
    ):
        kpis = normalize_fields([
            "profit",
            "margin",
            "project_progress",
            *[kpi for kpi in kpis if kpi not in {"profit", "margin", "duration_vs_plan", "project_progress"}],
        ])[:3]
        explicit_kpis = list(kpis)

    if is_contract_type_count_question(question):
        return _sanitize_plan(
            QueryPlan(
                intent="contract",
                query_mode="breakdown",
                strategy="deterministic",
                complexity="low",
                detail_level="summary",
                dimensions=["contract_type"],
                kpis=["contract_count"],
                ranking_metric="contract_count",
                requested_fields=["contract_type", "contract_count"],
                coverage_profile=["contract_type", "contract_count"],
                time_grain="none",
                limit=detect_limit(question),
                hard_reasoning=False,
                rationale="heuristic-planner|contract_type_count",
            )
        )
    # F5 (dev brief 2026-07-11): RISK_METRIC_BY_ENTITY is a heavy-only mapping
    # ("asset" -> "asset_downtime_hours") and bypasses detect_kpis's own
    # LEGACY_KPI_TEMPLATE_MAP remap, so a non-heavy risk/ranking follow-up
    # (e.g. "máy nào tệ nhất?") resolved a heavy-only metric/profile whose
    # tables (fact_asset_utilization, dim_asset) don't exist for mechanical_manufacturing.
    # Apply the same template remap here so the follow-up path stays in-template.
    risk_metric = RISK_METRIC_BY_ENTITY.get(intent)
    if risk_metric:
        risk_metric = LEGACY_KPI_TEMPLATE_MAP.get(get_current_org_template(), {}).get(risk_metric, risk_metric)
    if query_mode == "risk":
        if risk_metric and not explicit_kpis:
            if risk_metric not in kpis:
                kpis = [risk_metric, *kpis]
            kpis = kpis[:3]

    customer_billing_risk = (
        intent == "customer"
        and query_mode == "risk"
        and any(kpi in {"billing_gap", "contract_progress"} for kpi in kpis)
    )
    if customer_billing_risk:
        kpis = normalize_fields(["billing_gap", "contract_progress", *kpis])[:3]

    complexity = "hard" if hard_reasoning else ("medium" if query_mode in {"comparison", "trend", "risk", "breakdown"} else "low")
    strategy = "deterministic" if (not hard_reasoning and query_mode in {"ranking", "comparison", "trend", "risk", "breakdown", "generic"}) else "llm"
    requested_fields = build_requested_fields(intent, detail_level, kpis)
    coverage_profile = build_coverage_profile(intent, detail_level, kpis)
    ranking_metric = (
        (risk_metric if (query_mode == "risk" and not explicit_kpis) else None)
        or (kpis[0] if kpis else "revenue")
    )
    if customer_billing_risk:
        requested_fields = ["customer_name", "total_contract_value", "total_billed", "billing_gap", "unpaid_pct"]
        coverage_profile = requested_fields
        ranking_metric = "billing_gap"

    # Non-heavy dimension detection: detect entity/dimension from Vietnamese keywords
    # when intent is 'generic' (heavy entities not matched).
    _nonheavy_dimensions: list[str] = []
    _current_tpl = get_current_org_template()
    if _current_tpl != "heavy_industry" and intent == "generic":
        _nonheavy_dimensions = _detect_nonheavy_dimensions(question, _current_tpl)
    if _current_tpl == "mechanical_manufacturing":
        if _is_mechanical_total_revenue_question(question):
            intent = "generic"
            query_mode = "generic"
            detail_level = "summary"
            kpis = ["sales_revenue"]
            explicit_kpis = list(kpis)
            _nonheavy_dimensions = []
            requested_fields = ["sales_revenue", "gross_profit", "order_count"]
            coverage_profile = requested_fields
            ranking_metric = "sales_revenue"

        normalized_for_template = match_text(question)
        mechanical_kpis = set(kpis)
        deterministic_mechanical_hard_pattern = (
            (
                "downtime_hours_by_reason" in mechanical_kpis
                and any(token in normalized_for_template for token in ("reason", "nguyen nhan", "dung may", "downtime"))
            )
            or (
                "defect_by_reason" in mechanical_kpis
                and any(token in normalized_for_template for token in ("pareto", "nguyen nhan loi", "ly do loi", "defect reason"))
            )
            or {"oee", "defect_rate", "downtime_hours_by_reason"}.issubset(mechanical_kpis)
        )
        if deterministic_mechanical_hard_pattern:
            hard_reasoning = False
            complexity = "medium"
            strategy = "deterministic"

    rationale = with_rank_direction_rationale("heuristic-planner", question)
    if _current_tpl == "mechanical_manufacturing" and _is_mechanical_total_revenue_question(question):
        rationale = f"{rationale}|total_aggregate"
    explicit_month = _extract_explicit_month(question)
    relative_window = _extract_relative_time_window(question)
    if explicit_month:
        rationale = f"{rationale}|explicit_month={explicit_month}"
    if relative_window is not None:
        rationale = f"{rationale}|relative_window={relative_window[1]}_{relative_window[0]}"

    # An explicit month ("trong tháng 5/2026") on an entity-ranking/aggregate
    # question is a time FILTER, not a grouping grain. Keep time_grain="none" so
    # _validate_sql_result_against_plan does not demand a period/date column —
    # that requirement forces an LLM correction that re-buckets the result by
    # period and loses the machine ranking (prod E2E blocker: "Máy nào downtime
    # nhiều nhất trong tháng 5" returned by-period instead of by-machine).
    _time_grain = detect_time_grain(question)
    _effective_dims = _nonheavy_dimensions or dimension_for_intent(intent)
    _time_dims = {"period", "month", "day", "date", "quarter", "year"}
    _has_entity_dim = any((d or "") not in _time_dims for d in (_effective_dims or []))
    # Comparison with an entity breakdown ("... thực tế so với kế hoạch theo máy
    # trong tháng 5") is also filter+entity, not period grain — without this the
    # plan keeps grain=month, _validate_sql_result_against_plan demands a period
    # column, and the LLM re-buckets the machine breakdown into period grain
    # (prod E2E F5). Bare time comparisons (no entity dim) keep their grain.
    if (explicit_month or relative_window is not None) and (
        query_mode in {"ranking", "risk", "generic"}
        or (query_mode == "comparison" and _has_entity_dim)
    ):
        _time_grain = "none"

    return _sanitize_plan(
        QueryPlan(
            intent=intent,
            query_mode=query_mode,
            strategy=strategy,
            complexity=complexity,
            detail_level=detail_level,
            dimensions=_nonheavy_dimensions or dimension_for_intent(intent),
            kpis=kpis,
            ranking_metric=ranking_metric,
            requested_fields=requested_fields,
            coverage_profile=coverage_profile,
            time_grain=_time_grain,
            limit=detect_limit(question),
            hard_reasoning=hard_reasoning,
            rationale=rationale,
        )
    )


# Mechanical KPIs whose deterministic builders are audited to match the dashboard
# exactly. These are the metrics where letting the LLM planner (or a refinement→llm
# flip) re-plan produces a DIVERGENT number instead of the dashboard-equivalent one
# (QA re-test 2026-07-12: OTD rendered 0.50 vs 44.4; "OEE tháng 5" empty). The runtime
# forces the deterministic builder for these (sql_engine._should_force_audited_deterministic),
# and _heuristic_confidence boosts them so build_query_plan short-circuits to the
# heuristic plan before the LLM planner runs. Single source of truth for both.
MECHANICAL_AUDITED_DETERMINISTIC_KPIS = frozenset({
    "oee",
    "defect_rate",
    "downtime_hours_by_reason",
    "otd_pct",
    "late_order_rate",
    "order_lead_time_days",
    "ar_days_outstanding",
})


def _heuristic_confidence(plan: QueryPlan, question: str) -> float:
    if str(plan.rationale or "").strip().lower().startswith("heuristic-demo-"):
        return 0.99
    # pmo_task_tracking hand-built plans have a deterministic builder keyed on the
    # pmo_shape= rationale tags — never let the LLM planner (which has no PMO
    # vocabulary and hallucinates heavy fields like project_progress) replace them.
    if "pmo_shape=" in str(plan.rationale or "").lower():
        return 0.97
    if plan.hard_reasoning or plan.complexity == "hard":
        return 0.2

    confidence = 0.55
    if plan.strategy == "deterministic":
        confidence += 0.2
    if plan.intent != "generic":
        confidence += 0.1
    if plan.query_mode in {"ranking", "comparison", "trend", "risk", "breakdown"}:
        confidence += 0.05
    if plan.dimensions:
        confidence += 0.05
    if plan.kpis:
        confidence += 0.05
    if (
        get_current_org_template() == "mechanical_manufacturing"
        and plan.strategy == "deterministic"
        and any(kpi in MECHANICAL_AUDITED_DETERMINISTIC_KPIS for kpi in plan.kpis)
    ):
        # These KPIs have audited mechanical deterministic builders. Keep the
        # LLM planner from replacing their strategy with dialect-unsafe SQL.
        confidence += 0.11
    if detect_limit(question) != 20:
        confidence += 0.03

    return min(0.99, confidence)


async def build_query_plan(
    question: str,
    primary_intent: str | None,
    conversation_context: dict[str, Any] | None,
) -> QueryPlan:
    fallback = heuristic_plan(question, primary_intent=primary_intent)
    # T2 honest-abstain short-circuits the LLM planner entirely: an out-of-schema
    # measure is unanswerable regardless of how the LLM would plan it, and we must
    # preserve the abstain flag (the LLM path would build a fresh, non-abstain plan).
    if getattr(fallback, "abstain", False):
        return fallback
    normalized_question = normalize_text(question)
    compact_question = normalize_compact(question)
    previous_rationale = ""
    if isinstance(conversation_context, dict) and isinstance(conversation_context.get("previous_planner"), dict):
        previous_planner = conversation_context.get("previous_planner") or {}
        previous_rationale = str(previous_planner.get("rationale", "")).strip().lower()
    demo_followup_context = previous_rationale in {"heuristic-demo-q1", "heuristic-demo-q2"}
    if (
        (should_use_demo_script_plan(question) or demo_followup_context)
        and isinstance(conversation_context, dict)
        and isinstance(conversation_context.get("previous_planner"), dict)
    ):
        previous_planner = conversation_context.get("previous_planner") or {}
        if (
            previous_rationale == "heuristic-demo-q1"
            and (
                fallback.intent == "customer"
                or "khach" in normalized_question
                or "khch" in compact_question
                or "customer" in normalized_question
                or "doanh" in normalized_question
                or "revenue" in normalized_question
            )
        ):
            fallback = heuristic_plan(
                "Cac du an nay dang phuc vu khach hang nao? Khach hang nao dang chiem ty trong doanh thu lon nhat?",
                primary_intent="customer",
            )
        elif (
            previous_rationale == "heuristic-demo-q2"
            and "billing" in normalize_text(question)
        ):
            fallback = heuristic_plan(
                "Trong so cac khach hang vua neu, ai dang co cong no billing cham hoac chua thanh toan tren 30%?",
                primary_intent="customer",
            )
    if should_use_demo_script_plan(question) and fallback.rationale == "heuristic-planner":
        if ("20" in normalized_question and "6" in normalized_question and ("chi phi" in normalized_question or "chi ph" in compact_question or "cost" in normalized_question)):
            fallback = heuristic_plan("Du an nao co chi phi tang dot bien tren 20% so voi thang truoc trong 6 thang qua?")
        elif ("15" in normalized_question and "billing" in normalized_question and ("tien do" in normalized_question or "progress" in normalized_question)):
            fallback = heuristic_plan("Du an nao dang tre tien do tren 15% nhung van duoc billing binh thuong - tuc la dang billing khong tuong xung voi thuc te thi cong?")
        elif ("active" in normalized_question and " 3 " in f" {normalized_question} " and " 2 " in f" {normalized_question} " and ("doanh" in normalized_question or "revenue" in normalized_question)):
            fallback = heuristic_plan("Tai sao doanh thu thang 3 thap hon thang 2 trong khi so luong hop dong active khong giam?")
        elif ("offshore" in normalized_question and "onshore" in normalized_question and "marine" in normalized_question):
            fallback = heuristic_plan("So sanh hieu qua tai chinh cua 3 don vi Offshore, Onshore va Marine theo bien loi nhuan va toc do thu hoi cong no trong 2024")
        elif (
            "top 3" in normalized_question
            and ("ban giam doc" in normalized_question or "ban gim c" in compact_question or "board" in normalized_question)
            and ("bao cao" in normalized_question or "bo co" in compact_question or "report" in normalized_question)
        ):
            fallback = heuristic_plan("Tao bao cao tom tat tinh hinh tai chinh thang nay de toi gui len ban giam doc - bao gom doanh thu, chi phi, loi nhuan, top 3 du an noi bat va 3 rui ro can chu y")
        elif (("giao ban" in normalized_question or "gio ban" in compact_question or "meeting" in normalized_question) and ("ban tai chinh" in normalized_question or "ban ti chnh" in compact_question or "finance" in normalized_question)):
            fallback = heuristic_plan("Neu hom nay la ngay hop giao ban cuoi thang, cau hoi nao ban giam doc thuong hoi ban tai chinh nhat - va cau tra loi hien tai la gi?")
    fallback = _apply_refinement_followup_to_fallback(question, fallback, conversation_context)
    fallback = _apply_metric_followup_to_fallback(question, fallback, conversation_context)
    fallback = _apply_context_metric_inheritance_to_fallback(question, fallback, conversation_context)
    fallback = _apply_resolved_reference_to_fallback(fallback, conversation_context)
    fallback = _apply_pmo_context_followup_to_fallback(question, fallback, conversation_context)
    fallback = _apply_pmo_filter_followup_to_fallback(question, fallback, conversation_context)
    heuristic_confidence = _heuristic_confidence(fallback, question)

    if heuristic_confidence > 0.9:
        return fallback

    is_pmo = get_current_org_template() == "pmo_task_tracking"
    allowed_dimensions, allowed_kpis = (
        _pmo_llm_catalog() if is_pmo else (sorted(VALID_DIMENSIONS), sorted(get_allowed_metrics()))
    )
    payload = {
        "question": question,
        "primary_intent": primary_intent,
        "conversation_context": conversation_context,
        "fallback_plan": fallback.model_dump(),
        "allowed_dimensions": allowed_dimensions,
        "allowed_kpis": allowed_kpis,
        "detail_levels": ["summary", "detail"],
    }

    try:
        planned = await generate_structured_output(
            kind="planner",
            system_prompt=PLANNER_SYSTEM_PROMPT,
            user_prompt=json.dumps(payload, ensure_ascii=False),
            model_type=QueryPlan,
            temperature=0.0,
            schema_name="query_plan",
            force_model=settings.INTENT_MODEL,
            force_mode="saving",
        )
        merged = _merge_kpis_with_fallback(planned, fallback)
        sanitized = _sanitize_plan(merged)
        if is_pmo:
            sanitized = _pmo_restrict_plan(sanitized)
        # If the LLM assigned a heavy_industry-only intent (asset/vendor/work_package/…)
        # to a non-heavy template, reset to "generic" — those intents have no corresponding
        # tables on commerce/real_estate/mechanical schemas.
        if sanitized.intent in COMPILER_FIRST_INTENTS and get_current_org_template() != "heavy_industry":
            sanitized = sanitized.model_copy(update={"intent": "generic"})
        refined = _apply_refinement_followup_to_fallback(question, sanitized, conversation_context)
        return _apply_resolved_reference_to_fallback(refined, conversation_context)
    except Exception:
        return fallback
