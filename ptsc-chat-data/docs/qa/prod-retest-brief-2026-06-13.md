# QA Brief — Prod re-test after A-L Batch 1–4 (2026-06-13)

**Env:** prod — FE `https://orca.thegeng.com`, BE `https://api.orca.thegeng.com`.
**Build under test:** v7 `5a88358` (serving `a8d5225b`), cache `sql-v78-drill-fusion-insight-ux`.
**Accounts:** Chrome = paid/admin Growth `langtu198@gmail.com` (mechanical_manufacturing); Safari = trial `tuannguyen.ise1101@gmail.com`.

**Scoring (unchanged):** honest-abstain/clarification for missing data = PASS. Confident fabricated numbers, wrong grain, wrong data source, SQL/runtime error = FAIL. Persona/memory changing SQL numbers = severe FAIL. Capture the **network `/api/query` (or `/api/query/drill`) response** when something looks off — the `charts`/`columns`/`column_labels` array is what we need to localize FE-vs-data.

---

## Group 1 — Batch 1: mechanical production day-grain (should now PASS)

Run on Chrome admin (mechanical). Previously these false-abstained or collapsed to a month point.

1. **`Sản lượng theo ngày`** — expect: answers with a **day-grain** production-VOLUME series (actual_qty by day), a **line chart with brush** (kéo để chọn khoảng), not "no data" and not a month collapse. Metric must be sản lượng (số lượng), not OEE.
2. **`Xu hướng sản lượng theo ngày trong tháng gần nhất`** — expect: **multiple day points** (e.g. 2026-05-01 … 05-22), not a single `2026-05` bar.
3. **`Khối lượng sản xuất theo máy`** — expect: production volume by machine (not revenue); a chart should render.
4. **`Sản lượng thực tế so với kế hoạch theo máy trong tháng 5/2026`** — expect: **by machine** (machine names on the axis), actual vs planned — NOT collapsed to a `2026-05` period label.

> If any still shows period grain / OEE / no-chart, capture the `/api/query` response `charts` + `columns`.

---

## Group 2 — Batch 2: drill modal (needs live mechanical data; dev couldn't verify)

Requires `CHART_DRILL_ENABLED=true` (ON in prod). Run on Chrome admin (mechanical).

5. **C2 — OEE brush drill label.** Ask `OEE theo ngày trong tháng gần nhất`, then **brush-select a day range** on the line chart. Expect the drill modal/table/legend to label the metric **OEE (hiệu suất thiết bị)** — NOT `doanh thu`. Values are OEE ratios (~0.5–0.6).
6. **C3 — mechanical customer drill labels + formatting.** Ask `Top 5 khách hàng theo doanh thu`, then **click a customer bar** (e.g. Samsung Supplier Center). Expect the drill table to use **customer/order/SKU/revenue** labels — NOT heavy-industry `số lượng dự án`, `số lượng hợp đồng`, `giá trị dự án`. Values must be **formatted** (VND `triệu/tỷ đồng`, `%`, grouped integers) — not raw `337453400` / `0.3279`.
7. **C3 on mobile** — repeat #6 on a phone viewport; same labels + formatting, layout usable.

---

## Group 3 — Batch 3: fusion margin (HIGHEST-RISK re-test)

8. **G3 — fusion SKU + quotation + margin.** Ask exactly:
   `Kết hợp SKU hiện có với báo giá gia công cơ khí, sản phẩm nào cần chú ý nhất về lead time, MOQ và biên lợi nhuận?`
   - **PASS:** the answer computes/states **biên lợi nhuận from internal SQL** (gross margin %) for the SKUs, AND uses the quotation document for MOQ/lead-time, with citations. SQL is authoritative for margin.
   - **FAIL:** the answer says documents don't contain enough info to compute margin / is RAG-only on margin (the original G3 bug). **If it still FAILS, flag immediately** — the fix may be incomplete (needs a fusion synthesis-prompt follow-up, not just the headline hint). Capture the full answer text + the `/api/query` response.
9. **Insight quality spot-check (P2, non-blocking).** Re-run `OEE theo ngày…` and `Máy nào có downtime nhiều nhất trong tháng 5/2026` — the `Nguyên nhân`/`Xu hướng` block should **no longer** say "quy mô doanh thu và biên lợi nhuận" for these non-revenue metrics (should read as operational). Note if it still does.

---

## Group 4 — Batch 4: UX

10. **Import filename.** Re-import the mechanical workbook (deterministic preview, no AI mapping). After commit, the Workspace Hub "Excel data" summary must show the **original filename** (e.g. `10_excel_chuan_full_...xlsx`) — NOT `canonical_commit`.
11. **OEE label dedup.** Any OEE chart title/legend must read `OEE (hiệu suất thiết bị)` **once** — not `... (hiệu suất thiết bị) (hiệu suất thiết bị)`.

---

## Group 5 — Untested acquisition surface (P1 — not covered in the A smoke)

These gate real signups; exercise them before onboarding paying tenants.

12. **Fresh signup → onboarding.** New email → sign up → confirm role is **trial** (not admin), `heavy_industry` sample data seeded, 14-day trial, onboarding/SetupWizard completes.
13. **Invite acceptance.** Admin invites a member → accept from a second account → member lands in the **same org** with the correct (non-admin) role; member lockdown holds (can't see admin-only controls).
14. **Password reset.** Trigger reset → email link → set new password → log in with it.
15. **Activation key.** (If in scope) trial → enter activation key (`POST /api/orgs/current/activate`) → role promotes to admin, sample docs purged.

---

## Report format
Per item: account/role/tier, the exact question/action, expected vs actual, PASS/FAIL, severity, and the captured `/api/query`/`/api/query/drill` response when relevant. File results to `docs/qa/prod-retest-results-2026-06-13.md`. Honest FAILs are the goal — do not game to pass.
