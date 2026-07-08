# Dev brief — Post-audit hardening batch (QA round 2026-07-06 residuals)

**Target branch:** `fix/post-audit-hardening-2026-07` off `v7-fast-track` HEAD (`b2a457c`). **Do NOT push to v7** — CTO gates + merges.
**Type:** hardening batch (6 real findings, priority-ordered). Not a fire-drill — none is pilot go/no-go.
**Source:** QA audit "production query pipeline edge cases smoke misses" (8 findings). CTO nghiệm-thu verified all 8 against `b2a457c`:
- **F8 (investigation all-NULL → 0.0%)** = **already closed** by the F2 fix ([agents/investigation.py:248](../../backend/agents/investigation.py) counts `value IS NOT NULL` → all-NULL window → `no_data` abstain). **No code — lock it (see P3-lock below).**
- **F3 (stale cache after re-import)** = **largely closed** — `dataset_version` already folds `active_import_batch_id` into the cache key. Only the fail-open residual is real (below).
- The three "no-finding" checks (org_id in cache key · `value=0` vs `None` in `detect_anomalies` · `force_sqlite` ContextVar isolation) are **sound** — no work.

Two themes tie the residuals together: **dataset-version stamping** (F2 + F3, half-done — threaded through the cache, not conversation context) and **PG dialect-adapter coverage** (F5 + F6, same family as the `#4` builder class the fail-loud net watches).

---

## P1 — Dataset-version stamping (Findings 2 + 3 residual) — DO THIS ONE (pilot-shaped)

The pilot's exact shape is *import → then chat*. Both findings are one mechanism, half-built.

### F2 — follow-up inherits stale context across a re-import boundary
`_apply_refinement_followup_to_fallback` / `_apply_context_metric_inheritance_to_fallback` ([planner.py](../../backend/planner.py)) inherit `previous_planner` / `previous_columns` / `focus_values` / resolved refs from earlier turns. After a tenant **re-imports / replaces data mid-conversation**, that context is against the *old* dataset → empty rows, wrong filters, or a misleading capability gap. Fresh-session smoke can't reach this (never reuses context across an import boundary).

