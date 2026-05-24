---
title: "Never assume heavy_industry template"
date: 2026-05-24
tags: [template, sql, planner, registry]
---

## Anti-Pattern
Writing SQL generation code that references `fact_project_finance`, `dim_project.planned_progress`,
or heavy-specific metrics without checking `get_current_org_template() == "heavy_industry"`.

## Why it fails
- 3 of 4 templates don't have `fact_project_finance`
- `QUERY_COMPILER` and `REGISTRY` are NOT template-aware (heavy-only)
- Deterministic SQL templates are all hardcoded to heavy schema
- Heuristic KPIs like `project_value` and `duration_vs_plan` only work with heavy

## Correct approach
1. Check `_is_heavy_industry()` before using heavy-specific tables/columns
2. Return `None` for non-heavy → falls through to template-aware LLM path
3. Strip heavy-only KPIs in `_sanitize_plan` for non-heavy templates
4. When adding new deterministic SQL, explicitly state which templates it supports
