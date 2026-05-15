# FAQ — Commerce & Logistics

## 1. ORCA AI phù hợp với loại hình doanh nghiệp thương mại nào?

ORCA AI phù hợp với: chuỗi bán lẻ, nhà phân phối sỉ lẻ, seller trên Shopee/Tiki/Lazada, công ty thương mại điện tử, nhà cung cấp 3PL, công ty vận tải hàng hóa, và đơn vị giao hàng chặng cuối. Điều kiện cốt lõi: bạn quản lý dữ liệu bán hàng, tồn kho và/hoặc đơn giao hàng và cần phân tích nhanh.

## 2. Tôi cần chuẩn bị dữ liệu gì để bắt đầu?

Tải file Excel mẫu từ wizard onboarding. Bạn cần điền 4 sheet:
- `dim_product` — danh mục SKU, giá bán, giá vốn
- `fact_sales` — đơn hàng theo ngày, SKU, kênh
- `fact_inventory` — snapshot tồn kho (ngày × SKU × kho)
- `fact_shipment` — đơn vận chuyển, tình trạng, ngày giao thực tế

Hệ thống tự validate và báo lỗi chi tiết (sai cột, sai kiểu dữ liệu, thiếu FK).

## 3. ORCA hỗ trợ đa kênh (Shopee, Tiki, offline) không?

Có. Bạn chỉ cần đảm bảo cột `channel` trong `fact_sales` ghi đúng kênh (shopee, tiki, lazada, offline, website...). ORCA tự phân tích theo kênh khi bạn hỏi "doanh thu kênh nào cao nhất?" hoặc "AOV của shopee vs offline tháng này?"

## 4. Tôi có thể hỏi về hợp đồng 3PL và chính sách vận hành không?

Có. ORCA kết hợp hai nguồn: (1) dữ liệu số (doanh thu, tồn kho, hiệu suất tài xế), và (2) tài liệu (hợp đồng 3PL, SLA tài xế, quy chế kho vận). Ví dụ: *"Hợp đồng 3PL quy định mức phạt gì nếu tỷ lệ giao hàng dưới 95%, và tháng này hiệu suất của nhà cung cấp đang ở đâu?"*

## 5. Có thể theo dõi tồn kho realtime không?

ORCA phân tích dữ liệu bạn đã upload. Để realtime, bạn cần tích hợp API đẩy dữ liệu từ WMS hoặc hệ thống POS của bạn vào ORCA (tính năng trong gói Growth+). Với upload thủ công, tần suất refresh phụ thuộc vào bạn (thông thường cuối ngày hoặc mỗi 4 giờ).

## 6. Hệ thống xử lý dữ liệu nhạy cảm (tên KH, địa chỉ) như thế nào?

Chúng tôi khuyến nghị ẩn danh hóa PII (tên khách hàng, số điện thoại) trước khi upload vào ORCA — chỉ giữ mã KH (customer_code) thay vì tên thật. Gói Business có tính năng PII masking tự động tại thời điểm upload.

## 7. ORCA có tích hợp được với phần mềm kế toán / ERP không?

Hiện tại: upload Excel/CSV. Connector trực tiếp với Bravo, MISA, SAP Commerce đang trong roadmap Q3 2026. Nếu phần mềm của bạn có tính năng export Excel/CSV, bạn có thể dùng ngay bây giờ.

## 8. Tôi có thể hỏi ORCA về khách hàng nào sắp rời đi (churn)?

Có, nếu bạn có dữ liệu lịch sử mua hàng. Ví dụ: *"Khách hàng nào không mua trong 60 ngày, từng mua từ 3 đơn trở lên?"* ORCA tổng hợp danh sách và lịch sử mua của họ ngay lập tức.

## 9. Bao nhiêu người dùng tôi cần?

Bắt đầu với 1 người (Admin). Gói Starter cho 3 người, Growth cho 10 người, Business cho 30 người. Nhiều nhất là đội Sales + Operations + trưởng kho cùng dùng.

## 10. Tôi có thể thử trước khi trả tiền không?

Có. 14 ngày dùng thử toàn bộ tính năng, không cần thẻ tín dụng. Sau 14 ngày, tài khoản chuyển sang read-only — bạn vẫn xem được dữ liệu nhưng không chạy được query mới cho đến khi nâng cấp.
