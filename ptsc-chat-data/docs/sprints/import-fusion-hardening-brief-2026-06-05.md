# Brief: Import-pipeline + Fusion hardening (hậu prod smoke test mechanical Growth-paid)

> **Loại:** Brief thực thi cho dev. CTO đã review báo cáo smoke prod ([docs/audit/prod-growth-paid-smoke-2026-06-05.md](audit/prod-growth-paid-smoke-2026-06-05.md)) **và verify độc lập từng claim trọng yếu trong code** (không nhận nguyên si lời dev). Mỗi item dưới đây có **locus đã xác minh + repro + DoD**. Dev làm **đúng phạm vi** — không tự mở rộng.
> **Nhánh đích:** `sprint/import-fusion-hardening-2026-06-05` (base off `v7-fast-track` HEAD). **KHÔNG push thẳng `v7-fast-track`** (auto-deploy prod) — CTO giữ quyền merge (AGENTS.md §5b.0). Commit theo cluster (§5b.1), không để uncommitted qua đêm (repo nằm trong iCloud, §5b.2).
> **Cascade point:** importer (`data_uploader.py`, `excel_schema_import.py`) + deterministic SQL builder (`planner_sql_nonheavy.py`) + planner intent (`planner_intent.py`) + request routing (`request_intent.py`, `routers/_query_pipeline.py`) + FE (`frontend/src/api.ts`). **Bắt buộc gate:** Postgres lane (`pytest -m postgres`) cho mọi item đụng importer/prod-SQL; **bump `CACHE_KEY_VERSION`** khi đổi planner/SQL semantics; `check_schema_sync.py --all` nếu đụng schema; `check_mojibake.py` (VN UTF-8).
> **Constraints:** KHÔNG đụng Stripe (`billing_webhooks.py`/`stripe_state_machine.py`/`billing.py`); branding generic **ORCA** (không PTSC); **không** `--no-verify`/amend/force-push; **không** reseed `ptsc_demo.db`; **heavy_industry không được hồi quy** (demo 9q giữ 9/9, `verify_demo_9q_local.py`); commit co-author `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`.
> **Ngày:** 2026-06-05 · **Reviewer:** CTO

---

## 0. Bối cảnh + 3 insight thống nhất (đọc trước khi sửa)

Smoke test là **adversarial thật** (messy headers, FK mismatch, multi-file, fusion) — chất lượng cao. Verdict CTO: **lõi "bộ não" của ORCA đang đúng** (planner trung thực, RAG/markitdown DOCX+PDF mạnh, dimension SQL chuẩn). Lỗi **tụ ở 2 bề mặt mới nhất**: **import pipeline** và **fusion wiring**. Ba insight định hướng toàn bộ brief:

1. **Quy luật fan-out doanh thu:** mọi con số doanh thu **đi qua join `fact_production_run`** đều **bị thổi phồng** (×số production run / sản phẩm); doanh thu lấy **thẳng từ `fact_sales_order`** thì đúng. Bằng chứng: 4.5-Q3/Q4 (sales trực tiếp) PASS với total ~839 triệu, nhưng 6.3 (join qua production_run) ra **8,07 tỷ** cho 1 dòng. Đây là class bug nguy hiểm nhất: **số SAI nhìn như thật**.
2. **Phân kỳ SQLite ↔ Postgres:** path xoá dữ liệu khi import dùng `TRUNCATE … CASCADE` trên Postgres (`data_uploader.py:535`) nhưng `DELETE FROM` không-cascade trên SQLite (`:607`). **Test suite SQLite-only KHÔNG bao giờ bắt được** đường mất-dữ-liệu CASCADE — đúng cảnh báo CLAUDE.md. ⇒ P0-3 **bắt buộc** có test ở Postgres lane.
3. **No-data trung thực là TÍNH NĂNG, không phải bug.** Ở mọi case fact rỗng, app trả "không có dữ liệu" thay vì bịa số — đây là thuộc tính an toàn số 1 và nó giữ vững. **Đừng** sửa P2 (UX copy) theo hướng làm app "đoán" số khi thiếu data. Chỉ cải thiện *thông điệp*, không cải thiện *sự im lặng về số*.

---

