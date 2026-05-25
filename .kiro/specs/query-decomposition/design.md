# Technical Design: Query Decomposition (Multi-Step Reasoning)

## Overview

This design adds a **Decomposer** layer between intent detection and SQL generation that detects multi-hop questions, breaks them into ordered sub-queries, executes each through the existing pipeline, and composes results into a unified response.

**Design philosophy:** The decomposer is an orchestrator, not a replacement. Each sub-query reuses the full existing pipeline (planner → deterministic/LLM SQL → validate → execute). This maximizes reuse of existing guardrails and minimizes new code surface.

## Architecture

```
Vietnamese question
    ↓
┌─────────────────────────────────────────────┐
│ Intent Detection (existing)                 │
│ ↓                                           │
│ Decomposer (NEW)                            │
│   ├─ single-hop (confidence ≥ 0.7)         │
│   │   → existing pipeline unchanged        │
│   └─ multi-hop (confidence ≥ 0.7)          │
│       → DecompositionPlan (2-5 sub-queries) │
│       → CompositionEngine orchestrates      │
│           ├─ Sub-query 1 → pipeline         │
│           ├─ Sub-query 2 → pipeline (may    │
│           │   depend on Sub-query 1 results)│
│           └─ ...                            │
│       → Merge results                       │
│       → Unified response                    │
└─────────────────────────────────────────────┘
```

## Data Models

### New Pydantic models (`backend/schemas.py`)

```python
class SubQueryStep(BaseModel):
    """A single atomic step in a decomposition plan."""
    step_id: str                          # "step_1", "step_2", ...
    description: str                      # Vietnamese: what this step computes
    question_rewrite: str                 # Atomic Vietnamese question for this step
    target_entity_type: str               # "project", "customer", "contract", etc.
    target_tables: list[str] = []         # Expected tables to query
    depends_on: list[str] = []            # step_ids this depends on
    join_key: Optional[str] = None        # Field to join with dependent results
    expected_columns: list[str] = []      # Columns this step should produce

class DecompositionPlan(BaseModel):
    """The full multi-hop execution plan."""
    is_multi_hop: bool = False
    confidence: float = 0.0
    hop_count: int = 1
    rationale: str = ""
    steps: list[SubQueryStep] = []
    composition_strategy: Literal[
        "join",          # Merge on shared key (customer_id, project_id)
        "union",         # Stack results (same columns, different filters)
        "enrich",        # Step N adds columns to step N-1 results
        "filter_chain",  # Step N filters step N+1 input
    ] = "join"
    fallback_to_single_hop: bool = False
    fallback_reason: Optional[str] = None

class SubQueryResult(BaseModel):
    """Result from executing one sub-query step."""
    step_id: str
    status: Literal["success", "failed", "timeout", "skipped"]
    columns: list[str] = []
    rows: list[dict[str, Any]] = []
    sql: Optional[str] = None
    error: Optional[str] = None
    latency_ms: int = 0
    tables_used: list[str] = []
```

### QueryPlan extension

```python
class QueryPlan(BaseModel):
    # ... existing fields ...
    decomposition: Optional[DecompositionPlan] = None  # NEW
```

## Module Design

### 1. `backend/decomposer.py` (NEW — ~300 LOC)

**Responsibility:** Detect multi-hop questions and produce DecompositionPlan.

**Two-stage detection:**

1. **Heuristic pass (fast, no LLM):** Regex patterns for common multi-hop Vietnamese structures:
   - `"... và ..."` / `"... kèm ..."` / `"... bao gồm ..."` connecting distinct entity types
   - `"... của họ ..."` / `"... trong số đó ..."` indicating dependency chains
   - `"... mà ..."` / `"... nhưng ..."` indicating cross-table filter conditions
   - Multiple entity type keywords in one question (from `REGISTRY.entities`)
   - Explicit multi-metric across different fact tables

2. **LLM pass (only if heuristic is ambiguous, confidence 0.4–0.7):**
   Uses a structured prompt asking the LLM to classify and produce the step plan.
   Model: `settings.INTENT_MODEL` (gpt-5.4-nano — fast, cheap).
   Response format: JSON matching `DecompositionPlan` schema.

