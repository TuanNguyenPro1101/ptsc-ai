# Brief: Hỗ trợ dữ liệu thiếu khi onboarding (Partial-Data Import)

> **Loại tài liệu:** Brief thực thi cho dev. Mọi quyết định trong đây đã được CTO chốt — dev thực hiện đúng phạm vi, không tự mở rộng. Có thắc mắc thì hỏi lại CTO trước khi code.
> **Ngày chốt:** 2026-05-22 · **Branch:** `v7-fast-track`

---

## 1. Bối cảnh & vấn đề

Setup wizard hiện bắt user upload 1 workbook Excel nhiều sheet (1 sheet/bảng theo template). Nhiều công ty **không có đủ data chuẩn** cho mọi sheet. Khảo sát code hiện tại:

- Sheet trống / thiếu hẳn → `sheet_empty` / `missing_tables` = **warn**, KHÔNG chặn. → "thiếu sheet" bản thân nó đã cho qua.
- **Cái thực sự chặn** (`block`, không commit được): `fk_missing` (fact trỏ tới mã dimension không tồn tại), `required_missing`, `missing_header`, `duplicate_pk`.
- Cơ chế import là **full-replace** toàn workbook.

→ Hệ quả: khi user không điền 1 sheet dimension, mọi dòng fact trỏ tới nó biến thành lỗi FK `block` → dựng tường, không onboard được.

## 2. Quyết định đã chốt (CTO)

| # | Quyết định | Ghi chú |
|---|---|---|
| QĐ-1 | **FK gãy: hạ `block` → `warn`. Khi commit, BỎ dòng fact mồ côi + báo số lượng (phương án B2).** | Không tự tạo dimension placeholder. |
| QĐ-2 | **Phạm vi đợt này = A + D + B.** Incremental per-table import (C) để **Phase 2**, KHÔNG làm đợt này. | |
| QĐ-3 | **Bug #1 (thông điệp "chưa upload dữ liệu") gộp vào Workstream D**, không vá riêng. | Nền đã có: `_relation_missing_message()` trong `sql_engine.py` (commit `8af9c5d`). |
| QĐ-4 | **Bảng CORE rỗng → `block` (không commit). Bảng OPTIONAL rỗng → `warn` (giữ nguyên).** | Core = sàn tối thiểu để workspace trả lời được nhóm KPI headline. Đây là quyết định của CTO; dev không nới lỏng. |
| QĐ-5 | **Ngưỡng cảnh báo đậm: nếu 1 sheet bị bỏ > 20% số dòng dữ liệu do FK gãy → nâng cảnh báo "đậm"** (vẫn warn, không block) ở cả preview lẫn kết quả commit. | Tránh user vô tình mất số liệu lớn. |

---

## 3. Workstream A — Phân tầng bảng core/optional

### A.1 Cơ chế (data-driven, không hardcode trong code)
Thêm field `tier` cho từng bảng trong `templates/<t>/import_meta.yml` block `tables`:
```yaml
tables:
  fact_project_finance: { pk: [...], tier: core }
  dim_customer:         { pk: customer_id }          # không khai = optional (mặc định)
```
- Mặc định khi không khai `tier` = `optional`.
- `import_specs.ImportTableSpec` thêm field `tier: str = "optional"`; `build_import_table_specs` đọc `meta_for_table.get("tier")`.

### A.2 Danh sách CORE đã chốt (CTO tự dẫn xuất — nguyên tắc: FK-closure của fact KPI headline)
Mọi bộ dưới đây đã được kiểm tra **FK-closed** (dimension mà core fact tham chiếu cũng nằm trong core).

| Template | CORE | OPTIONAL |
|---|---|---|
| `heavy_industry` | `fact_project_finance`, `dim_project`, `dim_business_unit` | `dim_customer`, `dim_contract`, `fact_contract_billing`, `fact_ar_aging` |
| `commerce_logistics` | `fact_sales`, `dim_product`, `dim_customer` | `dim_warehouse`, `fact_inventory`, `fact_shipment` |
| `real_estate_services` | `fact_revenue`, `dim_property` | `dim_unit`, `dim_customer`, `dim_agent`, `fact_sales`, `fact_occupancy` |
| `mechanical_manufacturing` | `fact_sales_order`, `dim_product`, `dim_customer` | `dim_machine`, `dim_bom`, `fact_production_run`, `fact_downtime`, `fact_inventory_on_hand`, `fact_invoice`, `fact_ar_aging` |

### A.3 Hành vi validation (`import_inspector.inspect_import_source`)
- Sheet **core** rỗng (hoặc thiếu hẳn) → đổi từ `sheet_empty/warn` thành code mới `core_table_empty` / **severity `block`**, message: *"Sheet '<label>' là dữ liệu cốt lõi của template — cần ít nhất 1 dòng để workspace trả lời được câu hỏi."*
- Sheet **optional** rỗng → giữ `sheet_empty` / `warn` (như hiện tại).
- `summary.can_commit` = `block_count == 0` (giữ logic, nay tự phản ánh core rỗng).

