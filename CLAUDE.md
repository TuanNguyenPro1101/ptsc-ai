# PTSC AI — Project Status & Context

> Quick-scan file. Read top-to-bottom to get context before starting any session.
> Updated: 2026-05-01

---

## What This Project Is

Chat-to-data analytics system for PTSC (oil & gas). Users ask Vietnamese questions; the system generates SQL, runs it against a SQLite demo database, and returns structured insight narratives. The runtime lives in `ptsc-chat-data/`.

**Stack:** FastAPI backend · SQLite (`ptsc_demo.db`) · Anthropic Claude for planning + insight · React frontend

**4-phase rollout:** Phase 0 = demo → Phase 1 = F&A pilot → Phase 2 = domain expansion → Phase 3 = enterprise

---

## Current Phase: Phase 0 — Demo Preparation

**Goal:** 15-question scripted live demo that drives 8 stakeholder decisions gating Phase 1 pilot.

**Demo questions file:** `ptsc-chat-data/scripts/run_demo_15q.py`

---

## Session History — What Was Changed

### Session 1 (previous, summarized)
CTO claimed "15/15 pass" but the pass criterion only checked `ok = bool(sql) and isinstance(rows, list) and "insight" in body` — no quality checks. Brian's actual complaints were about answer quality, not pipeline errors.

### Session 2 (2026-05-01) — Brian's Q1–Q7 fixes

**Files modified:**
- `ptsc-chat-data/backend/planner.py` — major SQL routing overhaul
- `ptsc-chat-data/backend/sql_engine.py` — validator + temporal filter fixes
- `ptsc-chat-data/backend/mock_data.py` — data enrichment
- `ptsc-chat-data/ptsc_demo.db` — **deleted and reseeded** (fresh data required)

**Changes by question:**

| Q | Problem | Fix | Status |
|---|---|---|---|
| Q1 | No `margin`, `planned_progress`, or period column | New `_build_project_ranking_sql` handler; added early override before `duration_vs_plan` interceptor; unconditional `period` column | ✅ |
| Q2 | No `revenue_share_pct` (tỷ trọng) | CTE wrapper `WITH _cust AS (...)` computes `revenue * 100 / total` | ✅ |
| Q3 | No `unpaid_pct`; all customers showed 92% unpaid due to JOIN fan-out | New customer billing handler with pre-aggregated billing subquery; moved before QUERY_COMPILER interceptor | ✅ |
| Q4 | 0 spikes (6-month window hit empty 2026 data) | Removed window cap — uses full history (577 real spikes in data) | ✅ |
| Q5 | LLM strategy (risk mode excluded from deterministic set); wrong columns | Added `"risk"` to `heuristic_plan` deterministic modes; new risk SQL with `proj_billing` CTE | ✅ |
| Q6 | LLM question ("tại sao") — by design | Added month-comparison rule to `SQL_SYSTEM_PROMPT`; fixed `_apply_compiler_temporal_filter` for project/customer intents | ✅ (LLM) |
| Q7 | Wrong table (contracts+unpaid instead of BU); inflated collection_rate | New `_build_business_unit_comparison_sql` with pre-aggregated finance+billing CTEs; intercepts before QUERY_COMPILER | ✅ |

**Systemic bugs fixed (affected Q2/Q3/Q5/Q7):**

1. **SQL validator rejecting CTEs** (`Disallowed table access: _cust, monthly_cost, with_lag`) — added CTE name extraction from `WITH x AS (` patterns to the allowlist in `sql_engine.py:validate_sql_or_raise`

2. **JOIN fan-out inflation** — when joining `dim_contract → fact_contract_billing` directly, `SUM(contract_value)` gets multiplied by the number of billing installments per contract. Fixed by pre-aggregating billing per contract/project in a subquery before joining.

3. **Handler ordering** — `duration_vs_plan` and `customer_revenue_risk_score` handlers intercepted Q1 and Q3 before our handlers. Fixed by placing Q1+Q3 overrides before the QUERY_COMPILER block.

**Mock data enrichment (`mock_data.py`):**
- Cost spikes: 15% probability of ×1.25–1.65 vs previous month (for Q4)
- 4-tier billing ratios: 25–50% / 55–70% / 70–85% / 88–100% billed (for Q3)
- Delayed projects: `i%4==0` pattern produces 18–35% progress deficit (for Q5)
- Database reseeded: 1,314 finance rows, 704 billing rows, 120 contracts

**Final assertion results (2026-05-01):**
```
Q1: PASS  rows=5   cols=[project_name, profit, revenue, margin, planned_progress, actual_progress_avg, period]
Q2: PASS  rows=20  cols=[customer_name, project_value, revenue, profit, margin, revenue_share_pct]
Q3: PASS  rows=20  cols=[customer_name, total_contract_value, total_billed, billing_gap, unpaid_pct]
Q4: PASS  rows=20  cols=[project_name, period, cost, cost_prev_month, cost_change_pct]
Q5: PASS  rows=20  cols=[project_name, actual_progress_avg, planned_progress, progress_gap, total_contract_value, total_billed, billing_progress, billing_gap]
Q7: PASS  rows=3   cols=[operation_zone, unit_name, revenue, cost, profit, margin, total_contract_value, total_billed, collection_rate, billing_gap]
```

**Note:** Q6 is LLM-strategy ("tại sao" = causal reasoning). SQL/rows pass; narrative quality must be spot-checked in browser. Q8–Q15 not touched in this session.

---

## What Has NOT Been Done (Next Steps by Priority)

### P0 — Must do before demo (Week 1 from CTO plan)

