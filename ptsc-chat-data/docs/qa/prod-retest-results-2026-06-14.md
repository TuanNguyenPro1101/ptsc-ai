# QA Re-test Results — Round 2 (2026-06-14)

**Env:** prod — FE `https://orca.thegeng.com`, BE `https://api.orca.thegeng.com`
**Build under test:** v7-fast-track `c838813` (Railway serving `c8cd8a5c`), cache `sql-v79-drill-where-sku-margin`
**Tested by:** Claude Code QA agent (automated browser via Chrome MCP extension)
**Date run:** 2026-06-14
**Account used:** Chrome — Growth admin `langtu198@gmail.com` (mechanical_manufacturing)
**Source QA brief:** [prod-retest-fixes-2026-06-14.md](prod-retest-fixes-2026-06-14.md) (CTO fix report)
**Prior round:** [prod-retest-results-2026-06-13.md](prod-retest-results-2026-06-13.md)

**Scope:** Re-test the 4 FAILs from Round 1 only: #1 (P1), #8 (P0), #6/#7 (P1), #11 (P2).

---

## #8 (P0) — G3 Fusion SKU + quotation + margin

**Question (exact):** `Kết hợp SKU hiện có với báo giá gia công cơ khí, sản phẩm nào cần chú ý nhất về lead time, MOQ và biên lợi nhuận?`
**Result:** PASS
**API snapshot:**
- `query_mode: "hybrid_sql_rag"` ✓ (was `greeting_or_help` / RAG-only in Round 1)
- `sql_executed`: SQL fired (columns include `gross_margin_by_sku`, `gross_profit`, `gross_margin_pct`)
- `cached: false`

**Answer quality:** System explicitly attributed:
- Biên lợi nhuận (%) per SKU → `[SQL]` (SQL-authoritative, computed from `fact_sales_order JOIN dim_product`)
- MOQ and lead-time → `[1]` (quotation document, with citation)

**Root cause fixed:** New `_mechanical_sku_margin` builder in `planner_sql_nonheavy.py`, routed before the lead-time builder when a margin KPI is requested on a product/SKU dimension. SQL side now returns gross margin data reliably → fusion synthesizes both sides.

---

## #6/#7 (P1) — Drill modal heavy_industry label contamination

**Question:** `Top 5 khách hàng theo doanh thu` → click customer bar (Samsung Supplier Center)
**Result:** FAIL (labels) / PARTIAL FIX (data)
**Severity:** P1 (label contamination persists)

**What improved:**
- SQL now executes (HTTP 200, no double-WHERE error)
- `giá trị dự án` = **337.5 tr** (correct value, was 0 in Round 1 — proves SQL now hits the right path)
- The `apply_where_clause` WHERE/AND fix resolved the execution failure and eliminated the heavy_industry SQL fallback

**What is still wrong:**
- Drill table column labels still show: `số lượng dự án`, `số lượng hợp đồng`, `giá trị dự án`
- These are EPC/heavy_industry field labels — NOT the correct mechanical_manufacturing labels (customer/order/channel/revenue breakdown)
- The correct labels should be: order count, sales amount or similar SMB-appropriate labels

**Root cause diagnosis (residual):** The `apply_where_clause` double-WHERE fix resolved the SQL *execution* failure. However, the B8 customer-drill builder still uses `heavy_industry` column aliases in its SELECT clause. The fix eliminated the fallback path (which was using a fully heavy_industry SQL), but the B8 builder itself was apparently already using heavy_industry column aliases — or a different code path within the drill builder is still applying them. The data values are now correct; only the column labels are wrong.

**Action required:** Inspect B8 customer-drill builder SELECT aliases in `chart_drill.py` or the drill query builder — the column label definitions (`số lượng dự án` etc.) need to be replaced with mechanical_manufacturing-appropriate labels (or made tenant-aware).

---

## #1 (P1) — Short-form `Sản lượng theo ngày` false abstain

**Question (exact):** `Sản lượng theo ngày`
**Session:** Fresh session (new conversation, cleared M2 context)
**Result:** STILL FAIL
**Severity:** P1 (routing bug confirmed, not stale cache)

**API snapshot (fresh session, `cached: false`):**
- `query_mode: "greeting_or_help"` — planner classifies the 3-word query as a greeting/help request, not a production query
- `sql_executed: null` — no SQL fired
- `has_charts: false`

**CTO hypothesis disproven:** The v79 cache bump did NOT fix this. Multiple runs across fresh sessions all show `query_mode: "greeting_or_help"`, `cached: false`. This is a real `detect_mode` routing bug, not a stale-cache artifact.

