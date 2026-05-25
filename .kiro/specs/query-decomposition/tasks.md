# Implementation Tasks

## Task 1: Add data models to schemas.py
- [ ] Add `SubQueryStep` model with step_id, description, question_rewrite, target_entity_type, target_tables, depends_on, join_key, expected_columns
- [ ] Add `DecompositionPlan` model with is_multi_hop, confidence, hop_count, rationale, steps, composition_strategy, fallback fields
- [ ] Add `SubQueryResult` model with step_id, status, columns, rows, sql, error, latency_ms, tables_used
- [ ] Add `decomposition: Optional[DecompositionPlan] = None` field to `QueryPlan`
- [ ] Add `DecompositionMetrics` model for observability

**Requirements:** R2.1, R2.2, R6.4

## Task 2: Create decomposer module (heuristic detection)
- [ ] Create `backend/decomposer.py`
- [ ] Implement `_heuristic_detect(question, template)` — regex patterns for Vietnamese multi-hop structures ("và", "kèm", "bao gồm", "của họ", "mà", "nhưng" + multiple entity types)
- [ ] Implement `_validate_plan(plan, template)` — check cycles (topological sort), table existence, hop_count ≤ 5
- [ ] Implement `_build_heuristic_plan(question, template)` — for cases where heuristic is confident enough to produce the plan without LLM
- [ ] Implement main `decompose(question, template, conversation_context)` entry point
- [ ] Respect `ENABLE_QUERY_DECOMPOSITION` and `DECOMPOSITION_CONFIDENCE_THRESHOLD` settings
- [ ] Template-aware: use `load_template_schema_ddl` + entity registry to validate tables

**Requirements:** R1.1–R1.7, R2.1–R2.6, R5.1–R5.4, R7.4

## Task 3: Create LLM decomposer (for ambiguous cases)
- [ ] Create `backend/prompts/decompose.py` with `DECOMPOSE_SYSTEM_PROMPT`
- [ ] Implement `_llm_decompose(question, template, entity_hints)` in decomposer.py
- [ ] Use `settings.INTENT_MODEL` (gpt-5.4-nano) for cost efficiency
- [ ] Parse LLM JSON response into `DecompositionPlan`
- [ ] Add 5-second timeout for LLM decomposition call
- [ ] Fall back to single-hop on LLM timeout or invalid response

**Requirements:** R1.6, R2.1, R7.1

## Task 4: Create composition engine
- [ ] Create `backend/composition_engine.py`
- [ ] Implement `execute_decomposed_query(plan, question, db_path, access_context, conversation_context)` orchestrator
- [ ] Implement `_execute_step(step, prior_results, db_path, access_context)` — calls existing pipeline per step
- [ ] Implement dependency injection: convert prior step results into `conversation_context.focus_values` for dependent steps
- [ ] Implement concurrent execution for independent steps (`asyncio.gather`)
- [ ] Implement 30-second total timeout via `asyncio.wait_for`
- [ ] Implement `_compose_results(plan, results)` with strategies: join, enrich, filter_chain, union
- [ ] Handle partial failures: mark failed steps, compose from successful ones with disclaimer

**Requirements:** R3.1–R3.6, R4.1–R4.5

## Task 5: Integrate into sql_engine.py pipeline
- [ ] Add decomposition call after decision layer, before LLM SQL generation
- [ ] Skip decomposition when: semantic cache hit exists, conversation_context (follow-up), confidence below threshold
- [ ] Route multi-hop plans to composition_engine.execute_decomposed_query
- [ ] Ensure composed results match the expected return format of run_pipeline
- [ ] Add `decomposition` field to pipeline response metadata
- [ ] Cache composed results with `set_query_cache`

**Requirements:** R6.1–R6.6, R7.3

## Task 6: Add configuration settings
- [ ] Add to `backend/config.py`: ENABLE_QUERY_DECOMPOSITION (bool, default True), DECOMPOSITION_CONFIDENCE_THRESHOLD (float, default 0.7), DECOMPOSITION_MAX_HOPS (int, default 5), DECOMPOSITION_TIMEOUT_SECONDS (float, default 30.0), DECOMPOSITION_LLM_TIMEOUT_SECONDS (float, default 5.0)

**Requirements:** R1.7, R7.1, R7.4

## Task 7: Add observability
- [ ] Add `DecompositionMetrics` to `ObservabilitySummary` in pipeline response
- [ ] Log decomposition decisions (single-hop bypass, multi-hop execute, fallback)
- [ ] Track per-step latency in `step_latencies_ms`
- [ ] Track fallback events with reason codes

**Requirements:** R6.3, R7.2, R7.3

## Task 8: Write tests
- [ ] Create `tests/backend/test_decomposer.py` — unit tests for heuristic detection (Vietnamese multi-hop patterns)
- [ ] Add tests for plan validation (cycle detection, table existence, hop cap)
- [ ] Add tests for single-hop bypass (zero overhead verification)
- [ ] Create `tests/backend/test_composition_engine.py` — integration tests for step execution + result merging
- [ ] Add tests for partial failure handling
- [ ] Add tests for timeout enforcement

**Requirements:** R1.1–R1.5, R3.3, R3.5, R7.1, R7.4

## Task 9: Bump cache version + update MEMORY.md
- [ ] Bump `CACHE_KEY_VERSION` in `backend/cache.py`
- [ ] Update `MEMORY.md` §4 (architecture), §6 (current state), §10 (learnings)
- [ ] Add ADR-018 documenting the decomposition design decision

**Requirements:** (housekeeping)
