# Batch 3 Smoke — fusion-insight-quality — 2026-06-13

Branch: `sprint/fusion-insight-quality-2026-06-13`
Cache: `sql-v77-fusion-insight`

## Changes

### G3 — fusion.py: gross_margin_pct authority for margin questions
- `_CONCERN_METRIC_HINTS` margin pattern extended: added `gross_margin_pct` as first
  candidate and `bien loi|biên lợi` to the question regex.
- Effect: when user asks "biên lợi nhuận" / "lợi nhuận gộp", `_question_concern_column`
  now returns `gross_margin_pct` → `_sql_authority_headline` leads with the SQL margin
  value rather than the incidental revenue top-row.
- Test: `test_fusion.py::test_sql_authority_headline_surfaces_gross_margin_pct_for_margin_questions`
  (no stub — calls real `_sql_authority_headline` and `_CONCERN_METRIC_HINTS`).

### P2 — insight.py: metric-family-aware fallback causes text
- `build_deterministic_insight_payload` line ~1684: the hardcoded fallback
  "quy mô doanh thu và biên lợi nhuận" now only fires when
  `metric_family_for_column(metric_column) == "currency_vnd"`.
- Non-currency metrics (OEE, downtime_hours, actual_qty → family="count"; ratio/percentage)
  get: "Chênh lệch {metric_label} giữa các {dimension_label} phản ánh mức độ hoạt động
  và hiệu suất vận hành khác nhau."
- Test: `test_insight_labels.py::test_build_deterministic_insight_no_revenue_boilerplate_for_oee`
  (no stub — calls real `build_deterministic_insight_payload`).

## Gates

| Gate | Result |
|------|--------|
| ruff (modified files) | 0 warnings |
| pytest tests/backend | 1614 pass, 33 skip |
| frontend npm run test:run | 176 pass |
| demo 9/9 | PASS |
| schema sync | OK (39 tables, 4 templates) |
