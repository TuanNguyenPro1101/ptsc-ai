# Dev Brief (follow-up) — Finish Task 7 + Task 8 (accuracy parity harness)

**Date:** 2026-05-28 · **Target branch:** `sprint/parity-harness-2026-05-28` (base off `v7-fast-track` HEAD `b1916f9`).
**DO NOT push to `v7-fast-track`** — it auto-deploys to prod. Push to the sprint branch; CTO reviews on the branch and decides the merge. (See AGENTS.md §5b.0.)

## Context — what already happened
The first pre-pilot sprint shipped Task 7 (`test_postgres_numeric_parity.py`) and Task 9 as a scaffold, but CTO review on real Postgres found:
- **Task 9 had a suite-breaking bug** (a collection-time monkeypatch of `metric_registry.get_current_org_template` was never restored → 108 false failures). **CTO already fixed** this (commit `5c6a83a`). Nothing to do here, but read it as a cautionary example: never mutate a global in a `@parametrize` helper without try/finally restore.
- **Task 2 (VAS) and Task 6 (cost) were corrected by CTO** (`b1916f9`, `386414f`). Don't redo them.
- **Task 7 does NOT pass yet** — that's this brief.

Run gates the CTO uses (your work isn't done until these are green on the sprint branch):
```bash
cd ptsc-chat-data
pytest tests/backend -q                         # 1286 pass / 33 skip / 0 fail baseline (SQLite)
docker compose up -d postgres
DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai pytest tests/backend -m postgres -q
```
Report REAL counts (the last sprint reported "12 failures / 85 FE pass" when reality was 108 / 137 — CTO re-runs everything, so accuracy in your report saves a round-trip).

---

## Task 7 — make the SQLite↔Postgres parity harness actually pass

**Current state (CTO ran it):** `test_postgres_numeric_parity.py` runs, but:
1. `test_briefing_metric_parity_heavy` FAILS: `revenue_recognized` → SQLite=731,730,361.6 vs **PG=0.0**. PG returns 0 because the seed replay into the provisioned `org_*` schema did **not populate** the table(s) `revenue_recognized` reads. This is a **seeding-completeness gap**, not a real divergence.
2. The other 3 templates (commerce/real_estate/mechanical) are **skipped** — seeding only implemented for heavy.
3. The zero-guard is wrong: it skips only when a value is `None`, so a genuine seeding gap that yields `0.0` (via `COALESCE(...,0)`) slips through as a hard failure instead of being detected.

**Do:**
1. **Complete the seed replay so ALL fact/dim tables each template's briefing + builder SQL reads are populated** in the provisioned Postgres schema — for all 4 templates, mirroring the SQLite demo seed (`mock_data.py` / `ptsc_demo.db`). After this, `revenue_recognized` (and every default-briefing metric) must return the **same non-zero number** on PG as on SQLite.
2. **Fix the zero-vs-missing guard.** Distinguish "table empty because seeding incomplete" from "genuinely zero in the period." Preferred: verify (in a fixture assertion) that the seed populated the expected row counts per table, so a `0.0` afterward is trustworthy. Don't paper over a real mismatch by widening tolerance or skipping `0.0`.
3. Parametrize across all 4 templates (no blanket skips). Keep `@pytest.mark.postgres` + auto-skip when Docker/DB absent.

**Acceptance:** `pytest tests/backend -m postgres -q` is **fully green** — all 4 templates' default briefing metrics + a sample of deterministic builders return SQLite==PG within tolerance, with **zero skips** when Postgres is reachable. If any real numeric divergence surfaces, fix it at the SQL layer and report what was wrong (do not loosen tolerance).

---

## Task 8 — briefing numbers must equal CHAT numbers (not just SQLite==PG)

**Important distinction:** Task 7 proves the *same briefing SQL* gives the same number on SQLite vs Postgres (dialect parity). Task 8 is different: it proves the **briefing metric value equals the value the CHAT/planner path returns** for the **same KPI + period** — i.e. the morning briefing and the in-app answer agree. Briefing SQL lives in `briefing_defaults.py`; the chat path goes through the planner/`metric_registry`. They are parallel definitions today.

**Do (on the now-working seeded tenant from Task 7):**
- For each KPI in `DEFAULT_METRIC_NAMES`, compute the **briefing value** (`briefing_defaults.render_sql` → execute) and the **chat-path value** for the same KPI + period, and assert they're equal within tolerance.
- Where they diverge, fix the **briefing** SQL to match the canonical metric definition (chat/`metric_registry` is source of truth — never change chat numbers to match briefing).
- Bump `CACHE_KEY_VERSION` if you change any metric SQL.

**Acceptance:** a passing test proving briefing == chat per default KPI per template; any divergence fixed on the briefing side with a one-line note on the cause. Mark `@pytest.mark.postgres` (it needs the seeded tenant).

---

## Out of scope / reminders
- Don't touch the CTO fixes (`5c6a83a`, `386414f`, `b1916f9`).
- Don't enable `ENABLE_QUERY_DECOMPOSITION` / `ENABLE_SEMANTIC_SQL_CACHE` (still gated on this harness proving accuracy first).
- Don't promote `SQL_AST_MODE` to enforce — the readiness sample is too small; needs a broader shadow-log review (separate task).
- Push to `sprint/parity-harness-2026-05-28`, report the branch SHA + real gate output; CTO merges to v7 after review.
