# Brief: Mechanical pilot prep — onboarding + Q&A experience (5–10 công ty cơ khí/sản xuất)

> **Loại:** Brief thực thi cho dev. CTO + founder đã chốt hướng. Dev làm **đúng phạm vi**, không tự mở rộng.
> **Nhánh đích:** tạo `sprint/mechanical-pilot-prep-2026-06-04`, **base off `sprint/partial-import-capability` HEAD (`e03036a`)** — KHÔNG base v7, KHÔNG push v7. (Phụ thuộc AI-import + M3 guard + schema của partial-import; CTO sẽ điều phối thứ tự merge v7.)
> **Bối cảnh pilot:** 5–10 công ty cơ khí chế tạo / sản xuất. **Phần lớn KHÔNG có ERP/MES — chỉ có Excel/Google Sheet tự chế.** ⇒ onboarding (AI-import + template) là ấn tượng đầu, quyết go/no.
> **Cascade points:** schema.sql → `SCHEMA_DDL`/`ALLOWED_TABLES` ([semantic.py](../backend/semantic.py)) → metrics.yml → deterministic builders ([planner_sql_nonheavy.py](../backend/planner_sql_nonheavy.py)) → `TEMPLATE_KPI_KEYWORDS` ([planner_intent.py](../backend/planner_intent.py)) → few-shot/eval → `CACHE_KEY_VERSION`. Đổi 1 mắt xích phải đồng bộ cả chuỗi + `scripts/check_schema_sync.py --all`.
> **Constraints:** generic **ORCA** (không PTSC); **không** đụng Stripe; **không** reseed `ptsc_demo.db`; **không** bật web-search/firecrawl; **không** đụng template heavy/commerce/real_estate (trừ `_shared`); **không** `--no-verify`/amend/force-push.
> **Ngày:** 2026-06-04 · **Reviewer:** CTO

---

## 0. GUARDRAILS — bài học từ sprint partial-import (đọc trước, đừng lặp lại)

1. **Cột optional thiếu data → `capability_gap`, KHÔNG bao giờ silent 0/NULL.** Cột đo (measure) gặp giá trị phi số → skip cả bảng + issue (guard M1 ở `excel_schema_import`). KPI thiếu cột nguồn → khóa, không tính bừa (M2). Đây là moat "không bao giờ số sai".
2. **Mọi short-circuit result (gap/clarification) PHẢI dùng full run_pipeline result-shape** (question, sql, columns, rows, entity_resolutions, data_gap, …). Dict thiếu key → handler `/api/query[/stream]` raise KeyError 500. Render message qua kênh `data_gap` sẵn có (`_build_missing_data_insight`). Xem `_build_capability_gap_response` ([sql_engine.py](../backend/sql_engine.py)).
3. **Test KHÔNG được monkeypatch `metric_registry.get_current_org_template`** — `planner_sql*` import nó **by-value** → patch không tới builder + rò binding vĩnh viễn. Set template bằng `request_context_scope(RequestContext(org_id=template))` (đọc live).
4. **Migration cột mới phải tới được tenant CŨ trên prod** (không chỉ provision mới): pattern M4 = Postgres init script + `tenant_provisioner.apply_postgres_tenant_patches()` (startup, idempotent DO-block qua `public` + `org_*`) + bước marker SQLite. Xem `018_product_id_nullable.sql` + `apply_postgres_tenant_patches`.
5. **Đụng SQL builder/schema → BẮT BUỘC chạy Postgres lane** (`pytest -m postgres`). Suite mặc định SQLite giấu lỗi Postgres-only.
6. **Bump `CACHE_KEY_VERSION`** mỗi khi đổi semantics SQL/KPI/prompt.

---

## WI-1 — AI-import polish cho mechanical (onboarding)

**Mục tiêu:** file Excel/Sheet tự chế của xưởng (header viết tắt tiếng Việt, lý do free-text, nhiều sheet) import mượt, first-pass mapping cao, chi phí LLM kiểm soát.

### 1a. Mapping hints riêng cho mechanical (2 tầng)
- **Tầng deterministic (chính):** bộ matcher candidate-column của importer hiện ưu tiên match tên cột. Bổ sung **alias tiếng Việt viết tắt → target column** cho mechanical, ví dụ: `SL`/`số lượng`→`actual_qty`, `KH`/`kế hoạch`→`planned_qty`, `phế`/`lỗi`/`hỏng`→`defect_qty`, `TG dừng`/`dừng máy`→`downtime_minutes`, `ca`→`shift`, `máy`/`mã máy`→`machine_code`, `ngày`→`run_date`/`incident_date`, `đơn giá`→`unit_price`, `thành tiền`→`revenue`, `giá vốn`→`cogs`. Đặt nguồn alias ở chỗ build candidate (đừng hardcode rải rác — gom 1 map per-template, có thể đọc từ `import_meta.yml` hoặc 1 file `column_aliases.yml` per template).
- **Tầng LLM (resolve ambiguity):** thêm ví dụ mechanical vào `IMPORT_SCHEMA_MAPPING_FEWSHOT` ([prompts/import_mapping.py](../backend/prompts/import_mapping.py)) — vài cặp (header lộn xộn → candidate đúng). Giữ nguyên luật: LLM **chỉ chọn trong candidate backend cấp**, không tạo cột mới. **Bump `IMPORT_SCHEMA_MAPPING_PROMPT_VERSION`.**

