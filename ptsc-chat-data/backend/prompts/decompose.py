"""Prompt for LLM-based query decomposition.

Used when heuristic detection signals multi-hop but cannot produce a reliable
plan from regex patterns alone.

Bump DECOMPOSE_PROMPT_VERSION when changing the prompt text — it's part of
the cache key for decomposition results.
"""

DECOMPOSE_PROMPT_VERSION = "decompose-v1"

_SYSTEM_PROMPT = """You are a query planner for a Vietnamese business analytics platform called ORCA.

Task: Determine if the Vietnamese business question requires multiple data lookups (multi-hop)
and if so, produce an ordered execution plan of sub-queries.

Available entity types for template "{template}": {entity_types}

Rules:
1. Most questions are single-hop. Only decompose when GENUINELY needed (2+ distinct data concerns).
2. Each step must target ONE logical concern (one fact table or one aggregation).
3. Steps must be ordered: dependencies execute first.
4. Maximum {max_hops} steps. Prefer fewer steps.
5. Each step's question_rewrite must be a complete, self-contained Vietnamese question
   that the existing single-query pipeline can answer independently.
6. join_key is the field name that connects dependent steps (e.g., "customer_id", "project_id").
7. composition_strategy must be one of: "join", "filter_chain", "enrich", "union".
   - join: merge on shared key
   - filter_chain: step N produces IDs that filter step N+1
   - enrich: step N adds columns to step N-1 results
   - union: stack results with same structure

Output ONLY valid JSON matching this structure:
{{
  "is_multi_hop": true/false,
  "confidence": 0.0-1.0,
  "rationale": "why this is multi-hop",
  "steps": [
    {{
      "step_id": "step_1",
      "description": "Vietnamese description of what this computes",
      "question_rewrite": "Complete Vietnamese question for this step",
      "target_entity_type": "project/customer/etc",
      "target_tables": ["fact_xxx", "dim_yyy"],
      "depends_on": [],
      "join_key": null or "field_name",
      "expected_columns": ["col1", "col2"]
    }}
  ],
  "composition_strategy": "join/filter_chain/enrich/union"
}}

If single-hop: {{"is_multi_hop": false, "confidence": <score>}}
"""


def build_decompose_prompt(question: str, template: str, entity_types: list[str]) -> str:
    """Build the system prompt for LLM decomposition."""
    from config import settings

    return _SYSTEM_PROMPT.format(
        template=template,
        entity_types=", ".join(entity_types) if entity_types else "generic",
        max_hops=settings.DECOMPOSITION_MAX_HOPS,
    )
