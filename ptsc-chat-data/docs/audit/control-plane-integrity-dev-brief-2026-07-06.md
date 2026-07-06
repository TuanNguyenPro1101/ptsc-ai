# Dev brief — Control-plane integrity fixes (F1–F5)

**Target branch:** `fix/control-plane-integrity-f1-f5-2026-07`, branched off `v7-fast-track` HEAD.
**Do NOT push to `v7-fast-track`.** CTO re-runs full gates (incl. the Postgres lane) on this branch and decides the merge.
**Origin:** post-smoke structural audit (2026-07-06), CTO-verified against source. Every finding below was confirmed in code.

## Why this batch matters
The control-plane agents (Investigation, Briefing) emit **persisted, "evidenced", lineage-tracked** artifacts — the trust/fundraising narrative. Today they **fail OPEN on numbers**: they will confidently persist a wrong or fabricated number. Chat has the fusion-grounding gate + abstain; these agents don't. F1 in particular makes **7 of the 9 live mechanical dashboard "Investigate" buttons** narrate the wrong number under the KPI's name. This is a pre-pilot correctness/trust batch, not polish.

**Guiding principle for the whole batch: fail CLOSED.** When an agent can't compute a metric correctly or has no data, it must **abstain** (return `{"error": ...}` → the existing 404 path), never emit a number.

**Cache:** only **F4** touches the chat SQL-acceptance path → **bump `CACHE_KEY_VERSION`** in [backend/cache.py](../../backend/cache.py:9) if F4 lands (e.g. `sql-v92-cte-column-validator`). F1/F2/F3/F5 are control-plane/briefing/activation and need **no** cache bump.

---

## F1 — Investigation agent computes the WRONG metric for 7 of 9 dashboard cards  🔴 P1 (P0 for the Investigate feature)

**Location:** [backend/agents/investigation.py](../../backend/agents/investigation.py) `_resolve_metric_table` (:103–158). Called from `run_investigation`; reached via [backend/routers/agents.py](../../backend/routers/agents.py) `run_investigation` (:42–67, metric is free-text, validated only non-empty). The dashboard sends `drill_context.metric = metric_id` per card ([backend/dashboard.py](../../backend/dashboard.py):620/671).

**Root cause:** `_resolve_metric_table` uses a `SUM(column)` period-variance model, but (a) has a silent final fallback `first = next(iter(template_map.values()))` = **revenue**, and (b) maps several ratio/derived/days/snapshot KPIs onto raw additive columns. The 9 live mechanical card `metric_id`s resolve as:

| Card `metric_id` | resolves to | correct? |
|---|---|---|
| `oee` | → revenue (fallback) | ❌ ratio → revenue VND |
| `otd_pct` | → revenue (fallback) | ❌ ratio → revenue VND |
| `gross_margin_by_sku` | → revenue | ❌ margin → revenue |
| `defect_rate` | → defect_qty | ❌ rate(%) → raw count |
| `production_yield` | → actual_qty | ❌ ratio → raw count |
| `ar_days_outstanding` | → outstanding_amount | ❌ days → VND (also a snapshot) |
| `inventory_on_hand_days` | → qty_on_hand | ❌ days → qty (also a snapshot) |
| `downtime_hours_by_reason` | → duration_minutes | ✅ additive flow |
| `sales_revenue` | → revenue | ✅ additive flow |

A SUM-over-a-window variance is **only meaningful for additive flow metrics** (revenue, downtime duration, defect *count*, production *quantity*). Ratios, %, "days", and snapshot balances (inventory/AR) cannot be computed this way — they must not be faked.

**Fix (fail-closed allowlist, do NOT try to "add more rows"):**
1. Replace the `mappings` dict + partial-match + `first` fallback with an **explicit supported-metric allowlist** per template, mapping only additive flow metrics to `(table, value_col, date_col)`. For mechanical, supported = **`sales_revenue`/`revenue`/`doanh_thu`** (fact_sales_order.revenue), **`downtime_hours_by_reason`** (fact_downtime.duration_minutes), **`defect_qty`/production defect count** (fact_production_run.defect_qty), **`production`/`san_luong`/actual production qty** (fact_production_run.actual_qty). Keep the heavy/commerce/real-estate additive entries you can justify the same way.
2. `_resolve_metric_table` returns `None` (or raises a sentinel) for anything not in the allowlist. **Remove the `first` fallback and every ratio/%/days/snapshot mapping** (`oee`, `otd_pct`, `gross_margin_by_sku`, `defect_rate`→as a *rate*, `production_yield`, `ar_days_*`, `inventory_*_days`, `wip_value`, `cost`→actual_qty). If you keep `defect_qty`/`actual_qty` as **counts**, name them so no caller mistakes them for a rate.
3. In `run_investigation`, when resolution returns `None`, `return {"error": f"Investigation chưa hỗ trợ chỉ số '{metric}'."}` — this already routes to a 404 (router :65-66) and the artifact is never created (`run_and_create_artifact` :475-476).
4. **FE**: don't let the user click into a guaranteed 404. Add a backend boolean `investigation_supported` on each card payload ([dashboard.py](../../backend/dashboard.py) `_build_card`/`_build_chart`, driven by the *same* allowlist so there's one source of truth) and gate the "Investigate/Điều tra biến động" button on it in [DashboardView.tsx](../../frontend/src/components/DashboardView.tsx) (~:300) / [InvestigationCard.tsx](../../frontend/src/components/InvestigationCard.tsx). Floor requirement if you skip the flag: InvestigationCard must render the 404 `detail` as an honest "không hỗ trợ chỉ số này" message, never a spinner-then-blank.