**Key functions:**

```python
async def decompose(
    question: str,
    template: str,
    conversation_context: dict | None,
) -> DecompositionPlan:
    """Main entry point. Returns plan with is_multi_hop=False for single-hop."""

def _heuristic_detect(question: str, template: str) -> tuple[bool, float]:
    """Fast regex-based detection. Returns (is_multi_hop, confidence)."""

async def _llm_decompose(
    question: str,
    template: str,
    entity_hints: str,
) -> DecompositionPlan:
    """LLM-based decomposition for ambiguous cases."""

def _validate_plan(plan: DecompositionPlan, template: str) -> DecompositionPlan:
    """Validate: no cycles, tables exist in template, hop_count ≤ 5."""
```

### 2. `backend/composition_engine.py` (NEW — ~250 LOC)

**Responsibility:** Execute sub-queries and merge results.

**Key functions:**

```python
async def execute_decomposed_query(
    plan: DecompositionPlan,
    question: str,
    db_path: str,
    access_context: dict | None,
    conversation_context: dict | None,
) -> dict[str, Any]:
    """Orchestrate sub-query execution and compose final result."""

async def _execute_step(
    step: SubQueryStep,
    prior_results: dict[str, SubQueryResult],
    db_path: str,
    access_context: dict | None,
) -> SubQueryResult:
    """Execute one sub-query step through the existing pipeline."""

def _compose_results(
    plan: DecompositionPlan,
    results: dict[str, SubQueryResult],
) -> tuple[list[dict], list[str], dict[str, str]]:
    """Merge sub-query results into unified rows/columns/labels."""
```

**Execution strategy:**

1. Topological sort steps by `depends_on`
2. Execute layers concurrently (`asyncio.gather` for independent steps)
3. For dependent steps: inject prior results as `conversation_context.focus_values`
4. On failure: mark step as failed, continue with partial results

**Result composition strategies:**

| Strategy | When | How |
|---|---|---|
| `join` | Steps share a join key (customer_id) | LEFT JOIN on the key, merge column sets |
| `enrich` | Step 2 adds detail to step 1 entities | Append columns from step 2 to step 1 rows |
| `filter_chain` | Step 1 produces IDs that filter step 2 | Inject step 1 IDs as WHERE IN for step 2 |
| `union` | Same structure, different filters | UNION-like stack of row sets |

### 3. Integration into `backend/sql_engine.py`

**Insertion point:** After `decision` computation, before LLM SQL generation.

```python
# In run_pipeline():
# After: decision = _decision_metadata(planner, question)
# Before: LLM SQL generation

if not sql and not semantic_sql_cache_hit:
    from decomposer import decompose
    decomposition = await decompose(question, template, conversation_context)
    
    if decomposition.is_multi_hop and not decomposition.fallback_to_single_hop:
        from composition_engine import execute_decomposed_query
        return await execute_decomposed_query(
            plan=decomposition,
            question=question,
            db_path=db_path,
            access_context=access_context,
            conversation_context=conversation_context,
        )
    # else: continue with existing single-hop pipeline
```

### 4. Prompt design (`backend/prompts/decompose.py` — NEW)

```python
DECOMPOSE_SYSTEM_PROMPT = """You are a query planner for a Vietnamese business analytics platform.

Task: Determine if the question requires multiple data lookups (multi-hop) and if so,
produce an execution plan.

Template schema tables: {available_tables}
Entity types: {entity_types}

Rules:
1. Most questions are single-hop. Only decompose when genuinely needed.
2. Each step must target ONE fact table or ONE logical concern.
3. Steps must be ordered so dependencies execute first.
4. Maximum 5 steps. Prefer fewer steps over more.
5. Each step's question_rewrite must be a complete, self-contained Vietnamese question.

Output JSON matching this schema:
{schema}

If the question is single-hop, return: {"is_multi_hop": false, "confidence": <score>}
"""
```

