# Dev brief B1 — Data Quality agent integrity audit (the unexamined sibling)

**Target branch:** `audit/dq-agent-integrity-2026-07` off `v7-fast-track` HEAD. Do NOT push to v7; CTO gates + merges.
**Type:** targeted audit + (only if it finds a real fail-open) fix. Time-box: ~half day.
**Why:** the post-smoke structural audit fixed the number-integrity of the **Investigation** and **Briefing** agents (F1–F5), but the **third control-plane agent — Data Quality** ([backend/agents/data_quality.py](../../backend/agents/data_quality.py), emits the `data_health` artifact) — was **not examined**. It's the same class (deterministic control-plane agent → persisted "evidenced" artifact). Confirm it fails **closed**, don't assume.

## What it does (so you know where to look)
Deterministic SQL profiling over the tenant's imported tables (`ImportTableSpec`-driven): `_check_row_counts`, `_check_null_rates`, `_check_fk_orphans`, `_check_duplicates`, `_check_date_ranges`, `_check_kpi_sanity` → `run_data_quality_checks` → `run_and_create_artifact` (a `data_health` artifact with `issues_found`, findings, evidence, lineage). No LLM in the number path. Structurally lower-risk than Investigation (it emits **counts/detections named correctly**, not "a metric under a name"), so the F1 class likely does NOT apply — but three fail-open questions do:

## Audit questions (answer each with evidence, then fix only what's real)
1. **Empty / no-data → "healthy"?** If the tenant's tables are empty (or a checked table has 0 rows), does `run_data_quality_checks` return `issues_found == 0` and the artifact read as *"data is healthy"* — i.e., present **no data as a clean bill of health**? That's the F2/F5 fail-open. If so, it must distinguish *"no issues"* from *"nothing to check"* (a `no_data`/`insufficient_data` state on the artifact, not a green "0 issues").
2. **Template-column assumptions silently skip.** `_check_kpi_sanity` gates on `if "revenue" in columns`. On templates where the revenue column is named differently (commerce `total_amount`, real_estate `amount`) the KPI-sanity check **silently does nothing** — a **coverage gap**, not a wrong number. Confirm this is the behaviour (guarded skip, not a false finding), and decide: either make the check template-aware (use the template's revenue column) or **honestly report which checks ran vs were skipped** so the artifact doesn't imply full coverage it didn't do.
3. **Divide-by-zero / ratio findings.** Any check that computes a rate (null-rate %, orphan %, duplicate %) — does it emit a misleading number when the denominator is 0 or the column is all-NULL? Same contributing-rows fix as F2/F5 if so.

## Fix bar (only if a question above is a real fail-open)
Same principle as F1–F5: **abstain / honest state, never a misleading number.** An artifact must say *"chưa đủ dữ liệu để kiểm tra"* rather than *"0 vấn đề"* when there's nothing to check.

## Tests (mirror the F1–F5 style)
- Empty tenant DB → `run_and_create_artifact` reports a no-data/insufficient state, NOT `issues_found=0`-as-healthy.
- A tenant with real issues → still detects them (guard against over-abstaining).
- Non-heavy template (commerce/real_estate) → KPI-sanity either runs against the right column or is honestly reported as skipped.

## DoD (gates — run ALL independently)
- `ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402` → 0
- `pytest tests/backend -q` → green (add new tests)
- **Postgres lane** (data_quality runs on the PG path too): `docker compose down -v && docker compose up -d postgres --wait && DATABASE_URL=… pytest tests/backend -m postgres -q` (`.env` aside, fresh volume)
- `check_schema_sync.py --all` clean; FE only if you touch the artifact display.
- **No CACHE_KEY_VERSION bump** (control-plane, not the query cache). No Stripe. Every line traces to this audit.

## Note
If all three questions come back clean (agent already fails closed), the deliverable is a **short written confirmation** (this doc + findings) — not forced code. A clean audit is a valid outcome; say so explicitly.