**Tests:**
- `agents/investigation.py`: for mechanical, every unsupported slug (`oee`, `otd_pct`, `gross_margin_by_sku`, `defect_rate`, `production_yield`, `ar_days_outstanding`, `inventory_on_hand_days`) → `run_and_create_artifact` returns `{"error": ...}` and **creates no artifact**; each supported slug resolves to the expected `(table, value_col, date_col)`.
- A parametrized test that drives **every mechanical dashboard card `metric_id`** (import the specs from `dashboard.py`) through `_resolve_metric_table` and asserts it is either a correct additive mapping or an explicit abstain — this is the regression that keeps the two lists in sync.
- FE: card with `investigation_supported=false` does not render the Investigate button (or the 404 renders an honest message).

**Done when:** no mechanical dashboard card can produce an investigation artifact whose value column contradicts the card's KPI; unsupported metrics abstain with a 404.

---

## F2 — Investigation variance fabricates "0.0% change" on an all-NULL / empty window  🔴 P1

**Location:** [backend/agents/investigation.py](../../backend/agents/investigation.py) `_compute_variance` (:252–279); consumed at :418–419 (`if "error" in variance: return variance`).

**Root cause:** `COALESCE(SUM(CASE … ELSE 0 END),0)` returns `0` for both current and previous when the window has no rows OR the value column is NULL for every row. `pct_change = … if previous != 0 else 0.0` → a clean **`percent_change: 0.0`** with no `error` key → the run proceeds and persists *"giảm 0.0% so với kỳ trước. Giá trị kỳ hiện tại: 0, kỳ trước: 0"* with recommendations. Missing data is presented as a precise "no change" fact. Compounds F1 (an unsupported metric that slipped through → NULL revenue → doubly-wrong 0%).

**Fix:** in `_compute_variance`, also select a **contributing-row count** per window — rows where the value column is non-NULL and within the window, e.g.
`SUM(CASE WHEN {date} BETWEEN … AND {value} IS NOT NULL THEN 1 ELSE 0 END)` for current and previous.
If the **current** window has 0 contributing rows (and/or both windows are 0), `return {"error": "no_data", "message": "Kỳ được chọn chưa có dữ liệu cho chỉ số này."}` instead of a numeric variance. It routes through the existing `if "error" in variance` short-circuit → 404, no artifact.

**Tests:** seed a tenant where the value column is NULL for every row in the window (and separately, a window with no rows) → `run_and_create_artifact` returns `{"error": ...}` and creates no artifact. A window WITH real data still returns a numeric variance (guard against over-abstaining). Add both to the SQLite path; add one `@pytest.mark.postgres` execution test since the contributing-count SQL is prod-executed.

---

## F3 — Activation doesn't invalidate the query cache → newly-paid tenant can be served trial-era heavy-demo answers  🟡 P2 (cheap, do it)

**Location:** [backend/routers/orgs.py](../../backend/routers/orgs.py) `activate_current_org` (~:444–533). It purges sample RAG docs (`delete_sample_corpus_docs`) but never calls `bump_org_cache_version` / `reset_org_dataset_state`. The import-commit path (~:1012–1021) calls **both**.

**Root cause:** activation is treated as a dataset boundary for RAG (docs purged) but **not** for the query cache. Within `CACHE_TTL_SECONDS` (1h), a trial→paid org that re-asks a template-insensitive/generic question (same `heuristic_profile`/`planner_rationale`/`primary_intent`) gets a **cache HIT** on the trial's heavy_industry demo answer, short-circuiting the empty-workspace/coverage guards (cache check precedes them).

**Fix:** in `activate_current_org`, after the sample-doc purge, mirror the import path:
```python
await asyncio.to_thread(reset_org_dataset_state, org_id=org_id)
bump_org_cache_version(org_id)
```
(Use the same imports the import path uses.) No `CACHE_KEY_VERSION` bump — this is a per-org bump.

**Tests:** prime the query cache for an org under a trial dataset, activate, assert the same question no longer hits the primed entry (cache key changed via `cv`) — mirror the existing re-import cache-bust test. Assert `reset_org_dataset_state` + `bump_org_cache_version` are called in `activate_current_org`.

---

## F4 — Column validator false-rejects a CTE named after a real table  🟡 P2/P3

