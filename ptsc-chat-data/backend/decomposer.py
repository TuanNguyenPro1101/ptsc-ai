"""Query Decomposer — detect multi-hop questions and produce execution plans.

Multi-hop questions require data from multiple fact tables or entity types
composed together. The decomposer breaks them into ordered sub-queries
that execute through the existing pipeline independently.

Two-stage detection:
1. Heuristic pass (fast, no LLM): regex patterns for Vietnamese multi-hop structures
2. LLM pass (only if heuristic is ambiguous): structured JSON from intent model

Priority: accuracy > UX > speed/cost.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any

from config import settings
from planner_text import normalize_text
from schemas import DecompositionPlan, SubQueryStep

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Vietnamese multi-hop signal patterns
# ---------------------------------------------------------------------------

# Connectors that join distinct concerns in one question
_MULTI_CONCERN_CONNECTORS = re.compile(
    r"(,\s*kèm\s+|,\s*bao\s*gồm\s+|,\s*và\s+(cả\s+)?|;\s*đồng\s*thời\s+|"
    r"\.\s*Ngoài\s*ra\s+|\.\s*Thêm\s*vào\s*đó\s+)",
    flags=re.IGNORECASE,
)

# Dependency chains: "of those", "among them", "for each"
_DEPENDENCY_PHRASES = re.compile(
    r"(của\s+(họ|những|các)\s|trong\s+số\s+đó|của\s+từng|cho\s+mỗi|per\s+each|"
    r"kèm\s+theo\s+|tương\s+ứng\s+|respectively)",
    flags=re.IGNORECASE,
)

# Cross-table filter: "that also", "but", "while", "which haven't"
_CROSS_FILTER_PHRASES = re.compile(
    r"(mà\s+(chưa|không|đã|đang|vẫn|cũng)|nhưng\s+(chưa|không|vẫn|đã)|"
    r"trong\s+khi\s+|while\s+|mặc\s+dù\s+|although\s+|"
    r"chưa\s+bao\s+giờ\s+|never\s+)",
    flags=re.IGNORECASE,
)

# Entity type keywords (template-agnostic core entities)
_ENTITY_KEYWORDS: dict[str, re.Pattern] = {
    "project": re.compile(r"(dự\s*án|du\s*an|project)", re.IGNORECASE),
    "customer": re.compile(r"(khách\s*hàng|khach\s*hang|customer)", re.IGNORECASE),
    "contract": re.compile(r"(hợp\s*đồng|hop\s*dong|contract)", re.IGNORECASE),
    "vendor": re.compile(r"(nhà\s*(cung\s*cấp|thầu)|nha\s*(cung\s*cap|thau)|vendor|supplier)", re.IGNORECASE),
    "employee": re.compile(r"(nhân\s*sự|nhan\s*su|employee|staff|nhân\s*viên)", re.IGNORECASE),
    "asset": re.compile(r"(tài\s*sản|tai\s*san|asset|thiết\s*bị)", re.IGNORECASE),
    "business_unit": re.compile(r"(đơn\s*vị|don\s*vi|business\s*unit|offshore|onshore|marine)", re.IGNORECASE),
    "work_package": re.compile(r"(gói\s*công\s*việc|goi\s*cong\s*viec|work\s*package|wbs)", re.IGNORECASE),
    # Commerce-specific
    "product": re.compile(r"(sản\s*phẩm|san\s*pham|product|sku)", re.IGNORECASE),
    "driver": re.compile(r"(tài\s*xế|tai\s*xe|driver)", re.IGNORECASE),
    "route": re.compile(r"(tuyến|tuyen|route)", re.IGNORECASE),
    "warehouse": re.compile(r"(kho|warehouse)", re.IGNORECASE),
    # Real estate
    "property": re.compile(r"(bất\s*động\s*sản|bat\s*dong\s*san|property|căn\s*hộ|can\s*ho)", re.IGNORECASE),
    "agent": re.compile(r"(môi\s*giới|moi\s*gioi|agent|sales)", re.IGNORECASE),
    # Mechanical
    "machine": re.compile(r"(máy|may|machine|cnc)", re.IGNORECASE),
}


def _detect_entity_types(question: str) -> list[str]:
    """Return entity types mentioned in the question."""
    found: list[str] = []
    for entity_type, pattern in _ENTITY_KEYWORDS.items():
        if pattern.search(question):
            found.append(entity_type)
    return found


def _heuristic_detect(question: str, template: str) -> tuple[bool, float, str]:
    """Fast regex-based multi-hop detection.

    Returns (is_multi_hop, confidence, rationale).
    """
    text = question.strip()
    signals: list[str] = []
    score = 0.0

    # Signal 1: Multiple entity types mentioned
    entity_types = _detect_entity_types(text)
    if len(entity_types) >= 3:
        score += 0.4
        signals.append(f"3+ entity types: {entity_types[:4]}")
    elif len(entity_types) == 2:
        score += 0.25
        signals.append(f"2 entity types: {entity_types}")

    # Signal 2: Multi-concern connectors ("kèm", "bao gồm", "và cả")
    if _MULTI_CONCERN_CONNECTORS.search(text):
        score += 0.25
        signals.append("multi-concern connector")

    # Signal 3: Dependency phrases ("của họ", "cho mỗi", "từng")
    if _DEPENDENCY_PHRASES.search(text):
        score += 0.2
        signals.append("dependency phrase")

    # Signal 4: Cross-table filter ("mà chưa", "nhưng không", "trong khi")
    if _CROSS_FILTER_PHRASES.search(text):
        score += 0.2
        signals.append("cross-table filter")

    # Signal 5: Question length (very long questions tend to be multi-hop)
    word_count = len(text.split())
    if word_count > 30:
        score += 0.1
        signals.append(f"long question ({word_count} words)")

    # Cap confidence at 0.95
    confidence = min(score, 0.95)
    is_multi_hop = confidence >= settings.DECOMPOSITION_CONFIDENCE_THRESHOLD
    rationale = "; ".join(signals) if signals else "no multi-hop signals"

    return is_multi_hop, confidence, rationale


def _build_heuristic_plan(
    question: str,
    entity_types: list[str],
    template: str,
) -> DecompositionPlan | None:
    """Build a decomposition plan purely from heuristic analysis.

    Returns None if the pattern is too complex for heuristic plan generation
    (will need LLM pass).
    """
    if len(entity_types) < 2:
        return None

    # Split on multi-concern connectors
    parts = _MULTI_CONCERN_CONNECTORS.split(question)
    # Filter out the connector matches (groups), keep only the content parts
    content_parts = [p.strip() for p in parts if p and len(p.strip()) > 10 and not _MULTI_CONCERN_CONNECTORS.match(p)]

    if len(content_parts) < 2:
        # Try splitting on dependency phrases
        content_parts = [p.strip() for p in _DEPENDENCY_PHRASES.split(question) if p and len(p.strip()) > 10]

    if len(content_parts) < 2:
        # Cannot split reliably — need LLM
        return None

    # Limit to max hops
    content_parts = content_parts[: settings.DECOMPOSITION_MAX_HOPS]

    steps: list[SubQueryStep] = []
    for i, part in enumerate(content_parts):
        step_id = f"step_{i + 1}"
        # Detect entity type for this part
        part_entities = _detect_entity_types(part)
        target_entity = part_entities[0] if part_entities else "generic"

        # Determine dependency
        depends_on: list[str] = []
        join_key: str | None = None
        if i > 0 and _DEPENDENCY_PHRASES.search(part):
            depends_on = [f"step_{i}"]
            # Infer join key from the previous step's entity
            prev_entity = steps[i - 1].target_entity_type if steps else "generic"
            join_key = f"{prev_entity}_id" if prev_entity != "generic" else None

        steps.append(
            SubQueryStep(
                step_id=step_id,
                description=part[:100],
                question_rewrite=part,
                target_entity_type=target_entity,
                depends_on=depends_on,
                join_key=join_key,
            )
        )

    if not steps or len(steps) < 2:
        return None

    # Determine composition strategy
    has_dependency = any(s.depends_on for s in steps)
    strategy = "filter_chain" if has_dependency else "join"

    return DecompositionPlan(
        is_multi_hop=True,
        confidence=0.75,  # heuristic plans get moderate confidence
        hop_count=len(steps),
        rationale="heuristic_split",
        steps=steps,
        composition_strategy=strategy,
    )


def _validate_plan(plan: DecompositionPlan, template: str) -> DecompositionPlan:
    """Validate plan: check cycles, table existence, hop cap.

    Returns plan with fallback_to_single_hop=True if invalid.
    """
    # Check hop count
    if plan.hop_count > settings.DECOMPOSITION_MAX_HOPS:
        plan.fallback_to_single_hop = True
        plan.fallback_reason = f"hop_count {plan.hop_count} exceeds max {settings.DECOMPOSITION_MAX_HOPS}"
        return plan

    # Check for cycles via topological sort
    step_ids = {s.step_id for s in plan.steps}
    visited: set[str] = set()
    in_progress: set[str] = set()
    step_map = {s.step_id: s for s in plan.steps}

    def has_cycle(step_id: str) -> bool:
        if step_id in in_progress:
            return True
        if step_id in visited:
            return False
        in_progress.add(step_id)
        step = step_map.get(step_id)
        if step:
            for dep in step.depends_on:
                if dep not in step_ids:
                    continue  # invalid dep reference, skip
                if has_cycle(dep):
                    return True
        in_progress.discard(step_id)
        visited.add(step_id)
        return False

    for sid in step_ids:
        if has_cycle(sid):
            plan.fallback_to_single_hop = True
            plan.fallback_reason = "circular dependency detected"
            logger.warning("Decomposition plan has circular dependency, falling back to single-hop")
            return plan

    # Validate tables against template schema
    try:
        from semantic import load_template_schema_ddl
        schema_ddl = load_template_schema_ddl(template)
        # Extract table names from DDL
        available_tables = {
            m.lower()
            for m in re.findall(
                r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+([a-zA-Z_][a-zA-Z0-9_]*)",
                schema_ddl,
                flags=re.IGNORECASE,
            )
        }
        for step in plan.steps:
            for table in step.target_tables:
                if table.lower() not in available_tables:
                    plan.fallback_to_single_hop = True
                    plan.fallback_reason = f"table '{table}' not in template '{template}'"
                    return plan
    except Exception:
        pass  # If schema loading fails, don't block

    return plan


async def decompose(
    question: str,
    template: str,
    conversation_context: dict[str, Any] | None,
) -> DecompositionPlan:
    """Main entry point: detect multi-hop and produce plan.

    Returns DecompositionPlan with is_multi_hop=False for single-hop questions.
    """
    if not settings.ENABLE_QUERY_DECOMPOSITION:
        return DecompositionPlan(is_multi_hop=False, confidence=1.0, rationale="decomposition_disabled")

    # Skip decomposition for follow-up questions (context already narrows scope)
    if conversation_context and conversation_context.get("focus_dimension"):
        return DecompositionPlan(is_multi_hop=False, confidence=1.0, rationale="followup_skip")

    start = time.time()

    # Stage 1: Heuristic detection
    is_multi_hop, confidence, rationale = _heuristic_detect(question, template)

    if not is_multi_hop:
        return DecompositionPlan(
            is_multi_hop=False,
            confidence=confidence,
            rationale=f"single_hop: {rationale}",
        )

    # Stage 2: Try heuristic plan generation
    entity_types = _detect_entity_types(question)
    plan = _build_heuristic_plan(question, entity_types, template)

    if plan is None and confidence >= 0.6:
        # Stage 3: LLM decomposition for ambiguous cases
        try:
            plan = await asyncio.wait_for(
                _llm_decompose(question, template, entity_types),
                timeout=settings.DECOMPOSITION_LLM_TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            logger.warning("LLM decomposition timed out after %.1fs, falling back to single-hop",
                          settings.DECOMPOSITION_LLM_TIMEOUT_SECONDS)
            return DecompositionPlan(
                is_multi_hop=False,
                confidence=confidence,
                rationale="llm_decompose_timeout",
                fallback_to_single_hop=True,
                fallback_reason="llm_timeout",
            )
        except Exception as e:
            logger.warning("LLM decomposition failed: %s, falling back to single-hop", e)
            return DecompositionPlan(
                is_multi_hop=False,
                confidence=confidence,
                rationale=f"llm_decompose_error: {e}",
                fallback_to_single_hop=True,
                fallback_reason=str(e)[:100],
            )

    if plan is None:
        # Could not produce a plan — fall back to single-hop
        return DecompositionPlan(
            is_multi_hop=False,
            confidence=confidence,
            rationale="could_not_produce_plan",
            fallback_to_single_hop=True,
            fallback_reason="heuristic_split_failed",
        )

    # Validate the plan
    plan = _validate_plan(plan, template)

    elapsed_ms = int((time.time() - start) * 1000)
    logger.info(
        "Decomposition: multi_hop=%s, hops=%d, confidence=%.2f, strategy=%s, elapsed=%dms",
        plan.is_multi_hop and not plan.fallback_to_single_hop,
        plan.hop_count,
        plan.confidence,
        plan.composition_strategy,
        elapsed_ms,
    )

    return plan


async def _llm_decompose(
    question: str,
    template: str,
    entity_types: list[str],
) -> DecompositionPlan | None:
    """LLM-based decomposition for ambiguous multi-hop questions."""
    from llm import generate_sql  # Reuse the LLM call infrastructure
    from prompts.decompose import DECOMPOSE_PROMPT_VERSION, build_decompose_prompt

    prompt = build_decompose_prompt(question, template, entity_types)

    try:
        response = await generate_sql(
            prompt,
            json.dumps({"question": question, "template": template}, ensure_ascii=False),
        )
    except Exception as e:
        logger.warning("LLM decompose call failed: %s", e)
        return None

    # Parse JSON response
    try:
        # Strip markdown fences if present
        cleaned = response.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned[3:]
            if cleaned.endswith("```"):
                cleaned = cleaned[:-3]
            cleaned = cleaned.strip()

        data = json.loads(cleaned)
    except (json.JSONDecodeError, ValueError):
        logger.warning("LLM decompose returned invalid JSON: %.200s", response)
        return None

    # Convert to DecompositionPlan
    if not data.get("is_multi_hop"):
        return DecompositionPlan(is_multi_hop=False, confidence=float(data.get("confidence", 0.5)))

    steps: list[SubQueryStep] = []
    for step_data in data.get("steps", []):
        steps.append(
            SubQueryStep(
                step_id=str(step_data.get("step_id", f"step_{len(steps)+1}")),
                description=str(step_data.get("description", "")),
                question_rewrite=str(step_data.get("question_rewrite", "")),
                target_entity_type=str(step_data.get("target_entity_type", "generic")),
                target_tables=list(step_data.get("target_tables", [])),
                depends_on=list(step_data.get("depends_on", [])),
                join_key=step_data.get("join_key"),
                expected_columns=list(step_data.get("expected_columns", [])),
            )
        )

    if len(steps) < 2:
        return None

    return DecompositionPlan(
        is_multi_hop=True,
        confidence=float(data.get("confidence", 0.7)),
        hop_count=len(steps),
        rationale=str(data.get("rationale", "llm_decomposed")),
        steps=steps,
        composition_strategy=str(data.get("composition_strategy", "join")),
    )
