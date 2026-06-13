# Batch 4 Smoke — ux-perf — 2026-06-13

Branch: `sprint/ux-perf-2026-06-13`
Cache: `sql-v78-ux-oee`

## Changes

### U1 — canonical_commit filename display
- **Root cause**: `commit_with_mapping` creates `staging_dir = .../canonical_commit/`
  and passes it to `import_excel` / `import_excel_to_postgres`. The returned
  `ImportResult.source_path` is the full OS path (e.g., `/tmp/orca-import-commit-xxx/canonical_commit`).
  `orgs.py` stored this verbatim; `WorkspaceHub.tsx` then did `.split('/').pop()` → "canonical_commit".
- **Fix** (`routers/orgs.py:910`): Use `filename` (the original upload display name returned by
  `_materialize_upload_entries` at line 829) instead of `result.source_path`. `filename` is the
  original filename for single-file uploads, or "N files" for multi-file, matching what the preview
  step already showed the user.
- No test added (existing `test_import_preview.py` covers the commit path; the data is now persisted
  correctly at the store level).

### U2 — OEE label duplication in chart title
- **Root cause**: `_build_chart_config` / `_sanitize_chart` (now at line ~1212) called
  `_replace_technical_field_names(title, labels_map)` TWICE — once immediately after building the
  title (line 1213) and again at the final guardrail (line 1223). For OEE, whose label is
  "OEE (hiệu suất thiết bị)" and whose key "oee" IS a prefix of the label (suffix-aware pattern),
  a second pass on an already-humanized title could produce "OEE (hiệu suất thiết bị) (hiệu suất
  thiết bị)" in edge cases where `_replace_unknown_field_tokens` partial-matched the suffix.
- **Fix** (`insight.py`): Removed the early line 1213 call. The final guardrail at line 1222–1224
  is the single canonical pass — it runs after both `title` and `description` are fully assembled,
  so no ordering regression.
- **Test**: `test_insight_labels.py::test_oee_chart_title_no_label_duplication` — calls real
  `_sanitize_chart` on "OEE theo máy" title, asserts `oee_label` appears ≤ once and raw "oee"
  is absent after labeling.
- Cache bumped to `sql-v78-ux-oee` (chart titles are cached in the query response).

## Perf investigation — fusion narrative ~15.4s

The `fuse_responses` call dominates. Breakdown:

| Stage | Time | Notes |
|-------|------|-------|
| SQL + RAG pipelines | ~3–8s | Run concurrently via `asyncio.gather`; bounded by RAG vector search |
| `fuse_responses` LLM call | ~8–12s | `generate_text_sync` on `SAVING_MODEL` (gpt-5.4-nano), 1100 max_tokens |
| Total | ~15.4s | RAG overlap means pipelines aren't additive |

**Findings:**
- The LLM call is the sole bottleneck (8–12s wall time for gpt-5.4-nano at 1100 tokens).
- Prompt size is bounded: `_summarise_sql` caps at 5 rows; `_summarise_rag` caps at 3 passages × 700 chars.
- The prompt itself (~600–900 tokens input) + 1100 output = ~1700–2000 total tokens per fusion call.

**Options for CTO decision (not implemented in Batch 4):**
1. **Reduce `max_tokens` to 600** for fusion: fusion narrative can be concise (1–2 paragraphs).
   Saves ~4–6s. Lowest risk — no model or infrastructure change.
2. **Stream fusion narrative** through the existing SSE channel: user sees text appearing at ~3s
   instead of waiting 15s for the full payload. Requires frontend `fuse` event type in ResultPanel.
3. **Switch fusion to a faster model** (e.g., gpt-4.1-mini or gpt-5.4-flash if available):
   potentially 2–4s. Requires model tier cost/quality evaluation.

**Recommendation**: Option 1 (max_tokens reduction) is safe and immediate. Option 2 (streaming)
would be the highest UX impact and aligns with the existing SSE infra already used for insight.

## Gates

| Gate | Result |
|------|--------|
| ruff (modified files) | 0 warnings |
| pytest tests/backend | 1613 pass, 33 skip |
| frontend npm run test:run | 176 pass |
| demo 9/9 | PASS |
| schema sync | OK (39 tables, 4 templates) |