**Root cause:** The `detect_mode` / intent classifier in the planner does not recognize the 3-word short form "Sản lượng theo ngày" as a production query. The explicit form "Xu hướng sản lượng theo ngày trong tháng gần nhất" routes correctly (PASS in Round 1 #2). The 3-word heuristic threshold for `greeting_or_help` is too aggressive.

**Action required:** Lower the `greeting_or_help` detection threshold for Vietnamese short-form queries that contain recognized KPI vocabulary (sản lượng, OEE, doanh thu, etc.), OR add "Sản lượng theo ngày" to the production query keyword set in `planner_intent.py`.

---

## #11 (P2) — OEE label dedup

**Question:** `OEE theo ngày trong tháng gần nhất`
**Session:** Fresh session (new conversation — see M2 finding below for why this was necessary)
**Result:** PASS
**Severity:** P2 resolved

**API snapshot:**
- `query_mode: "trend"` ✓
- `chart0_description: "Biểu đồ thể hiện OEE (hiệu suất thiết bị) theo kỳ. OEE (hiệu suất thiết bị) dao động từ 0,50 (2026-05-02) đến 0,58 (2026-05-13); so với điểm đầu 2026-05-01, điểm cuối 2026-05-22 tăng 3.4%."` — suffix appears **exactly once** per occurrence ✓

**UI rendering:** Chart description in the result panel reads "OEE (hiệu suất thiết bị)" exactly once — no doubling observed. The `sanitizeDisplayText` suffix lookahead fix in `ResultPanel.tsx` is working correctly.

**Chart:** Line chart with brush rendered, day-grain 2026-05-01 → 2026-05-22, OEE values 0.50–0.58.

---

## NEW FINDING — M2 cross-question contamination (P1)

**Discovered during:** Test #11 investigation
**Severity:** P1 (causes silent misrouting with no error)

**Reproduction sequence:**
1. In a single session: ask `Top 5 khách hàng theo doanh thu` (ranking/customer query) → chart renders
2. In the SAME session: ask `OEE theo ngày trong tháng gần nhất`

**Expected:** OEE day-grain trend chart
**Actual:** No chart. Planner misroutes as a ranking/customer query.

**API planner snapshot from step 2:**
```json
{
  "intent": "customer",
  "query_mode": "ranking",
  "strategy": "deterministic",
  "dimensions": ["customer_name"],
  "kpis": ["sales_revenue"],
  "ranking_metric": "sales_revenue",
  "requested_fields": ["period", "oee"],
  "rationale": "heuristic-planner|refinement-followup|refinement-followup"
}
```

**Root cause:** M2 (`USER_MEMORY_INJECT`, now LIVE on prod) is injecting the previous customer ranking query's context into the subsequent OEE question. The `rationale: "refinement-followup|refinement-followup"` (doubled) confirms M2 context was applied twice or the memory injection is treating the OEE question as a follow-up to the customer chart. The planner then classifies it as `intent: "customer"` with `dimensions: ["customer_name"]` instead of OEE/trend.

**Impact:** Any OEE (or other operational) query asked after a customer/revenue ranking query in the same session will be misrouted. No chart renders; insight analysis references wrong metric fields ("Không đủ dữ liệu phù hợp để trả lời chính xác theo chỉ số 'doanh thu bán hàng'").

**Workaround:** Start a new chat session to clear M2 context.

**Action required:** `user_memory_inject.py` — the refinement/follow-up injection logic must respect the topic switch. When the current question's KPI vocabulary is unambiguously different from the previous session context (e.g., "OEE" vs. "khách hàng / doanh thu"), M2 should not inject the prior session context as a refinement hint.

---

## Round 2 Summary

| # | Test | Round 1 | Round 2 | Δ |
|---|------|---------|---------|---|
| 8 | G3 Fusion margin (P0) | FAIL — RAG-only, sql=null | **PASS** — hybrid_sql_rag, margin from SQL | ✅ Fixed |
| 6/7 | Drill modal labels (P1) | FAIL — heavy labels + giá trị dự án=0 | **PARTIAL** — SQL executes, data correct, labels still wrong | ⚠️ Partial |
| 1 | Short-form sản lượng (P1) | FAIL — false abstain | **STILL FAIL** — detect_mode bug confirmed, not cache | ❌ Not fixed |
| 11 | OEE label dedup (P2) | FAIL — FE doubles suffix | **PASS** — suffix appears once in UI and API | ✅ Fixed |
| NEW | M2 cross-question contamination | Not observed | **NEW P1** — OEE misrouted after customer query in same session | 🆕 Regression |

**Remaining open items after v79:**
- **P1 #6/#7:** Column label contamination in B8 customer drill — `số lượng dự án` / `số lượng hợp đồng` / `giá trị dự án` aliases need to be replaced with mechanical labels in `chart_drill.py` builder.
- **P1 #1:** `detect_mode` misclassifies "Sản lượng theo ngày" (3-word form) as `greeting_or_help`. Needs keyword threshold fix in `planner_intent.py`.
- **P1 NEW:** M2 user memory injection contaminates intent detection when topic switches (e.g., customer → OEE). `user_memory_inject.py` needs topic-switch guard.
