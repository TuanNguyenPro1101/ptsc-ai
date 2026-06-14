# CTO Fix Report — Prod QA Re-test Round 4 (2026-06-14)

**Branch:** `sprint/qa-retest-r4-2026-06-14` (off v7 `8539708`) → CTO merge to `v7-fast-track`.
**Cache:** `sql-v80-…` → **`sql-v81-followup-topic-switch`**.
**Source QA:** [prod-retest-results-2026-06-14-r3.md](prod-retest-results-2026-06-14-r3.md) — round 3 confirmed **#1 PASS**; M2 and #6/#7 still open.

Round 3 fixed **#1 (short-form intent) — confirmed PASS by QA**. This round addresses the two remaining. As in every round, both QA hypotheses were re-examined against the real code: **QA's "M2 = `user_memory_inject`" is wrong** (that module is plan-invariant — suggestions + persona tone only), and **QA's "B8 builder has hardcoded heavy aliases" is wrong** (B8 emits `customer_name/channel/sales_revenue/order_count`).

---

## M2 — OEE-after-customer cross-contamination — **FIXED**

**Round 3 partial fix** (template-aware refinement guard) moved the failure from a pure customer ranking to a mixed `customer:trend:summary:oee` plan that fails on `Thiếu bảng bắt buộc: dim_customer`. The residual `intent=customer` was leaking from a layer upstream of the planner.

**Real root cause (reproduced):** `SessionContextStore.get_followup_context` returns a follow-up context **carrying the previous customer plan** for `OEE theo ngày trong tháng gần nhất`, because the temporal phrase makes it look like a refinement and the existing topic-reset gate (`_is_topic_reset`, explicit markers only; and the entity-mismatch branch, *entity* names only) doesn't recognize that **OEE is a metric orthogonal to the customer/revenue topic**. That customer context then anchors the (LLM) planner → `intent=customer`. **Not `user_memory_inject`** (plan-invariant).

**Fix:** a template-aware implicit **topic-switch gate** in `get_followup_context` (`_is_kpi_topic_switch`): when the follow-up names a KPI (via `TEMPLATE_KPI_KEYWORDS`, mirroring `detect_kpis`) **wholly disjoint** from the previous turn's plan KPIs, clear focus and return no context — same effect as an explicit topic reset. Conservative by construction:
- a genuine back-reference refinement (`…của họ`, `nhóm đó`) keeps scope (new `BACKREF_MARKERS` + `FOLLOWUP_MARKERS`);
- a same-metric follow-up (`còn doanh thu thì sao`) or a bare temporal refinement (`trong tháng gần nhất`) keeps scope;
- only an orthogonal-KPI switch resets.
File: `backend/conversation_context.py`. This is the single chokepoint, so it kills the leak across **all** downstream inheritance paths (heuristic refinement, metric-followup, and LLM anchoring) at once.

---

## #6/#7 — Drill heavy-column labels — **logging unblocked; root cause still pending QA evidence**

The drill table shows the heavy customer-detail builder's 8 columns (`project_count`/`contract_count`/`project_value` → `số lượng dự án`/…). That builder only runs when `get_current_org_template()` resolves to `heavy_industry` mid-drill. The round-3 explicit-context pin and a regression test prove the drill resolves to mechanical **when `access_context.org_id` is present** — and `_build_access_context` *does* set `org_id = principal.org_id`. So either the pin isn't behaving as the test predicts on the real imported tenant, or the cause is elsewhere — **and the round-3 diagnostics were invisible because the backend had no root-logger config.**

**Fix this round (the unblocker):** `_configure_app_logging()` in `main.py` startup sets the root logger to INFO + a stdout handler (uvicorn configures only its own named loggers, so app `logger.info()` — including the `chart_drill:` lines — was dropped). Verified: an app INFO log now reaches stdout.

**This does NOT declare #6/#7 fixed.** The decisive step is unchanged: **QA re-runs the customer drill on prod and captures the now-visible `chart_drill: running drill org_id=… template=… columns=…` lines.** That tells us definitively whether the org pins to mechanical and what template/columns the drill resolves — and I fix from evidence, not another guess. (QA's "B8 hardcoded heavy aliases" is not the cause — B8 emits mechanical columns; the heavy *builder* is running.)

---

## Verification (all green)

| Gate | Result |
|---|---|
| ruff `E,F,W` | **0** |
| backend `pytest tests/backend -q` | **1633 passed**, 33 skipped, 0 failed (+6 new) |
| Postgres lane `-m postgres` | **68 passed** |
| demo 9q | **9/9** |
| schema sync | clean |
| frontend | unchanged (no FE files this round) |

**New tests:** `test_followup_topic_switch.py` (orthogonal-KPI follow-up clears scope; back-reference / same-metric / pure-temporal keep scope; fail-open with no prev KPIs); `test_app_logging_config.py` (root → INFO + stdout handler; idempotent, no duplicate handler).

## QA re-test targets (prod)
- **M2:** `Top 5 khách hàng theo doanh thu` → `OEE theo ngày trong tháng gần nhất` (same session) → OEE day-grain trend chart (no `dim_customer` error). Also sanity: `biên lợi nhuận của họ` after a customer query still scopes to those customers.
- **#6/#7:** re-run the customer drill and **capture the `chart_drill:` log lines from Railway** (now visible). Send them — they pinpoint the heavy-resolution cause.

## Ops note
- Owner rotated the **Supabase Postgres prod password** (2026-06-14) — the standing security TODO is **closed**.
