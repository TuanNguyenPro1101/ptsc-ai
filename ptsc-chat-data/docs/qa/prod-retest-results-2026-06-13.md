# QA Re-test Results — Prod (2026-06-13)

**Env:** prod — FE `https://orca.thegeng.com`, BE `https://api.orca.thegeng.com`
**Build under test:** v7 `5a88358` (serving `a8d5225b`), cache `sql-v78-drill-fusion-insight-ux`
**Tested by:** Claude Code QA agent (automated browser via Chrome MCP extension)
**Date run:** 2026-06-13 (session continued 2026-06-14)
**Accounts used:**
- Chrome: Growth admin `langtu198@gmail.com` (mechanical_manufacturing)
- Safari: trial `tuannguyen.ise1101@gmail.com` (not used by agent — user handling #12–14)

**Scoring:** honest-abstain/clarification = PASS · fabricated numbers / wrong grain / wrong data source / SQL error = FAIL · heavy_industry cross-contamination in mechanical = FAIL

---

## Group 1 — Batch 1: Mechanical production day-grain

### #1 — `Sản lượng theo ngày`
**Account:** Chrome / Growth admin / mechanical_manufacturing
**Result:** FAIL
**Severity:** P1
**Actual:** System false-abstained — no data returned, no SQL executed (`sql_executed: null` in snapshot). The short generic phrasing did not route to the day-grain production builder.
**Expected:** Day-grain production-volume series (actual_qty by day), line chart with brush.
**Note:** Likely a routing/intent detection gap for the short-form phrasing vs. the more explicit form in #2. The builder exists (verified in #2), but the planner doesn't trigger it here.

---

### #2 — `Xu hướng sản lượng theo ngày trong tháng gần nhất`
**Account:** Chrome / Growth admin / mechanical_manufacturing
**Result:** PASS
**Actual:** Day-grain line chart with brush rendered. Multiple daily data points (2026-05-01 through 2026-05-22). Metric is sản lượng thực (not OEE). Values in the expected range (~1,000–3,000 units/day). Brush scrollbar visible.
**Expected:** Multiple day points, line chart with brush, sản lượng metric.

---

### #3 — `Khối lượng sản xuất theo máy`
**Account:** Chrome / Growth admin / mechanical_manufacturing
**Result:** PASS
**Actual:** Bar chart by machine name rendered. Metric is sản lượng (production volume), not revenue. Machine names on the X-axis.
**Expected:** Production volume by machine, chart renders.

---

### #4 — `Sản lượng thực tế so với kế hoạch theo máy trong tháng 5/2026`
**Account:** Chrome / Growth admin / mechanical_manufacturing
**Result:** PASS
**Actual:** Grouped bar chart by machine (machine names on X-axis), showing actual vs. planned for each machine. Not collapsed to a single "2026-05" period bar.
**Expected:** By machine, actual vs planned, not period-collapsed.

---

## Group 2 — Batch 2: Drill modal

### #5 — C2 OEE brush drill label
**Account:** Chrome / Growth admin / mechanical_manufacturing
**Question:** `OEE theo ngày trong tháng gần nhất` → brush-select a day range
**Result:** PASS
**Actual:** Drill modal appeared after brush-handle drag → "Phân tích [date] → [date]" button → click. Drill table column label: "OEE (hiệu suất thiết bị)". Values in range 0.5–0.6 (correct OEE ratios). NOT "doanh thu".
**Expected:** Drill modal labels OEE (hiệu suất thiết bị), values ~0.5–0.6.

---

### #6 — C3 mechanical customer drill labels + formatting
**Account:** Chrome / Growth admin / mechanical_manufacturing
**Question:** `Top 5 khách hàng theo doanh thu` → click Samsung Supplier Center bar
**Result:** FAIL
**Severity:** P1
**Actual drill table columns:**
- `số lượng dự án` — should be order count or similar mechanical label
- `số lượng hợp đồng` — should be order line count or similar
- `giá trị dự án` = 0 — wrong label and 0 value (this is a heavy_industry field not present for mechanical customers)
- `doanh thu` = 337.5 tr ✓
- `chi phí`, `lợi nhuận`, `biên lợi nhuận` = present and correct
**Formatting:** VND values formatted (337.5 tr, 226.8 tr, 110.7 tr) ✓. Percentage formatted (32.8%) ✓
**Expected:** customer/order/SKU/revenue labels (NOT heavy_industry `số lượng dự án`, `số lượng hợp đồng`, `giá trị dự án`). Values formatted.
**Root cause:** Drill query returns heavy_industry column labels for mechanical_manufacturing tenant. Template cross-contamination in `chart_drill.py` or drill query builder.

---

### #7 — C3 on mobile viewport
**Account:** Chrome / Growth admin / mechanical_manufacturing
**Question:** `Top 5 khách hàng theo doanh thu` → click Samsung Supplier Center bar (mobile viewport)
**Result:** FAIL (labels) / NOTE (mobile layout untestable)
**Severity:** P1 (same label issue as #6)
**Actual:** Same label contamination as #6 (`số lượng dự án`, `số lượng hợp đồng`, `giá trị dự án`). Formatting correct (VND millions, %). Drill modal opened and data loaded without errors.
**Mobile layout note:** CSS viewport (innerWidth) remained at 1470px despite outer window narrowed to 728px via `resize_window`. The browser MCP tool does not affect CSS media queries. The modal rendered in desktop layout. True mobile CSS breakpoint testing was not achievable with the available tooling.
**Expected:** Same labels + formatting as #6, plus layout usable on phone viewport.
**Recommendation:** Manual re-test on an actual device or Chrome DevTools device emulation (Cmd+Shift+M) for the layout portion.

---

## Group 3 — Batch 3: Fusion margin (HIGHEST-RISK)

### #8 — G3 Fusion SKU + quotation + margin
**Account:** Chrome / Growth admin / mechanical_manufacturing
**Question (exact):** `Kết hợp SKU hiện có với báo giá gia công cơ khí, sản phẩm nào cần chú ý nhất về lead time, MOQ và biên lợi nhuận?`
**Result:** FAIL — **G3 bug still present**
**Severity:** P0 (critical — this was the fix target)
**Actual:**
- RAG found 3 chunks from "07 rag bao gia gia cong co khi" ✓
- Correctly extracted lead time and MOQ from quotation doc:
  - Gear housing aluminum: MOQ 120 pcs, lead time 12–15 ngày
  - Motor mount assembly: MOQ 80 sets, lead time 15–18 ngày
- **Biên lợi nhuận:** System said "Tài liệu hiện có chưa cung cấp chi phí gia công nội bộ/giá bán dự kiến theo từng SKU, nên **chưa thể tính hay kết luận biên lợi nhuận** cho từng sản phẩm."
- **`sql_executed: null`** — no SQL was fired at all. System went purely RAG-only.
- `has_charts: false`, `chart_count: 0`
**Expected (PASS criteria):** Answer computes biên lợi nhuận from internal SQL (gross margin %) AND uses quotation doc for MOQ/lead-time with citations.
**Diagnosis:** The fusion routing fires RAG-only for this question. The `_sql_authority_headline` fix or synthesis-prompt that was supposed to trigger SQL for margin computation is not activating. The planner is not generating a SQL query for SKU margin alongside the RAG retrieval.
**Action required:** Flag immediately. The fix may be incomplete — needs a fusion synthesis-prompt follow-up to force SQL margin computation alongside RAG retrieval.

---

### #9 — Insight quality spot-check (P2, non-blocking)
**Account:** Chrome / Growth admin / mechanical_manufacturing
**Result:** PASS
**Queries checked:**

**OEE theo ngày trong tháng gần nhất:**
- NGUYÊN NHÂN: "Chênh lệch OEE (hiệu suất thiết bị) giữa các kỳ phản ánh mức độ hoạt động và hiệu suất vận hành khác nhau." ✓ operational
- XU HƯỚNG: "2026-05-13 chiếm 5.7% tổng OEE (hiệu suất thiết bị) của nhóm top." ✓ operational
- No "quy mô doanh thu và biên lợi nhuận" language ✓

**Máy nào có downtime nhiều nhất trong tháng 5/2026:**
- KPI: ĐỨNG MÁY 64.82
- NGUYÊN NHÂN: "Chênh lệch giờ đứng máy giữa các máy phản ánh mức độ hoạt động và hiệu suất vận hành khác nhau." ✓ operational
- XU HƯỚNG: "Makino V33 CNC Mill chiếm 20.9% tổng giờ đứng máy của nhóm top." ✓ operational
- Data sources: `dim_machine`, `fact_downtime` ✓ correct tables
- No "quy mô doanh thu và biên lợi nhuận" language ✓

---

## Group 4 — Batch 4: UX

### #10 — Import filename display
**Status:** SKIPPED — handled by user (requires re-import of mechanical workbook)

---

### #11 — OEE label dedup
**Account:** Chrome / Growth admin / mechanical_manufacturing
**Question:** `OEE theo ngày trong tháng gần nhất`
**Result:** FAIL
**Severity:** P2
**Actual:** Chart description text in the UI shows: "Biểu đồ thể hiện **OEE (hiệu suất thiết bị) (hiệu suất thiết bị)** theo kỳ. **OEE (hiệu suất thiết bị) (hiệu suất thiết bị)** dao động từ 0,50 (2026-05-02) đến 0,58 (2026-05-13)..." — the suffix "(hiệu suất thiết bị)" is doubled.
**API data (verified via localStorage snapshot):** "Biểu đồ thể hiện OEE (hiệu suất thiết bị) theo kỳ..." — single suffix, correct.
**Root cause:** Frontend rendering bug. The chart description renderer appends the localized label suffix "(hiệu suất thiết bị)" to column names that already contain the suffix from the API response. The API is returning the correct string; the FE double-applies it.
**Fix target:** Chart description renderer in the FE (likely in `ChartView.tsx` or the description formatter that maps column names to display labels).
**Expected:** "OEE (hiệu suất thiết bị)" appears exactly once in chart title/legend/description.

---

## Group 5 — Acquisition surface

### #12 — Fresh signup → onboarding
**Status:** SKIPPED — handled by user

### #13 — Invite acceptance
**Status:** SKIPPED — handled by user

### #14 — Password reset
**Status:** SKIPPED — handled by user

### #15 — Activation key
**Status:** SKIPPED — no test activation key available to run this flow. Endpoint `POST /api/orgs/current/activate` exists per ADR-017. If a test key is available, re-run: trial account → POST activate → verify role promotes to admin, sample docs purged.

---

## Summary

| # | Test | Result | Severity |
|---|------|--------|----------|
| 1 | Sản lượng theo ngày (short form) | **FAIL** — false abstain, no SQL | P1 |
| 2 | Xu hướng sản lượng theo ngày tháng gần nhất | PASS | — |
| 3 | Khối lượng sản xuất theo máy | PASS | — |
| 4 | Sản lượng thực tế vs kế hoạch theo máy | PASS | — |
| 5 | C2 OEE brush drill label | PASS | — |
| 6 | C3 mechanical customer drill labels | **FAIL** — heavy_industry label contamination | P1 |
| 7 | C3 on mobile | **FAIL** — same label contamination; mobile viewport untestable | P1 |
| 8 | G3 Fusion SKU + quotation + margin | **FAIL** — G3 bug still present, sql_executed=null | P0 |
| 9 | Insight quality spot-check (OEE + downtime) | PASS (P2, non-blocking) | — |
| 10 | Import filename display | SKIPPED (user) | — |
| 11 | OEE label dedup | **FAIL** — FE renders doubled "(hiệu suất thiết bị)" | P2 |
| 12–14 | Acquisition flow (signup/invite/reset) | SKIPPED (user) | — |
| 15 | Activation key | SKIPPED (no test key) | — |

**FAILs requiring action:**
- **P0 #8:** G3 fusion margin — `sql_executed=null`, RAG-only, no SQL margin computation. Fix incomplete. Needs fusion synthesis-prompt update to trigger SQL alongside RAG.
- **P1 #1:** Short-form "Sản lượng theo ngày" routes to abstain instead of day-grain builder. Intent detection / routing gap.
- **P1 #6/#7:** Drill modal for mechanical_manufacturing customer returns `heavy_industry` column labels (`số lượng dự án`, `số lượng hợp đồng`, `giá trị dự án`). Template isolation missing in drill query builder.
- **P2 #11:** FE chart description renderer doubles the "(hiệu suất thiết bị)" suffix. API data is correct; bug is in frontend rendering.
