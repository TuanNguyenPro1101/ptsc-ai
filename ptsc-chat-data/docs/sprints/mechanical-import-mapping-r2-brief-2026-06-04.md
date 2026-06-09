# Brief: Mechanical import-mapping R2 — onboarding file thật (WI-1 round 2)

> **Loại:** Brief thực thi cho dev. CTO chốt sau khi chạy **e2e live**. Dev làm đúng phạm vi.
> **Nhánh đích:** tạo `sprint/mech-import-mapping-r2-2026-06-04`, **base off `sprint/mechanical-pilot-prep-2026-06-04` HEAD (`256f48a`)** — KHÔNG base/push v7.
> **Vì sao gấp:** e2e với file xưởng realistic → **chỉ 2/6 sheet import được** ⇒ OTD/defect/MTBF **không chạm tới được qua onboarding thật**. Builder đúng (đã verify trên tenant Postgres seed ở lane) nhưng khách **không nhập nổi data vào**. Onboarding = ấn tượng đầu, quyết go/no của pilot.
> **Cascade:** candidate-generation + alias ([excel_schema_import.py](../backend/agents/excel_schema_import.py), [import_specs.py](../backend/import_specs.py), `import_meta.yml`) → data_contract → importer ([data_uploader.py](../backend/data_uploader.py)). Mapping là **onboarding-critical**, không phải cosmetic.
> **Constraints:** generic ORCA; không Stripe; không reseed demo; không web-search/firecrawl; §0 guardrails của brief mechanical-pilot-prep vẫn áp (no silent-number; gap full-shape; no by-value monkeypatch leak; migration M4; Postgres lane; bump cache nếu đổi SQL/KPI). Không `--no-verify`/amend/force-push.
> **Ngày:** 2026-06-04 · **Reviewer:** CTO

---

## 0. Bằng chứng e2e (đây là fix-target, đừng đoán lại)

File `scripts/test_data/co_khi_dai_phat_t3.xlsx` (CTO dựng, 6 sheet, header VN viết tắt, lý do free-text). Import qua HTTP thật (`/import-preview` rồi `/import-ai-map`) → **2/6 sheet committable** (dim_customer, fact_downtime). 4 sheet hỏng, nguyên nhân CHÍNH XÁC theo từng cột:

| Sheet → table | Cột thiếu (required) | Nguyên nhân chính xác |
|---|---|---|
| dim_machine | `production_line` | "Chuyền"→None (không có alias) |
| **dim_product** | `product_name`, `unit_cost` | **"Tên SP"→`sku` conf 1.0 (MIS-MAP, che product_name)**; "Giá vốn"→unit_cost trượt |
| fact_production_run | `run_id` | "Mã lệnh"→None (không có alias) |
| fact_sales_order | `revenue`, `cogs` | mechanical bắt buộc revenue/cogs là CỘT; file chỉ có qty + đơn giá (commerce thì TỰ TÍNH) |

**Table-matching ĐÚNG cả 6 sheet** (sheet→table confidence ≥0.79). Lỗi nằm 100% ở **column mapping**.

**2 sự thật cứng về AI mapping:**
1. `/import-ai-map` chạy **1.7s, log không có call LLM** → AI **không resolve** cột mơ hồ. Prompt import-mapping chỉ cho LLM **chọn trong candidate backend đề xuất** → nếu candidate-generation không đề xuất `run_id` cho "Mã lệnh", **cả deterministic lẫn LLM đều không chọn được**. ⇒ Gốc là **candidate generation**, không phải LLM.
2. **Tier:** `AI_EXCEL_IMPORT_TIERS="growth,business"`. Khách pilot tier thấp (trial/free) **không có AI import** ⇒ **deterministic alias phải tự gánh onboarding**. Không được phụ thuộc AI.

---

## R2.1 — Phủ alias VN (deterministic candidate generation)
Gom alias vào **1 nguồn per-template** (đề xuất file `templates/mechanical_manufacturing/column_aliases.yml` hoặc mở rộng `import_meta.yml`), feed vào candidate-generation. Bổ sung tối thiểu (từ e2e):
- "chuyền" / "dây chuyền" / "line" → `production_line`
- "mã lệnh" / "lệnh sx" / "lệnh sản xuất" / "số lệnh" → `run_id`
- "tên sp" / "tên sản phẩm" / "tên hàng" → `product_name`
- "giá vốn" / "giá thành" → `unit_cost`
- "công suất" / "công suất/giờ" / "năng suất" → `capacity_per_hour`
- "tg chạy" / "thời gian chạy" / "giờ chạy" → `run_time_minutes`
- "tg dừng" / "thời gian dừng" → `downtime_minutes` (đã có? verify)
- "đvt" / "đơn vị" → `unit_of_measure`
- "bắt đầu"/"kết thúc" → `start_time`/`end_time`; "ngày hẹn giao"→`promised_date`; "ngày giao thực"/"ngày giao"→`actual_ship_date`
- Rà thêm header thật phổ biến của xưởng VN (KH/TT/SL/phế/ca…).
**AC:** mỗi alias có unit test (header → đúng target column).

