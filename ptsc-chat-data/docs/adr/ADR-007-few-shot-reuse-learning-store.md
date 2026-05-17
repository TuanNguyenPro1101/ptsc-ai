# ADR-007: Reuse `learning_store.few_shot_examples` for curated examples

- **Status:** Accepted
- **Date:** 2026-05-17 (decided during Phase 4 of template enrichment v2)
- **Deciders:** Brian Nguyen

## Context

To improve SQL planner accuracy on Vietnamese natural-language questions, ORCA needed a corpus of (question, SQL) examples to retrieve and few-shot into the SQL prompt at inference time.

There was already a production-grade few-shot pipeline:

- `backend/learning_store.py` — `few_shot_examples` table with embedding column
- `backend/learning_store.retrieve_few_shots(question, top_k)` — cosine-similarity retrieval, already wired into `sql_engine.py:1389`
- Embedding pipeline supports OpenAI embeddings + local hash fallback (`local-hash-v1`)

The catch: the table was empty (0 rows in the demo DB). The system used a **feedback** path — whenever a user thumbs-up'd an answer, the (question, SQL) got promoted with `source='feedback'`. But we had no users yet, so no feedback, so an empty corpus.

Phase 4 of the template enrichment delivered 60 curated examples (20 per industry template), JSONL files. The decision was: **build a parallel pipeline for "curated" examples, or reuse the existing `few_shot_examples` table?**

## Decision

**Reuse `learning_store.few_shot_examples`** with a new `source` value:

1. Existing rows: `source='feedback'` (promoted from thumbs-up)
2. New rows: `source='curated_template'` (seeded from JSONL appendix files)

Add `learning_store.promote_curated_examples(conn, *, examples, tenant_id, replace=False) -> dict[str, int]`:
- Bulk insert from a list of dicts
- Idempotent via `INSERT OR IGNORE` keyed on `query_id` (a UNIQUE constraint, global per DB)
- Skips examples that have no SQL (intent: `document_lookup` examples are valid but not for SQL few-shots)
- Returns `{"inserted": N, "skipped_no_sql": M, "skipped_duplicate": K}`

CLI: `scripts/seed_curated_few_shots.py --tenant <id> | --all [--dry-run] [--replace]`. Reads `templates/<slug>/few_shot_examples.jsonl`, calls the promote function.

Retrieval at inference time is unchanged: `retrieve_few_shots(question, top_k)` returns the top-k closest regardless of source. The `source` field is preserved for observability (analytics on "where did this winning example come from").

## Consequences

**Positive:**
- Zero new infrastructure: embedding pipeline, retrieval, cache invalidation — all reused
- Curated + organically-promoted examples retrieve from the same pool — best example wins regardless of provenance
- Idempotent seeding lets us re-run the script after each curation pass without dedupe scripting
- Analytics on `source` distribution tells us when the corpus is healthy enough that curated examples no longer matter

**Negative / cost:**
- `query_id` UNIQUE constraint is global per DB, not per-tenant. When seeding via `--all`, the 2nd and 3rd tenants see duplicates from the 1st. Acceptable under ADR-005 (single-tenant-per-DB): in production each tenant has its own DB so no collision. In demo this just means some tenants get 0 inserts.
- The 2 of 20 examples per template flagged `intent: document_lookup` produce no SQL → "skipped_no_sql". This is correct behavior, but the script output looks like a bug on first read. Mitigated by explicit return-dict reporting.
- Tagging with `source='curated_template'` means we can't easily distinguish "curated by Brian" from "curated by template author" if we later have multiple curation streams. Currently fine; tag splits possible later.

**Neutral / future work:**
- A `--by-tenant` mode that scopes `query_id` to `(tenant_id, query_id)` would clean up the global-uniqueness footgun. Defer until multi-tenant demo DB.
- Promotion of high-rated feedback into the "blessed" pool (with a different `source='blessed'`) as a quality signal. Possible enhancement to ranking.
- A diff tool that shows what would be added/removed from the corpus on next seeding pass. Useful when iterating on `few_shot_examples.jsonl`.

## Alternatives considered

1. **Build a parallel BM25 retrieval over JSONL files** — proposed in early brainstorm. Rejected once we realized the existing vector pipeline already worked end-to-end with `local-hash-v1` fallback when no OpenAI embedding key is set.
2. **Inline all 60 examples in a Python constant** — quick and dirty, but no embedding, no retrieval ranking, blows up the planner prompt.
3. **Per-template `few_shot_examples` table** — over-isolation; loses the benefit of cross-template lessons (e.g., a question about month-over-month comparison transfers across industries).
4. **Don't seed; wait for organic feedback** — rejected; cold-start with 0 examples gives mediocre SQL on day 1.

## References

- `backend/learning_store.py` — `few_shot_examples` schema, `retrieve_few_shots`, `promote_curated_examples`
- `backend/sql_engine.py:~1389` — retrieval call site
- `scripts/seed_curated_few_shots.py` — CLI seeder
- `templates/<slug>/few_shot_examples.jsonl` — 20 examples per template
- `docs/template-enrichment/few-shot-corpus.md` — taxonomy and authoring guide
- `docs/template-enrichment/appendix-few-shot-{heavy,commerce,realestate}.jsonl` — source JSONL
- Related: ADR-005 (single-tenant-per-DB scopes the UNIQUE constraint correctly)
