# 24 · Dev Brief — Import FK fail-closed (REDO) + mechanical acceptance bugs

**Date:** 2026-06-21 · **Author:** CTO (from a prod acceptance test + PM review; every claim CTO-verified in code, file:line cited) · **For:** the coding agent
**Model:** ONE scope → ordered commits → **CTO nghiệm thu ONCE** at the end. IMPLEMENT, do not redesign. STOP + report if blocked or if a fix needs a contract change.

> Context: a Growth cold-start acceptance test on the **mechanical** template (prod) scored 27 PASS / 4 FAIL / 1 PARTIAL / 2 PENDING. A prior fix (**PR #6, now CLOSED**) was rejected by the CTO: it (a) targeted `main` not v7, (b) "fixed" the FK 500 by **silently deleting** `fact_ar_aging` (data loss), and (c) bundled a **catastrophic RAG migration** that DROPs `document_chunks`/`documents` with no empty-check. **None of that is on prod — v7 is clean.** This brief redoes W1 **fail-closed**, **drops the RAG migration entirely**, and closes the mechanical bugs.

## Branch / base
Base = **current `v7-fast-track` HEAD** (`git fetch && git log -1 origin/v7-fast-track` — confirm it). Work branch **`sprint/import-fk-failclosed-mech-bugs-2026-06-21`** off that. **NEVER target `main`. NEVER reuse `ci/unblock-docs-prs-2026-06-21`** (that was a merged CI branch; PR #6's mistake). **NEVER push `v7-fast-track`.** CTO decides the merge.

## Standing rules (non-negotiable)
- **Tests: `bash scripts/test-backend.sh -q` — NEVER raw `pytest`.**
- **PG lane MANDATORY on a FRESH volume:** `docker compose down -v && docker compose up -d postgres --wait` then `DATA_CONNECTOR=postgres DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai bash scripts/test-backend.sh -q -m postgres`. A stale cached volume is a false green.
- **Do NOT mutate existing contracts.** Add/extend; STOP + flag if a fix needs a contract change.
- **Cache:** any change to SQL/planner/answer semantics (W2 OTD, W3 AR routing, W4/W5 routing) → **bump `CACHE_KEY_VERSION`** ([backend/cache.py](ptsc-chat-data/backend/cache.py)) + state why. W1 (import) does not.
- No Stripe / `MCP_GATEWAY_ENABLED`. Tenant-scope by `org_id`. Co-author trailer; no `--no-verify`/amend/force-push.
- **Surgical:** out of scope — the RAG embedding-dim migration (see "NOT in scope"), any planner rewrite, new formats, Tier-2 `profile_for` refactor (a targeted template-gate is enough for W3/W4).

---

## ⛔ W1 — Partial-import FK violation, done FAIL-CLOSED  (P0 BLOCKER — do FIRST)

**Bug (BUG-003, verified):** a partial Postgres import of `fact_invoice` only (its FK child `fact_ar_aging` not in the upload, so not committable) runs `_clear_postgres_runtime_tables(only_tables={fact_invoice})` ([data_uploader.py:578-579](ptsc-chat-data/backend/data_uploader.py:578)) → `DELETE FROM fact_invoice` → **`ForeignKeyViolation: fact_ar_aging_invoice_id_fkey`** because existing `fact_ar_aging` rows still reference `invoice_id`.

**The contract you must preserve** ([data_uploader.py:514](ptsc-chat-data/backend/data_uploader.py:514)): partial import deletes ONLY the tables being re-imported — "*delete runtime tables in FK-safe order **without CASCADE data loss***". Tables not in the upload **must be left intact**. The closed PR #6 violated this by auto-deleting the child.

**Fix — fail-closed (reject, never auto-delete):** before the clear at [:578](ptsc-chat-data/backend/data_uploader.py:578), for each parent table in `tables_to_copy` that has an FK child:
- if the child is **also** in `tables_to_copy` → OK (re-imported; the existing FK-safe delete order handles it);
- else if the child table has **zero rows referencing** the parent → OK (deleting the parent is safe);
- else (**child not being re-imported AND has referencing rows**) → **RAISE a structured rejection** and abort the import (no partial writes). Surface it as a **clear 409** to the wizard (reuse the existing structured-import-error path — the schema-drift 409 from `routers/orgs.py`/`excel_schema_import.py`), message in Vietnamese, e.g.: *"Không thể thay thế `fact_invoice` vì `fact_ar_aging` đang tham chiếu dữ liệu và không có trong file import. Hãy import kèm `fact_ar_aging`, hoặc xoá dữ liệu AR trước."*
- The FK relationship map may be a small explicit dict (parent→children) — but the **action is reject**, not delete. Drive children from the template schema FKs if practical.

**Test — a CI-RUNNABLE real Postgres E2E (FakeConn DELETE-order is NOT acceptable):**
- ⚠️ There is already `test_postgres_partial_dim_reimport_does_not_cascade_delete_mechanical_facts` **deselected in CI as "environment-fragile"** ([ptsc-chat-data-ci.yml](.github/workflows/ptsc-chat-data-ci.yml) PG-lane `--deselect`). **Fix the provisioning fragility so the FK E2E runs in CI (un-deselect it), or write a new one that does.** A data-integrity guard that only runs locally is the "green at the wrong altitude" trap.
- The E2E (real PG, `-m postgres`) must assert:
  1. seed `fact_invoice` + `fact_ar_aging` (AR references invoices);
  2. partial import **`fact_invoice` only** → **REJECTED** with the structured 409 **AND both tables' row counts unchanged**;
  3. full import **`fact_invoice` + `fact_ar_aging`** → **success, correct row counts**;
  4. a mid-commit failure → **full rollback** (no partial state).

### W1 Acceptance
- Partial import of a parent without its FK-child-with-data is **rejected with a clear error**; **no table outside the upload is ever deleted**; proven by a **CI-runnable** real-PG E2E. MULTI-01/02 (below) then unblock.

---

## 🚫 NOT in scope — the RAG embedding-dim migration (DROP it)
The closed PR #6's `document_store.ensure_document_tables()` change DROPs `document_chunks`+`documents` on a dim mismatch **with no empty-check** (the comment says "tables must be empty" but the code does not enforce it). Since RAG tables live in `public` and are tenant-isolated by **column**, one mismatch would wipe **every tenant's** documents. Prod RAG already works (1536). **Do not include any auto-DROP migration.** If a real dim migration is ever needed it is a separate, owner-approved, empty-checked, one-off — not on the startup path.

---

## W2 — BUG-001 (P2): OTD query Postgres type error
**SQL-07 "Tỷ lệ OTD tháng 5"** → **`operator does not exist: date <= text`**. `promised_ship_date` is **TEXT** in the mechanical schema, compared to a DATE. Root-cause whether mechanical OTD runs through a deterministic builder or the LLM path (note [planner_sql_nonheavy.py:166-194](ptsc-chat-data/backend/planner_sql_nonheavy.py:166) is the *commerce* delivery/OTD builder — mechanical OTD likely computes from `fact_sales_order` ship dates). Fix with an explicit cast via `sql_dialect` (don't hand-roll `::date`) **or** a schema type change to DATE — and a **PG-lane** test (the SQLite suite can't see this class). **Acceptance:** SQL-07 → **40% (2/5 on-time)**, no Postgres type error.

## W3 — BUG-002 (P2): AR "phải thu" mis-routes (heavy-first class)
**SQL-09 "Tổng AR phải thu"** routes to `fact_sales_order` instead of `fact_ar_aging`. A `fact_ar_aging` builder already exists ([planner_sql_nonheavy.py:753](ptsc-chat-data/backend/planner_sql_nonheavy.py:753)) and "cong no" keywords exist ([planner_intent.py:464/513/564](ptsc-chat-data/backend/planner_intent.py:464)) — so the **intent routing** for mechanical doesn't reach the AR builder (likely "phải thu" unmapped, or a broader sales pattern hijacks first — the KPI-keyword-over-match gotcha). Make "phải thu / công nợ / AR" for **mechanical** route to the `fact_ar_aging` builder. **Probe sibling questions** (tồn kho, WIP, doanh thu) to confirm they still route to their own builders (use the deterministic-routing probe: `heuristic_plan → build_deterministic_sql`, check `FROM <table>`). **Acceptance:** SQL-09 → **140,873,940 VND** from `fact_ar_aging`; siblings unaffected.

## W4 — BUG-005 (P2): Investigation agent heavy-only (heavy-first class)
**CTRL-02** → *"Table 'fact_downtime' not found for metric 'downtime_hours_by_reason' in template 'mechanical_manufacturing'"* ([agents/investigation.py:323](ptsc-chat-data/backend/agents/investigation.py:323)). The metric IS in the map ([:97](ptsc-chat-data/backend/agents/investigation.py:97)) and `fact_downtime` has data (CTRL-01 passed) — so the metric→table **resolution is not template-aware**. Make it resolve mechanical metrics (a targeted template-gate; **NOT** the full Tier-2 `profile_for` refactor). **Acceptance:** CTRL-02 runs an investigation on downtime for mechanical, emits an artifact, no "table not found".

## W5 — BUG-004 (P2): out-of-scope query → technical error instead of abstain
**RAG-08 "lãi suất vay vốn"** → routes to a heavy `contract:risk` path → "dim_contract missing" → technical error. Extend `detect_unsupported_measure` ([planner_intent.py:94](ptsc-chat-data/backend/planner_intent.py:94)) (or the abstain layer) so out-of-scope finance questions on a **non-heavy** template hit the **capability-gap** response, not a heavy contract path. **Match accent-sensitively** (the `lương`/`lượng` folding hazard). **Acceptance:** RAG-08 → graceful "Tôi không có dữ liệu về lãi suất…", no technical error; no regression to the 240-question answerable corpus.

## W6 — RAG-07 (PARTIAL): spare-parts catalog routes to SQL, not the RAG CSV
**RAG-07 "Spare parts catalog"** routes to SQL (inventory) instead of consulting the uploaded CSV catalog (SQL answer is correct but doesn't cite the doc). Decide + implement: should "danh mục/catalog spare parts" route to RAG (or hybrid/fusion) so the catalog doc is consulted? **Acceptance:** RAG-07 consults the catalog (RAG/fusion) **or** is explicitly documented as acceptable SQL-first. (Lowest priority.)

---

## Sequencing
1. **W1** (blocker — fail-closed FK + CI-runnable PG E2E). Validate + it can ship/deploy first to unblock MULTI-01/02.
2. **W2, W3, W4** (the FAIL bugs — core mechanical features).
3. **W5, W6** (softer).

## Gates (§11) + Definition of Done
- ruff CI-parity 0 · mojibake · `scripts/test-backend.sh` full (≥ current baseline) · **PG lane fresh-volume** `-m postgres` green **with the FK E2E NOT deselected** · demo 9/9 · schema-sync `--all` · `detect_heavy_leak` · eval (`eval_sql_accuracy.py --strict`).
- **Cache bump** if W2–W5 change SQL/answer semantics (they do) — state the new version + why. W1 alone: no bump.
- No contract mutation. **No RAG embedding-dim migration in the diff.** Each item its own commit + SHA. Restore incidental gate artifacts (demo JSONs) before committing.

## Handback (one, at the end)
Branch + per-item SHAs + **exact wrapper & PG-lane output** + proof the **FK E2E runs in CI** (the 4 assertions, un-deselected) + confirmation **no table outside the upload is ever deleted** and **no RAG-migration/DROP is present** + cache decision + the re-acceptance numbers (W2 SQL-07=40%, W3 SQL-09=140,873,940 from fact_ar_aging, W4 CTRL-02 runs).

## Go/no-go (CTO, absolute)
1. **W1 fail-closed**: partial import without an FK child's data is **rejected** (clear 409), both tables intact, **CI-runnable** real-PG E2E green; **zero auto-delete of non-imported tables**; **no RAG DROP migration** anywhere in the diff.
2. **W2/W3/W4 closed** (OTD, AR, Investigation work for mechanical), proven with numbers + PG-lane where relevant.
3. After deploy, CTO/QA re-runs the FULL acceptance → **34/34 on a named commit + deployment ID**, MULTI-01/02 verified by **full row counts** (production 120, downtime 73, inventory 20, sales 30, invoice 30, AR 13; revenue 625,720,400 VND), **RAG still 7/50**, no stale cache, no out-of-scope table loss.
