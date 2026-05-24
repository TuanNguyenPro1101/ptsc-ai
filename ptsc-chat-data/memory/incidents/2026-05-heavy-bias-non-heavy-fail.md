---
title: "Non-heavy templates fail on financial + document queries"
date: 2026-05-24
tags: [template, planner, deterministic, rag, routing]
---

## Symptoms
- Mechanical manufacturing org asking "doanh thu" gets "Câu hỏi cần dữ liệu từ sheet 'project finance'"
- "Các báo giá gần nhất giá trị bao nhiêu" returns "Unknown column reference: c.project_value"

## Root Cause
5-layer heavy_industry bias, all unfenced for non-heavy templates:
1. `metric_prompt_catalog()` leaked heavy metrics into all templates
2. `prompts/sql.py` had hardcoded heavy entity mapping
3. Deterministic SQL builders (`planner_sql.py`) — all FROM fact_project_finance
4. `QUERY_COMPILER` fallback in `sql_engine.py` — heavy-only but used for all
5. `request_intent.py` missing "báo giá" in DOCUMENT_LOOKUP_PATTERN

## Fix
- Gate deterministic builders with `_is_heavy_industry()` (return None → LLM path)
- Gate QUERY_COMPILER fallback to heavy_industry only
- Add "bao gia" to DOCUMENT_LOOKUP_PATTERN
- Strip heavy-only heuristic KPIs (project_value, duration_vs_plan) in `_sanitize_plan` for non-heavy
- Bump CACHE_KEY_VERSION
