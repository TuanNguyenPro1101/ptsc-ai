# Requirements Document

## Introduction

Query Decomposition enables ORCA to handle complex Vietnamese business questions that require multiple data lookups composed together. Currently the pipeline is single-shot (one question → one SQL query). This feature breaks multi-hop questions into ordered sub-queries, executes each independently, then composes results into a unified response. Inspired by Numbers Station and DuoSQL approaches.

## Glossary

- **Decomposer**: The module that analyzes a Vietnamese question and determines whether it requires decomposition, and if so, produces an ordered list of Sub_Queries.
- **Sub_Query**: A single atomic query unit within a decomposition plan. Each Sub_Query targets one fact table or one logical concern and produces an intermediate result set.
- **Composition_Engine**: The module that merges intermediate result sets from Sub_Queries into a single unified response (rows, charts, narrative).
- **Hop_Count**: The number of distinct data lookups required to answer the original question. Single-hop = 1 Sub_Query; multi-hop = 2+ Sub_Queries.
- **Dependency_Graph**: A directed acyclic graph expressing which Sub_Queries depend on results from prior Sub_Queries (e.g., "get customer IDs first, then filter contracts by those IDs").
- **Pipeline**: The existing ORCA query execution flow: intent detection → query plan → SQL generation → execution → validation → narrative.
- **QueryPlan**: The Pydantic model in `schemas.py` that captures planner output (intent, strategy, kpis, dimensions, etc.).

## Requirements

### Requirement 1: Multi-Hop Detection

**User Story:** As a Vietnamese business user, I want ORCA to recognize when my question requires multiple data lookups, so that complex questions are handled correctly instead of producing incomplete single-query answers.

#### Acceptance Criteria

1. WHEN a question is received, THE Decomposer SHALL classify it as single-hop or multi-hop based on the number of distinct fact tables, entity types, or logical concerns referenced.
2. WHEN a question references two or more distinct entity types with a dependency relationship (e.g., "khách hàng nào có doanh thu giảm, và hợp đồng nào của họ đang trễ"), THE Decomposer SHALL classify the question as multi-hop.
3. WHEN a question contains comparison across business units with multiple metrics (e.g., "so sánh hiệu suất tài sản giữa Offshore và Onshore, bao gồm cả downtime và utilization"), THE Decomposer SHALL classify the question as multi-hop.
4. WHEN a question requires filtering one entity ranking by a condition from a different fact table (e.g., "Vendor nào có PO value cao nhất mà chưa bao giờ giao đúng hạn?"), THE Decomposer SHALL classify the question as multi-hop.
5. WHEN a question involves only a single entity type with a single metric and no cross-table dependency, THE Decomposer SHALL classify the question as single-hop and pass it to the existing single-shot Pipeline unchanged.
6. THE Decomposer SHALL return a confidence score between 0.0 and 1.0 for the multi-hop classification.
7. IF the confidence score is below a configurable threshold (default 0.7), THEN THE Decomposer SHALL fall back to single-hop execution.

### Requirement 2: Sub-Query Plan Generation

**User Story:** As a system operator, I want the decomposition to produce an explicit ordered plan of sub-queries with dependency information, so that execution is predictable and debuggable.

#### Acceptance Criteria

1. WHEN a question is classified as multi-hop, THE Decomposer SHALL produce a Dependency_Graph containing 2 to 5 Sub_Queries.
2. THE Decomposer SHALL assign each Sub_Query a unique step identifier, a natural-language description, the target entity type, and a list of dependency step identifiers.
3. THE Decomposer SHALL order Sub_Queries such that no Sub_Query executes before all its dependencies have completed.
4. IF circular dependencies are detected in the generated plan, THEN THE Decomposer SHALL reject the plan and fall back to single-hop execution with a logged warning.
5. THE Decomposer SHALL cap the maximum Hop_Count at 5 Sub_Queries per question to bound latency and cost.
6. WHEN the Decomposer produces a plan, THE Decomposer SHALL include a rationale string explaining why decomposition was chosen over single-hop.

### Requirement 3: Sub-Query Execution

**User Story:** As a system operator, I want each sub-query to execute through the existing Pipeline (planner → SQL → validate → execute), so that all existing guardrails (allowlist, validation, confidence abort) remain active.

#### Acceptance Criteria

