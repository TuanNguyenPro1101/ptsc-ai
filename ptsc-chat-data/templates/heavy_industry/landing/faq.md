# FAQ — Heavy Industry & EPC

## 1. ORCA AI phù hợp với loại hình công ty nào trong ngành Heavy Industry?

ORCA AI phù hợp với: công ty dịch vụ kỹ thuật dầu khí (O&G services), tổng thầu EPC, nhà sản xuất công nghiệp nặng (thép, xi măng, hóa chất), nhà thầu hạ tầng, công ty khai khoáng. Điều kiện cốt lõi: bạn quản lý nhiều dự án / hợp đồng và cần theo dõi doanh thu, chi phí, tiến độ theo kỳ.

## 2. Tôi cần chuẩn bị dữ liệu theo định dạng nào để bắt đầu?

Tải file Excel mẫu từ wizard onboarding. Bạn cần điền 3 sheet: `dim_project` (danh sách dự án), `fact_project_finance` (doanh thu/chi phí theo tháng), `fact_contract_billing` (hóa đơn theo hợp đồng). Hệ thống tự validate và báo lỗi nếu có cột thiếu.

## 3. ORCA có thể hỏi về hợp đồng không, hay chỉ hỏi số liệu?

Có. ORCA kết hợp hai nguồn: (1) dữ liệu số từ Excel/DB — doanh thu, chi phí, tiến độ; (2) tài liệu doanh nghiệp — hợp đồng PDF, quy chế thanh toán, thông tư thuế. Bạn có thể hỏi: *"Điều khoản thanh toán hợp đồng ABC quy định gì, và hiện tại đã billing được bao nhiêu %?"* — ORCA trả lời kết hợp cả hai.

## 4. Tiếng Việt trong hệ thống có đủ chính xác cho câu hỏi nghiệp vụ không?

ORCA được xây dựng natively cho tiếng Việt với từ điển KPI chuyên ngành (doanh thu ghi nhận, tỷ lệ thu tiền, tiến độ vs kế hoạch…). Không phải bản dịch từ tiếng Anh — không bị mất ngữ nghĩa nghiệp vụ.

## 5. Dữ liệu của tôi có được bảo mật không?

Dữ liệu của từng tổ chức được lưu trong schema Postgres riêng biệt (`org_{id}`) — không trộn lẫn với tổ chức khác. Dữ liệu không được dùng để train model. Bạn có thể yêu cầu xóa toàn bộ dữ liệu bất kỳ lúc nào.

## 6. Hệ thống kết nối với ERP (SAP, Oracle, Bravo) như thế nào?

Hiện tại: upload Excel/CSV. Connector ERP trực tiếp (SAP, Oracle, Bravo) đang trong roadmap Q3 2026. Nếu ERP của bạn có thể export Excel, bạn có thể dùng ngay từ bây giờ.

## 7. Bao nhiêu người dùng tôi cần để bắt đầu?

Bắt đầu với 1 người (Admin). Gói Starter cho 3 người, Growth cho 10 người, Business cho 30 người. Bạn có thể thêm người dùng bất kỳ lúc nào.

## 8. Khi nào tôi cần nâng cấp lên Enterprise / Deep Track?

Nếu bạn cần: triển khai on-premise (không lưu dữ liệu lên cloud), tích hợp SSO với Active Directory, tùy chỉnh KPI sâu theo domain riêng, hoặc SLA uptime 99.5%+ — vui lòng liên hệ để được tư vấn Enterprise.

## 9. Hệ thống xử lý dữ liệu nhạy cảm (PII) như thế nào?

Mặc định, bạn kiểm soát dữ liệu nào upload. Hệ thống không tự động thu thập thông tin cá nhân. Nếu dữ liệu của bạn có PII (tên nhân viên, thông tin khách hàng cá nhân), khuyến nghị dùng gói Business với tính năng PII masking trước khi truy vấn.

## 10. Tôi có thể thử trước khi trả tiền không?

Có. 14 ngày dùng thử miễn phí toàn bộ tính năng, không cần thẻ tín dụng. Sau 14 ngày, nếu không nâng cấp, tài khoản chuyển sang trạng thái read-only (xem được dữ liệu nhưng không query).
