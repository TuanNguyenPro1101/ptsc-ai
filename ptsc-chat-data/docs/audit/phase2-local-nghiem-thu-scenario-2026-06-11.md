# Phase 2 — Kịch bản nghiệm thu trực quan (local)

**Ngày:** 2026-06-11 · **Branch:** `integrate-p2` · cho **anh Brian** tự bấm thử trên UI local.

## 0. Chuẩn bị (em đã làm sẵn)
- Backend `:8010` + Frontend `:5173` đang chạy; Postgres `ptsc-postgres` healthy.
- Đã bật cờ trong `.env` (LOCAL ONLY, **chưa** vào repo — `.env` gitignored): `CHART_DRILL_ENABLED=true`, `USER_MEMORY_INJECT=true`.
- Workspace `default` = template **mechanical_manufacturing** (máy/sản phẩm/khách hàng — KHÔNG có "đơn vị kinh doanh").
- Mở: **http://localhost:5173** (tự đăng nhập pilot `…@local`, org `default`, role Admin).

> Nếu cần khởi động lại backend sau khi sửa cờ: `lsof -ti :8010 | xargs kill -9` rồi `(cd ptsc-chat-data/backend && ../.venv/bin/python -m uvicorn main:app --host 0.0.0.0 --port 8010 &)`. Backend **không hot-reload**.

---

## 1. T2 — Honest-abstain (ORCA biết mình KHÔNG có dữ liệu gì)
Tính năng này **luôn bật** (không cần cờ). Vì workspace `default` đang BẬT web-search, hãy **tắt web cho câu hỏi này** (bấm tắt globe ở ô chat) để thấy đúng nhánh abstain nội bộ.

| Hỏi (tắt web) | Kỳ vọng |
|---|---|
| `Lượng phát thải carbon theo từng dự án` | "Không đủ dữ liệu… workspace chưa có **dữ liệu phát thải/ESG**", **confidence THẤP**, KHÔNG có bảng số bịa |
| `Điểm hài lòng khách hàng CSAT theo sản phẩm` | Tương tự — báo thiếu **dữ liệu CSAT/NPS** |
| `Chi phí marketing và quảng cáo theo sản phẩm` | Báo thiếu **dữ liệu chi phí marketing** |

**Đối chứng (phải KHÔNG abstain — trả lời bình thường):**
- `Số lượng nhân viên theo phòng ban`, `Khối lượng sản xuất theo máy` → trả lời bình thường (đây là bẫy dấu "lượng/lương" — phải không nhầm thành abstain).

> Em đã xác minh live: câu abstain trả **HTTP 200 + confidence 0.4 (thấp)**. (Trước đó có bug 400 — em đã sửa, xem §findings.)

---

## 2. C2 — Chart drill (bấm cột → truy vấn chi tiết có lineage)
1. Hỏi: **`Top 5 khách hàng theo doanh thu`** (tắt web). → ra **biểu đồ cột**, góc trên hiện badge **"drill"**.
2. **Bấm vào 1 cột** (ví dụ *Samsung Supplier Center*). → mở **modal drill**: câu hỏi chi tiết tự sinh, **bảng số + SQL + badge lineage/AST**. Đây là **truy vấn mới qua pipeline** (không phải cắt dữ liệu sẵn) — SQL có `WHERE customer = …`.
3. Hỏi `Doanh thu theo sản phẩm` → bấm cột 1 sản phẩm → tương tự.

> ⚠️ Lưu ý demo: chỉ bấm vào giá trị **có dữ liệu chi tiết**. Nếu bấm giá trị không có grain con, drill trả "không đủ dữ liệu" (hiện tại modal có thể không hiện gì — xem §findings, đây là điểm em đề xuất tinh chỉnh).

