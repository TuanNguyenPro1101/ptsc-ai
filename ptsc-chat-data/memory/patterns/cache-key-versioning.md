---
title: "Cache key versioning on semantic changes"
date: 2026-05-24
tags: [cache, planner, sql, prompt]
---

## Pattern
Whenever planner logic, SQL generation, prompts, or metric definitions change semantically,
bump `CACHE_KEY_VERSION` in `backend/cache.py`. This invalidates all cached query results
so users see the new behavior immediately.

## When to bump
- Changed a prompt in `backend/prompts/`
- Modified planner heuristics or intent detection
- Added/removed deterministic SQL templates
- Changed metric definitions or KPI mapping
- Modified RAG routing logic

## How
```python
# backend/cache.py
CACHE_KEY_VERSION = "sql-vNN-description-of-change"
```

## Why
Stale cache = users see old answers. Silent. Hard to debug. Always bump on semantic changes.
