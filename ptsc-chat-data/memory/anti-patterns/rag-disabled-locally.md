---
title: "RAG is disabled by default locally — set ENABLE_RAG=true for repros"
date: 2026-05-24
tags: [rag, config, testing, routing]
---

## Anti-Pattern
Attempting to reproduce RAG/intent routing bugs locally without setting `ENABLE_RAG=true`.
The default is `false`, which silently skips all RAG branches → false negative "it works on my machine".

## Correct approach
When debugging document_lookup, hybrid, or RAG-related issues:
```bash
ENABLE_RAG=true python -m pytest tests/backend/test_xxx.py
```
Or in `.env`:
```
ENABLE_RAG=true
RAG_DATABASE_URL=postgresql://...
```

Production always has `ENABLE_RAG=true` — local default is false to avoid requiring Postgres for basic dev.
