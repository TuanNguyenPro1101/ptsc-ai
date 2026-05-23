# Brief: Template-scope planner — sửa câu tài chính fail trên template non-heavy

> **Loại:** Brief thực thi cho dev. Quyết định đã CTO chốt — dev làm đúng phạm vi, không tự mở rộng. Branch `v7-fast-track`. Đây là **cascade point** (SQL semantics) → bắt buộc eval cả 4 template + bump version. Không đụng Stripe, branding generic ORCA.
> **Ngày:** 2026-05-23

---

## 1. Triệu chứng (prod thật)
Org paid `org_5494ae8b8d97e5de`, template `mechanical_manufacturing`. Hỏi **"chi tiết doanh thu"** → app trả:
> "Câu hỏi này cần dữ liệu từ sheet 'project finance', nhưng workspace của bạn chưa có bảng này."

`project finance` = `fact_project_finance` (bảng của **heavy_industry**), không tồn tại trong tenant mechanical.

## 2. Đã loại trừ (bằng chứng prod — đừng đi lại)
- ✅ Data đúng: tenant schema `org_org_5494ae8b8d97e5de` có `fact_sales_order=5, fact_invoice=5, fact_ar_aging=5, dim_product=3, dim_customer=2`; **`fact_project_finance` không tồn tại**. Import KHÔNG bỏ dòng.
- ✅ `orgs.industry = 'mechanical_manufacturing'` (resolve template đúng; `get_current_org_template()` đã sửa ở commit `fe13add`).
- ✅ `semantic_sql_cache = 0 rows` (không phải cache).
- ✅ audit_log: **"danh sách đơn hàng" → success** (truy `fact_sales_order`); chỉ **câu tài chính ("doanh thu") → fail**.

## 3. GỐC (2 tầng — đã xác minh bằng repro)

**Tầng 1 (CHÍNH) — Metric catalog rò metric heavy vào MỌI template.**
`metric_registry.metric_prompt_catalog()` (metric_registry.py:358) seed từ **`REGISTRY.metric_by_name`** (metadata_registry — bộ metric **heavy tĩnh**) rồi mới overlay `load_effective_metric_records()` (metric template + VAS chung). Repro với context org mechanical → catalog trả **36 metric**, gồm cả heavy `revenue`/`cost`/`profit` → `fact_project_finance` LẪN mechanical `sales_revenue`/`sales_by_channel`/... → `fact_sales_order`. Câu "doanh thu" khớp metric `revenue` (heavy) → sinh SQL `fact_project_finance` → fail.

Lệnh repro (chạy từ `backend/`):
```python
import request_context as rc, org_store
rc.set_request_context(rc.RequestContext(org_id='mech-x'))
org_store.get_org=lambda oid:{'org_id':oid,'industry':'mechanical_manufacturing','plan':'active'}
import metric_registry
cat=metric_registry.metric_prompt_catalog()
print([n for n,v in cat.items() if 'fact_project_finance' in str(v)])  # -> ['cost','profit','revenue']  (KHÔNG nên có)
```

**Tầng 2 (PHỤ) — Prose hardcode heavy trong prompt SQL-gen.**
`prompts/sql.py` `SQL_SYSTEM_PROMPT` (dòng 29-46) nhét cứng luật heavy: dòng 31 *"Revenue from fact_project_finance must join via…"*, dòng 32-36 dim_project/contract/asset/vendor/work_package, dòng 45-46 heuristic năm + `SUM(revenue)`/`project_id` theo `fact_project_finance`. Dù `{schema}` đã per-template, prose này ép LLM về bảng heavy.

> Hệ quả: mọi câu tài chính/entity (doanh thu, lợi nhuận, top khách hàng, chi phí…) trên **mechanical_manufacturing, commerce_logistics, real_estate_services** đều lệch.

## 4. Quyết định đã chốt (CTO)
**Per-template hints từ metrics.yml = template-scope metric catalog + dọn prompt:**
- Org template **non-heavy** chỉ thấy metric của **chính template đó** (metrics.yml) + **VAS chung**; KHÔNG thấy metric heavy tĩnh từ `REGISTRY`.
- Org **heavy_industry** giữ nguyên hành vi (KHÔNG hồi quy demo 9q).
- Prompt SQL-gen bỏ prose hardcode heavy, thay bằng hướng dẫn template-agnostic dựa trên `{schema}` + `{kpis}` (đã per-template sau fix này).

---

## 5. Execution

### 5.1 Template-scope metric catalog (tầng 1 — phần lõi)
File `backend/metric_registry.py`:
- Trong `metric_prompt_catalog()` (line 358): **chỉ seed từ `REGISTRY.metric_by_name` khi template hiện tại là `heavy_industry`**. Với template khác → base rỗng, rồi overlay `load_effective_metric_records()` như cũ (vốn đã trả metric template + VAS chung).
  - Lấy template hiện tại qua `get_current_org_template()` (cùng module).
  - Giữ nguyên VAS chung cho mọi template (đến từ overlay, không phải REGISTRY).