**Location:** [backend/sql_engine.py](../../backend/sql_engine.py) `_validate_sql_column_references` (:869). `validate_sql_or_raise` already computes `cte_names` for the **table** allowlist (:954–965) but the **column** validator recomputes `_extract_table_aliases` with no knowledge of CTEs.

**Root cause:** when the (nondeterministic) LLM emits a CTE named after a real table, e.g.
`WITH fact_sales_order AS (SELECT customer_id, SUM(revenue) AS rev FROM fact_sales_order GROUP BY customer_id) SELECT f.customer_id, f.rev FROM fact_sales_order f`,
the alias `f` resolves to the **real** `fact_sales_order`; `rev` is a CTE-output column absent from the real schema → `raise ValueError("Unknown … column: f.rev")`. A legitimate answerable question intermittently fails and burns correction attempts (non-colliding CTE names are already safe). This false-**rejects**; it does not produce wrong data.

**Fix:** compute (or thread) `cte_names` into `_validate_sql_column_references` and **skip real-table column-scoping for any alias that resolves to a CTE-shadowed name** (treat it like the existing subquery-alias skip). Reuse the CTE-name extraction already in `validate_sql_or_raise` (factor it into a helper rather than duplicating the regex).

**Tests:** the colliding-name example above passes `validate_sql_or_raise` without raising; a genuinely unknown column (`f.not_a_col` where `f` is a real table, no CTE) still raises. **Bump `CACHE_KEY_VERSION`** (this changes which SQL is accepted).

---

## F5 — Briefing anomaly detector treats a real 0 (rows present) as a valid measurement  🟡 P2 (bounded: preview/manual, auto-send OFF)

**Location:** [backend/briefing_engine.py](../../backend/briefing_engine.py) `detect_anomalies` (:345, branch `if value is None or row_count == 0:`); `_fetch_scalar`.

**Root cause:** a KPI whose SQL returns rows (`row_count > 0`) but sums to an explicit `0` (value column NULL/absent) falls through the missing-data branch into the delta/target checks → `_delta_pct(0, prior) = -1.0` → a false **"−100% / crashed to zero"** critical/warn anomaly, plus a `below_target` for `target_mode="min"`. Same real-0-vs-no-data conflation as F2.

**Fix:** have `_fetch_scalar` return a **"no contributing rows"** signal distinct from a measured 0 (a contributing-row count, as in F2), and route that to the `missing_rows` branch in `detect_anomalies` (`if value is None or row_count == 0 or contributing_count == 0:`). A genuine measured 0 with contributing rows keeps flowing to the delta/target checks.

**Tests:** route a snapshot whose window has rows but an all-NULL value column through `detect_anomalies` → a `missing_rows` anomaly, **not** a `-100%`/below-target one; a real measured 0 (with contributing rows) still produces the delta/target anomaly.

---

## Out of scope (deliberately excluded — do NOT fix in this branch)
- **F6** (bump_org_cache_version is a per-process dict) — **latent only**; prod runs a single `uvicorn` worker (Dockerfile CMD, no `--workers`), so it does not fire today. This is a **gate before adding `--workers` or a 2nd replica**, tracked separately.
- **Secondary (optional 1-liner if trivial):** investigation `lineage.dataset_version = results["template"]` ([investigation.py](../../backend/agents/investigation.py):495) is the template slug, not a real dataset id → two runs across a re-import have identical lineage. If cheap, set it to the org's `active_import_batch_id`/`active_imported_at`; otherwise leave it.
- Stale planner rationale across a re-import in a durable session; `capability_gap.missing_tables` shows canonical table names to the tenant's own admin (cosmetic, not a security leak) — both noted, not in scope.

---

## Definition of Done (gates — run ALL, independently, before handing back)
- `ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402` → 0
- `pytest tests/backend -q` → green (baseline 1774 pass + 26 skip on current v7 HEAD; add the new tests)
- **Postgres lane (mandatory — F2/F5 add prod-executed SQL):** `docker compose down -v && docker compose up -d postgres --wait && DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai pytest tests/backend -m postgres -q` (run with `.env` ASIDE + fresh volume to match CI)
- `python scripts/verify_demo_9q_local.py` → 9/9
- `python scripts/check_schema_sync.py --all` → clean
- `cd frontend && npm run test:run && npm run build` (F1 touches the FE)
- **Cache:** bump `CACHE_KEY_VERSION` **iff F4 is included**; F1/F2/F3/F5 need no bump.
- **Do not touch Stripe files.** Match existing style. Every changed line traces to F1–F5.

## Suggested commit shape (logical, per finding)
1. `fix(investigation): fail-closed metric allowlist — abstain on ratio/derived/snapshot KPIs (F1)` (+ FE button gate)
2. `fix(investigation): abstain on no-contributing-rows window instead of fabricating 0% (F2)`
3. `fix(orgs): bust query cache + reset dataset state on activation, symmetric with import (F3)`
4. `fix(sql): teach the column validator about CTE-shadowed table names (F4)` (+ cache bump)
5. `fix(briefing): treat all-NULL/empty window as missing data, not a real 0 (F5)`