### 1b. Phân loại `reason_code` từ free-text tiếng Việt
- Xưởng ghi lý do dừng máy tự do: "kẹt phôi", "mòn dao", "mất điện", "đổi khuôn", "bảo trì"… Cột enum `fact_downtime.reason_code` (mechanical/electrical/tooling/material/changeover/planned_pm).
- Thêm **classifier deterministic** (keyword map VN → enum) trong importer mechanical ([data_uploader.py](../backend/data_uploader.py) `_import_mechanical_mfg_tables`): mòn dao/dao/tool→`tooling`, kẹt phôi/thiếu vật tư/phôi→`material`, mất điện/điện/CB→`electrical`, hỏng cơ/gãy/kẹt cơ→`mechanical`, đổi khuôn/setup/changeover→`changeover`, bảo trì/PM/định kỳ→`planned_pm`. Không khớp → giữ `reason_desc` gốc + `reason_code='unknown'` (đúng default partial-import, KHÔNG bịa).
- Giữ luôn `reason_desc` (free-text gốc) để không mất thông tin.

### 1c. Excel template mechanical sạch + đường tải
- Làm `templates/mechanical_manufacturing/excel_template.xlsx` **sạch, đúng cột, có 1-2 dòng ví dụ + sheet hướng dẫn tiếng Việt** (mỗi fact 1 sheet: production_run, downtime, machine, product, sales_order…). Đây là đường onboarding RẺ NHẤT cho công ty chịu khó điền.
- FE: nút **"Tải template mẫu"** trong SetupWizard bước upload (nếu chưa có endpoint trả template, thêm `GET /api/templates/{slug}/excel-template`).

### 1d. Cache mapping plan (chi phí LLM)
- Store `import_mapping_plans` đã có (migration `016`). **Verify**: import lần 2 của cùng tenant/cùng chữ ký file/header → tái dùng plan đã lưu, KHÔNG gọi LLM lại. Nếu chưa wire → wire (key = org + template + header-signature). Báo rõ trạng thái hiện tại trong report.

**AC WI-1:**
- File mechanical bẩn (header VN viết tắt + lý do free-text) → first-pass mapping ≥ phần lớn cột đúng (đo bằng 1 file fixture realistic); `reason_code` được phân loại đúng (test keyword map); không khớp → 'unknown' (không bịa).
- Import lần 2 cùng file → 0 lần gọi LLM mapping (cache hit) — chứng minh bằng log/counter.
- Nút tải template hoạt động; template mở ra đúng cột.
- Test: classifier reason_code; cache-hit reuse; mapping alias matcher.

---

## WI-2 — Data model P0 + P1 (mở khóa OTD, quality, reliability)

> Triết lý partial-import: thêm cột/bảng **optional, nullable** → có data thì mở khóa, không có → capability_gap (guard M3), KHÔNG crash. Nên thêm "tham" mà ít rủi ro.

### P0 — `actual_ship_date` (mở khóa OTD — KPI xương sống xưởng)
- `fact_sales_order`: thêm `actual_ship_date TEXT` (nullable). Đã có `promised_date` + `status`; chỉ thiếu vế "giao thực".
- Mở khóa: **OTD % = đơn giao ≤ promised / tổng đơn giao**, **lead-time thực = actual_ship_date − order_date**, **đơn trễ theo khách/sản phẩm**.

### P1 — quality + reliability
- **P1a `fact_production_run.defect_reason TEXT`** (nullable) → defect Pareto theo nguyên nhân (hiện chỉ có `defect_qty` là số, không biết lý do). Phân loại từ free-text như 1b (nguyên nhân lỗi VN → nhóm).
- **P1b MTBF/MTTR — KHÔNG cần bảng mới**: suy ra từ `fact_downtime` (số sự cố unplanned, tổng duration) + `run_time_minutes`. Chỉ cần KPI + builder (WI-3). MTBF = tổng run_time / số lần dừng unplanned; MTTR = tổng duration / số lần dừng.

