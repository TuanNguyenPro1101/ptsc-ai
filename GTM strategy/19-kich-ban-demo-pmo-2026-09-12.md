# Kịch bản demo PMO — PTSC (2026-09-12)

Nhánh `feature/pmo-task-tracking`. Chạy local: backend :8010, frontend :5173
(xem `ptsc-chat-data/docs/runbook/local-dev-mac.md`). Dữ liệu: snapshot báo cáo
giao ban PTSC, mốc cập nhật **21/08/2026**, 389 nhiệm vụ / 27 ban chủ trì.

## Trước khi vào phòng họp

1. Backend + frontend đang chạy, mở sẵn `http://localhost:5173/workspace`.
2. **Hâm nóng cache**: `.venv/bin/python scripts/warm_pmo_demo_cache.py` —
   chạy hết 12 câu dưới đây một lượt và in ra câu nào thiếu phân tích/biểu đồ.
   Sau khi hâm nóng, câu đã hỏi trả lời trong ~0,2–2s; câu mới ~4s.
3. Tạo một đoạn chat mới (nút `+`) để lịch sử sạch.

Mỗi câu trả lời có 4 khối: câu kết luận (số do SQL), **Xu hướng** + **Nguyên
nhân** (do AI viết trên số đã tính), **Hành động đề xuất**, và **Biểu đồ**.

## Màn 1 — Bức tranh toàn Tổng công ty (2 phút)

| # | Câu hỏi | Điểm nhấn khi nói |
|---|---|---|
| 1 | Mỗi ban chủ trì đang phụ trách bao nhiêu nhiệm vụ? Xếp từ nhiều đến ít. | 389 nhiệm vụ / 27 ban, **hiện đủ 27 ban** chứ không cắt top 20 |
| 2 | Nhiệm vụ trọng tâm và nhiệm vụ thường xuyên mỗi loại có bao nhiêu? | phân loại theo đúng Khung báo cáo giao ban |
| 3 | Mỗi nhóm công việc có bao nhiêu nhiệm vụ? | 25 nhóm công việc — đọc ra cơ cấu công việc |

## Màn 2 — Điểm nóng: quá hạn (3 phút)

| # | Câu hỏi | Điểm nhấn |
|---|---|---|
| 4 | Có bao nhiêu nhiệm vụ đang quá hạn? | 54 nhiệm vụ. Câu trả lời là **một con số**, nhưng ORCA tự tách thêm biểu đồ theo ban — và chỉ hiện khi tổng khớp đúng 54 |
| 5 | Những nhiệm vụ nào quá hạn nhưng chưa giải trình lý do? | 56 hạng mục / 51 nhiệm vụ — **đây là câu PMO cần nhất** |
| 6 | Đơn vị nào có tỷ lệ quá hạn cao nhất? | tỷ lệ luôn đọc kèm **mẫu số**: 50% trên 14 nhiệm vụ khác hẳn 100% trên 2 |

## Màn 3 — Đào sâu một ban (3 phút)

| # | Câu hỏi | Điểm nhấn |
|---|---|---|
| 7 | Tổng hợp tình hình Ban Thương mại | 6 chỉ số một ban: tổng / quá hạn / đã giải trình / đúng tiến độ / chưa tiến triển / chưa cập nhật |
| 8 | *(hỏi nối tiếp)* Những nhiệm vụ quá hạn của ban này là gì? | ORCA giữ bộ lọc "Ban Thương mại" từ lượt trước — không phải hỏi lại |
| 9 | Nhiệm vụ nào có đề xuất, kiến nghị? | phần **✨ Tóm tắt bởi AI** trích thẳng văn bản báo cáo, có dẫn mã hạng mục |

## Màn 4 — Đóng gói cho lãnh đạo (2 phút)

| # | Thao tác | Điểm nhấn |
|---|---|---|
| 10 | Bấm **Tạo kế hoạch** trên một hành động đề xuất | hành động thành việc có người chịu trách nhiệm |
| 11 | Nút **Báo cáo giao ban** → chọn ban → *Tạo báo cáo* | bản tin họp đầy đủ: việc đã làm, kế hoạch, quá hạn, kiến nghị — lưu trong Workspace › Báo cáo |
| 12 | **Xuất PDF** trên khung kết quả | in ra bản A4 để phát tay (dialog in của trình duyệt → Save as PDF) |
| 13 | Bấm vào một lượt chat cũ ở khung trái | xem lại nguyên kết quả của lượt đó, không phải hỏi lại |

## Ba câu hỏi PTSC sẽ hỏi — và câu trả lời

**"Số này AI bịa hay lấy từ báo cáo của chúng tôi?"**
Mọi con số đều do SQL chạy trên chính file báo cáo giao ban; AI chỉ viết lời
diễn giải, và mọi con số trong lời diễn giải bị đối chiếu ngược lại với số đã
tính — sai một chữ số là cả câu bị bỏ. Bấm "Cách tôi tìm ra kết quả" để xem
đúng câu SQL đã chạy, hoặc mở tab **Pipeline** (bật bằng `VITE_SHOW_PIPELINE_TAB=1`
trong `frontend/.env`) để đi hết 6 bước: hiểu câu hỏi → bộ lọc đã áp dụng →
SQL → dữ liệu trả về → ai viết phần diễn giải → biểu đồ lấy số từ đâu, kèm
thời gian và chi phí từng chặng. Tab này chỉ dành cho bản local/pilot, tự tắt
khi chạy ở chế độ demo công khai.

**"389 hay bao nhiêu mới là đúng?"**
389 = số **mã nhiệm vụ** (đã gộp các hạng mục con của cùng một nhiệm vụ).
Khi câu hỏi hỏi ở cấp hạng mục, ORCA nói rõ "hạng mục" thay vì "nhiệm vụ".

**"Dữ liệu tính đến bao giờ?"**
21/08/2026 — hiện ngay trên báo cáo giao ban và trong các câu trả lời có mốc hạn.

## Giới hạn, nói trước khi bị hỏi

- Dữ liệu là **một snapshot**, chưa nối trực tiếp vào hệ thống của PTSC; muốn
  cập nhật hàng kỳ thì cần một đường nạp file định kỳ.
- ORCA **không suy diễn nguyên nhân** — bảng nhiệm vụ không chứa bằng chứng
  nhân quả, nên phần "Nguyên nhân" chỉ mô tả cách đọc con số.
- Chưa có phân quyền theo ban trong bản demo: ai mở cũng thấy toàn bộ 27 ban.