- **Cảnh báo cascade — `REGISTRY` còn được dùng ở chỗ khác:** `sql_engine.py` line 941, 983, 1016 dùng `REGISTRY.metric_by_name` cho check `has_metric_kpi` (kpi có phải metric "đã biết"). Với non-heavy, kpi như `sales_revenue` KHÔNG nằm trong `REGISTRY` → `has_metric_kpi=False` → rẽ nhánh sai (strict-schema). **Phải làm các check này template-aware**: kiểm tra kpi theo catalog đã resolve (hoặc `load_effective_metric_records`/`metric_prompt_catalog` keys), không chỉ `REGISTRY`. Rà soát toàn bộ caller của `REGISTRY.metric_by_name` trong `sql_engine.py` + `planner_intent.py` + `planner_sql.py`.

### 5.2 Dọn prompt heavy (tầng 2)
File `backend/prompts/sql.py`:
- Bỏ/viết lại khối "Entity mapping" (dòng 29-37) và "Month-over-month" (dòng 39-46) cho **template-agnostic**: hướng dẫn chung "khớp primary dimension với intent câu hỏi; dùng đúng formula trong KPI definitions; chỉ dùng bảng/cột có trong schema; không suy ra bảng ngoài schema". KHÔNG nhắc tên bảng cụ thể của bất kỳ template nào (`fact_project_finance`, `dim_project`, …).
- Nếu cần giữ chất lượng heavy: chèn hint **per-template** sinh từ `metrics.yml` của template hiện tại (label/aliases → source_tables) qua placeholder mới `{entity_hints}`, build trong `sql_engine.py` ngay chỗ `SQL_SYSTEM_PROMPT.format(...)` (line 1363). Với heavy, hint dẫn xuất sẽ tương đương luật cũ (revenue → fact_project_finance) nên không hồi quy.
- **Bump `SQL_PROMPT_VERSION`** (prompts/sql.py line 11) — nó nằm trong SQL cache key (ADR-001).

### 5.3 Deterministic SQL builders (xác minh, sửa nếu cần)
`planner_sql.py` line 434-693 có builder hardcode `fact_project_finance` (heavy-only). Audit cho thấy câu lỗi đi đường LLM (sql rỗng khi error) nên builder có thể KHÔNG phải thủ phạm của "doanh thu". **Xác minh**: builder này có bị gọi cho org non-heavy không? Nếu có → gate theo template (chỉ chạy cho heavy) hoặc tổng quát hóa. Nếu không → ghi chú và để nguyên (ngoài scope).

### 5.4 Cache version
**Bump `CACHE_KEY_VERSION`** trong `backend/cache.py` (SQL semantics đổi cho non-heavy).

---

## 6. Tiêu chí nghiệm thu (AC)
- [ ] Repro §3: với context org mechanical, `metric_prompt_catalog()` **không** còn chứa `revenue`/`cost`/`profit`(heavy→fact_project_finance); có `sales_revenue`→`fact_sales_order`.
- [ ] Với heavy_industry, catalog giữ nguyên metric heavy (không mất).
- [ ] `prompts/sql.py` không còn nhắc tên bảng template cụ thể; `SQL_PROMPT_VERSION` bumped.
- [ ] `has_metric_kpi` (sql_engine 941/983/1016) hoạt động đúng cho kpi non-heavy (template-aware), không rẽ nhầm strict-schema.
- [ ] **demo 9q heavy giữ 9/9** (không hồi quy): `python scripts/verify_demo_9q_local.py`.
- [ ] Eval golden set cả 4 template pass (đặc biệt mechanical "doanh thu" → SQL `fact_sales_order`, không `fact_project_finance`). Chạy eval suite per template (xem docs/TESTING.md mục eval).
- [ ] `CACHE_KEY_VERSION` bumped.

## 7. Cổng verify (bắt buộc xanh)
```bash
REDIS_URL= .venv/bin/pytest tests/backend -q          # giữ ≥967 pass
python scripts/verify_demo_9q_local.py                # 9/9 heavy; git restore *.json sau khi chạy
python scripts/check_schema_sync.py
# eval golden set 4 template (theo docs/TESTING.md)
cd frontend && npm run test:run && npx tsc --noEmit
```
Thêm test: `metric_prompt_catalog()` template-scoped (heavy giữ revenue/cost/profit; mechanical/commerce/real_estate KHÔNG có chúng, có metric riêng). Commit gọn, mô tả rõ. Không `--no-verify`, không amend, không force-push.

## 8. Ngoài phạm vi
- Không refactor toàn bộ `REGISTRY`/metadata_registry (chỉ template-scope điểm tiêu thụ: catalog + has_metric_kpi checks).
- Không đổi metrics.yml các template (đã đủ; mechanical có `sales_revenue` alias "doanh thu").
- Không đụng Stripe.

## 9. Liên quan — #2 (CTO đã làm, bundle cùng)
Fix nhỏ "paid không auto-seed sample corpus" (gate trong `template_catalog.apply_template_to_org`: org plan != trial → bỏ qua bootstrap sample) + test, **đã CTO code sẵn**, sẽ push chung đợt này. Dev rebase trên đó, không cần làm lại. (Org paid hiện có 4 doc sample cũ → user tự xóa qua UI delete đã có.)