---

## 4. Workstream B — Soft-FK B2 (bỏ dòng mồ côi + báo số)

### B.1 Validation (`import_inspector.py`)
- Đổi `fk_missing` từ `severity="block"` → `severity="warn"`.
- Giữ nguyên message, đổi `fix_vi` thành: *"Dòng này sẽ bị bỏ khi import vì mã tham chiếu chưa có ở sheet dimension. Bổ sung dòng dimension hoặc sửa mã nếu muốn giữ lại."*
- Trong `inspect_import_source`, tổng hợp số `fk_missing` theo sheet → thêm vào response field `predicted_dropped_rows: { "<sheet>": <count>, ... }` để preview hiển thị TRƯỚC commit.
- **QĐ-5:** với mỗi sheet, nếu `predicted_dropped / data_rows_of_sheet > 0.20` → thêm 1 issue code `high_drop_ratio` / `warn` (đậm) nêu rõ tỉ lệ %.

### B.2 Commit (`data_uploader.import_excel_to_postgres` + đường SQLite tương ứng)
- Trước khi insert fact rows: với mỗi FK của bảng, loại các dòng có giá trị FK không nằm trong tập PK của target đã nạp. Đếm theo `(sheet, fk_column)`.
- Trả về trong kết quả commit: `dropped_rows: [{ "sheet": ..., "fk_column": ..., "target_table": ..., "count": N }]` và `dropped_total`.
- **Không** tạo dimension placeholder. **Không** chèn FK = NULL để "cứu" dòng — bỏ hẳn dòng.
- Thứ tự nạp: dimension trước, fact sau (để tập PK target đã sẵn sàng khi lọc fact). Nếu code hiện đã theo thứ tự này thì giữ.

### B.3 Hiển thị (frontend SetupWizard – màn kết quả commit)
- Sau commit hiện banner: *"Đã nạp {imported_total} dòng. Bỏ {dropped_total} dòng do thiếu mã tham chiếu."* + bảng chi tiết theo sheet.
- Nếu có `high_drop_ratio` → banner màu cảnh báo đậm (amber), không chặn.

---

## 5. Workstream D — Capability map + thông điệp query-time (gộp bug #1)

