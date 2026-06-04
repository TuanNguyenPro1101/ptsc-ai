# Brief: Partial-import — MUST-FIX trước nghiệm thu (sửa "số sai âm thầm" + dựng coverage guard)

> **Loại:** Brief thực thi cho dev. CTO đã review code working-tree (22 file, +372/−261, **đang uncommitted**) và chốt danh sách must-fix. Dev làm **đúng phạm vi** — không tự mở rộng.
> **Nhánh đích:** `sprint/partial-import-capability` (**KHÔNG** phải `v7-fast-track` — nhánh đó auto-deploy prod). Commit lại WIP đang dirty theo §5b.1 (mỗi cluster 1 commit) TRƯỚC khi sửa tiếp; đừng để uncommitted qua đêm (§5b.2, repo nằm trong iCloud).
> **Cascade point:** importer (`data_uploader.py`) + deterministic SQL builder (`planner_sql_nonheavy.py`) + schema DDL (`schema.sql`) + planner semantics → **bắt buộc**: Postgres lane (`pytest -m postgres`), bump `CACHE_KEY_VERSION`, `check_schema_sync.py --all`.
> **Constraints:** không đụng Stripe (`billing_webhooks.py`/`stripe_state_machine.py`/`billing.py`); branding generic **ORCA** (không PTSC); **không** `--no-verify`/amend/force-push; **không** reseed `ptsc_demo.db`; heavy_industry **không được hồi quy** (demo 9q giữ 9/9).
> **Ngày:** 2026-06-04 · **Reviewer:** CTO

---

## 0. Nguyên tắc đang khôi phục (đã founder + CTO chốt)

1. **Commit theo BẢNG, không bao giờ theo dòng.** Bảng đủ cột required+key → vào trọn; thiếu → skip nguyên bảng. **Tuyệt đối không drop dòng lẻ / không bịa số mặc định cho cột _đo lường_** → tổng sai âm thầm là điều cấm.
2. **Đụng data CHƯA có → từ chối + dẫn đường, guard Ở PLANNER trước khi sinh SQL.** Không trả số suy biến (NULL→0, gom rổ, margin 100%). Trả "capability gap" + nói rõ trả lời được gì + cần import gì.
3. **Thẻ năng lực** (answerable/locked + tên thân thiện) — *ngoài phạm vi đợt này*, chỉ cần backend trả cấu trúc gap đủ để FE hiện gọn.

## 1. CTO verdict (vì sao phải sửa)

| Hạng | Item | Trạng thái |
|---|---|---|
| ✅ Đúng | A1/A2/A3 routing+intent guardrail, B1 `required=False` per-table, dup→demote-cả-bảng, readiness rollback | Giữ |
| 🔴 Sai âm thầm | **M1** `_number()` zero-fill cột đo; **M2** `gross_margin_pct` tính khi thiếu giá vốn → 100% | **Phải sửa** |
| 🔴 Thiếu lõi | **M3** guard coverage ở planner — chưa tồn tại; A4/B2 còn làm ngược (SQL chạy với data suy biến) | **Phải làm** |
| 🔴 Prod-break | **M4** `product_id DROP NOT NULL` chạy ALTER tay, không có migration → tenant prod cũ vẫn NOT NULL → importer crash | **Phải sửa** |
| 🟠 Skip nhầm | **M5** PK line-level gom về `order_id` → file đơn-nhiều-dòng bị block/skip nguyên bảng (fail loud, không mất dòng âm thầm) | **Phải sửa** |
| 🔴 Gate | **M6** Postgres lane / schema-sync / test / cache — chưa chạy/chưa viết | **Bắt buộc** |

---

## 2. MUST-FIX (blocking — không qua nghiệm thu nếu thiếu)

### M1 — `_number()` không được zero-fill âm thầm cột ĐO LƯỜNG
**Bằng chứng:** `data_uploader.py:190-198` — `except (ValueError, TypeError): return default`. Khi AI mapper map nhầm cột text (`nguyen_nhan_dung` = "Mòn dao") → cột đo `downtime_minutes`, giá trị thật bị thay **0.0 âm thầm** → `SUM(downtime)` thiếu hụt, chart vẫn đẹp. Đây đúng kịch bản "doanh thu thiếu 30%" bị cấm.