1. THE Composition_Engine SHALL execute each Sub_Query through the existing Pipeline, preserving table allowlist validation, SQL injection guards, and confidence-based abort.
2. WHEN a Sub_Query depends on a prior Sub_Query's result, THE Composition_Engine SHALL inject the prior result set (filtered entity IDs or aggregated values) as a WHERE-clause filter or CTE input into the dependent Sub_Query.
3. IF any Sub_Query execution fails validation or returns zero rows, THEN THE Composition_Engine SHALL mark that sub-query as failed, log the failure reason, and attempt to produce a partial response from the remaining successful Sub_Queries.
4. THE Composition_Engine SHALL execute independent Sub_Queries (no mutual dependencies) concurrently to minimize total latency.
5. WHILE executing Sub_Queries, THE Composition_Engine SHALL enforce a total wall-clock timeout of 30 seconds for the entire decomposition plan.
6. THE Composition_Engine SHALL pass the tenant org_id and template context to each Sub_Query so that template-scoped SQL generation applies correctly per sub-step.

### Requirement 4: Result Composition

**User Story:** As a Vietnamese business user, I want the final answer to merge results from multiple sub-queries into a single coherent table, chart, and narrative, so that I see one unified answer rather than fragmented partial results.

#### Acceptance Criteria

1. WHEN all Sub_Queries complete successfully, THE Composition_Engine SHALL merge result sets by the join keys specified in the Dependency_Graph (e.g., customer_id, project_id).
2. THE Composition_Engine SHALL produce a single unified column set, rows list, chart configuration, and narrative insight from the merged results.
3. WHEN partial failure occurs (one or more Sub_Queries failed), THE Composition_Engine SHALL produce a response from successful Sub_Queries and include a disclaimer in the narrative stating which data aspects are missing.
4. THE Composition_Engine SHALL preserve column labels and unit metadata from each Sub_Query in the merged response.
5. THE Composition_Engine SHALL generate a combined EvidencePackage that lists source tables from all Sub_Queries for auditability.

### Requirement 5: Template Compatibility

**User Story:** As a multi-tenant platform operator, I want query decomposition to work correctly across all 4 industry templates, so that non-heavy-industry tenants benefit equally.

#### Acceptance Criteria

1. THE Decomposer SHALL use the tenant's active template (heavy_industry, commerce_logistics, real_estate_services, mechanical_manufacturing) to determine valid entity types and fact tables when classifying hops.
2. THE Decomposer SHALL NOT assume heavy_industry-specific tables (fact_project_finance, dim_project) exist for non-heavy templates.
3. WHEN decomposing for a non-heavy template, THE Decomposer SHALL reference only entity types and tables defined in that template's schema.sql.
4. IF a Sub_Query references a table not present in the tenant's template schema, THEN THE Composition_Engine SHALL reject that Sub_Query at plan validation time before execution.

### Requirement 6: Integration with Existing Pipeline

**User Story:** As a backend engineer, I want query decomposition to integrate cleanly with the existing planner, cache, few-shot retrieval, and observability systems, so that decomposed queries are cacheable, observable, and benefit from existing optimizations.

#### Acceptance Criteria

1. THE Pipeline SHALL invoke the Decomposer after intent detection and before SQL generation, extending the existing build_query_plan flow.
2. WHEN a multi-hop plan is produced, THE Pipeline SHALL store a cache entry keyed by the full decomposition plan hash so that repeated identical multi-hop questions return cached results.
3. THE Pipeline SHALL emit observability metrics (latency per Sub_Query, total hop count, decomposition confidence) in the ObservabilitySummary attached to the QueryResponse.
4. THE Pipeline SHALL populate the QueryPlan model with a new field indicating decomposition status (single-hop or multi-hop with hop count).
5. WHEN few-shot retrieval is enabled, THE Pipeline SHALL retrieve few-shot examples scoped to multi-hop patterns to guide LLM decomposition.
6. IF semantic SQL cache contains a match for the full original question, THEN THE Pipeline SHALL skip decomposition entirely and serve the cached result.

### Requirement 7: Graceful Degradation

**User Story:** As a product owner prioritizing accuracy over speed, I want the system to degrade gracefully when decomposition fails or produces low-confidence plans, so that users always get the best possible answer.

#### Acceptance Criteria

1. IF the Decomposer fails to produce a valid plan within 5 seconds, THEN THE Pipeline SHALL fall back to single-hop execution and log the timeout.
2. IF the composed result has fewer rows than expected (based on Sub_Query estimates), THEN THE Composition_Engine SHALL include a caveat in the narrative.
3. WHEN falling back from multi-hop to single-hop, THE Pipeline SHALL log the fallback reason and include it in the observability trace.
4. THE Pipeline SHALL NOT degrade single-hop query performance; single-hop questions classified with confidence above 0.7 SHALL bypass the Decomposer entirely with zero additional latency.