### D.1 (P0) Thông điệp query-time theo sheet — mở rộng `_relation_missing_message()` & query pipeline
Hiện trạng (commit `8af9c5d`):
- trial → fallback F&A.
- paid org `has_data=False` → "Workspace này chưa có dữ liệu riêng. Vui lòng vào Setup…". ✅ (bug #1 cơ bản đã xong)

Bổ sung 2 nhánh:
1. **Relation does-not-exist + paid + has_data=True:** trích tên bảng từ message lỗi (`relation "<x>" does not exist` / `no such table: <x>`), map sang label tiếng Việt (lấy `label_vi` cấp bảng nếu có, else tên bảng), trả: *"Câu hỏi này cần dữ liệu từ sheet '<label>', nhưng workspace của bạn chưa có bảng này. Vui lòng bổ sung trong Setup."*
2. **Query chạy được nhưng trả 0 dòng & bảng tham chiếu rỗng** (best-effort): trong query pipeline, khi kết quả rỗng, dùng helper `referenced_tenant_tables(sql)` để liệt kê bảng tenant trong SQL; nếu ≥1 bảng tồn tại nhưng `COUNT=0` → trả thông điệp tương tự ("cần bổ sung sheet '<label>'") thay vì câu trả lời rỗng/sai. Nếu không xác định được → giữ hành vi hiện tại.

> Lưu ý: bảng rỗng KHÔNG ném "relation does not exist" (bảng vẫn tồn tại sau provision) → nhánh (2) là phần thật sự xử lý "đã active, đã chọn template, nhưng sheet đó trống".

### D.2 (P1) Capability map ở màn hoàn tất Setup
Dẫn xuất hoàn toàn từ metadata có sẵn — **không cần curate thêm**:
- Mỗi metric trong `metrics.yml` đã có `source_tables`. Mỗi starter question (`starter_questions.json`) có `expected_metric`.
- **Bảng "active"** = có ≥1 dòng sau import.
- **Câu hỏi answerable** = mọi `source_tables` của metric tương ứng đều active. Câu `document_lookup` (không có metric) → coi như luôn answerable.
- Backend: thêm helper trả map `{ table: populated_bool }` cho org (tổng quát hoá `_has_workspace_data`, xem D.3) + tính `answerable/locked` cho starter questions.
- Endpoint: mở rộng readiness payload hoặc thêm `GET /api/orgs/current/data-coverage` trả `{ tables: {...}, questions: [{id, text, status: answerable|locked, needs_tables: [...]}] }`. Tất cả `_require_admin_role`.
- Frontend: ở bước cuối SetupWizard hiện "Đã mở khoá X/Y câu hỏi mẫu" + list, câu `locked` ghi "cần sheet: …".

### D.3 (P0, fix kèm) Sửa & tổng quát hoá readiness table map
`readiness._PRIMARY_FACT_TABLE_CANDIDATES["real_estate_services"]` đang là `("fact_unit", "fact_sales")` — `fact_unit` **không tồn tại** trong import tables. Sửa thành `("fact_revenue", "fact_sales")`. Khi làm D.2, tổng quát hoá phần đọc "bảng nào có dữ liệu" để D.1(2) và D.2 dùng chung (đọc từ danh sách import tables của template, không hardcode rời rạc).

---

## 6. NGOÀI phạm vi (đừng làm)
- Incremental per-table import / bỏ full-replace (phương án C) → Phase 2.
- Tự sinh dimension placeholder (B1) → đã loại.
- Đường upload 1 sheet phẳng (phương án E) → không làm.
- Đụng file Stripe (`billing_webhooks.py`, `stripe_state_machine.py`, `pilot_expiration.py`, phần Stripe của `billing.py`).
- Reseed `ptsc_demo.db`.

---

## 7. Tiêu chí nghiệm thu (AC)

**Workstream A**
- [ ] `import_meta.yml` 4 template có `tier: core` đúng danh sách §A.2.
- [ ] `ImportTableSpec.tier` đọc đúng; bảng không khai = `optional`.
- [ ] Preview: core rỗng → `block` (`can_commit=false`); optional rỗng → `warn` (`can_commit=true` nếu không lỗi khác).

**Workstream B**
- [ ] `fk_missing` là `warn`, không còn `block`.
- [ ] Preview trả `predicted_dropped_rows`; commit trả `dropped_rows` + `dropped_total` đúng số.
- [ ] Dòng fact mồ côi bị bỏ; dimension/fact hợp lệ vẫn nạp đủ. Không có placeholder, không có FK=NULL "cứu" dòng.
- [ ] Sheet bỏ > 20% → có `high_drop_ratio` warn.
- [ ] FE hiện banner số dòng nạp/bỏ; >20% → banner amber.

**Workstream D**
- [ ] Paid org đã active + đã chọn template + sheet liên quan trống → hỏi câu cần sheet đó → nhận thông điệp "cần bổ sung sheet '<label>' trong Setup" (KHÔNG phải message F&A-scope, KHÔNG phải câu trả lời rỗng).
- [ ] Paid org chưa có data nào → vẫn nhận thông điệp "vào Setup" (giữ bug #1 đã fix).
- [ ] `readiness` real_estate dùng `fact_revenue`/`fact_sales`, bỏ `fact_unit`.
- [ ] (P1) Endpoint data-coverage trả answerable/locked đúng theo `source_tables`; SetupWizard hiện "mở khoá X/Y".

**Cổng verify (bắt buộc xanh trước khi báo xong)**
```bash
REDIS_URL= .venv/bin/pytest tests/backend -q
PTSC_TEST_POSTGRES_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai .venv/bin/pytest tests/backend -q -k "postgres or import or usage or readiness"
python scripts/check_schema_sync.py
python scripts/verify_demo_9q_local.py        # 9/9, nhớ git restore các file demo-9q JSON sau khi chạy
cd frontend && npm run test:run && npx tsc --noEmit
```
- Thêm test cho: core-empty→block, optional-empty→warn, fk soft-drop + count, predicted_dropped_rows, query-time per-sheet message (D.1 nhánh 2).
- **Không** `--no-verify`, không amend, không force-push. Commit theo từng workstream (A / B / D) cho dễ review.

## 8. File dự kiến đụng
- `templates/*/import_meta.yml` (×4) — thêm `tier`.
- `backend/import_specs.py` — `ImportTableSpec.tier`, đọc tier.
- `backend/import_inspector.py` — core-empty block, fk_missing→warn, predicted_dropped_rows, high_drop_ratio.
- `backend/data_uploader.py` (+ đường SQLite) — soft-FK drop + dropped_rows report.
- `backend/sql_engine.py` — mở rộng `_relation_missing_message()` (D.1 nhánh 1).
- `backend/routers/_query_pipeline.py` (hoặc nơi xử lý kết quả query) — D.1 nhánh 2.
- `backend/readiness.py` — fix real_estate map + helper populated-tables dùng chung.
- `backend/routers/orgs.py` — endpoint data-coverage (D.2).
- `frontend/src/components/SetupWizard.tsx` — banner dropped rows + capability map.
- `tests/backend/*` , `frontend` tests — bổ sung theo AC.
