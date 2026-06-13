# CTO State-of-the-Repo Assessment — 2026-06-13

Snapshot after prod-E2E A-L Batch 1–4 shipped. v7 head `5a88358` (serving `a8d5225b`), cache `sql-v78-drill-fusion-insight-ux`. Prod healthy. This is a "what's actually needed" assessment, prioritized by risk to the pilot and to scaling.

## Verdict

The product is **functionally strong and the moat invariants hold** (tenant isolation, number-invariance under persona/memory, honest-abstain, SQL-authority fusion, RAG provenance — all PASS in the A-L run). The gaps are **not correctness-of-the-core**; they are **(1) engineering reliability that won't scale past one CTO, (2) a few unverified-on-prod fixes, (3) latency, and (4) pre-scale security hygiene.** None are blockers to *demoing* the pilot; several are blockers to *operating* it with more than one engineer or onboarding real paying tenants.

---

## P0 — Do before onboarding real paying tenants

### 1. Make CI a real gate (currently bypassed on every merge)
- **State:** `lint` GREEN, `frontend-tests` GREEN, but `backend-tests` RED on **one** test: `test_api_query_flow.py::test_api_query_returns_non_empty_rows_with_db_seed` → returns **400 in CI** (CI Py3.11 + fake OPENAI key) while passing locally (Py3.14). `1611 passed, 1 failed`. That single failure also **skips the eval/demo CI jobs** (they `need: backend-tests`). Every merge uses **admin bypass**; the CTO local-gate is the *only* real safety net → does not scale past one person.
- **Need:** diagnose the CI-env divergence (Py-version behavior, the mocked `generate_sql` not intercepting the real planner path, or seed) and fix that one test → CI becomes trustworthy again. The stale MEMORY §7 note ("lint ~198 ruff errors") is **outdated** — lint is 0.
- **Effort:** ~half a day. **Highest leverage item in the repo.**

### 2. CI does not run the Postgres lane
- **State:** the workflow's Postgres entry is a stub. The exact bug class we keep hitting in prod (SQLite-passes / Postgres-400: strftime, date modifiers, `round(double, int)`) is **invisible to CI**. The CTO local `-m postgres` run is the only PG gate.
- **Need:** add a `postgres` CI job (docker service + `pytest -m postgres`). ~half a day.

### 3. Rotate the exposed Supabase Postgres password
- **State:** a Supabase Postgres password was exposed in chat history (MEMORY §7). RLS + anon-key exposure are already closed, but the DB password rotation is still pending.
- **Need:** rotate the password + update Railway `DATABASE_URL` before scaling pilots. Founder action (CTO can do via Supabase/Railway CLI on confirmation).

### 4. GitHub Actions Node 20 deprecation (imminent)
- `actions/checkout@v4`, `actions/setup-python@v5`, `actions/setup-node@v4` run on Node 20, **deprecated ~2026-06-16**. CI will start failing/forcing Node 24. Bump to current action majors. ~1 hour.

---

## P1 — Verify-on-prod + finish the A-L surface

### 5. Re-test the just-shipped fixes on the real prod tenant
The dev smokes honestly flagged these as **not verified live** (needs imported mechanical tenant data, which only prod has):
- **B2/C2** OEE brush drill labels OEE (not doanh thu); **B2/C3** mechanical customer drill uses customer/order/SKU labels + formatted values.
- **B3/G3 — highest-risk:** the margin fix only changes *which SQL column leads the headline*. If the fusion router didn't *run* the SQL side or the synthesis *deferred margin to documents*, G3 may still be RAG-dominated → **needs a real prod re-test; if it still defers margin, a synthesis-prompt/SQL-invocation follow-up is required.**
- **Batch 1** production day-grain questions (already CTO-verified on SQLite + real Postgres, but confirm on the prod imported tenant).

