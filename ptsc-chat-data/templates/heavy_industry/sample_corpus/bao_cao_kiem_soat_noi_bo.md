# BÁO CÁO ĐÁNH GIÁ HỆ THỐNG KIỂM SOÁT NỘI BỘ
## Mã báo cáo: KSNB-2024-Q1 — Bộ phận Kiểm toán nội bộ Công ty XYZ

**Kỳ đánh giá:** Quý I/2024
**Phát hành:** 22/04/2024

## I. Mục tiêu

Đánh giá thiết kế và vận hành của hệ thống kiểm soát nội bộ (Internal Control System — ICS) tại các quy trình:

- Quản lý hợp đồng và đấu thầu
- Mua sắm và quản lý nhà thầu
- Thanh toán và quản lý dòng tiền
- Quản lý kho và tài sản
- Lập và phê duyệt báo cáo tài chính

## II. Tiêu chuẩn áp dụng

- COSO Internal Control — Integrated Framework (2013)
- Sarbanes-Oxley Act — Section 404 (tham chiếu, không bắt buộc)
- Thông tư 22/2024/TT-BTC về Hệ thống Kiểm soát Nội bộ doanh nghiệp Nhà nước

## III. Phát hiện chính

### F-KSNB-01: Phân quyền phê duyệt thanh toán

**Mô tả:** Hệ thống ERP hiện chưa khóa cứng hạn mức phê duyệt theo vai trò. Người dùng có quyền truy cập màn hình phê duyệt vẫn có thể bỏ qua bước kiểm tra hạn mức.

**Mức độ:** Cao
**Khuyến nghị:** Cấu hình segregation of duties (SoD) trong ERP Q2/2024.

### F-KSNB-02: Đối chiếu công nợ không tự động

**Mô tả:** Đối chiếu công nợ với khách hàng được thực hiện thủ công 3 tháng/lần. Không có cảnh báo tự động khi số dư hai bên lệch.

**Mức độ:** Trung bình
**Khuyến nghị:** Tích hợp module đối chiếu công nợ tự động trong nền tảng Hệ thống Analytics AI hoặc ERP nâng cấp 2024.

### F-KSNB-03: Bảo mật chứng từ điện tử

**Mô tả:** 18 trường hợp chứng từ điện tử (hóa đơn, biên bản nghiệm thu) được lưu trữ trên SharePoint phòng nhưng không có signing chain hoặc audit log truy cập.

**Mức độ:** Trung bình
**Khuyến nghị:** Áp dụng e-signature theo Nghị định 130/2018/NĐ-CP và lưu trữ tập trung qua Document Management System.

### F-KSNB-04: Thẩm quyền ký hợp đồng

**Mô tả:** Một số phụ lục hợp đồng giá trị 1–3 tỷ VND ký bởi Phó Tổng Giám đốc kiêm phụ trách dự án; theo quy chế phải có chữ ký Tổng Giám đốc khi tích lũy giá trị phụ lục vượt 5% giá trị hợp đồng gốc.

**Mức độ:** Cao
**Khuyến nghị:** Cấu hình hệ thống quản lý hợp đồng tự động cảnh báo khi tổng giá trị phụ lục vượt ngưỡng.

## IV. Đánh giá tổng thể

ICS của Công ty XYZ đạt mức **"Cải thiện liên tục"** (Continuous Improvement) trong khung trưởng thành 5 cấp. Để đạt mức **"Tối ưu hóa"** (Optimized), cần:

1. Tự động hóa kiểm soát phân quyền theo vai trò
2. Tích hợp dashboard kiểm soát nội bộ với báo cáo tài chính
3. Đào tạo thường xuyên cho cán bộ về quy chế và rủi ro

## V. Kế hoạch khắc phục

Các phát hiện F-KSNB-01 và F-KSNB-04 (mức độ Cao) phải hoàn tất trong Quý II/2024.
F-KSNB-02 và F-KSNB-03 (Trung bình) hoàn tất trong Quý III/2024.

Phòng Kiểm toán nội bộ tái kiểm tra tại Quý IV/2024.
