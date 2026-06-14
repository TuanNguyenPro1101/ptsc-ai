# QA Re-test Results — Round 4 (2026-06-14)

**Env:** prod — FE `https://orca.thegeng.com`, BE `https://api.orca.thegeng.com`
**Build under test:** v7 `d37f8d5` (Railway serving cache `sql-v81-followup-topic-switch`)
**Tested by:** Claude Code QA agent (automated browser via Chrome MCP extension)
**Date run:** 2026-06-14 ~23:00–23:10
**Account used:** Chrome — Growth admin `langtu198@gmail.com` (mechanical_manufacturing)
**Source brief:** CTO Round 4 deployment message (2 re-test targets: M2, #6/#7 log capture)
**Prior rounds:** [round-3 results](prod-retest-results-2026-06-14-r3.md)

---

## M2 — OEE-after-customer cross-contamination

**Session sequence:** "Top 5 khách hàng theo doanh thu" → click Samsung Supplier Center bar (drill opened) → close drill → "OEE theo ngày trong tháng gần nhất" (all in same session)
**Result:** PASS ✓ — FIXED
**Severity:** Resolved

**API snapshot (localStorage `orca_snapshot_result__org_5494ae8b8d97e5de`):**
- `query_mode: "trend"` ✓ (was `"ranking"` in Round 2, `"analytics_query"` with profile error in Round 3)
- `columns: ["period", "oee", "defect_rate_pct", "actual_qty"]` ✓ — correct OEE columns, zero customer contamination
- `cached: false` ✓
- `chart0_title: "Xu hướng chỉ số chính"` ✓

**UI observation:** OEE line chart rendered in same session after customer ranking + customer drill. Insight correctly references "OEE (hiệu suất thiết bị)", data sources `dim_machine` + `fact_production_run`. Chart description: "Biểu đồ thể hiện OEE (hiệu suất thiết bị) theo kỳ. OEE (hiệu suất thiết bị) dao động từ 0,50 (2026-05-02) đến 0,58 (2026-05-13)..."

**Root cause fixed:** `get_followup_context()` topic-switch guard in `user_memory_inject.py` now correctly detects KPI-orthogonal topic switches (OEE vocabulary ≠ customer/revenue) and suppresses the prior-session context injection. The mixed `customer:trend:summary:oee` profile no longer forms.

---

## #6/#7 (P1) — Drill modal heavy_industry column labels + Railway log capture

**Question:** `Top 5 khách hàng theo doanh thu` → click Samsung Supplier Center bar
**Result:** STILL FAIL
**Severity:** P1 (unchanged)

**Drill modal columns observed (same as Round 3):**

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

**`chart_drill:` Railway log lines (CAPTURED — decisive evidence):**

```
2026-06-14 16:04:03,280 INFO chart_drill chart_drill: running drill org_id=org_5494ae8b8d97e5de template=mechanical_manufacturing dimension=customer_name has_value=True
2026-06-14 16:04:09,251 INFO chart_drill chart_drill: drill result org_id=org_5494ae8b8d97e5de template=mechanical_manufacturing columns=['customer_name', 'project_count', 'contract_count', 'project_value', 'revenue', 'cost', 'profit', 'margin']
```

**Diagnosis (CTO decision tree — Branch 3 confirmed):**
- `org_id=org_5494ae8b8d97e5de` — NOT `<ambient>`. Org resolves correctly. ✓
- `template=mechanical_manufacturing` — NOT `heavy_industry`. Template resolves correctly. ✓
- `columns=['customer_name', 'project_count', 'contract_count', 'project_value', ...]` — raw SQL column names are `project_count`, `contract_count`, `project_value`. These are EPC/heavy_industry field names hardcoded in the B8 customer-drill builder's SELECT clause.

**Conclusion:** The org-context scope pinning (`request_context_scope`) is working correctly — `drill_org_id` resolves, template is `mechanical_manufacturing`, not `heavy_industry`. The label contamination is entirely in the B8 customer-drill builder's SELECT aliases. The builder hardcodes heavy_industry column names (`project_count` → `số lượng dự án`, `contract_count` → `số lượng hợp đồng`, `project_value` → `giá trị dự án`) regardless of tenant template.

**Action required (single fix):** Find the B8 customer-drill builder in `chart_drill.py` or the drill query builder (the SQL that produces `project_count`, `contract_count`, `project_value` columns for a `dimension=customer_name` drill) and replace those SELECT aliases with mechanical_manufacturing-appropriate labels (e.g., `order_count`, `sales_order_count`, `sales_value` or similar SMB-appropriate column names).

---

## Round 4 Summary

| Item | Round 3 | Round 4 | Δ |
|---|---|---|---|
| **M2 OEE-after-customer (P1)** | STILL FAIL — `analytics_query`, mixed profile `customer:trend:summary:oee` fails on `dim_customer` | **PASS** — `trend`, OEE columns, no contamination ✓ | ✅ Fixed |
| **#6/#7 drill labels (P1)** | STILL FAIL — `chart_drill:` logs not captured (no logging config) | **STILL FAIL** — logs captured; Branch 3: template correct, B8 builder aliases are hardcoded heavy | ❌ Log captured, root cause confirmed |

**Only 1 open item after Round 4:**
- **P1 #6/#7:** B8 customer-drill builder SELECT aliases hardcoded as heavy_industry names (`project_count`, `contract_count`, `project_value`). Fix the builder SQL to use mechanical_manufacturing-appropriate column aliases. Org resolution and template detection are confirmed working correctly.
