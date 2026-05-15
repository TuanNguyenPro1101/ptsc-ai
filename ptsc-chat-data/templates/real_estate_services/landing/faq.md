# FAQ — Real Estate & Services

## 1. ORCA AI phù hợp với loại hình bất động sản và dịch vụ nào?

ORCA AI phù hợp với: chủ đầu tư dự án nhà ở/căn hộ, nhà phát triển bất động sản nghỉ dưỡng, chuỗi khách sạn và resort, chuỗi F&B (nhà hàng, cà phê), nhà cung cấp văn phòng dịch vụ (serviced office), và công ty quản lý tòa nhà. Điều kiện cốt lõi: bạn quản lý dữ liệu bán hàng, đặt phòng, doanh thu dịch vụ và cần phân tích nhanh mà không phụ thuộc vào BI team.

## 2. Tôi cần chuẩn bị dữ liệu gì để bắt đầu?

Tải file Excel mẫu từ wizard onboarding. Bạn cần điền tối thiểu 3 sheet:
- `dim_property` — danh mục dự án / khách sạn / cửa hàng
- `dim_customer` — danh sách khách hàng / khách lưu trú
- `fact_sales` — hợp đồng bán căn (BĐS) hoặc đặt phòng (hospitality)

Tùy sub-segment, bạn có thể bổ sung thêm:
- `fact_occupancy` — công suất phòng hàng ngày (khách sạn, chuẩn STR)
- `fact_revenue` — doanh thu F&B và dịch vụ (chuỗi F&B, văn phòng cho thuê)

## 3. ORCA có hỗ trợ ghi nhận doanh thu theo tiến độ thi công (IFRS 15) không?

Có. Cột `completion_pct` trong `fact_sales` cho phép ORCA tính doanh thu được ghi nhận theo phương pháp hoàn thành (Percentage of Completion theo IFRS 15). Hỏi: *"Doanh thu ghi nhận tháng này của dự án A theo tiến độ xây dựng là bao nhiêu?"* — ORCA tổng hợp ngay từ dữ liệu completion_pct bạn cung cấp.

## 4. Tôi có thể hỏi về nội dung hợp đồng và điều khoản pháp lý không?

Có. ORCA kết hợp hai nguồn: (1) dữ liệu số (doanh số, hoa hồng, công suất phòng), và (2) tài liệu (hợp đồng mua bán, chính sách đặt chỗ, hợp đồng nhượng quyền, luật KDBĐS). Ví dụ: *"Hợp đồng quy định phạt bao nhiêu nếu chậm bàn giao, và dự án X hiện tại hoàn thành bao nhiêu %?"*

## 5. Theo dõi OCC, ADR và RevPAR khách sạn theo chuẩn STR có được không?

Có. ORCA tính đầy đủ 3 chỉ số STR cốt lõi từ bảng `fact_occupancy`:
- **OCC** = occupied_rooms / available_rooms
- **ADR** = room_revenue / occupied_rooms
- **RevPAR** = room_revenue / available_rooms (= OCC × ADR)

Có thể phân tích theo ngày, tuần, tháng, kênh đặt phòng (direct / OTA / corporate).

## 6. Tôi có thể theo dõi hiệu suất agent và hoa hồng không?

Có. Với bảng `dim_agent` và `fact_commission`, ORCA trả lời: agent nào bán nhiều nhất, tổng hoa hồng đã chi trả, tỷ lệ chuyển đổi booking sang hợp đồng của từng agent. Hệ thống cũng hỗ trợ chính sách bậc thang (Bronze / Silver / Gold / Platinum) nếu bạn điền cột `commission_tier`.

## 7. SSS Growth cho chuỗi F&B được tính như thế nào?

ORCA tính Same-Store Sales Growth dựa trên cột `is_same_store = 1` trong `fact_revenue` — chỉ tính các outlet đã mở ≥12 tháng. Hỏi: *"SSS Growth của chuỗi F&B so với cùng kỳ năm ngoái?"* — ORCA loại các cửa hàng mới mở khỏi phép tính, đảm bảo tăng trưởng phản ánh thực chất kinh doanh.

## 8. Tôi có thể phân tích pipeline bán hàng và tỷ lệ chuyển đổi không?

Có. Với bảng `fact_booking`, ORCA theo dõi: tổng giá trị booking đang pending, tỷ lệ chuyển từ booking sang hợp đồng ký, booking nào sắp hết hạn 7 ngày. Giúp Sales Director biết ngay pipeline có đủ đệm để đạt mục tiêu tháng không.

## 9. Dữ liệu nhạy cảm (tên khách hàng, số điện thoại) được xử lý như thế nào?

Chúng tôi khuyến nghị chỉ nhập `customer_code` thay vì tên và SĐT thật. Gói Business có tính năng PII masking tự động theo Nghị định 13/2023/NĐ-CP. Dữ liệu BĐS thường không chứa nhiều PII nếu bạn dùng mã khách hàng thay vì thông tin cá nhân.

## 10. Tôi có thể thử trước khi trả tiền không?

Có. 14 ngày dùng thử toàn bộ tính năng, không cần thẻ tín dụng. Sau 14 ngày, tài khoản chuyển sang read-only — bạn vẫn xem được dữ liệu và lịch sử câu hỏi nhưng không chạy được query mới cho đến khi nâng cấp.
