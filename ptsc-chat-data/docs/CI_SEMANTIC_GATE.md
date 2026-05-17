# CI Semantic Gate

Prevents shipping planner/SQL/KPI regressions undetected. Born from the S0 incident (2026-05-17) where heavy_industry eval regressed to 66% without CI catching it.

## Who needs to read this

- Any engineer touching planner, SQL generation, KPI definitions, or template schemas
- Reviewers approving PRs that change the above

## What the gate covers

`ptsc-chat-data-ci.yml` runs on every PR touching `ptsc-chat-data/**`:

| Job | Pass criteria | Blocks merge? |
|---|---|---|
| `backend-tests` | 696 passed, 23 skipped | Yes |
| `demo-9q-verification` | 9/9 PASS | Yes (needs backend-tests) |
| `template-evals` (heavy_industry) | ≥80% PASS | Yes (needs backend-tests) |
| `template-evals` (commerce_logistics) | ≥80% PASS | Yes |
| `template-evals` (real_estate_services) | ≥80% PASS | Yes |
| `hybrid-eval` | ≥80% PASS (15/15 current) | Yes |
| `schema-sync-check` | No drift detected | Yes |
| `frontend-tests` | 60 passed | Yes |

## Semantic-change rule

Any PR that touches the files below **must** also bump `CACHE_KEY_VERSION` in `backend/cache.py`:

- `backend/planner*.py` — planning logic, intent detection, SQL generation
- `backend/cache.py` — cache key itself
- `backend/semantic*.py` — table allowlist, SCHEMA_DDL
- `backend/prompts/` — any prompt file
- `templates/*/metrics.yml` — KPI definitions
- `templates/*/schema.sql` — table structure

Forgetting the bump means cached answers silently serve stale results after deploy. See [ADR-001](adr/ADR-001-cache-key-versioning-protocol.md) for the full protocol.

## When SME/PM approval is required

- Changing a KPI formula (e.g. how `margin` is computed)
- Changing metric grain (e.g. per-project → per-BU)
- Relaxing an eval quality gate (changing what columns are accepted as "correct")
- Any change to `eval_golden_set.jsonl`

Tag Brian Nguyen (@brian) in the PR and get explicit approval before merging.

## Running locally before pushing

```bash
cd ptsc-chat-data

# Full semantic gate (run in order)
.venv/bin/pytest tests/backend -q
.venv/bin/python scripts/verify_demo_9q_local.py
.venv/bin/python tests/eval/heavy_industry_eval.py
.venv/bin/python tests/eval/commerce_logistics_eval.py
.venv/bin/python tests/eval/real_estate_services_eval.py
.venv/bin/python tests/eval/hybrid_eval.py
.venv/bin/python scripts/check_schema_sync.py
```

## References

- [ADR-001 — Cache Key Versioning Protocol](adr/ADR-001-cache-key-versioning-protocol.md)
- [docs/TESTING.md](TESTING.md) — full test suite docs