**Yêu cầu:** bản năng "đừng crash cả import vì 1 ô" là đúng, nhưng **sai tầng**. Phân biệt:
- Ô **trống/optional** → default hợp lệ (giữ).
- Ô **có giá trị phi số** trong cột **đo lường** → đây là **mapping sai / data bẩn**, KHÔNG được nuốt thành 0. Khi tỉ lệ ô phi số của một cột đo vượt ngưỡng (đề xuất: >5% số dòng có dữ liệu, hoặc ≥1 ô phi số "có nội dung") → **chặn cả bảng** (per-table skip, kèm issue rõ "cột X nhận giá trị phi số — mapping nghi sai") thay vì commit số 0.
- Lý tưởng: bắt sớm hơn ở tầng mapping (mapper không nên map text→cột float). Tối thiểu phải chặn ở ingest, không silent.

**AC:** file có cột text bị map vào cột đo → bảng đó **bị skip + báo issue**, KHÔNG có dòng `downtime_minutes=0` lọt vào DB. File sạch vẫn import bình thường.

---

### M2 — KPI cần giá vốn phải KHÓA khi thiếu cost (đừng tính 100%)
**Bằng chứng:** `planner_sql_nonheavy.py` `_commerce_revenue_ranking`, `gross_margin_expr` ≈ dòng 69-71: `ROUND(SUM(s.revenue - s.cogs)/NULLIF(SUM(s.revenue),0)*100, 1)`. Partial-import không có cột cost → `cogs=0` → **biên lợi nhuận = 100% mọi lúc**. Đây **chính xác ví dụ "giá vốn"** ở Nguyên tắc 1: KPI cần cost phải **bị khóa** khi thiếu cost.

**Yêu cầu:** khi cột `cogs` **không thực sự được import** (toàn 0 / chưa map) → **không xuất** `gross_margin_pct` (và `cogs`) trong kết quả; thay bằng lock-reason "cần dữ liệu giá vốn để tính biên lợi nhuận". Tín hiệu "cột cogs có dữ liệu thật" lấy từ coverage cột-mức (xem M3 — capability-map ở `routers/orgs.py:920` đã tính column-level coverage; tái dùng, đừng tính lại).

**AC:** org có doanh thu nhưng **chưa import giá vốn** → câu "biên lợi nhuận"/"top sản phẩm theo margin" KHÔNG trả 100%; trả lock-reason. Org **có** cost thật → margin tính đúng như cũ.

---

### M3 — Dựng coverage guard Ở PLANNER, trước khi sinh/chạy SQL (lõi của moat — Nguyên tắc 2)
**Bằng chứng thiếu:** `grep -n "answerable\|coverage" backend/routers/query.py backend/sql_engine.py` = **rỗng**. Logic answerable/coverage chỉ tồn tại ở `readiness.py` + endpoint capability-map `routers/orgs.py:920` (nuôi UI) — **không gate đường chạy query**. Hệ quả: hỏi câu đụng bảng/cột chưa có → planner vẫn sinh SQL, và A4(LEFT JOIN→"Chưa phân loại")/B2(NULL product_id)/M2(margin 100%) khiến SQL **chạy thành công với data suy biến** thay vì từ chối.

**Yêu cầu — đặt 1 chốt chặn DÙNG CHUNG cho cả 2 endpoint:**
- **Vị trí:** chèn ở chokepoint dùng chung trước SQL-exec — ưu tiên `routers/_query_pipeline.py` (cả `/api/query` và `/api/query/stream` đi qua). **⚠️ Bài học web-search (commit `175021b`): hai endpoint từng phân kỳ** — phải verify CẢ HAI nhánh đều qua guard + **viết regression test trên nhánh `/query/stream`** (không chỉ `/api/query`).
- **Logic:** từ `QueryPlan` đã build (intent/kpis/dimensions) → suy ra bảng+cột nguồn cần (metrics.yml `source_tables`; dimension→bảng) → đối chiếu coverage thực (bảng có ≥1 dòng; cột đo có dữ liệu thật) bằng helper sẵn có (`readiness._postgres_has_data`, coverage cột-mức ở `routers/orgs.py:920`, nhãn thân thiện ở `templates/_shared/capabilities.yml`). Nếu bảng/cột bắt buộc rỗng → trả **`capability_gap` có cấu trúc**, KHÔNG sinh SQL:
  ```
  { kind: "capability_gap",
    message_vi: "Câu này cần <tên thân thiện> — workspace chưa có dữ liệu đó.",
    answerable_now: [ <câu/▢KPI trả lời được ngay> ],
    unlock_hint: "Import <file/cột> để mở khóa." }
  ```