- [ ] **Tighten `run_demo_15q.py` assertions** — replace loose `ok` check with per-Q quality gates:
  - Q2: assert `revenue_share_pct` in payload AND narrative contains `\d+%`
  - Q4: assert distinct months ≥ 6
  - Q6, Q12: assert any column matches `(period|date|month)`
  - Q7: assert `intent=="business_unit"` AND rows == 3
  - Q8: assert SQL references `customer_revenue_risk_score`
  - Q13: assert SQL references `currency_usd_exposure` or `fx_impact_5pct`
  - File: `ptsc-chat-data/scripts/run_demo_15q.py`

- [ ] **Spot-check Q8–Q15 in browser** — verify answers against Brian's original failure log. Q8/Q13/Q14 need risk/FX fields in narrative. Q9/Q11/Q15 drift risk. Q6/Q12 need period column visible.

- [ ] **Run demo 3× consecutively** with fresh sessions. Roadmap line 105: "2 lần liên tiếp không lỗi" → target 3.

- [ ] **Capture golden SQL + narrative per question** in `ptsc-chat-data/docs/demo-15q-scenarios-results.md` — closes roadmap Phase 0 criterion (line 106: "Mỗi câu hỏi demo có expected SQL/expected insight"). Currently only metadata, no golden answers.

- [ ] **Pre-render fallback static markdown** for all 15 Qs (roadmap line 99). Presenter pastes if API stalls past 20s.

### P1 — First wow lever: Reasoning depth (Week 2 from CTO plan)

- [ ] **Strengthen `INSIGHT_SYSTEM_PROMPT` few-shots** in `ptsc-chat-data/backend/insight.py` — add 2–3 causal narrative examples for Q6 pattern:
  - "Doanh thu tháng 3 giảm vì 2 dự án EPC lớn (X, Y) đã chuyển sang giai đoạn close-out, billing rate giảm 60%..."
  - Target: Q5, Q6, Q12, Q15

- [ ] **Add reasoning chips** — extend `computed_metrics` in `insight.py` to surface 1–3 supporting facts per answer. Render as "Vì sao?" chips in frontend.

- [ ] **Q15 meta-question oracle** — reroute to hardcoded Top-5 executive questions with one-line answers. Currently SQL query; should feel like system reflection.

### P1 — Second wow lever: Speed + polish (Week 3 from CTO plan)

- [ ] **Pre-warm cache** before demo — run 15 questions once to seed `sql-v7-intent-temporal-riskfx` cache. Target: 5–15s → <1s on replay.

- [ ] **Chart rendering on frontend** for `query_mode in {trend, comparison, breakdown}` — sparkline for trend, grouped bars for comparison, pie for breakdown. Candidates: Q4, Q6, Q7, Q10, Q11, Q12.

- [ ] **Polish Vietnamese UI copy** — walk all screen states (loading, error, empty, follow-up suggestions). Replace English strings.

- [ ] **Demo story-arc rehearsal script** — transition lines between questions for flow. Arc: Q1 → Q2+Q3 (chain) → Q4 → Q5+Q6 (WOW reasoning) → Q7 → Q8 → Q10 → Q11 → Q12 → Q13 → Q14 → Q15.

- [ ] **Stakeholder gate slide** — surface 8 PTSC decisions as the demo closer. Converts spectacle → project momentum.

---

## Open Risks

| Risk | Severity | Mitigation |
|---|---|---|
| Q9/Q11/Q15 LLM correction loop may fail silently | Medium | Add circuit-breaker returning fallback static answer for these 3 specifically |
| Narrative quality is LLM-stochastic (Q2, Q5, Q6, Q8–Q15) | High | Golden file captures + 3× consecutive run test |
| 8 stakeholder decisions still gate Phase 1 | Blocker | Post-demo follow-up plan must land same week as demo |
| `run_demo_15q.py` assertions still loose | High | See P0 above |
| API key not in dev `.env` | Low (expected) | Set before demo; pre-warm cache run validates end-to-end |

---

## Key Files Reference

```
ptsc-chat-data/
  backend/
    planner.py          — intent detection, SQL builder, heuristic_plan()
    sql_engine.py       — pipeline orchestration, validator, temporal filter
    mock_data.py        — seed data (delete ptsc_demo.db to force reseed)
    insight.py          — INSIGHT_SYSTEM_PROMPT, computed_metrics, narrative gen
    cache.py            — cache key: sql-v7-intent-temporal-riskfx
    metadata_registry.py — schema registry, risk/FX field definitions
    semantic.py         — ALLOWED_TABLES, SCHEMA_DDL, KPI_DEFINITIONS
  scripts/
    run_demo_15q.py     — smoke test (15 questions; assertions still loose)
  docs/
    demo-15q-scenarios-results.md  — golden answers (EMPTY — needs filling)
    ptsc-rollout-roadmap.md        — Phase 0 success criteria at line 105-106
  ptsc_demo.db          — SQLite demo DB (delete + restart backend to reseed)
```

## Database Reset Command

If `mock_data.py` changes and you need fresh data:
```bash
rm ptsc-chat-data/ptsc_demo.db
cd ptsc-chat-data/backend && python -c "import asyncio; from mock_data import init_db; asyncio.run(init_db('../ptsc_demo.db'))"
```

## Run Demo Smoke Test

Requires backend running on port 8000:
```bash
cd ptsc-chat-data && python scripts/run_demo_15q.py
```

---

## CTO Plan File Location

Full 3-week plan with verification checklist:
`C:\Users\langt\.claude\plans\my-cto-has-some-fuzzy-oasis.md`