## 1. CTO verdict (đã verify trong code)

| Hạng | Item | Trạng thái |
|---|---|---|
| ✅ Đúng (giữ) | No-data trung thực toàn bộ · partial-commit framing khớp DoD · RAG DOCX+PDF (5.2/5.3/5.4) · dimension SQL (4.2) · feedback export (7) | Không đụng |
| 🔴 P0 | **multipart multi-file 422** · **fan-out doanh thu (6.3)** · **CASCADE data-loss Postgres** | Blocking |
| 🟠 P1 | merge-aware preview (4.4) · `fact_downtime` dark (#13) · actual-vs-plan→OEE (#12) · fusion+copy PVN (6.2) · AI-map timeout + localhost URL (4.5/#14) | Trong cửa sổ pilot |
| 🟡 P2 | no-data nêu tên bảng · summary dimension-only · source card · warning collapsible · label/insight copy | UX/copy |
| 🎁 Bonus CTO bắt được | fan-out tiềm ẩn builder `_mechanical_lead_time` (818-819) · downtime ≠ merge-awareness (dev gộp nhầm) · thiếu test commit downtime ra dòng | Gộp vào P0-2/P1-2 |

**Hai chỗ chỉnh lại chẩn đoán của dev:** (a) 6.3 là query **LLM sinh**, không phải builder → fix là *thêm builder pre-agg*, không phải "audit builder"; (b) `fact_downtime` (#13) **không phải** merge-awareness (#3) — nó tái hiện ở file-full đơn lẻ nơi dim nằm cùng file.

---

## 2. P0 — BLOCKING (không onboard pilot thật nếu còn)

### P0-1 — Multipart multi-file upload 422 (Phase 2A)
**Locus:** `backend/routers/orgs.py:644-645` (import-preview), `:697-698` (import-ai-map), `:780-781` (import) — cả 3 khai báo `files: list[UploadFile] | None = File(None)`. FE `frontend/src/api.ts:912`: file đơn → field `'file'`; **nhiều file → append lặp field `'files'`**.
**Repro:** POST `/api/orgs/current/data/import-preview` với ≥2 file → **422** `{"type":"list_type","loc":["body","files"],"msg":"Input should be a valid list"}` (input là **một** file object thay vì list).
**Root cause (đã xác minh):** `Optional[list[UploadFile]]` (tức `list[UploadFile] | None`) + default `File(None)` là footgun kinh điển của FastAPI/Starlette — multipart lặp field không coerce được vào list khi có `| None`. Endpoint **đã** hỗ trợ cả `file` lẫn `files` qua `_coerce_upload_list` (`orgs.py:126-144`), nên KHÔNG cần "manual multipart parsing" như dev đề xuất — fix nhỏ hơn nhiều.
**Fix:** bỏ `| None`, đổi `files: list[UploadFile] = File(default_factory=list)` (giữ `file: UploadFile | None = File(None)` cho single). Nếu version FastAPI vẫn khó tính → nhận `request: Request` rồi `(await request.form()).getlist("files")`. **Áp dụng cả 3 route.**
**DoD:**
- Regression test **đi qua route thật** (FastAPI `TestClient`, KHÔNG chỉ unit `_coerce_upload_list`): POST multipart với 2 file lặp field `files` → **200**, payload materialize **đủ 2 file**; POST 1 file field `file` → vẫn 200; POST 3 file → 200.
- Smoke lại 2A trên local mac (3 file clean) → preview ra block/warn hợp lý, không 422.

### P0-2 — Fan-out doanh thu qua `fact_production_run` (Phase 6.3 + bonus 818-819)
**Locus:**
- **LLM-path (6.3):** query `SELECT m.machine_name, p.product_name, SUM(o.revenue) … JOIN fact_production_run … JOIN fact_sales_order` — **KHÔNG có** trong builder deterministic (grep `SUM(o.` + alias `m`/`o` trong `planner_sql_nonheavy.py` = rỗng). Planner rớt xuống LLM template-aware.
- **Bonus deterministic (dev bỏ sót):** `backend/planner_sql_nonheavy.py:818-819` — `_mechanical_lead_time` nhánh `customer_name`: `JOIN fact_sales_order so ON so.product_id = pr.product_id` làm fan-out `AVG(lead_time)` + `COUNT(pr.id) AS run_count`.
**Repro:** "Dựa trên dữ liệu doanh thu SKU và SOP bảo trì CNC, ORCA nên ưu tiên kiểm soát sản phẩm/máy nào…" → bảng có dòng **8,07 tỷ** (Assembly Cell 01 / Motor mount) trong khi total doanh thu thật toàn workspace < 1 tỷ (4.5-Q4: 839 triệu).
**Root cause:** join `fact_sales_order` vào `fact_production_run` theo `product_id` → mỗi sales order nhân với số production run của cùng product → `SUM(revenue)` ×N.
**Fix:**
- Thêm **deterministic builder** cho intent "doanh thu theo máy / máy×sản phẩm theo doanh thu-rủi ro": **pre-aggregate sales per product TRƯỚC** rồi mới join sang production/machine (mirror pattern `_build_business_unit_comparison_sql` trong `planner.py` — đã ghi trong CLAUDE.md "pre-aggregate billing per contract before joining"). Grain controlled: revenue từ subquery `SELECT product_id, SUM(revenue) FROM fact_sales_order GROUP BY product_id`, KHÔNG để revenue chạy qua bảng production.
- Sửa `_mechanical_lead_time` 818-819: bỏ join sales (lead time per customer không nên đi qua sales fan-out) — hoặc pre-agg `run` per product trước khi map customer. Nếu mapping product→customer vốn đa trị (1 product bán nhiều khách) → trả lock-reason thay vì số méo.
- Bump `CACHE_KEY_VERSION` (đổi SQL semantics).
**DoD:**
- Eval regression: với dataset full workbook, tổng doanh thu của **mọi** truy vấn machine/product **== `SELECT SUM(revenue) FROM fact_sales_order`** (sai số 0). Test phải **FAIL trước fix** (ghi lại số 8,07 tỷ) **PASS sau**.
- Unit cho builder mới: assert SQL không chứa pattern `fact_sales_order … JOIN fact_production_run` với `SUM(revenue)` ở cùng grain.
- Chạy Postgres lane (builder mới chạy prod).

### P0-3 — Mất dữ liệu CASCADE chỉ trên Postgres (CTO phát hiện — black-box không thấy)
**Locus:** `backend/data_uploader.py:533-535` — `pg_conn.execute(f"TRUNCATE TABLE {truncate_targets} RESTART IDENTITY CASCADE")` chỉ truncate `tables_to_copy` (= `tables_to_replace ∩ runtime tables`, `:526-530`). Đường SQLite `:600-607` dùng `DELETE FROM` **không** cascade.
**Repro (BẮT BUỘC Postgres lane):** (1) import full workbook (dims+facts) → đủ rows; (2) re-import **chỉ 1 file master** (vd `dim_product`) → `tables_to_replace={dim_product}` → `TRUNCATE dim_product … CASCADE` **xoá luôn** `fact_sales_order`/`fact_inventory_on_hand`/`fact_production_run` (FK `product_id`) + `dim_bom` (FK `sku`), nhưng các bảng đó **không** trong `tables_to_copy` → **không được copy lại** → fact bốc hơi. Đây là luồng "sửa lại danh mục sản phẩm rồi upload lại" — hoàn toàn bình thường với user.
**Root cause:** `CASCADE` truncate lan sang bảng phụ thuộc không nằm trong tập re-copy. SQLite-only test không tái hiện được (no cascade).
**Fix (chọn 1, ưu tiên a):**
- (a) Bỏ `CASCADE`; truncate/delete **đúng** `tables_to_copy` theo thứ tự con→cha (tái dùng `_MECHANICAL_MFG_RUNTIME_DELETE_TABLES` / `_DELETE_ORDER`). Nếu một dim bị truncate mà còn fact tham chiếu → để FK constraint báo lỗi *fail-loud* thay vì cascade-xoá *âm thầm*.
- (b) Nếu giữ replace-per-table: khi `tables_to_replace` chứa 1 dim, **bắt buộc** các fact phụ thuộc cũng phải nằm trong tập (else block commit với thông điệp rõ "re-import dim X sẽ ảnh hưởng fact Y/Z — hãy import kèm hoặc xác nhận").
**DoD:** test `@pytest.mark.postgres`: full import → dim-only re-import → assert **row count các fact KHÔNG đổi**. Test **FAIL trước fix, PASS sau**. (Đây là DoD quan trọng nhất của cả brief — nó chốt một đường hỏng dữ liệu prod.)

---

## 3. P1 — fix trong cửa sổ pilot

### P1-1 — Preview committability phải merge-aware với workspace (Phase 4.4)
**Locus:** `backend/agents/excel_schema_import.py` — hàm tính `committable_tables` (`:1166-1327`); discard tại `:1255` (`empty_required_values`) và các check FK trước đó. `build_preview_payload` (`:1509`) hiện **không** nhận dim hiện hữu. Route `orgs.py:642` không đọc dim từ DB. Commit-gate ở `orgs.py:815-818` chặn theo `committable_tables_count`.
**Repro:** import file master (dims) → commit OK → import file operations-only → preview báo "dim_machine: no real rows in current upload", "MC-CNC-01 not found in dim_machine.machine_code", ~213 dòng skip → facts **không bao giờ vào** dù dim đã có sẵn trong workspace.
**Root cause (đã xác minh + chỉnh lại dev):** preview validate FK **chỉ trên file** (không có conn tới tenant DB) → fact bị loại khỏi `committable_tables` → loại khỏi `tables_to_replace` → không copy. **Lưu ý:** commit-time FK resolver **đã** đọc dim từ DB (`data_uploader.py:1284-1290`) — nên fix nằm ở **preview gate**, KHÔNG phải "viết lại toàn bộ FK validation" như dev nói.
**Fix:** `build_preview_payload` nhận thêm `existing_dimension_keys: dict[table → set[business_key]]` (route fetch qua connector trước khi gọi); FK-committability check validate trên **union(dims trong file, dims trong workspace)**. Fail-open: đọc workspace lỗi → coi như rỗng (không chặn thêm).
**DoD:** test — seed workspace có `dim_machine`/`dim_product`/`dim_customer`, rồi preview file operations-only → `fact_production_run`/`fact_downtime`/`fact_inventory_on_hand` **committable**, commit → query "downtime/sản lượng" ra **dòng thật**. (Chạy cả SQLite + Postgres lane.)

### P1-2 — `fact_downtime` không bao giờ query được (Phase 4.5/#13) — bug RIÊNG, không phải merge-awareness
**Locus:** filter required-col `excel_schema_import.py:1243-1262` (drop dòng thiếu required → nếu 0 dòng sống thì discard cả bảng `empty_required_values`); FK-drop commit `data_uploader.py:1342-1346` (`machine_id is None` → `continue`); aliases **đã có** (`excel_schema_import.py:58` mc→machine_code, `:99` ngay su co→incident_date, `:107` stop min→duration_minutes, `:129` table-alias downtime). `_require` (`data_uploader.py:157`) **raise** (abort cả txn) — nên downtime drop là qua FK-`continue`, không phải raise.
**Repro:** full workbook (có sheet downtime) → import → "Máy nào có downtime nhiều nhất tháng 5/2026?" → **no data**, TRONG KHI `fact_production_run` lại có (4.5-Q2 ra OEE 0.53 từ `fact_production_run`). Cả hai key trên `machine_code` ⇒ khác biệt là downtime-specific.
**Root cause (giả thuyết đã thu hẹp):** cột nguồn của downtime (`incident_date` và/hoặc `machine_code`) **không resolve** → required-col filter (`:1243`) drop sạch dòng → bảng discard. Nghi anti-collision: file messy có **một** cột "Ngay" phục vụ cả `run_date` (production) lẫn `incident_date` (downtime); matcher gán cho 1 target → `incident_date` rỗng. (3A xác nhận: "downtime missing machine_code, incident_date, duration_minutes dù alias có sẵn".)
**Fix:** (1) **Điều tra bằng repro** — bật trace để biết *chính xác* cột required nào của `fact_downtime` về rỗng (với cả file messy 04 lẫn file full 10). (2) Cho phép **một** cột date nguồn thoả **cả** `run_date` lẫn `incident_date` khi sheet map sang target downtime (không để anti-collision triệt tiêu). (3) Nếu machine_code downtime tham chiếu máy chưa có trong dim → để lộ rõ ("downtime tham chiếu máy X chưa có trong danh mục máy"), không skip âm thầm.
**DoD (lấp test-gap):** **thêm regression test mới** import full mechanical workbook → assert `loaded["fact_downtime"] > 0` **VÀ** truy vấn downtime ra ≥1 dòng. *Hiện tại CHƯA có test này* — các test downtime đang có chỉ assert **skip-on-bad-data** (`test_partial_import_must_fix.py:101`) hoặc **mapping target** (`test_workspace_import_commit.py:500`), không test commit-ra-dòng. Đây là lý do bug lọt prod.

### P1-3 — "Sản lượng thực tế so với kế hoạch theo máy" route nhầm sang OEE (Phase 4.5/#12)
**Locus:** builder planned-vs-actual **đã tồn tại** nhưng chỉ cho `dimension == "production_line"`: `planner_sql_nonheavy.py:1005-1033` (`_mechanical_production_line`, có `planned_qty`/`actual_qty`/`yield_pct`). Builder machine-dimension hiện chỉ có OEE (`:280-311`) và actual_qty (`:316-332`) — **không có nhánh planned-vs-actual theo máy**. Intent detect ở `planner_intent.py` (`TEMPLATE_KPI_KEYWORDS`).
**Repro:** "Sản lượng thực tế so với kế hoạch theo máy trong tháng 5/2026" → trả **OEE 0,53 theo tháng** (lặp nhãn "hiệu suất thiết bị" 2 lần), nguồn `dim_machine`+`fact_production_run` — sai view.
**Root cause:** dimension=machine_name + cụm "thực tế so với kế hoạch" không có builder/intent riêng → metric rớt về `oee` → builder OEE-theo-máy. (Builder tốt là B3, nhưng nó khóa `production_line`.)
**Fix (rẻ — builder đã có mẫu):** (1) thêm nhánh machine-dimension planned-vs-actual: copy B3 (`:1019-1033`) đổi `m.production_line`→`m.machine_name`, trả `planned_qty`/`actual_qty`/`attainment_pct`(=actual×100/planned)/`variance`. (2) intent: map cụm "thực tế so với kế hoạch"/"so với kế hoạch"/"planned vs actual"/"đạt kế hoạch" → metric `production_output` (KHÔNG để rơi vào `oee`); đảm bảo không nuốt nhầm câu OEE thật. (3) sửa nhãn lặp "hiệu suất thiết bị (hiệu suất thiết bị)". Bump `CACHE_KEY_VERSION`.
**DoD:** regression cho **đúng câu VN này** → SQL chứa `planned_qty`+`actual_qty` GROUP BY machine (không phải OEE-theo-tháng); câu "OEE theo máy" vẫn ra OEE (không hồi quy).

### P1-4 — Fusion không wired cho mechanical + copy fallback PVN cũ (Phase 6.1/6.2/6.3)
**Locus:** `backend/request_intent.py:370-371` (suggested_questions hardcode "Điều khoản bảo lãnh trong hợp đồng PVN…", "Lợi nhuận dự án PVN 2024…") + `:423-424` ("Ở Phase 2, hệ thống chưa ghép SQL + RAG…"). Path `mixed_sql_rag_unsupported` block cứng.
**Repro (6.2):** "Kết hợp top khách hàng theo doanh thu với điều khoản thanh toán trong báo giá, rủi ro…" → trả thông điệp "Phase 2 chưa ghép… tách thành 2 câu" kèm **ví dụ PVN heavy-industry** trên workspace cơ khí. (6.1/6.3: trả lời 1 phía — chỉ RAG hoặc chỉ SQL.)
**Root cause:** intent mixed SQL+RAG bị chặn cứng + copy hardcode theo heavy-industry/PVN, không template-aware.
**✅ QUYẾT ĐỊNH CTO (2026-06-05):** founder **duyệt BẬT SQL+RAG fusion thật cho tier growth/business** (moat premium) — **NHƯNG là một sprint RIÊNG** (decomposition + routing + eval, lớn hơn nhiều). Hiện flag-OFF cho pilot (`ENABLE_QUERY_DECOMPOSITION=False`, `ENABLE_SEMANTIC_SQL_CACHE=False` per CLAUDE.md). ⇒ **Trong brief này P1-4 = CHỈ SỬA COPY** (vẫn bắt buộc: prod đang lộ "PVN/Phase 2" cho khách cơ khí — phải dứt ngay, và fallback đúng vẫn cần kể cả sau khi có fusion). **Fusion runtime wiring = brief/sprint kế tiếp** (`fusion-enablement-brief-*`, CTO sẽ viết).
**Fix (scope copy-only — KHÔNG build fusion ở đây):** (1) bỏ toàn bộ ví dụ PVN/"Phase 2" hardcode; thay bằng gợi ý **template-aware** kéo từ `templates/<industry>/starter_questions.json` (SQL ví dụ + RAG ví dụ của đúng template). (2) Thông điệp tách-câu phải đúng ngữ cảnh mechanical (vd "Top khách hàng theo doanh thu" + "Điều khoản thanh toán trong báo giá là gì?"). (3) **Không** đụng routing/decomposition fusion ở brief này — để dành sprint fusion. Chỉ đảm bảo path `mixed_sql_rag_unsupported` không hardcode heavy-industry, để sprint fusion sau nối vào sạch.
**DoD:** câu 6.2 trên workspace mechanical → **không còn chữ "PVN"/"Phase 2"** ở bất kỳ đâu; gợi ý tách-câu là mechanical-correct; regression test cho đúng câu VN này trên template mechanical. Grep `PVN` trong response path = rỗng.

### P1-5 — AI-map timeout 20s file lớn + URL localhost lộ trên prod (Phase 4.5/5.1/#14)
**Locus:** FE `frontend/src/api.ts:58-73` — danh sách `candidates` push `:8000`/`127.0.0.1:8000`/`localhost:8000`/`127.0.0.1:8010` **vô điều kiện** (dòng 71-73 không guard hostname) → khi API prod timeout, thông điệp liệt kê cả localhost. Timeout AI-map call (~20s) làm `import-ai-map (canceled)`.
**Repro:** upload workbook 11 sheet → bấm AI mapping → 4× `import-ai-map (canceled) ~20s` → "Không thể kết nối tới máy chủ API. Đã thử: …`localhost:8000`, `localhost:8010`… (signal timed out)".
**Root cause:** (a) client timeout quá ngắn cho LLM AI-map trên file lớn; (b) FE fallback candidates gồm localhost **không** guard theo môi trường → lộ trên prod (vừa thiếu chuyên nghiệp, vừa lộ FE chưa set `VITE_API_BASE_URL` chuẩn?).
**Fix:** (a) tăng/he stream timeout cho `import-ai-map` (call dài) hoặc hiện progress thay vì cancel câm 20s; (b) **chỉ** push candidate localhost khi `hostname ∈ {localhost,127.0.0.1}` (dev) — prod build không bao giờ liệt kê localhost. Verify `VITE_API_BASE_URL` prod đã set đúng `https://api.orca.thegeng.com/api`.
**DoD:** workbook lớn AI-map **không** cancel câm (hoàn tất hoặc có progress); thông điệp lỗi trên prod **không** chứa localhost/127.0.0.1; vitest cho `candidates` khi hostname=prod → không có localhost.

---

## 4. P2 — UX / copy (không blocking; **không** đổi hành vi số)

> Nguyên tắc: chỉ cải thiện *thông điệp*, giữ nguyên *no-data trung thực*. Không để app đoán số khi thiếu data.

- **P2-1 — No-data nêu tên bảng thiếu (Phase 4.3/4.4/#9).** Locus: empty-result path trong `routers/_query_pipeline.py` + insight. DoD: query fact rỗng → "Chưa có dữ liệu `fact_sales_order` (0 dòng), nên chưa xếp hạng được… Hãy import file đơn hàng" (nêu đúng tên bảng + gợi ý file), thay "Không có dữ liệu để hiển thị".
- **P2-2 — Summary dimension-only không được sập về "no data" (Phase 4.1/#7).** Repro: "Tóm tắt… máy, sản phẩm, khách hàng và đơn hàng" khi dims có / facts rỗng → trả "Không có dữ liệu". DoD: trả partial summary có cấu trúc (Máy: 5 / SKU: 6 / KH: 4 / Đơn: chưa import), không sập.
- **P2-3 — Source card: filename gốc + tag AI mapping + gom chunk cùng file (Phase 3B/5.2/5.4/#5/#16).** Locus: FE source card + workspace data card (`canonical_commit` → tên file gốc). DoD: hiện `05_excel_messy_sales_export.xlsx` + badge "AI mapping"/"canonicalized by ORCA"; gom `_tables` + text chunk cùng 1 file vào 1 card; "Import gần nhất: … · N files · AI mapping".
- **P2-4 — Warning panel collapsible cho preview nhiều cảnh báo (Phase 4.4/#10).** Repro: file operations → ~340 warn dựng tường. DoD: mặc định hiện summary theo bảng/lý do; expand mới hiện chi tiết; cap số dòng render ban đầu.
- **P2-5 — Label + insight cho list dimension-only (Phase 4.2/#8/#4.2).** DoD: nhãn `unit chi phí`→`chi phí đơn vị`/`unit cost`; bỏ insight chung chung "cơ cấu hiệu quả chưa phân tán đều" cho danh sách master; ưu tiên 1 câu súc tích ("Có 5 máy, công suất cao nhất AIDA NC1 Press 110T 120/h").

---

## 5. Gate bắt buộc + workflow (đọc kỹ — §5b)

**Gate trước khi báo cáo nghiệm thu (FULL, không partial — §5b.4):**
```bash
cd ptsc-chat-data
.venv/bin/python -m pytest tests/backend -q                         # baseline + test mới
docker compose up -d postgres && DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai \
  .venv/bin/python -m pytest tests/backend -m postgres -q           # BẮT BUỘC cho P0-3, P1-1, P1-2, P0-2
.venv/bin/python scripts/verify_demo_9q_local.py                    # heavy 9/9 — KHÔNG hồi quy; rồi `git restore '*.json'`
.venv/bin/python scripts/eval_sql_accuracy.py --strict              # P0-2 grain + P1-3 routing
.venv/bin/python scripts/check_schema_sync.py --all                 # nếu đụng schema
.venv/bin/python -m ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402
.venv/bin/python scripts/check_mojibake.py                          # VN UTF-8
cd frontend && npm run test:run && npm run build                    # P0-1, P1-5
```
**Bump `CACHE_KEY_VERSION`** (`backend/cache.py`) khi land P0-2 và/hoặc P1-3 (đổi SQL/intent semantics) — nếu không, cache che mất thay đổi.
**Sprint report PHẢI kèm commit SHA** (§5b.3) + **honest test count** trước/sau (§5b.5). Commit theo cluster (§5b.1), không gộp cuối sprint, không để uncommitted qua đêm (§5b.2).
**Nhánh:** `sprint/import-fusion-hardening-2026-06-05` off v7 HEAD. CTO re-run full gate (gồm Postgres lane) trên nhánh → CTO merge vào v7. **Dev KHÔNG merge v7.**

**Thứ tự đề xuất:** P0-1 (mở khoá multi-file, là root của nhiều lỗi) → P0-3 (chặn mất dữ liệu) → P0-2 (số sai) → P1-1 → P1-2 → P1-3 → P1-4 → P1-5 → P2.

---

## 6. Quyết định sản phẩm

1. **Fusion SQL+RAG cho growth/business — ✅ ĐÃ CHỐT (2026-06-05):** founder duyệt **BẬT** (moat premium), **tách sprint riêng** (`fusion-enablement-brief-*` — CTO viết kế tiếp). Brief này P1-4 chỉ sửa copy + không cản đường fusion sau (xem P1-4).
2. **`canonical_commit` lineage (còn mở):** P2-3 cần lộ tên file gốc — dev xác nhận artifact/import store đã giữ original filename(s) chưa, hay phải thêm field; báo lại CTO nếu cần thêm migration.

— Hết brief. Mọi item locus đã được CTO verify trong code; dev cần repro lại trước khi sửa và viết regression **đi qua đường thật** (route/endpoint), không chỉ unit nội bộ.