- **Dịch tên:** bảng kỹ thuật (`dim_product`) → ngôn ngữ người dùng ("danh mục sản phẩm"). Tái dùng nhãn trong `_shared/capabilities.yml` nếu có; thiếu thì bổ sung map nhỏ.
- **FE:** hiện `capability_gap` gọn trong vùng trả lời hiện có (tái dùng pattern fallback "không tìm thấy dữ liệu" + amber banner đã có). **Không** dựng thẻ năng lực 2 cột đầy đủ đợt này (Vấn đề 3 — để sau).
- **Fail-open trên hot path:** guard lỗi/timeout → KHÔNG chặn planner (giống quy ước org-memory). Chỉ chặn khi xác định chắc chắn thiếu coverage.

**AC (repro bắt buộc):** org có `fact_sales` (revenue thật) nhưng **không** có `dim_product`:
- "tổng doanh thu tháng này" → **số thật** (không chặn nhầm).
- "top 5 sản phẩm theo doanh thu" → **`capability_gap`** "cần danh mục sản phẩm", **KHÔNG** trả 1 rổ "Chưa phân loại".
- org thiếu cột `cogs` → "biên lợi nhuận" → `capability_gap`/lock "cần giá vốn", **KHÔNG** trả 100%.
- Test phải chạy qua **`/api/query/stream`** (SSE), không chỉ non-stream.

> Lưu ý: M3 **bao trùm** mặt hiển thị của M1/M2 (hết câu hỏi đụng data trống → không tới được nhánh suy biến). Nhưng M1 (ingest) vẫn phải sửa riêng — đừng để corrupt ngay lúc nạp.

---

### M4 — `product_id DROP NOT NULL`: viết MIGRATION thật, bỏ ALTER tay
**Bằng chứng:** `mechanical_manufacturing/schema.sql` đổi `product_id` → nullable + importer (`data_uploader.py:~1220`) insert NULL; nhưng `schema.sql` **chỉ áp cho tenant provision MỚI**. Dev tự thú đã chạy `ALTER TABLE public.fact_production_run ALTER COLUMN product_id DROP NOT NULL` **bằng tay trên Postgres local**. → tenant prod **hiện hữu** vẫn `NOT NULL` → importer insert NULL `product_id` sẽ **crash trên prod**.

**Yêu cầu:**
- Thêm migration thật: **Postgres** (script init kế tiếp sau `017` → `018_*.sql`) **và** SQLite (`sqlite_migrations.py` bước kế tiếp sau `026` → `027`).
- **Áp cho tenant cũ:** provisioner áp `schema.sql` cho org mới; tenant cũ (per-org schema `org_<id>` trên Postgres) cần được ALTER. **Xác minh cơ chế chạy migration cho schema tenant hiện hữu** — nếu chưa có runner per-tenant, phải thêm (hoặc nêu rõ giới hạn để CTO quyết).
- SQLite **không** `ALTER ... DROP NOT NULL` trực tiếp → dùng table-rebuild 12 bước, hoặc xác nhận tenant SQLite luôn tạo mới từ `schema.sql` (ghi rõ giả định).
- Xóa hẳn việc phụ thuộc ALTER tay.

**AC:** một tenant tạo TRƯỚC thay đổi này, sau deploy → `product_id` nullable; importer insert NULL `product_id` thành công (không crash). Postgres lane xanh.

---

### M5 — PK line-level: đừng để file đơn-nhiều-dòng bị skip nguyên bảng
**Bằng chứng:** `commerce_logistics/import_meta.yml` (`fact_sales`) và `mechanical_manufacturing/import_meta.yml` (`fact_sales_order`) gom PK `["order_id","sku","customer_code"]` → `"order_id"`. Hai bảng này **order-line-level** (1 đơn nhiều dòng SKU). Consumer: `excel_schema_import.py:951-976` (dup business-key → **demote cả bảng**, comment dòng 968 *"entire table is skipped"*) và `import_inspector.py:289-304` (dup → **BLOCK** `duplicate_pk`). → file đơn-nhiều-dòng **bình thường** giờ bị coi là trùng khóa → **skip/blocked nguyên bảng**.

