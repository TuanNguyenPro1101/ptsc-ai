# QA Re-test Results — Round 5 (2026-06-15)

**Env:** prod — FE `https://orca.thegeng.com`, BE `https://api.orca.thegeng.com`
**Build under test:** v7 head post-r5 fix (cache `sql-v82-nonheavy-detail-coverage`)
**Tested by:** Claude Code QA agent (automated browser via Chrome MCP extension)
**Date run:** 2026-06-15 ~07:48
**Account used:** Chrome — Growth admin `langtu198@gmail.com` (mechanical_manufacturing)
**Source brief:** CTO Round 5 — #6/#7 root cause fixed + LIVE; QA to re-confirm drill visually
**Prior rounds:** [round-4 results](prod-retest-results-2026-06-14-r4.md)

---

## #6/#7 (P1) — Drill modal column labels

**Question:** `Top 5 khách hàng theo doanh thu` → click Samsung Supplier Center segment (donut chart)
**Result:** PASS ✓ — FIXED
**Severity:** Resolved

**Drill modal observed:**

| Column header | Value | Verdict |
|---|---|---|
| `tên khách hàng` | Samsung Supplier Center | ✓ correct |
| `kênh bán hàng` | oem | ✓ mechanical_manufacturing label (sales channel) |
| `doanh thu bán hàng` | 337.5 tr | ✓ correct |
| `số đơn hàng` | 13 | ✓ mechanical_manufacturing label (order count) |

**Heavy_industry columns — ALL GONE:**
- ~~`số lượng dự án`~~ — eliminated
- ~~`số lượng hợp đồng`~~ — eliminated
- ~~`giá trị dự án`~~ — eliminated

**Chart in modal:** Single bar "Samsung Supplier Center" at 337.5M, legend "doanh thu bán hàng" ✓

**Root cause fixed:** `build_coverage_profile` / `build_requested_fields` in `planner_sql.py` were applying the heavy_industry `DETAIL_COVERAGE_BY_INTENT` map to non-heavy tenants — the coverage demanded `project_count / contract_count / project_value`, which the plan-validation loop then regenerated SQL to produce, resolving those columns from the `public` schema via `search_path`. Fix: both functions are now template-aware — non-heavy customer-detail coverage covers `[customer_name, sales_revenue]` only; heavy_industry coverage unchanged.

---

## Round 5 Summary — All Five QA Rounds Closed

| Item | Final Status |
|---|---|
| **#1 short-form `Sản lượng theo ngày` (P1)** | ✅ PASS — Round 3 |
| **#8 G3 fusion margin (P0)** | ✅ PASS — Round 2 |
| **#11 OEE label dedup (P2)** | ✅ PASS — Round 2 |
| **M2 OEE-after-customer cross-contamination (P1)** | ✅ PASS — Round 4 |
| **#6/#7 drill modal heavy labels (P1)** | ✅ PASS — Round 5 (this round) |

**0 open items. All P0/P1/P2 issues from the five-round QA cycle are resolved and QA-confirmed on prod.**