## Caching Strategy

- **Cache key:** hash(question + template + org_id) — same as current
- **Skip decomposition on cache hit:** If semantic SQL cache has a match for the full question, serve it directly (Req 6.6)
- **Per-step caching:** Individual sub-query results are NOT cached separately (too fragile with dependency context)
- **Composed result caching:** The final merged result IS cached using the standard `set_query_cache`

## Timeout Budget

Total pipeline timeout: `SQL_PIPELINE_TIMEOUT_SECONDS` (default 60s)

| Phase | Budget |
|---|---|
| Decomposer (heuristic) | ~5ms |
| Decomposer (LLM, if needed) | ≤5s |
| Sub-query execution (per step) | ≤15s |
| Composition | ≤500ms |
| **Total multi-hop** | ≤30s (hard cap via `asyncio.wait_for`) |

## Observability

Extends `ObservabilitySummary` with:

```python
class DecompositionMetrics(BaseModel):
    is_multi_hop: bool = False
    hop_count: int = 1
    decomposition_confidence: float = 0.0
    decomposition_latency_ms: int = 0
    step_latencies_ms: dict[str, int] = {}  # step_id → latency
    composition_strategy: str = ""
    fallback_used: bool = False
    fallback_reason: str = ""
```

## Template Compatibility

The decomposer receives the tenant's template name and uses `load_template_schema_ddl(template)` + `metric_prompt_catalog()` to determine:
- Which entity types are valid (only entities with tables in the template schema)
- Which fact tables can be referenced
- Which metrics are available for each template

This ensures non-heavy templates never get decomposition plans referencing `fact_project_finance`.

## Error Handling & Degradation

| Failure mode | Response |
|---|---|
| Decomposer LLM timeout (>5s) | Fall back to single-hop |
| Decomposer produces invalid plan (cycles, >5 steps) | Fall back to single-hop |
| Individual sub-query fails | Mark failed, compose partial result with disclaimer |
| All sub-queries fail | Fall back to single-hop retry on full question |
| Total multi-hop timeout (>30s) | Cancel remaining steps, compose partial result |
| Confidence too low (<0.7) | Skip decomposition entirely (zero overhead) |

## Performance Impact on Single-Hop

**Zero.** The heuristic detector (`_heuristic_detect`) runs in <5ms. Questions classified as single-hop with confidence ≥0.7 bypass the decomposer entirely — no LLM call, no additional latency.

## File Changes Summary

| File | Change |
|---|---|
| `backend/decomposer.py` | NEW — multi-hop detection + plan generation |
| `backend/composition_engine.py` | NEW — sub-query execution + result merging |
| `backend/prompts/decompose.py` | NEW — LLM decomposition prompt |
| `backend/schemas.py` | ADD SubQueryStep, DecompositionPlan, SubQueryResult models |
| `backend/sql_engine.py` | ADD decomposition call in run_pipeline |
| `backend/config.py` | ADD ENABLE_QUERY_DECOMPOSITION, DECOMPOSITION_CONFIDENCE_THRESHOLD |
| `tests/backend/test_decomposer.py` | NEW — unit tests for detection + plan validation |
| `tests/backend/test_composition_engine.py` | NEW — integration tests |

## Configuration

```python
# config.py additions
ENABLE_QUERY_DECOMPOSITION: bool = True
DECOMPOSITION_CONFIDENCE_THRESHOLD: float = 0.7
DECOMPOSITION_MAX_HOPS: int = 5
DECOMPOSITION_TIMEOUT_SECONDS: float = 30.0
DECOMPOSITION_LLM_TIMEOUT_SECONDS: float = 5.0
```

## Migration Path

1. **Phase 1 (this PR):** Heuristic-only detection + composition engine. No LLM call in decomposer. Covers the most obvious multi-hop patterns.
2. **Phase 2 (follow-up):** Add LLM decomposer for ambiguous cases. Requires prompt tuning.
3. **Phase 3 (future):** Few-shot examples for multi-hop patterns. Curated decomposition plans in `few_shot_examples.jsonl`.
