# Cold-start dry-run checklist (mechanical pilot go/no-go)

**Purpose:** the one surface no test covers — a *real, unseen* customer Excel taken
through import → mapping → provision → **first `/api/query`**. This is the pilot
go/no-go gate (T0-2). Run it SUPERVISED on the design-partner's real file before
their first live session. Five prod incidents all came from this path
(import-tenant LLM divergence, false-abstain, period-grain).

**Owner provides:** the partner's real `.xlsx` (dim + fact sheets). **Do NOT** run
this against prod's shared tenant — use a fresh throwaway trial workspace.

---

## A. Pre-flight
- [ ] AI mapper tier active for the test workspace (`AI_EXCEL_IMPORT_ENABLED=true` +
      tier `growth`/`business`). Trial/starter = deterministic mapping only → column
      names must match the ORCA template. Confirm which path the partner will use.
- [ ] Share the ORCA mechanical Excel template with the partner in advance; have them
      align sheet/column names where possible (reduces mapping misses).

## B. Import (preview → commit)
- [ ] Upload via SetupWizard (or `POST /api/orgs/current/data-import/preview` then
      `/commit`). Capture the response JSON.
- [ ] **Tables loaded:** every expected dim + fact has a non-zero row count.
- [ ] **Skipped tables:** if any, the reason names the missing required column
      (not an opaque failure). Decide if the table is pilot-critical.
- [ ] **Dropped FK rows (T0-3 now surfaces these):** `dropped_rows[].sample_values`
      names the unresolved codes (machine_code / sku / customer_code). If a fact
      table dropped a high ratio of rows → the dim sheet is missing/misaligned →
      fix the dim and re-upload BEFORE proceeding. A silent fact-table wipe here is
      the #1 way the pilot ends up with empty KPI charts.
- [ ] **CapabilityCard (Done step):** note which starter questions are `answerable`
      vs `locked`, and why (which tables a locked question needs).

## C. First-query smoke (the real `/api/query` pipeline)
Fire ~6–8 representative mechanical questions. For EACH, assert:
- [ ] `sql_executed` is **non-null** (no false-abstain / RAG-only fallback).
- [ ] `rows` is **non-empty**.
- [ ] Chart present with the **right encoding** (e.g. "theo máy" encodes machine;
      OEE plotted, not order_count).
- [ ] **OEE / ratio KPIs format as `%`** (T0-1 fix — not a bare number/count).
- [ ] No `heavy_leak:` line in the backend log for this tenant (the stability-net
      detector — a non-heavy tenant touching a heavy-only table).
- [ ] Insight ("Phân tích thông minh") is non-empty and on-topic.

Suggested question bank (adapt to the partner's data):
1. OEE theo máy tháng gần nhất
2. Sản lượng theo ngày (tháng gần nhất)
3. Top máy theo downtime
4. Tỷ lệ lỗi (defect rate) theo dây chuyền
5. Doanh thu theo SKU / khách hàng
6. Giao hàng đúng hạn (OTD) theo khách hàng
7. Tồn kho / vòng quay tồn kho
8. A follow-up on #1 ("còn theo ca thì sao?") — tests session context (Redis).

## D. Verdict
- **GO** if: import clean (or drops understood + acceptable), and ≥ the core
  questions return correct SQL+chart+insight with no heavy_leak.
- **NO-GO / fix-first** if: a pilot-critical table is skipped/wiped, OR a core
  question false-abstains / mis-encodes / mis-formats. Capture the failing
  question + the `chart_drill`/planner logs and triage before go-live.

> Capture all responses + backend logs for the session into
> `docs/qa/cold-start-dry-run-results-<date>.md`.
