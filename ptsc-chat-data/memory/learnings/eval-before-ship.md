---
title: "Run full eval gate before declaring done — partial tests mislead"
date: 2026-05-24
tags: [testing, eval, ci, workflow]
---

## Context
Dev ran targeted test (`pytest tests/backend/test_member_invites.py`) and reported "done".
CTO ran full suite (`pytest tests/backend -q`) and found failures from test pollution and
order-dependent state.

## Resolution
Before any sprint sign-off, run the FULL gate:
```bash
pytest tests/backend -q              # FULL, not filtered
cd frontend && npm run test:run      # FULL
python scripts/verify_demo_9q_local.py
python scripts/check_schema_sync.py
```

Never trust partial test runs as proof of correctness.
