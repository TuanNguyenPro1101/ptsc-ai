## Summary

<!--  1-3 bullets describing what changed and why -->
-
-

## Semantic-change checklist

> Complete this section if you touched: `backend/planner*.py`, `backend/cache.py`,
> `backend/semantic*.py`, `backend/prompts/`, `templates/*/metrics.yml`,
> `templates/*/schema.sql`. Skip if none of those files changed.

- [ ] Bumped `CACHE_KEY_VERSION` in `backend/cache.py` (required for any planner/SQL/KPI/prompt change)
- [ ] Demo 9Q passes: `python scripts/verify_demo_9q_local.py` → 9/9
- [ ] Relevant template evals pass: heavy_industry / commerce_logistics / real_estate_services / hybrid _(circle which apply)_
- [ ] Schema sync clean: `python scripts/check_schema_sync.py`
- [ ] SME/PM approved any metric formula or grain change _(if applicable)_

## Test plan

- [ ] `pytest tests/backend -q` → 696 passed, 23 skipped (or explain delta)
- [ ] Frontend: `npm run test:run` → 60 passed (if frontend touched)
- [ ]