**Fix:** stamp conversation context with the current `dataset_version` (reuse `_dataset_cache_meta`'s value, [sql_engine.py:2047](../../backend/sql_engine.py)). On a follow-up where the stored `dataset_version` ≠ current, **discard** the follow-up inheritance (treat as a fresh question) — or soften to metric-only if you can show that's safe. Prefer discard: a wrong inherited filter on new data is worse than re-asking.

### F3 — cache fails OPEN when dataset metadata is unreadable
`_dataset_cache_meta` returns `dataset_version=""` in **two** distinct cases that currently collapse together:
1. **Legitimate no-import** (demo / fresh trial / default tenant) — `""` is correct; cache normally. **Must stay cached** (don't regress the common path).
2. **`get_org` threw** (the `except` at [sql_engine.py:2062](../../backend/sql_engine.py)) — meta is *unreadable*, so we cannot prove the cache isn't stale. Today it still serves/writes cache under a stable key → **fail-OPEN**.

**Fix:** distinguish the two. On the **exception** path only, mark the request cache-unsafe and **skip the cache read + write** for that request (compute fresh, don't persist a maybe-stale answer). A clean `get_org` returning an org with no active import stays cached as today. Do **not** blanket-disable caching for no-import tenants.

**Verify (F2+F3):** unit test — re-import bumps `active_import_batch_id` → a repeated question does NOT return the pre-import cached rows (already partially covered; extend). Follow-up after a simulated re-import drops stale inheritance. `get_org` raising → cache is skipped, not served. No-import demo tenant → still cached (no regression).

**Cache bump:** YES — this changes when/whether an answer is served from cache (query-answer semantics). Bump `CACHE_KEY_VERSION` ([cache.py:9](../../backend/cache.py)) for this unit.

---

## P2 — Briefing canonical daily slot (Finding 1)

`run_daily_briefings_impl` sets `scheduled_at = now` truncated to the **minute** ([briefing_engine.py:788](../../backend/briefing_engine.py)); dedup is exact `(briefing_id, scheduled_at)` ([briefing_store.py:293](../../backend/briefing_store.py)). Prod cron is `30 0 * * *` (**1×/day**) and `EMAIL_BRIEFINGS_ENABLED` defaults **False**, so this is **not a live bug today** — the real trigger is a **Railway cron retry after a partial failure**: the retry lands on a *different minute* → different `scheduled_at` → not deduped → **duplicate send**.

**Fix:** compute a **canonical daily slot** key (UTC date — or the schedule's timezone/send-time if you honor it) instead of the wall-clock minute, and dedup / enforce uniqueness on `(briefing_id, slot)`. Minimum bar = **per-day idempotency** so a same-day retry is a no-op. Honoring the configured send time (skip schedules not yet due) is a nice-to-have, not required for this batch — if you skip it, say so.

**Verify:** two invocations at different minutes of the same UTC day → exactly one send (second is `skipped`, not a second `sent`). No cache bump (not the query cache).

---

## P2 — PG dialect-adapter coverage (Findings 5 + 6) — PG-lane

Same family as the `#4` builder class. Only bites LLM-emitted SQL (deterministic builders are safe), but the pilot tenant runs the LLM path on anything the builders don't cover.

- **F5:** `PostgreSQLConnector._adapt_sql` ([data_connector.py:216](../../backend/data_connector.py)) only rewrites bare-column / `CURRENT_DATE` / `'now'` date modifiers; it leaves `date(<expr>, '<modifier>')` over a **balanced expression** (e.g. `date(MAX(event_date), '-7 days')`) unchanged → PG errors at execution. **Fix:** extend the adapter to handle a balanced inner expression, OR fail validation pre-execution with a dialect-specific corrective hint (so the correction loop rewrites it).
- **F6:** Postgres window/alias-filter errors (`WHERE rn <= 10` on a `ROW_NUMBER() … AS rn` in the same SELECT) are wrapped as generic "SQLite runtime" messages → the correction loop can hand the model the wrong dialect hint. **Fix:** normalize the Postgres variant into the **same dialect-neutral** corrective hint SQLite already emits (wrap window output in a CTE/subquery, filter outside).

**Verify:** **Postgres lane, fresh volume** (`docker compose down -v` first — §5b.9 lesson 2). A `date(MAX(col), '-N days')` query executes on PG; a window-alias-filter query surfaces the CTE-rewrite hint on both dialects. No cache bump.

---

## P3 — Fold-in (Findings 7 + 4) — cheap hardening

- **F7 (info hygiene, low):** `capability_gap.missing_tables` ([sql_engine.py:1933](../../backend/sql_engine.py)) carries raw `fact_*`/`dim_*` names in the API payload; the user-facing `message_vi` already uses labels. **Fix:** drop raw table names from the user/API payload (keep `missing_labels`); if you want them for debugging, gate behind admin-only/server logs. Small — don't over-engineer.
- **F4 (theoretical, low):** a CTE named after a physical table (`WITH fact_sales AS (SELECT 1 …) … FROM fact_sales`) satisfies the allowlist because `extract_tables` sees the CTE ref as a real table. No incentive path exists (LLM gains nothing), but the F4 work already built `_extract_cte_names` — **reuse it** in `validate_sql_or_raise` to reject a CTE alias that collides with a physical allowed-table name. One guard, cheap.

**Verify:** F7 — capability-gap response has no `fact_`/`dim_` string in the client payload. F4 — a colliding-CTE SQL is rejected by the validator; a legit CTE with a non-colliding name still passes.

---

## P3-lock — Finding 8 (already closed): lock it, don't fix it

No code change. Add an **all-NULL value column** case to the investigation section of [tests/backend/test_number_integrity_contract.py](../../tests/backend/test_number_integrity_contract.py): rows present in the window, metric column all-NULL → assert `no_data` abstain (never `0.0%`). This is the B3 process rule in action — the contract test is where a closed number-integrity bug gets pinned so it can't silently regress.

---

## Explicitly OUT of scope
- Tier-2 heavy-first `profile_for` refactor — separate trigger/go (unchanged).
- Honoring per-schedule send-time in briefings (F1) beyond per-day idempotency — optional, call it out if skipped.
- Any Stripe file (`billing_webhooks.py`, `stripe_state_machine.py`, `billing.py` Stripe sections).

## DoD (gates — run ALL independently, report SHAs)
- `ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402` → 0
- `pytest tests/backend -q` green **under `OPENAI_API_KEY=test-key`** (`.env` aside — the F2/F5-class edge paths can route to the LLM; a real key masks a CI 401, §5b.9)
- **Postgres lane, fresh volume** (F3/F5/F6 touch SQL/PG): `docker compose down -v && docker compose up -d postgres --wait && DATABASE_URL=…:5432/ptsc_ai pytest tests/backend -m postgres -q`
- `python scripts/check_schema_sync.py --all` clean · `python scripts/verify_demo_9q_local.py` 9/9
- FE only if you assert the capability-gap payload shape in a FE test (F7) — otherwise none
- **Cache bump:** exactly once, **only if P1 ships** (dataset-version stamping changes query-answer semantics). P2/P3 need no bump. No Stripe.

## Suggested commit split (per §5b.1)
1. P1 dataset-version stamp (F2 + F3) + cache bump + tests
2. P2 briefing canonical slot (F1) + test
3. P2 PG dialect coverage (F5 + F6) + PG-lane tests
4. P3 fold-in (F7 + F4) + tests
5. P3-lock F8 contract-test case

Ship order = P1 first (it's the pilot-shaped one); the CTO may gate/merge P1 alone ahead of the rest.