**Chẩn đoán (đừng chỉ revert):** PK composite gốc `(order_id, sku)` **vốn ĐÚNG** cho grain line-level — 2 dòng khác SKU không đụng nhau. Lỗi gốc dev đang chữa là `missing_key` (sku/customer_code thành optional cho partial import → vắng → committable-gate `excel_schema_import.py:904` fail). Tách 2 nhu cầu:
- **Khóa bắt-buộc-để-commit** = `order_id` (cho phép partial import khi vắng sku).
- **Grain kiểm trùng** = `order_id (+ sku/line khi có)` — đừng flag trùng khi các dòng khác SKU.

**Chọn 1 hướng (theo AC):**
- (A) committable-gate chỉ cần `order_id`; còn dup-check dùng **toàn bộ key columns hiện diện** (order_id + sku…), không gom về order_id.
- (B) **không** chạy dup-business-key BLOCK trên **fact line-level** (surrogate `id` lo lưu trữ); dup-check chỉ áp cho **dim master** (dim_product.sku phải unique).

**AC:** file sales đơn-nhiều-dòng (cùng order_id, khác sku) → **import đủ mọi dòng** (không skip nguyên bảng, không mất dòng âm thầm — `SUM(revenue)` = đúng tổng của file). Dim master trùng khóa thật vẫn **BLOCK**.

---

### M6 — Cổng quy trình (bắt buộc, không partial — §5b.4)
- **Postgres lane** (đụng SQL builder + DDL + importer):
  ```
  docker compose up -d postgres
  DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai .venv/bin/pytest tests/backend -m postgres -q
  ```
- **Schema sync** (đổi DDL): `.venv/bin/python scripts/check_schema_sync.py --all`
- **Test mới (Nguyên tắc 4 — viết test tái hiện rồi mới sửa):** mỗi M1/M2/M3/M5 ≥1 regression test. Tối thiểu:
  - M1: bảng có ô phi số trong cột đo → bị skip + issue (không có dòng 0 lọt DB).
  - M2: org thiếu cogs → kết quả không có `gross_margin_pct`/không 100%.
  - M3: 3 case ở AC, **qua `/query/stream`**.
  - M5: file đơn-nhiều-dòng import đủ; dim trùng vẫn block.
- **Cache:** dev đã bump `sql-v56-nonheavy-template-routing`. M3 đổi semantics → **bump tiếp** `sql-v57-*`.
- **Heavy không hồi quy:** `.venv/bin/python scripts/verify_demo_9q_local.py` → 9/9 (chạy xong `git restore *.json`).

---

## 3. Cổng verify (phải XANH trước khi báo)

```bash
cd ptsc-chat-data
.venv/bin/pytest tests/backend -q                       # FULL, không filter — báo số thật (§5b.5)
docker compose up -d postgres && \
  DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai .venv/bin/pytest tests/backend -m postgres -q
.venv/bin/python scripts/verify_demo_9q_local.py        # 9/9 heavy; git restore *.json sau khi chạy
.venv/bin/python scripts/check_schema_sync.py --all
.venv/bin/python scripts/eval_sql_accuracy.py --strict  # non-heavy deterministic_rate không tụt
cd frontend && npm run test:run && npx tsc --noEmit
```

## 4. Ngoài phạm vi (đừng làm)
- Không refactor tổng importer / metric registry; chỉ sửa điểm phạm nguyên tắc.
- Không đụng path heavy_industry (không hồi quy demo 9q).
- Không dựng thẻ năng lực 2 cột đầy đủ (Vấn đề 3) — chỉ trả `capability_gap` + FE hiện gọn.
- Không đụng Stripe; không reseed demo DB; branding generic ORCA.

## 5. Nghiệm thu (§5b.3 — report PHẢI kèm SHA)
Báo theo format:
```
M1 _number ingest-guard:     commit <SHA>
M2 margin lock:              commit <SHA>
M3 planner coverage guard:   commit <SHA>  (gồm test /query/stream)
M4 product_id migration:     commit <SHA>
M5 line-level PK:            commit <SHA>
M6 cache bump + tests:       commit <SHA>
Verified: pytest -q → <N> pass/<M> skip · postgres lane → <N> · demo 9q → 9/9 · schema sync → clean · fe → <N> pass · tsc clean
```
Push lên `sprint/partial-import-capability`, báo SHA nhánh. **CTO chạy lại full gate (incl. Postgres lane) + verify từng SHA** trước khi quyết merge v7. Không SHA = chưa done.