### KPI mới trong `metrics.yml` (đúng format hiện có: formula sql + source_tables + aliases VN + approval_status)
`otd_pct`, `order_lead_time_days` (actual), `late_order_rate`, `defect_by_reason` (Pareto), `mtbf_hours`, `mttr_hours`. Aliases tiếng Việt: "giao hàng đúng hạn", "đúng hẹn", "lead time", "đơn trễ", "nguyên nhân lỗi", "thời gian giữa hỏng hóc"/"độ tin cậy máy", "thời gian sửa chữa".

### Cascade BẮT BUỘC cho mỗi cột/bảng thêm
- `schema.sql` (nullable) → `SCHEMA_DDL` + `SCHEMA_COLUMNS` trong [semantic.py](../backend/semantic.py) → `scripts/check_schema_sync.py --all` xanh.
- `data_contract.py` (cột `required=False`) + `import_meta.yml` + importer ([data_uploader.py](../backend/data_uploader.py)).
- **Migration tới tenant cũ** (pattern M4): Postgres init script kế tiếp (`019_*`/`020_*`) + mở rộng `apply_postgres_tenant_patches()` (idempotent, `ADD COLUMN IF NOT EXISTS`) + bước SQLite kế tiếp (marker hoặc rebuild).
- **Bump `CACHE_KEY_VERSION`.**

**AC WI-2:**
- Cột mới nullable; partial import KHÔNG có chúng → query OTD/defect-reason ra **capability_gap** (full-shape, message qua data_gap), KHÔNG crash, KHÔNG số sai.
- `check_schema_sync --all` xanh; Postgres lane xanh; migration áp được lên tenant tạo trước thay đổi (test như M4).
- KPI mới `approval_status: approved`, có aliases VN, source_tables đúng.

---

## WI-3 — Few-shot 12→~40 + deterministic builders (OTD / MTBF-MTTR / defect-Pareto)

### Builders mới trong [planner_sql_nonheavy.py](../backend/planner_sql_nonheavy.py)
- `_mechanical_otd` (OTD %, late-order, lead-time thực — cần `actual_ship_date` P0).
- `_mechanical_mtbf_mttr` (từ `fact_downtime` + run_time).
- `_mechanical_defect_pareto` (defect theo `defect_reason` — P1a).
- Route qua planner: thêm pattern vào `TEMPLATE_KPI_KEYWORDS["mechanical_manufacturing"]` ([planner_intent.py](../backend/planner_intent.py)) cho otd/giao-đúng-hạn, mtbf/mttr/độ-tin-cậy, nguyên-nhân-lỗi/defect-pareto.
- **Postgres-safe**: viết `ROUND(expr, n)` thường (`_adapt_sql` tự cast), date-cast cho cột TEXT (`::date`/`date()`), pre-aggregate trước join nếu có installment-style. Chạy Postgres lane.

### Few-shot 12 → ~40 ([few_shot_examples.jsonl](../templates/mechanical_manufacturing/few_shot_examples.jsonl))
Phủ: OEE biến thể, downtime Pareto, MTBF/MTTR, quality/defect theo nguyên nhân, OTD/lead-time/đơn trễ, capacity utilization, so sánh đa máy/đa chuyền, kỳ-trên-kỳ, top khách + concentration, AR aging, câu "tại sao/nguyên nhân". Tham chiếu [docs/template-enrichment/few-shot-corpus.md](template-enrichment/few-shot-corpus.md) cho format/tone.

### Eval + gate
- `eval_golden_set.jsonl` mechanical: 17 → ~25, gồm các metric mới (expected SQL trỏ đúng bảng).
- Gate `tests/backend/test_nonheavy_core_coverage.py`: thêm câu mechanical mới vào bộ deterministic; **mechanical deterministic_rate không tụt**.

**AC WI-3:**
- Câu OTD/MTBF/defect-Pareto → route **deterministic**, SQL qua validator; với tenant thiếu cột P0/P1 → capability_gap (không phải lỗi).
- `eval_sql_accuracy.py --strict` ALL PASS, mechanical deterministic_rate ≥ hiện tại.
- Postgres lane: builders mới chạy trên tenant mechanical thật.

---

## WI-4 — Org-memory glossary (admin sửa/xóa được) + personas (sâu thật)