### 2b. Brush/zoom (kéo chọn khoảng thời gian)
1. Hỏi 1 câu chuỗi thời gian ra **line/area**: ví dụ `Xu hướng doanh thu theo tháng`.
2. Dưới biểu đồ có **thanh brush** + badge "kéo để chọn khoảng". **Kéo chọn** vài tháng → hiện nút **"Phân tích `<từ>` → `<đến>`"**.
3. Bấm nút → re-query đúng khoảng đó qua pipeline (1 lần, không spam).

> Nếu câu tháng ra biểu đồ **cột** (không phải line), brush sẽ không hiện — đó là đúng (brush chỉ cho line/area). Thử "xu hướng/trend theo tháng" để ép ra line.

---

## 3. M2 — Cá nhân hóa gợi ý (KHÔNG bao giờ đổi số)
Cơ chế: ORCA học KPI/chiều anh hay hỏi → **đẩy các câu gợi ý liên quan lên trên**. (Em đã xác minh capture live: tài khoản `brian@local` đã có 5 tín hiệu — `sales_revenue` 6 hits, `product_name` 3 hits…)

1. Hỏi vài câu về **doanh thu/sản phẩm** (ví dụ `Doanh thu theo sản phẩm` 2–3 lần).
2. Gõ lời chào `xin chào` (hoặc câu ngoài phạm vi) → ORCA trả về **danh sách câu gợi ý**; các câu liên quan **doanh thu/sản phẩm** sẽ **xếp lên trước**.
3. Vào **Quản lý workspace → Bộ nhớ của tôi**: thấy các tín hiệu đã học, **xóa 1 tín hiệu** → gợi ý hết ưu tiên câu đó (delete-removes-effect).

**Bất biến số (quan trọng):** hỏi cùng 1 câu phân tích **trước/sau khi bật cờ** → **số & SQL y hệt** (cá nhân hóa chỉ đổi thứ tự gợi ý + giọng văn, không đụng số). Đã có test tự động khẳng định điều này.

---

## ⚠️ Findings trong lúc nghiệm thu live (em đã sửa hết, gate xanh lại)
Bật cờ chạy thật đã lộ 3 bug mà "gate xanh" trước đó KHÔNG bắt được (vì test chỉ chạy nhánh cờ-TẮT). Đã sửa + thêm test hồi quy + chạy lại full gate:
1. **Abstain 400** — capability-gap trả `sql=None` mà `QueryResponse.sql` bắt buộc là chuỗi → 400 trên template heavy/mechanical (web off). Sửa `sql=""`. (Đồng thời vá luôn bug tiềm ẩn M3 non-heavy trên prod.)
2. **Drill 500** — endpoint `/api/query/drill` viết theo API helper **cũ** (4 lời gọi sai chữ ký), chưa từng chạy thật. Sửa preamble + nối postprocess thật → drill ra insight+charts.
3. **Chart không drillable** — `_apply_drillable` chỉ nằm trong nhánh chart LLM; câu deterministic (đa số) đi nhánh fallback → chart trơ. Đánh dấu drillable ở fallback.

## Điểm còn hở (đề xuất, KHÔNG chặn merge)
- **M2 default-lens (persona) chưa hoạt động**: đọc tín hiệu `persona_lens` nhưng M1 capture **chưa ghi** loại này (chỉ ghi kpi/dimension/question). → mặt cá nhân hóa **gợi ý** chạy tốt; **default-lens nằm im** tới khi thêm 5 dòng capture persona. An toàn số. Anh quyết: thêm capture giờ, hay để dormant như các cờ-off khác.
- **Drill vào giá trị không có grain con** trả 400 → đề xuất đổi thành 200 + "không đủ dữ liệu ở mức chi tiết này" (UX mượt hơn).
- Nhãn drill hiện ghi raw field (`customer_name`) thay vì "khách hàng" — cosmetic, thêm vài map VN là xong.

## Tắt cờ sau khi nghiệm thu
Sửa `.env` xóa 2 dòng `CHART_DRILL_ENABLED`/`USER_MEMORY_INJECT` (hoặc `=false`) rồi restart backend — về đúng trạng thái ship (flag-off).
