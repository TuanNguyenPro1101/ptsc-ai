# 21 · Dev Brief 5 — D: Post-answer Investigation v1 (Mechanical-first)

**Date:** 2026-06-18 · **Author:** CTO · **For:** the coding agent · **Design:** [16 · Phase 0 v2.2](16-cto-phase0-technical-design-2026-06-18.md) §6 · **Sequence:** Brief 5 of {C, A, D} — execute **last** (uses C's data-health checks + A's "Điều tra" entry point + Tier-2 `profile_for`).
**Model:** one large scope → ordered commits → CTO nghiệm thu once. IMPLEMENT, do not redesign.

> This is the **highest-LLM-cost / hallucination-risk** bucket. Every headline number is from guarded SQL; every claim is evidence-tagged; cost is bounded; failure degrades to the original answer **without corrupting it.**

## Branch / base
Base = **`feature/operating-loop-integration-2026-06`** HEAD at start (has Tier-2 + B + C + A). Work branch `feature/brief5-investigation-2026-06`. **Never push `v7-fast-track`.**

## Standing rules (Brief 1/2/3/4 lessons)
- Tests: `bash scripts/test-backend.sh -q` (NEVER raw pytest). **PG lane MANDATORY** — `agents/investigation.py` is currently `sqlite3`-shaped (`_connect_tenant_db`); **every new decomposition query MUST go through `data_connector`/`_adapt_sql` and pass the PG lane fresh-volume.** A SQLite-only green proves nothing on prod Postgres (this class has bitten us repeatedly).
- **Do NOT change existing contracts** (the current investigation artifact shape that the control-plane already reads, the chat/query path). Extend; don't mutate.
- LLM calls: bounded (below). No Stripe/`MCP_GATEWAY_ENABLED`. No `CACHE_KEY_VERSION` bump. Tenant-scope `/api/orgs/current/*`. Co-author trailer; no `--no-verify`/amend/force-push.

## Commit plan
1. `feat(d): single-hop decomposition + driver ranking (guarded SQL via profile_for dims)`
2. `feat(d): evidence classes + RAG evidence + data-health exclusion (reuse C)`
3. `feat(d): 6-part investigation output + bounds/degrade + POST /api/orgs/current/investigations`

---

## Commit 1 — decomposition + driver ranking
Extend `agents/investigation.py` (keep the existing period-variance core; it already uses `profile_for`):
- **Single-hop decomposition** over **2–3 compatible dimensions** from `profile_for(template).dimensions` (e.g. machine, product, customer for mechanical). For the observed metric change, compute each dimension member's contribution via **guarded deterministic SQL** (route through `data_connector`/`_adapt_sql` — Postgres-safe).
- **Rank contributors** by magnitude + **share of the total change** (%). Cap at the **top 3 drivers**.
- Never mix incompatible metric/dimension grain (use `profile_for` to validate compatibility; skip a dimension that doesn't apply).

## Commit 2 — evidence + defect-exclusion
- **Three evidence classes:** `observed` (directly measured by SQL), `inferred` (a supported relationship, NOT confirmed cause), `unknown` (insufficient evidence). Language: "đóng góp vào / liên quan tới / giả thuyết cần kiểm chứng" — **never correlation-as-root-cause.**
- **Exclude data defects:** run **C's data-health checks** (Brief 3 `DataIssue`) over the involved tables/period; if a defect could explain the change, surface it as a driver/unknown rather than inventing a business cause.
- **RAG evidence:** retrieve relevant docs via the existing SQL+RAG fusion / `document_store`; attach as evidence where present, mark "no supporting document" where absent.

## Commit 3 — output, bounds, endpoint
- **Output artifact (reuse `artifact_store`, type=investigation):** `Observed` (SQL facts) · `Drivers` (≤3, with %share + evidence class) · `Evidence` (SQL lineage + docs + what's missing) · `Confidence` (high/medium/low + reason) · `Actions` (≤3: priority, recommended owner-role, next step, success measure) · `Unknowns` (what data would confirm/reject).
- **Bounds (hard):** ≤3 drivers, ≤3 hypotheses, ≤3 actions; a **query-count cap** and **wall-clock timeout** and **token budget**; on ANY failure/timeout → **degrade to the original answer** uncorrupted (return the pre-investigation result, never a half-built artifact).
- **Endpoint `POST /api/orgs/current/investigations`** (tenant-scoped). Entry "Điều tra nguyên nhân" is offered only with a valid baseline (period-change / vs-plan / entity-comparison / anomaly); ambiguous baseline → ask the user to pick.

## ACs
- Mechanical first; single-hop over 2–3 compatible dimensions.
- **All headline values + contribution % come from guarded SQL** (no LLM-invented numbers).
- ≤3 drivers / 3 hypotheses / 3 actions; never mixes incompatible grain.
- Each claim links to SQL evidence, a document, or an explicit `inferred`/`unknown` label.
- A data defect that could explain the change is surfaced (via C), not papered over with a business narrative.
- Cost/query-count/timeout bounded; **failure degrades to the original answer without corrupting it** (test this).
- User can save the investigation, create an action, investigate one driver further, or re-run after new data.

## Gates (§11) + DoD
ruff 0 · `scripts/test-backend.sh` full suite · **PG lane fresh-volume (mandatory — new decomposition SQL)** · schema-sync · `eval_sql_accuracy --strict` (investigation touches SQL generation-adjacent paths — run it) · demo 9/9 · `detect_heavy_leak` guard (investigation on a non-heavy tenant must show zero heavy-table leakage). New tests: decomposition shares sum sanely, ≤3 bounds enforced, evidence-class tagging, degrade-to-original on forced failure, **decomposition SQL on the PG lane**. **Handback:** branch + SHAs + wrapper + **PG-lane output** + eval + confirmation the investigation never returns LLM-invented numbers + existing artifact shape unchanged. No new migration expected.

---

## After D: the loop is complete
With C+A+D on integration, run the **§10 end-to-end** (synthetic Mechanical tenant, SQLite + PG): import → append delta → dashboard reflects → inject defect → C issue → replace-period correction → recheck + dashboard refresh → investigation ranks a driver w/ evidence → save artifact + action → re-run. That E2E is the Phase-1 acceptance gate before design-partner validation.