### 6. A-L surface not yet smoke-tested (out of the A scope)
- **Full invite acceptance, password reset, fresh signup/onboarding** were explicitly excluded from the A smoke. These are the *new-tenant acquisition path* — must be exercised before real signups.
- Multi-file import edge cases beyond the one workbook tested.

### 7. The import-tenant vs canonical-fixture divergence (root of many A-L findings)
- **Strategic gap:** the prod mechanical tenant runs on **imported** Excel data, which doesn't always hit the deterministic builders / diverges in grain & metric vs the canonical local fixture. This is *why* fixes pass locally but fail on prod (the recurring lesson all session).
- **Need:** a **synthetic "imported-tenant" test fixture** (canonical tables seeded the way the importer leaves them) so CI/local can catch this class without prod. Medium effort, high payoff — it closes the verification blind spot permanently.

---

## P2 — Latency (pilot UX) & product depth (fundraising)

### 8. Latency above pilot target
- Fusion narrative **~15.4s**, row-count catalog query **~15s** (target <5s). `fuse_responses` LLM @1100 max_tokens dominates. Dev's documented options (`docs/audit/batch4-smoke`): (1) max_tokens→600 (safe, ~4–6s saved, **recommended**), (2) SSE-stream the fusion narrative (best UX), (3) faster model. **CTO decision pending** — recommend doing (1) now + (2) next.

### 9. Insight quality & persona moat are thin
- Insight narrative is better after B3 but still generic (operational framing, not metric-specific manufacturing insight). The **persona moat is barely visible** (CFO ≈ Neutral in the H test). For the fundraising narrative these are the differentiators — either invest to make them real or stop leaning on them in the pitch.
- Control plane (artifacts/agents/org-memory) is positioned but minimal — fine as narrative, but don't oversell depth that isn't built.

---

## P3 — Tech debt (manage, don't worsen)

- **Metric registry / QUERY_COMPILER are heavy-only.** Non-heavy is served by hand-written per-pattern SQL builders (`planner_sql_nonheavy.py`, 1680 LOC) — **maintenance cost grows linearly with question coverage.** Each new common question = a new builder. Long-term this needs a template-aware registry or a more general (but still guarded) planner, or it becomes a tar pit as templates/questions multiply.
- **`insight.py` (1957 LOC) is a hotspot** — edited in nearly every recent sprint (metric selection, unit gate, labels, causes). Candidate for a focused split (metric-selection / formatting / narrative) à la ADR-012/013.
- Large files: `sql_engine.py` 2381, `planner_sql.py` 1757 — cohesive but large.
- `WorkspaceSetupPanel.tsx` orphaned (deletion candidate). `markitdown` in `requirements.txt` but not `requirements-dev.txt`. VAS `doanh_thu_vas_vs_dieu_hanh` leaks into non-heavy catalogs (low-impact).

---

## What's healthy (don't spend here)

- Deploy reliability: **fixed** (railway.toml healthcheckTimeout 300 → auto-promote works; verified 4× this session).
- Moat correctness: tenant isolation, number-invariance, honest-abstain, SQL-authority, RAG provenance — all verified PASS.
- Test discipline improving: real-function regression guards replacing the monkeypatch-the-bug anti-pattern; 1615 backend + 66 PG + 176 FE.
- Lint: 0. Code debt markers (TODO/FIXME): 3 total.

---

## Recommended order

1. **CI: fix the 1 test + add the Postgres job + bump Node-20 actions** (P0 #1,#2,#4) — makes the gate real before more agents touch the repo.
2. **Rotate the Supabase password** (P0 #3).
3. **QA prod re-test B2/B3/Batch-1; close G3 if still RAG-dominated** (P1 #5).
4. **Latency quick win: fusion max_tokens→600** (P2 #8).
5. **Synthetic imported-tenant fixture** (P1 #7) — then exercise invite/signup/password-reset (P1 #6).
6. Persona/insight depth + registry debt as planned product investment (P2/P3).
