# QA Re-test Results — Round 3 (2026-06-14)

**Env:** prod — FE `https://orca.thegeng.com`, BE `https://api.orca.thegeng.com`
**Build under test:** v7 `8539708` (Railway serving `f87a6cb6`), cache `sql-v80-intent-refinement-drillctx`
**Tested by:** Claude Code QA agent (automated browser via Chrome MCP extension)
**Date run:** 2026-06-14 ~18:48–19:00
**Account used:** Chrome — Growth admin `langtu198@gmail.com` (mechanical_manufacturing)
**Source brief:** CTO Round 3 deployment message (3 re-test targets: #1, M2, #6/#7)
**Prior rounds:** [round-2 results](prod-retest-results-2026-06-14.md)

---

## #1 (P1) — Short-form `Sản lượng theo ngày`

**Session:** Fresh session (new conversation)
**Result:** PASS ✓ — FIXED
**Severity:** Resolved

**API snapshot (localStorage):**
- `query_mode: "trend"` ✓ (was `"greeting_or_help"` in Rounds 1 and 2)
- `cached: false`
- `columns: ["period", "actual_qty", "planned_qty", "defect_qty"]` ✓ — correct production columns
- `chart0_title: "Xu hướng chỉ số chính"` — chart rendered

**Chart:** Day-grain line chart with brush (gray scrollbar visible), sản lượng thực bars + kế hoạch/lỗi lines, X-axis 2026-05-01 → 2026-05-22. Data source: `fact_production_run`.

**Root cause fixed:** Template-aware intent signal — `ANALYTICS_PATTERN` now includes mechanical production vocabulary, so 3-word "Sản lượng theo ngày" passes the `greeting_or_help` gate and routes to the correct deterministic builder.

---

## M2 — OEE-after-customer cross-contamination

**Session sequence:** "Sản lượng theo ngày" → "Top 5 khách hàng theo doanh thu" → "OEE theo ngày trong tháng gần nhất" (all in same session)
**Result:** STILL FAIL — partial improvement in failure mode
**Severity:** P1 (unchanged)

**Round 2 failure mode:** `query_mode: "ranking"`, `intent: "customer"`, `dimensions: ["customer_name"]`, `kpis: ["sales_revenue"]` — full misroute, no SQL for OEE

**Round 3 failure mode:** `query_mode: "analytics_query"`, `columns: []`, `cached: false`

**UI symptom (Round 3):** Planner error shown in chat: `"Planner profile 'customer:trend:summary:oee' chưa đáp ứng: Thiếu bảng bắt buộc: dim_customer"` with "Thử lại" button and `dim_customer` chip. No chart rendered, no OEE data.

**Interpretation:** The M2 topic-switch guard fix (unioning TEMPLATE_KPI_KEYWORDS) partially worked — the OEE query is no longer pure-classified as "ranking/customer". But the planner is now attempting a HYBRID profile `customer:trend:summary:oee` that still tries to join `dim_customer`, which is not needed for OEE and fails. The profile merge is happening at the planner dispatch level before the topic-switch guard can fully block the customer context injection.

**Expected:** `query_mode: "trend"`, `columns: ["period", "oee"]`, day-grain OEE line chart with brush — same as what a fresh session produces.

**Action required:** The `user_memory_inject.py` refinement-context injection needs a harder topic-switch cutoff: when the current question's KPI set (OEE vocabulary) is orthogonal to the in-session context (customer/revenue), the refinement context should be suppressed entirely rather than producing a mixed profile. The TEMPLATE_KPI_KEYWORDS union guard catches some overlap but doesn't prevent the `customer:trend:summary:oee` profile merge downstream.

---

## #6/#7 (P1) — Drill modal heavy_industry column labels

**Question:** `Top 5 khách hàng theo doanh thu` → click Samsung Supplier Center bar
**Result:** STILL FAIL
**Severity:** P1 (unchanged)

**Drill modal columns observed (zoomed screenshot):**

| Column header | Value | Verdict |
|---|---|---|
| `tên khách hàng` | Samsung Supplier Center | ✓ correct |
| `số lượng dự án` | 13 | ✗ heavy_industry label |
| `số lượng hợp đồng` | 13 | ✗ heavy_industry label |
| `giá trị dự án` | 337.5 tr | ✗ heavy_industry label |
| `doanh thu` | 337.5 tr | ✓ correct |
| `chi phí` | 226.8 tr | ✓ correct |
| `lợi nhuận` | 110.7 tr | ✓ correct |
| `biên lợi nhuận` | 32.8% | ✓ correct |

Data values are all correct (same as Round 2 partial fix). The `giá trị dự án` column has non-zero, correct value (337.5 tr). But `số lượng dự án`, `số lượng hợp đồng`, `giá trị dự án` label names are still heavy_industry EPC terms.

**`chart_drill:` diagnostic logs — NOT CAPTURED:**
- Backend logs showed only uvicorn access logs (`INFO:     ... "POST /api/query/drill HTTP/1.1" 200 OK`)
- No `chart_drill: running drill org_id=...` or `chart_drill: drill result org_id=...` lines appeared
- Root cause: Python application-level `logger.info()` calls in `chart_drill.py` are silently dropped on prod because there is no `logging.basicConfig(level=logging.INFO)` in the backend startup (no handler configured for the root Python logger — only uvicorn's own access log handler is active)
- The `logger.info("chart_drill: running drill org_id=...")` call at line 237 of `chart_drill.py` is in the code but its output never reaches stdout/Railway

**Impact of missing logs:** Cannot confirm whether `drill_org_id` is resolving correctly from `ctx_ac.get("org_id")`, or whether the `request_context_scope` pinning is actually being invoked. If `drill_org_id` is empty (no `org_id` in `access_context`), the `org_scope` falls back to `contextlib.nullcontext()` — no pinning, ambient context (which may be `heavy_industry`).

**Actions required (two separate fixes needed):**
1. **Logging bootstrap:** Add `logging.basicConfig(level=logging.INFO)` (or equivalent) to backend startup so app-level `logger.info()` calls reach Railway stdout. Without this, all `chart_drill:` diagnostics are silently suppressed.
2. **Column label contamination:** The B8 customer-drill builder's SELECT aliases still include heavy_industry column names (`project_count` → `số lượng dự án`, `contract_count` → `số lượng hợp đồng`, `project_value` → `giá trị dự án`). Even if the org-context scope pinning works correctly, these column aliases need to be replaced with mechanical_manufacturing-appropriate terms. The org-context fix may prevent the SQL *path* from going heavy, but if the B8 builder itself contains hardcoded heavy aliases, those labels will persist.

---

## Round 3 Summary

| Item | Round 2 | Round 3 | Δ |
|---|---|---|---|
| **#1 short-form sản lượng (P1)** | FAIL — `greeting_or_help` | **PASS** — `trend`, day-grain chart ✓ | ✅ Fixed |
| **M2 OEE-after-customer (P1)** | FAIL — pure `ranking` misroute | **STILL FAIL** — `analytics_query`, profile `customer:trend:summary:oee` fails on `dim_customer` | ⚠️ Different failure mode, not fixed |
| **#6/#7 drill labels (P1)** | FAIL — labels still heavy | **STILL FAIL** — same heavy labels; `chart_drill:` logs not captured (logging not configured) | ❌ Not fixed |

**Open items after Round 3 (2 items):**
- **P1 M2:** `user_memory_inject.py` — suppress refinement injection when topic vocab is orthogonal (OEE ≠ customer/revenue). The mixed `customer:trend:summary:oee` profile must not form when topics diverge.
- **P1 #6/#7:** Two sub-fixes needed: (a) add `logging.basicConfig(level=logging.INFO)` to backend startup so `chart_drill:` diagnostics reach Railway logs; (b) fix B8 customer-drill builder SELECT aliases — replace `số lượng dự án` / `số lượng hợp đồng` / `giá trị dự án` with mechanical_manufacturing labels.
