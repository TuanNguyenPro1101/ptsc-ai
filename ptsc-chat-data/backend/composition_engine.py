"""Composition Engine — execute sub-queries and merge results.

Orchestrates the execution of a DecompositionPlan by running each sub-query
through the existing pipeline (planner → SQL → validate → execute) and
composing the results into a unified response.

Each sub-query reuses ALL existing guardrails (table allowlist, injection
prevention, confidence abort, RBAC filters). This module only orchestrates
the execution order and merges the results.

Priority: accuracy > UX > speed/cost.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from config import settings
from schemas import (
    DecompositionMetrics,
    DecompositionPlan,
    SubQueryResult,
    SubQueryStep,
)

logger = logging.getLogger(__name__)


async def execute_decomposed_query(
    plan: DecompositionPlan,
    question: str,
    db_path: str,
    access_context: dict[str, Any] | None,
    conversation_context: dict[str, Any] | None,
) -> dict[str, Any]:
    """Orchestrate multi-hop execution and compose final result.

    Executes sub-queries in dependency order, injects prior results as context
    for dependent steps, then merges into a unified response matching the
    format expected by the streaming layer.
    """
    start = time.time()
    results: dict[str, SubQueryResult] = {}
    step_map = {s.step_id: s for s in plan.steps}

    # Topological sort for execution order
    execution_order = _topological_sort(plan.steps)

    # Group into layers (steps with same dependency depth can run concurrently)
    layers = _group_into_layers(execution_order, step_map)

    for layer in layers:
        # Execute all steps in this layer concurrently
        tasks = [
            _execute_step_safe(step_map[step_id], results, db_path, access_context)
            for step_id in layer
            if step_id in step_map
        ]
        if not tasks:
            continue

        try:
            layer_results = await asyncio.wait_for(
                asyncio.gather(*tasks, return_exceptions=True),
                timeout=settings.DECOMPOSITION_TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            # Mark remaining steps as timeout
            for step_id in layer:
                if step_id not in results:
                    results[step_id] = SubQueryResult(
                        step_id=step_id,
                        status="timeout",
                        error="decomposition_timeout",
                    )
            break

        # Collect results from this layer
        for step_id, result in zip(layer, layer_results):
            if isinstance(result, Exception):
                results[step_id] = SubQueryResult(
                    step_id=step_id,
                    status="failed",
                    error=str(result)[:200],
                )
            elif isinstance(result, SubQueryResult):
                results[step_id] = result

    # Compose final response
    elapsed_ms = int((time.time() - start) * 1000)
    composed_rows, composed_columns, composed_labels = _compose_results(plan, results)

    # Build metrics
    metrics = DecompositionMetrics(
        is_multi_hop=True,
        hop_count=plan.hop_count,
        decomposition_confidence=plan.confidence,
        decomposition_latency_ms=elapsed_ms,
        step_latencies_ms={sid: r.latency_ms for sid, r in results.items()},
        composition_strategy=plan.composition_strategy,
        fallback_used=False,
    )

    # Build partial failure disclaimer
    failed_steps = [sid for sid, r in results.items() if r.status != "success"]
    disclaimer = ""
    if failed_steps:
        failed_descriptions = [step_map[sid].description[:50] for sid in failed_steps if sid in step_map]
        disclaimer = f"Lưu ý: không thể lấy dữ liệu cho: {', '.join(failed_descriptions)}."

    # Collect all tables used
    all_tables = []
    all_sql_parts = []
    for r in results.values():
        if r.status == "success":
            all_tables.extend(r.tables_used)
            if r.sql:
                all_sql_parts.append(f"-- {r.step_id}\n{r.sql}")

    from sql_engine import _json_safe

    return _json_safe({
        "question": question,
        "sql": "\n\n".join(all_sql_parts) if all_sql_parts else None,
        "columns": composed_columns,
        "column_labels": composed_labels,
        "rows": composed_rows,
        "query_mode": "decomposed",
        "planner": {"decomposition": plan.model_dump()},
        "planner_profile": f"multi_hop_{plan.hop_count}",
        "plan_violations": [],
        "data_gap": None,
        "correction_attempted": False,
        "correction_attempts": 0,
        "correction_reasons": [],
        "sql_generation_attempts": len(results),
        "entity_resolutions": [],
        "rbac_filters_applied": [],
        "decision": None,
        "few_shot_examples_used": [],
        "semantic_sql_cache_hit": None,
        "cached": False,
        "tables_used": sorted(set(all_tables)),
        "decomposition_metrics": metrics.model_dump(),
        "partial_failure_disclaimer": disclaimer or None,
    })


async def _execute_step_safe(
    step: SubQueryStep,
    prior_results: dict[str, SubQueryResult],
    db_path: str,
    access_context: dict[str, Any] | None,
) -> SubQueryResult:
    """Execute one sub-query step through the existing pipeline. Never raises."""
    start = time.time()

    try:
        result = await _execute_step(step, prior_results, db_path, access_context)
        result.latency_ms = int((time.time() - start) * 1000)
        return result
    except Exception as e:
        return SubQueryResult(
            step_id=step.step_id,
            status="failed",
            error=str(e)[:200],
            latency_ms=int((time.time() - start) * 1000),
        )


async def _execute_step(
    step: SubQueryStep,
    prior_results: dict[str, SubQueryResult],
    db_path: str,
    access_context: dict[str, Any] | None,
) -> SubQueryResult:
    """Execute one sub-query step through the existing pipeline."""
    from sql_engine import run_pipeline

    # Build conversation context from prior step results (dependency injection)
    step_context: dict[str, Any] | None = None
    if step.depends_on and step.join_key:
        for dep_id in step.depends_on:
            dep_result = prior_results.get(dep_id)
            if dep_result and dep_result.status == "success" and dep_result.rows:
                # Extract the join key values from the dependent step
                join_values = [
                    row.get(step.join_key)
                    for row in dep_result.rows
                    if row.get(step.join_key) is not None
                ]
                if join_values:
                    step_context = {
                        "focus_dimension": step.join_key,
                        "focus_values": join_values[:200],  # cap to prevent huge IN clauses
                    }
                    break

    # Execute through the existing pipeline
    try:
        pipeline_result = await run_pipeline(
            question=step.question_rewrite,
            db_path=db_path,
            access_context=access_context,
            conversation_context=step_context,
        )
    except Exception as e:
        return SubQueryResult(
            step_id=step.step_id,
            status="failed",
            error=str(e)[:200],
        )

    # Extract results
    if isinstance(pipeline_result, dict):
        rows = pipeline_result.get("rows", [])
        columns = pipeline_result.get("columns", [])
        sql = pipeline_result.get("sql")
        tables_used = pipeline_result.get("tables_used", [])

        if not rows:
            return SubQueryResult(
                step_id=step.step_id,
                status="success",  # empty result is still a valid execution
                columns=columns,
                rows=[],
                sql=sql,
                tables_used=tables_used,
            )

        return SubQueryResult(
            step_id=step.step_id,
            status="success",
            columns=columns,
            rows=rows,
            sql=sql,
            tables_used=tables_used,
        )

    return SubQueryResult(step_id=step.step_id, status="failed", error="unexpected_pipeline_result_type")


def _topological_sort(steps: list[SubQueryStep]) -> list[str]:
    """Return step_ids in dependency-safe execution order."""
    step_ids = {s.step_id for s in steps}
    step_map = {s.step_id: s for s in steps}
    visited: set[str] = set()
    order: list[str] = []

    def visit(sid: str) -> None:
        if sid in visited or sid not in step_ids:
            return
        visited.add(sid)
        step = step_map.get(sid)
        if step:
            for dep in step.depends_on:
                visit(dep)
        order.append(sid)

    for step in steps:
        visit(step.step_id)

    return order


def _group_into_layers(
    execution_order: list[str],
    step_map: dict[str, SubQueryStep],
) -> list[list[str]]:
    """Group steps into concurrency layers. Steps in the same layer have
    all their dependencies satisfied by prior layers."""
    completed: set[str] = set()
    layers: list[list[str]] = []
    remaining = list(execution_order)

    while remaining:
        # Find all steps whose dependencies are in 'completed'
        layer: list[str] = []
        still_remaining: list[str] = []
        for sid in remaining:
            step = step_map.get(sid)
            if step and all(dep in completed for dep in step.depends_on):
                layer.append(sid)
            else:
                still_remaining.append(sid)

        if not layer:
            # Safety: if no progress, force the first remaining step
            layer = [still_remaining[0]]
            still_remaining = still_remaining[1:]

        layers.append(layer)
        completed.update(layer)
        remaining = still_remaining

    return layers


def _compose_results(
    plan: DecompositionPlan,
    results: dict[str, SubQueryResult],
) -> tuple[list[dict[str, Any]], list[str], dict[str, str]]:
    """Merge sub-query results into unified rows/columns/labels.

    Returns (rows, columns, column_labels).
    """
    successful_results = [
        (step_id, r) for step_id, r in results.items()
        if r.status == "success" and r.rows
    ]

    if not successful_results:
        return [], [], {}

    if len(successful_results) == 1:
        _, only = successful_results[0]
        return only.rows, only.columns, {}

    strategy = plan.composition_strategy

    if strategy == "join":
        return _compose_join(plan, successful_results)
    elif strategy == "filter_chain":
        # filter_chain: last step's results are the final output
        _, last_result = successful_results[-1]
        return last_result.rows, last_result.columns, {}
    elif strategy == "enrich":
        return _compose_enrich(plan, successful_results)
    elif strategy == "union":
        return _compose_union(successful_results)

    # Default: return the last successful result
    _, last = successful_results[-1]
    return last.rows, last.columns, {}


def _compose_join(
    plan: DecompositionPlan,
    successful_results: list[tuple[str, SubQueryResult]],
) -> tuple[list[dict[str, Any]], list[str], dict[str, str]]:
    """Join results on shared keys."""
    # Find the join key from the plan steps
    step_map = {s.step_id: s for s in plan.steps}

    # Use first result as base
    _, base_result = successful_results[0]
    merged_rows = list(base_result.rows)
    all_columns = list(base_result.columns)

    for step_id, result in successful_results[1:]:
        step = step_map.get(step_id)
        join_key = step.join_key if step else None

        if not join_key or not result.rows:
            # No join key — just add columns from this result to all rows
            new_cols = [c for c in result.columns if c not in all_columns]
            all_columns.extend(new_cols)
            continue

        # Build lookup from join key → row data
        lookup: dict[str, dict[str, Any]] = {}
        for row in result.rows:
            key_value = str(row.get(join_key, "")).strip()
            if key_value:
                lookup[key_value] = row

        # Merge into base rows
        new_cols = [c for c in result.columns if c not in all_columns and c != join_key]
        all_columns.extend(new_cols)

        for base_row in merged_rows:
            key_value = str(base_row.get(join_key, "")).strip()
            match = lookup.get(key_value, {})
            for col in new_cols:
                base_row[col] = match.get(col)

    return merged_rows, all_columns, {}


def _compose_enrich(
    plan: DecompositionPlan,
    successful_results: list[tuple[str, SubQueryResult]],
) -> tuple[list[dict[str, Any]], list[str], dict[str, str]]:
    """Enrich: append columns from later steps to first step's rows."""
    # Same as join but without a join key — just append columns
    _, base_result = successful_results[0]
    all_columns = list(base_result.columns)
    all_rows = list(base_result.rows)

    for _, result in successful_results[1:]:
        new_cols = [c for c in result.columns if c not in all_columns]
        all_columns.extend(new_cols)
        # If row counts match, zip them; otherwise append as separate section
        if len(result.rows) == len(all_rows):
            for i, row in enumerate(result.rows):
                for col in new_cols:
                    all_rows[i][col] = row.get(col)
        else:
            # Different row counts — append as additional rows
            for row in result.rows:
                padded = {col: row.get(col) for col in all_columns}
                all_rows.append(padded)

    return all_rows, all_columns, {}


def _compose_union(
    successful_results: list[tuple[str, SubQueryResult]],
) -> tuple[list[dict[str, Any]], list[str], dict[str, str]]:
    """Union: stack all rows with a source_step identifier."""
    all_columns: list[str] = ["_source_step"]
    all_rows: list[dict[str, Any]] = []

    for step_id, result in successful_results:
        for col in result.columns:
            if col not in all_columns:
                all_columns.append(col)
        for row in result.rows:
            new_row = {"_source_step": step_id}
            new_row.update(row)
            all_rows.append(new_row)

    return all_rows, all_columns, {}