### 4a. Seed glossary mechanical — ADMIN-EDITABLE (yêu cầu founder)
- Seed bộ alias/glossary mặc định cho tenant mechanical vào [org_memory_store.py](../backend/org_memory_store.py) khi provision (hoặc lần đầu vào workspace). Thuật ngữ shop-floor VN → canonical: "phế phẩm/hàng lỗi/hàng hỏng"→`defect_qty`, "dừng máy/sự cố/ngừng"→downtime, "ca/kíp"→shift, "chuyền/dây chuyền"→`production_line`, "OEE/hiệu suất thiết bị", "đúng hẹn/đúng hạn"→OTD, "tồn/tồn kho"→inventory, mẫu mã máy.
- **BẮT BUỘC (founder chốt):** entry seed phải **admin sửa/xóa được như entry tự tạo** qua CRUD `/api/org-memory` hiện có. Tag `source="template_seed"` chỉ để truy vết — **KHÔNG khóa, KHÔNG chặn delete**. Verify: admin xóa 1 entry seed → biến mất + không tự seed lại đè (chỉ seed lần đầu / khi store rỗng cho key đó).
- Verify luồng inject: entry **approved** chảy vào `planner_intent.detect_kpis` + `mdm` + insight theo cơ chế org-memory hiện có (**fail-open** trên hot path — không bao giờ chặn planner).

### 4b. Personas — DEEPEN, "insightful thực sự" (yêu cầu founder)
Hiện có 8 persona C-suite ([personas.yml](../templates/mechanical_manufacturing/personas.yml), cấu trúc tốt: focus/narrative_style/default_period/default_metrics) nhưng thiên C-suite chung chung. Yêu cầu:
- **Thêm ≥3 role shop-floor đặc thù cơ khí** (đang thiếu): **Quản đốc xưởng** (máy/ca/sự cố hôm nay-tuần này, root-cause cấp xưởng), **Trưởng QA/QC** (defect Pareto, first-pass-yield, chi phí chất lượng, lô/máy gây lỗi), **Trưởng Kế hoạch sản xuất** (bám kế hoạch vs thực tế, capacity, OTD, nghẽn chuyền).
- **Mỗi persona phải khác nhau THỰC SỰ**, không copy-paste: khác (i) bộ KPI ưu tiên, (ii) horizon thời gian, (iii) bối cảnh quyết định, (iv) giọng kể, (v) **≥1 ví dụ insight mẫu** trên cùng 1 dataset cho thấy lens khác nhau.
- **Luật khóa (không vi phạm):** persona **chỉ** điều biến narrative/tone — **KHÔNG đổi SQL, KHÔNG đổi số, KHÔNG đổi period/filter ngoài payload**.

**AC WI-4:**
- Glossary seed xuất hiện trong workspace mechanical; admin **sửa được + xóa được** qua UI/CRUD; xóa xong không bị seed lại đè; entry approved tác động đúng vào planner (test).
- ≥11 personas mechanical; reviewer (CTO) nhìn cùng 1 kết quả thấy **lens khác biệt rõ** giữa Quản đốc / Giám đốc SX / QA / CEO (không chỉ đổi tone). Test: persona scope chỉ đổi narrative, SQL/rows bất biến (regression chống persona rò vào SQL).

---

## Cổng verify (BẮT BUỘC xanh trước khi báo — full, không partial)
```bash
cd ptsc-chat-data
.venv/bin/pytest tests/backend -q                       # full SQLite
docker compose up -d postgres && \
  DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai .venv/bin/pytest tests/backend -m postgres -q
.venv/bin/python scripts/check_schema_sync.py --all     # schema mới đồng bộ
.venv/bin/python scripts/verify_demo_9q_local.py        # 9/9 heavy KHÔNG hồi quy; git restore *.json
.venv/bin/python scripts/eval_sql_accuracy.py --strict  # mechanical deterministic_rate ≥ cũ, các template khác không tụt
cd frontend && npm run test:run && npx tsc --noEmit      # nếu đụng FE (nút tải template)
```
+ Test mới cho từng WI (reason-code classifier, cache-hit, OTD/MTBF/defect builders, capability_gap cột thiếu, glossary admin CRUD, persona-không-rò-SQL). **Báo cáo PHẢI kèm SHA từng WI + số test thật** (§5b.3/5b.5).

## Ngoài phạm vi (đừng làm)
- P2 data (procurement/`fact_purchase_order`, labor/shift-cost) — **hoãn** tới khi pilot thật yêu cầu.
- Web-search / Firecrawl — giữ flag OFF.
- Không đụng Stripe / heavy / commerce / real_estate (trừ `_shared`). Không reseed demo DB.

## Thứ tự đề xuất
**WI-2 (data)** → **WI-3 (builders/few-shot cần cột P0/P1)** → **WI-1 (import polish, độc lập)** ∥ **WI-4 (glossary/personas, độc lập)**. WI-1 và WI-4 có thể chạy song song với WI-2/3.

## Nghiệm thu
Push lên `sprint/mechanical-pilot-prep-2026-06-04`, báo SHA từng WI + output các cổng verify. **CTO chạy lại full gate (incl. Postgres lane) + dry-run mechanical end-to-end** (file Excel xưởng thật/realistic → import → hỏi bộ câu pilot) trước khi quyết merge. Không SHA / không Postgres lane = chưa done.