## R2.2 — Sửa MIS-MAP tự tin (precedence/anti-collision) — ƯU TIÊN CAO NHẤT
"Tên SP"→`sku` conf 1.0 là sát thủ: alias/fuzzy của `sku` quá tham, nuốt cả "Tên SP", che `product_name`. Yêu cầu:
- **Luật anti-collision:** header chứa token tên ("tên", "name") **không được** map vào cột id/code (`sku`, `*_code`, `*_id`); ưu tiên cột `*_name`.
- **Không để 1 cột nguồn shadow cột required khác:** nếu đã có cột khác map đúng vào `sku`, thì "Tên SP" phải nhường, rớt sang `product_name`.
- Siết fuzzy của `sku`/code-columns để không match nhầm tên.
**AC:** "Tên SP"→`product_name` (không phải sku); "SKU"→`sku`. Test precedence.

## R2.3 — AI mapping phải THỰC SỰ resolve (khi tier có AI)
- Điều tra `build_preview_payload` (excel_schema_import.py:~794) — điều kiện invoke LLM. Đảm bảo LLM **được hỏi** cho cột `target=None` hoặc confidence < ngưỡng, **và** candidate-generation đề xuất đúng target (LLM chỉ chọn trong candidate).
- Cho phép AI **override** map deterministic sai-mà-tự-tin khi có va chạm (vd "Tên SP"→sku).
**AC:** với org tier có AI, "Mã lệnh"→`run_id` được AI resolve; log có call LLM (không còn 1.7s im lặng). **Nhưng R2.1+R2.2 phải đủ để pass kể cả KHÔNG có AI** (tier thấp).

## R2.4 — fact_sales_order tự tính revenue/cogs (như commerce)
Mechanical `fact_sales_order` đang bắt buộc `revenue`+`cogs` là cột. Làm giống commerce `fact_sales` (fix partial-import trước đó): `revenue`/`cogs` **optional**, importer **tự tính** `revenue = qty×unit_price×(1−discount)`, `cogs = qty×unit_cost` khi cột không có. Cascade: `data_contract.py` (required=False) + importer compute. **Postgres-safe.**
**AC:** file chỉ có qty + đơn giá → fact_sales_order vẫn import + revenue tính đúng; query doanh thu/OTD chạy.

## R2.5 — Gold-standard e2e test (cái này lẽ ra đã chặn được gap)
- Commit fixture `scripts/test_data/co_khi_dai_phat_t3.xlsx` (CTO đã dựng) làm test asset.
- Thêm test integration: import fixture qua `build_preview_payload` + `commit_with_mapping` (deterministic, enable_ai_mapping=False — mô phỏng tier thấp) → assert **≥5/6 sheet committable**, cột mới (`actual_ship_date`,`defect_reason`) land, và builder trả **giá trị biết trước**: **OTD = 4/7 = 57.1%**, **late = 3**, **top defect reason = "mòn dao"**, **unplanned incidents = 5**. Đây là gate vàng cho onboarding file thật.

---

## Cổng verify (BẮT BUỘC xanh, full không partial)
```bash
cd ptsc-chat-data
.venv/bin/pytest tests/backend -q
docker compose up -d postgres && DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai .venv/bin/pytest tests/backend -m postgres -q
.venv/bin/python scripts/check_schema_sync.py --all
.venv/bin/python scripts/eval_sql_accuracy.py --strict     # mechanical deterministic không tụt
.venv/bin/python scripts/verify_demo_9q_local.py           # 9/9 heavy; git restore *.json
cd frontend && npm run test:run && npx tsc --noEmit
```
+ test mới R2.1–R2.5. Báo cáo kèm **SHA từng item + số test thật**. **CTO sẽ chạy lại + dry-run live** (cùng file thật + thêm 1 file biến thể khác) → import ≥5/6 sheet + OTD/defect/MTBF ra số đúng trước khi clear pilot.

## Ngoài phạm vi
- Không đụng builder/KPI/personas/glossary của mechanical-pilot-prep (đã PASS) — round này CHỈ mapping/onboarding + fact_sales_order compute.
- Không bật web-search/firecrawl; không Stripe; không reseed demo.

## Bối cảnh quyết định
Code mechanical-pilot-prep đã **nghiệm thu PASS** (gates xanh, substance sạch) và sẽ merge v7 độc lập. R2 này là **gate CUỐI của onboarding** trước khi bật AI import + đón khách pilot thật — tách rời khỏi việc merge code.
