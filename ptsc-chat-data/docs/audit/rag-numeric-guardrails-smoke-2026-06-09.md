# RAG Numeric Guardrails Smoke — 2026-06-09

Branch: `sprint/rag-numeric-guardrails`

## Scope

- Added a non-blocking structured-data nudge for predominantly numeric `.xlsx` and `.csv` RAG uploads.
- Added `source_kind` provenance for RAG citations; document-sourced figures are labeled as reference.
- Hardened fusion so metric/KPI questions with SQL results lead with SQL-derived numbers; RAG adds context only.
- Bumped `CACHE_KEY_VERSION` to `sql-v63-rag-numeric-guardrails`.

## Verification

- Targeted backend:
  - `pytest tests/backend/test_rag_org_documents.py::test_tabular_numeric_detector_honors_boundary tests/backend/test_rag_org_documents.py::test_upload_tabular_xlsx_returns_structured_data_nudge tests/backend/test_rag_org_documents.py::test_upload_document_rejects_unsupported_extension tests/backend/test_perf_rag_ux.py::test_rag_search_hit_defaults_to_document_source_kind tests/backend/test_perf_rag_ux.py::test_fusion_rag_summary_labels_document_figures_as_reference tests/backend/test_perf_rag_ux.py::test_fusion_metric_headline_prefers_sql_number -q`
  - Result: `6 passed`
- Targeted ruff on touched backend files:
  - `ruff check backend/document_store.py backend/fusion.py backend/schemas.py backend/routers/orgs.py backend/routers/query.py backend/routers/_query_pipeline.py backend/routers/_public.py tests/backend/test_rag_org_documents.py tests/backend/test_perf_rag_ux.py --select E,F,W --ignore E501,E402`
  - Result: passed
- Backend full:
  - `pytest tests/backend -q`
  - Result: `1459 passed, 33 skipped, 60 deselected`
- Postgres lane:
  - `DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai pytest tests/backend -m postgres -q`
  - Result: `60 passed`
- Frontend:
  - `npm run test:run`
  - Result: `27 passed files, 148 tests passed`
  - `npm run build`
  - Result: passed
- Demo/script gates:
  - `python scripts/verify_demo_9q_local.py`
  - Result: `9/9 PASS`
  - `python scripts/check_schema_sync.py --all`
  - Result: clean

## Notes

- Full-repo ruff on this standalone B branch still shows the inherited lint debt from `v7-fast-track`; that debt is fixed on sibling branch `sprint/ci-green-gate`. Merge order should be A first, then B or rebase B after A.
- No Stripe files were touched.
