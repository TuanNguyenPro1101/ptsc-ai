---
title: "Template scoping: gate heavy-only paths, non-heavy uses LLM"
date: 2026-05-24
tags: [template, sql, planner, architecture]
---

## Decision
All deterministic SQL builders (`planner_sql.py`) are heavy_industry-only. Non-heavy templates
fall through to the template-aware LLM SQL path. The `QUERY_COMPILER` is also heavy-only and
must NOT be used as fallback for non-heavy templates.

## Context
ORCA has 4 industry templates. The deterministic builders (~1640 LOC) were written exclusively
for heavy_industry's schema (fact_project_finance, dim_project, etc.). Attempting to use them
for other templates produces invalid SQL against non-existent tables.

## Consequence
- Non-heavy templates are slightly slower (LLM call instead of deterministic template)
- Non-heavy templates benefit from template-scoped schema DDL + KPI catalog in the LLM prompt
- Any new deterministic builder must check `_is_heavy_industry()` or be template-aware
