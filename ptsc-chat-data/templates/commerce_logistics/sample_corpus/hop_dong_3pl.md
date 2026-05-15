# Hợp Đồng Dịch Vụ Logistics Bên Thứ Ba (3PL)

**doc_type:** contract
**department:** Supply Chain / Procurement
**tags:** 3PL, logistics, contract, SLA, outsourcing
**version:** 1.0 (Template)

---

## 1. Thông Tin Hợp Đồng

**Bên A (Chủ Hàng):** [Tên công ty]
**Bên B (Nhà Cung Cấp 3PL):** [Tên công ty logistics]
**Thời Hạn Hợp Đồng:** 12 tháng, tự động gia hạn nếu không có thông báo chấm dứt trước 30 ngày

## 2. Phạm Vi Dịch Vụ

Bên B cung cấp các dịch vụ sau:
- **Kho bãi:** Nhận hàng, kiểm đếm, phân loại, lưu kho, xuất hàng
- **Fulfillment:** Pick-pack-ship cho đơn B2C và B2B
- **Vận chuyển nội địa:** Giao hàng chặng cuối (last-mile) theo tuyến đã thỏa thuận
- **Quản lý trả hàng (Reverse Logistics):** Thu hồi, kiểm tra, phân loại hàng hoàn trả

## 3. Phí Dịch Vụ

| Dịch Vụ | Đơn Vị | Mức Giá (VND) |
|---|---|---|
| Lưu kho | Pallet/tháng | [X,000,000] |
| Nhận hàng vào kho | Pallet | [X00,000] |
| Pick & Pack (≤5 items/đơn) | Đơn hàng | [X0,000] |
| Pick & Pack (>5 items/đơn) | Đơn hàng + item thêm | [X0,000] + [X,000]/item |
| Giao hàng nội thành | Đơn (≤5kg) | [X0,000] |
| Giao hàng liên tỉnh | Đơn (≤5kg) | [X00,000] |
| Reverse logistics | Đơn | [X0,000] |

**Thanh toán:** Net 30 kể từ ngày xuất hóa đơn. Phí được chốt vào ngày cuối tháng dựa trên báo cáo thực tế.

## 4. Cam Kết Dịch Vụ (SLA)

### 4.1 Xử Lý Đơn Hàng

| Chỉ Số | Cam Kết |
|---|---|
| Thời gian xử lý đơn B2C (nhận → xuất kho) | ≤ 4 giờ (đơn trước 12:00) / Ngày hôm sau (đơn sau 12:00) |
| Thời gian xử lý đơn B2B | ≤ 1 ngày làm việc |
| Độ chính xác pick-pack | ≥ 99.5% |
| Tỷ lệ giao thành công | ≥ 95% (nội thành), ≥ 90% (liên tỉnh) |

### 4.2 Kho Bãi

| Chỉ Số | Cam Kết |
|---|---|
| Độ chính xác tồn kho | ≥ 99.8% (kiểm kê tháng) |
| Thời gian nhận hàng vào kho | ≤ 4 giờ kể từ khi xe đến |
| Báo cáo tồn kho | Realtime qua API / cuối ngày qua email |

### 4.3 Phạt Vi Phạm SLA

- Vi phạm SLA giao hàng > 5% trong tháng: giảm 10% phí tháng đó
- Mất hàng / hư hỏng do lỗi Bên B: bồi thường theo giá trị hàng trên hóa đơn mua
- Sai lệch tồn kho > 0.5%: kiểm kê lại không tính phí

## 5. Bảo Mật Dữ Liệu

- Bên B không được chia sẻ dữ liệu đơn hàng, khách hàng của Bên A cho bên thứ ba
- Dữ liệu được xóa trong vòng 90 ngày sau khi hợp đồng chấm dứt
- Bên A có quyền audit hệ thống Bên B 1 lần/năm (thông báo trước 5 ngày)

## 6. Chấm Dứt Hợp Đồng

- Thông báo trước 30 ngày (không có lý do)
- Ngay lập tức nếu vi phạm nghiêm trọng (mất hàng quy mô lớn, vi phạm bảo mật)
- Bên B phải xuất toàn bộ tồn kho của Bên A trong vòng 5 ngày làm việc sau khi chấm dứt
